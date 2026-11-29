# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
# SKILL COPY (scripted-part-from-photos)
# Reusable solid-building helpers extracted from the MadTrace wheel build (wheel_job/build.py). The algorithms
# are copied exactly. Only three mechanical changes so the file can be imported:
#   1. MB.obj / mirrored / join link into bpy.context.scene.collection at call time (build.py used a global COL
#      captured after read_factory_settings; a captured collection goes stale if the caller resets the file).
#   2. triplanar_uv takes uv_tile (default UV_TILE = 50 mm per UV unit, as in the wheel).
#   3. finalize takes axis / flat_up / uv_tile (defaults = the wheel's AXIS and an empty FLAT_UP set).
# Blender 5 only (imports bpy, bmesh, mathutils). Use from a build script run headless:
#   import sys; sys.path.insert(0, r'<scripts>')
#   from solid_helpers import *
"""Hard-surface solids from 2D rings, for scripted part builds in Blender 5 (headless).

Model frame while building: millimetres, +x right, +y up, +z toward the viewer / out of the part's face.
finalize() maps (x, y, z) mm -> Blender (x, -z, y) m so a glTF export comes out x right, y up, z forward, metres.

Rings are lists of (x, y) points, closed implicitly. Every 2D set operation (offset, difference, mirror,
symmetrise) happens BEFORE Blender in shape_prep.py (shapely); this file only stacks, zips, lathes and cuts.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

UV_TILE = 50.0                      # mm per UV unit
AXIS = Matrix(((0.001, 0, 0, 0), (0, 0, -0.001, 0), (0, 0.001, 0, 0), (0, 0, 0, 1)))


# ------------------------------------------------------------------ 2D helpers
def area(r):
    """Signed area of a ring (positive = counter-clockwise)."""
    a = np.asarray(r, float)
    return 0.5 * float(np.dot(a[:, 0], np.roll(a[:, 1], -1)) - np.dot(np.roll(a[:, 0], -1), a[:, 1]))


def ccw(r):
    """Ring as float tuples, closing duplicate dropped, counter-clockwise."""
    r = [(float(p[0]), float(p[1])) for p in r]
    if len(r) > 1 and r[0] == r[-1]:
        r = r[:-1]
    return r if area(r) > 0 else r[::-1]


def mir(r):
    """Mirror a ring across x = 0 (keeps it CCW)."""
    return ccw([(-x, y) for x, y in r])


def circle(cx, cy, r, n=64, a0=0.0):
    """Circle ring of n points."""
    return [(cx + r * math.cos(a0 + 2 * math.pi * k / n), cy + r * math.sin(a0 + 2 * math.pi * k / n)) for k in range(n)]


def rrect(x0, y0, x1, y1, r, n=8):
    """Rounded rectangle ring; corner radius clamped to fit."""
    r = max(1e-3, min(r, (x1 - x0) / 2 - 1e-3, (y1 - y0) / 2 - 1e-3))
    pts = []
    for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rrect_off(x0, y0, x1, y1, r, d, n=8):
    """Offset rounded rect: d > 0 grows, d < 0 shrinks."""
    return rrect(x0 - d, y0 - d, x1 + d, y1 + d, r + d, n)


def sgnpow(v, e):
    """Sign-keeping power, for superellipse sections."""
    return math.copysign(abs(v) ** e, v)


# ------------------------------------------------------------------ mesh builder
class MB:
    """Mesh builder with a vertex dictionary: equal points (rounded to 1e-4 mm) are ONE vertex, so rings shared
    by two bands weld by construction and solids come out watertight. obj(name) makes the object, welds,
    recalculates normals."""

    def __init__(self):
        self.v, self.f, self.idx = [], [], {}

    def vert(self, x, y, z):
        k = (round(x, 4), round(y, 4), round(z, 4))
        i = self.idx.get(k)
        if i is None:
            i = len(self.v)
            self.v.append((float(x), float(y), float(z)))
            self.idx[k] = i
        return i

    def face(self, ids):
        ids = [i for n, i in enumerate(ids) if i != ids[n - 1]]
        if len(set(ids)) >= 3:
            self.f.append(ids)

    def obj(self, name):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.v, [], self.f)
        me.update()
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        fix(ob)
        return ob


_tess_checked = [False]


def tess(ext, holes=()):
    """Triangulate a ring with holes. First call with holes asserts Blender really treats inner loops as holes."""
    loops = [ext, *holes]
    pts = [p for l in loops for p in l]
    tris = tessellate_polygon([[Vector((p[0], p[1], 0.0)) for p in l] for l in loops])
    if not _tess_checked[0] and holes:
        got = sum(abs(area([pts[a], pts[b], pts[c]])) for a, b, c in tris)
        want = abs(area(ext)) - sum(abs(area(h)) for h in holes)
        assert abs(got - want) < 0.01 * want, ('tessellate_polygon does not treat inner loops as holes', got, want)
        _tess_checked[0] = True
    return pts, tris


def cap(mb, ext, z, up, holes=()):
    """Flat face at height z from a ring (+ holes); up=True faces +z."""
    pts, tris = tess(ext, holes)
    for a, b, c in tris:
        pa, pb, pc = pts[a], pts[b], pts[c]
        cr = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
        if abs(cr) < 1e-10:
            continue
        ids = [mb.vert(pa[0], pa[1], z), mb.vert(pb[0], pb[1], z), mb.vert(pc[0], pc[1], z)]
        mb.face(ids if (cr > 0) == up else ids[::-1])


def wall(mb, ring, z0, z1, out=True):
    """Vertical wall of quads along a ring between z0 and z1 (out=False for hole walls)."""
    n = len(ring)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        q = [mb.vert(a[0], a[1], z0), mb.vert(b[0], b[1], z0), mb.vert(b[0], b[1], z1), mb.vert(a[0], a[1], z1)]
        mb.face(q if out else q[::-1])


def zipper(mb, A, za, B, zb, up):
    """Triangle band between two roughly parallel closed rings (both CCW); every triangle touches both rings.

    Use this for chamfer / round slopes between offset rings. Never tessellate a slope as 'polygon with a hole':
    that leaves flat slivers lying in the slope."""
    A_, B_ = np.asarray(A, float), np.asarray(B, float)
    na, nb = len(A_), len(B_)
    j0 = int(np.argmin(((B_ - A_[0]) ** 2).sum(1)))
    i = j = 0
    while i < na or j < nb:
        a0, a1 = A_[i % na], A_[(i + 1) % na]
        b0, b1 = B_[(j0 + j) % nb], B_[(j0 + j + 1) % nb]
        if i >= na:
            adv = False
        elif j >= nb:
            adv = True
        else:
            adv = ((a1 - b0) ** 2).sum() <= ((b1 - a0) ** 2).sum()
        if adv:
            p = (a0, a1, b0)
            tri = [mb.vert(a0[0], a0[1], za), mb.vert(a1[0], a1[1], za), mb.vert(b0[0], b0[1], zb)]
            i += 1
        else:
            p = (a0, b1, b0)
            tri = [mb.vert(a0[0], a0[1], za), mb.vert(b1[0], b1[1], zb), mb.vert(b0[0], b0[1], zb)]
            j += 1
        cr = (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[1][1] - p[0][1]) * (p[2][0] - p[0][0])
        mb.face(tri if (cr > 0) == up else tri[::-1])


def stack(mb, levels, holes=()):
    """Closed solid from rings at rising z: equal consecutive rings -> wall, different rings -> zipped slope.

    levels = [(ring, z), ...] bottom to top. Examples:
      prism        [(r, 0), (r, 5)]
      top chamfer  [(r, 0), (r, 5 - c), (inset_c, 5)]
      quarter round  rings from shape_prep.with_round: ring k at top - drop[k]
      cutter       [(r, z_below_floor), (r, z_above_top)]  (always overshoot the target)
    holes run straight through (vertical walls)."""
    lv = [(ccw(r), float(z)) for r, z in levels]
    hs = [ccw(h) for h in holes]
    cap(mb, lv[0][0], lv[0][1], False, hs)
    cap(mb, lv[-1][0], lv[-1][1], True, hs)
    for (r0, z0), (r1, z1) in zip(lv, lv[1:]):
        if r0 == r1:
            wall(mb, r0, z0, z1)
        else:
            zipper(mb, r0, z0, r1, z1, up=abs(area(r1)) < abs(area(r0)))
    for h in hs:
        wall(mb, h, lv[0][1], lv[-1][1], out=False)
    return mb


def lathe(mb, prof, cx, cy, seg=48, a0=0.0):
    """Revolve an (r, z) polyline about the z axis through (cx, cy). Counter-clockwise profile = outward faces.

    Start and end the profile on r = 0 for a closed solid. For a turret that must blend into a floor, start the
    profile slightly BELOW the floor instead of tangent to it."""
    for k in range(seg):
        t0, t1 = a0 + 2 * math.pi * k / seg, a0 + 2 * math.pi * (k + 1) / seg
        c0, s0, c1, s1 = math.cos(t0), math.sin(t0), math.cos(t1), math.sin(t1)
        for (r0, z0), (r1, z1) in zip(prof, prof[1:]):
            a = mb.vert(cx + r0 * c0, cy + r0 * s0, z0)
            b = mb.vert(cx + r1 * c0, cy + r1 * s0, z1)
            c = mb.vert(cx + r1 * c1, cy + r1 * s1, z1)
            d = mb.vert(cx + r0 * c1, cy + r0 * s1, z0)
            mb.face([a, d, c, b])
    return mb


def arc(cr, cz, rr, rz, a0, a1, n):
    """Elliptic arc points in the (r, z) half-plane, angles in degrees."""
    return [(cr + rr * math.cos(math.radians(a0 + (a1 - a0) * k / n)), cz + rz * math.sin(math.radians(a0 + (a1 - a0) * k / n)))
            for k in range(n + 1)]


def prism_y(mb, poly_xz, y0, y1):
    """Prism of an (x, z) polygon extruded along y from y0 to y1 (side scoops, saddles)."""
    poly = ccw(poly_xz)
    pts, tris = tess(poly)
    for a, b, c in tris:
        mb.face([mb.vert(pts[a][0], y0, pts[a][1]), mb.vert(pts[b][0], y0, pts[b][1]), mb.vert(pts[c][0], y0, pts[c][1])])
        mb.face([mb.vert(pts[c][0], y1, pts[c][1]), mb.vert(pts[b][0], y1, pts[b][1]), mb.vert(pts[a][0], y1, pts[a][1])])
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        mb.face([mb.vert(a[0], y0, a[1]), mb.vert(a[0], y1, a[1]), mb.vert(b[0], y1, b[1]), mb.vert(b[0], y0, b[1])])
    return mb


def radial_box(mb, cx, cy, ang, r_in, r_out, half_w, z0, z1):
    """Box pointing radially out of (cx, cy) at angle ang (radians): flutes, notches, radial cutters."""
    c, s = math.cos(ang), math.sin(ang)
    P = []
    for z in (z0, z1):
        for rr, tt in ((r_in, -half_w), (r_out, -half_w), (r_out, half_w), (r_in, half_w)):
            P.append(mb.vert(cx + rr * c - tt * s, cy + rr * s + tt * c, z))
    for q in ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        mb.face([P[i] for i in q])


# ------------------------------------------------------------------ object helpers
def fix(ob, weld=2e-4):
    """Weld, dissolve degenerate faces, recalc normals."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def stats(ob):
    """verts / tris / open (non-manifold) edges / signed volume in mm3."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    nm = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    vol = bm.calc_volume(signed=True)
    out = {'verts': len(bm.verts), 'tris': len(bm.faces), 'open_edges': nm, 'volume_mm3': round(vol, 1)}
    bm.free()
    return out


def drop(ob):
    """Delete an object and its mesh."""
    me = ob.data
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)


def boolean(target, cutter, op, keep=False):
    """EXACT boolean through an evaluated copy. op = 'DIFFERENCE' | 'UNION' | 'INTERSECT'.

    Prints tris / volume / open edges before and after and asserts the target is not empty, so a bad cut shows
    on the line it happens. The cutter is deleted unless keep=True."""
    before = stats(target)
    mod = target.modifiers.new('bool', 'BOOLEAN')
    mod.operation = op
    mod.object = cutter
    mod.solver = 'EXACT'
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(target.evaluated_get(dg))
    target.modifiers.remove(mod)
    old = target.data
    nm = old.name
    target.data = me
    bpy.data.meshes.remove(old)
    me.name = nm
    fix(target)
    after = stats(target)
    print(f'  bool {op:<10} {target.name:<16} <- {cutter.name:<14} tris {before["tris"]} -> {after["tris"]}  '
          f'vol {before["volume_mm3"]} -> {after["volume_mm3"]}  open {after["open_edges"]}')
    assert after['tris'] > 0, 'boolean emptied the target'
    if not keep:
        drop(cutter)
    return target


def mirrored(ob, name):
    """Copy of ob mirrored across x = 0 (normals flipped back outward)."""
    me = ob.data.copy()
    me.name = name
    me.transform(Matrix.Scale(-1.0, 4, Vector((1, 0, 0))))
    me.flip_normals()
    me.update()
    o2 = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o2)
    return o2


def join(obs, name):
    """Merge meshes into one object (separate closed shells stay separate shells). Use this instead of a UNION
    when shells would share coplanar walls."""
    bm = bmesh.new()
    for o in obs:
        bm.from_mesh(o.data)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for o in obs:
        drop(o)
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


# ------------------------------------------------------------------ finish: UV, axis map, shading
def triplanar_uv(me, uv_tile=UV_TILE):
    """Box-projected UVs in millimetres (uv_tile mm per UV unit), chosen per face by its dominant normal axis."""
    me.calc_loop_triangles()
    nl = len(me.loops)
    vi = np.empty(nl, np.int32)
    me.loops.foreach_get('vertex_index', vi)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)[vi]
    pn = np.empty(len(me.polygons) * 3)
    me.polygons.foreach_get('normal', pn)
    tot = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('loop_total', tot)
    ln = np.repeat(pn.reshape(-1, 3), tot, axis=0)
    ax = np.argmax(np.abs(ln), axis=1)
    uv = np.where((ax == 2)[:, None], co[:, [0, 1]], np.where((ax == 0)[:, None], co[:, [1, 2]], co[:, [0, 2]])) / uv_tile
    layer = me.uv_layers.new(name='UVMap')
    layer.data.foreach_set('uv', uv.astype(np.float32).ravel())


def finalize(ob, mat, sharp, axis=AXIS, flat_up=frozenset(), uv_tile=UV_TILE):
    """Finish one part: weld + normals, triplanar UV in mm, axis map mm -> glTF metres, one material, smooth with
    sharp edges above `sharp` degrees, then a baked weighted-normal pass (FACE_AREA, keep sharp) so large flat
    faces stay flat next to rounds. flat_up = names of open decal sheets whose normals must face +z."""
    me = ob.data
    fix(ob)
    if ob.name in flat_up:      # open decal sheets: recalc cannot know which way is out
        nz = sum(p.normal.z * p.area for p in me.polygons)
        if nz < 0:
            me.flip_normals()
            me.update()
    triplanar_uv(me, uv_tile)
    me.transform(axis)
    me.update()
    me.materials.clear()
    me.materials.append(mat)
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp))
    mod = ob.modifiers.new('wn', 'WEIGHTED_NORMAL')
    mod.keep_sharp = True
    mod.mode = 'FACE_AREA'
    mod.weight = 60
    dg = bpy.context.evaluated_depsgraph_get()
    new = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    old = ob.data
    ob.data = new
    bpy.data.meshes.remove(old)
    new.name = ob.name
