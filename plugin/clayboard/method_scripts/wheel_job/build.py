# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job (tools/part-builds/steering-wheel-madtrace-podium/src).
# WHEEL-SPECIFIC: every build_* function, the named z constants at the top, the material table, FLAT_UP names.
# REUSABLE: the helper block (area/ccw/circle/rrect, MB, tess/cap/wall/zipper/stack/lathe/arc/prism_y/radial_box,
# fix/stats/drop/boolean/mirrored/join, triplanar_uv/finalize). Same code, importable: ../solid_helpers.py.
# Paths: J = the folder above this file's folder (a job dir holding out/shapes.json). Blender 5 headless only.
"""JQ Werks / MadTrace GEN2 PODIUM steering wheel - Blender 5.0 headless build.

Run:  blender --background --factory-startup --python src/build.py -- [--dish 34] [--pod 9.5] [--disp 9.5] [--tag wheel]
Input: out/shapes.json (src/prep.py). Output: out/<tag>.blend, out/<tag>.glb, out/<tag>-report.json.

Model frame while building (mm): origin = wheel axis on the wheel mounting face, +x right, +y up (driver's view),
+z toward the driver. The last step maps (x, y, z) mm -> Blender (x, -z, y) m, so the glTF comes out x right, y up,
z toward the driver, in metres.

Hard-surface rules used here (geometry-spec.md section 8b): traced outlines are extruded as exact prisms, chamfers and
rounds are offset rings zipped together, collars are lathes, pockets / bores / scoops are boolean cuts. No smoothing knob.
"""
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

J = Path(__file__).resolve().parents[1]
OUT = J / 'out'
S = json.loads((OUT / 'shapes.json').read_text())
ARGV = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []


def opt(name, default, cast=float):
    return cast(ARGV[ARGV.index(name) + 1]) if name in ARGV else default


# ------------------------------------------------------------------ named dimensions (mm). OBSERVED plan sizes come
# from shapes.json; every z below is INFERRED (spec section 4/5) and is what the rl-00 camera fit tunes.
TAG = opt('--tag', 'wheel', str)
DISH = opt('--dish', 34.0)          # rim centre plane z (H1: 34 dished R353 / 2.25 flat L360)
T_PLATE = 4.5                       # wheel plate thickness
Z_POD = opt('--pod', 9.5)           # lower pod top (H2: plate + 2 / 5 / 8)
Z_BAND = Z_POD - 0.5                # top band (necks, upper pods)
Z_PAD = Z_BAND + 0.8                # LED pad top
Z_DISP = opt('--disp', 9.5)         # display bezel top (H3: plate + 2 / 5)
Z_BACK = -12.0                      # hub back face
Z_SEAM_B, Z_SEAM_T = -3.2, -2.8     # shell seam groove
Z_COLLAR = Z_POD + 3.0              # lower-pod turret top
Z_PFLOOR = Z_POD - 1.5              # lower-pod pocket floor
Z_FOOT = T_PLATE + 0.5              # apron foot at the wheel-plate edge
Z_NECK = Z_BAND - 2.8               # saddle floor between LED ledge and upper pods
CAP_UP_LOWER, CAP_UP_UPPER = 2.5, 5.5   # cap top above collar / above upper pod top
R_PLATE_HOLE = 26.7
Z_SP0 = T_PLATE / 2                 # spoke centre z at the plate
QR_R, QR_Z = opt('--qr_r', 44.0), opt('--qr_z', -95.0)   # UNKNOWN: plain cylinder behind
MOD_Z0, MOD_Z1 = -19.0, -3.2        # paddle module box
BLADE_Z0, BLADE_Z1 = -9.5, -6.5
UV_TILE = 50.0                      # mm per UV unit

bpy.ops.wm.read_factory_settings(use_empty=True)
COL = bpy.context.scene.collection
PARTS = []          # (object, material name, sharp angle deg)
REPORT = {}


# ------------------------------------------------------------------ 2D helpers
def area(r):
    a = np.asarray(r, float)
    return 0.5 * float(np.dot(a[:, 0], np.roll(a[:, 1], -1)) - np.dot(np.roll(a[:, 0], -1), a[:, 1]))


def ccw(r):
    r = [(float(p[0]), float(p[1])) for p in r]
    if len(r) > 1 and r[0] == r[-1]:
        r = r[:-1]
    return r if area(r) > 0 else r[::-1]


def mir(r):
    return ccw([(-x, y) for x, y in r])


def circle(cx, cy, r, n=64, a0=0.0):
    return [(cx + r * math.cos(a0 + 2 * math.pi * k / n), cy + r * math.sin(a0 + 2 * math.pi * k / n)) for k in range(n)]


def rrect(x0, y0, x1, y1, r, n=8):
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
    return math.copysign(abs(v) ** e, v)


# ------------------------------------------------------------------ mesh builder
class MB:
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
        COL.objects.link(ob)
        fix(ob)
        return ob


_tess_checked = [False]


def tess(ext, holes=()):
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
    pts, tris = tess(ext, holes)
    for a, b, c in tris:
        pa, pb, pc = pts[a], pts[b], pts[c]
        cr = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
        if abs(cr) < 1e-10:
            continue
        ids = [mb.vert(pa[0], pa[1], z), mb.vert(pb[0], pb[1], z), mb.vert(pc[0], pc[1], z)]
        mb.face(ids if (cr > 0) == up else ids[::-1])


def wall(mb, ring, z0, z1, out=True):
    n = len(ring)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        q = [mb.vert(a[0], a[1], z0), mb.vert(b[0], b[1], z0), mb.vert(b[0], b[1], z1), mb.vert(a[0], a[1], z1)]
        mb.face(q if out else q[::-1])


def zipper(mb, A, za, B, zb, up):
    """Triangle band between two roughly parallel closed rings (both CCW); every triangle touches both rings."""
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
    """Closed solid from rings at rising z: equal consecutive rings -> wall, different rings -> zipped slope."""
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
    """Revolve an (r, z) polyline about the z axis through (cx, cy). Counter-clockwise profile = outward faces."""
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
    c, s = math.cos(ang), math.sin(ang)
    P = []
    for z in (z0, z1):
        for rr, tt in ((r_in, -half_w), (r_out, -half_w), (r_out, half_w), (r_in, half_w)):
            P.append(mb.vert(cx + rr * c - tt * s, cy + rr * s + tt * c, z))
    for q in ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        mb.face([P[i] for i in q])


# ------------------------------------------------------------------ object helpers
def fix(ob, weld=2e-4):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def stats(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    nm = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    vol = bm.calc_volume(signed=True)
    out = {'verts': len(bm.verts), 'tris': len(bm.faces), 'open_edges': nm, 'volume_mm3': round(vol, 1)}
    bm.free()
    return out


def drop(ob):
    me = ob.data
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)


def boolean(target, cutter, op, keep=False):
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
    me = ob.data.copy()
    me.name = name
    me.transform(Matrix.Scale(-1.0, 4, Vector((1, 0, 0))))
    me.flip_normals()
    me.update()
    o2 = bpy.data.objects.new(name, me)
    COL.objects.link(o2)
    return o2


def join(obs, name):
    """Merge meshes into one object (separate closed shells stay separate shells)."""
    bm = bmesh.new()
    for o in obs:
        bm.from_mesh(o.data)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for o in obs:
        drop(o)
    ob = bpy.data.objects.new(name, me)
    COL.objects.link(ob)
    return ob


def part(ob, mat, sharp=30.0):
    PARTS.append((ob, mat, sharp))
    return ob


# ------------------------------------------------------------------ F1 rim
def build_rim():
    cl = np.asarray(ccw(S['rim_centreline']))
    n = len(cl)
    t = np.roll(cl, -1, 0) - np.roll(cl, 1, 0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    nrm = np.stack([t[:, 1], -t[:, 0]], 1)
    a, b, p, K = S['rim_half_radial'], S['rim_half_axial'], 2.4, 36
    sec = [(a * sgnpow(math.cos(2 * math.pi * k / K), 2 / p), b * sgnpow(math.sin(2 * math.pi * k / K), 2 / p)) for k in range(K)]
    mb = MB()
    rings = [[mb.vert(cl[i, 0] + u * nrm[i, 0], cl[i, 1] + u * nrm[i, 1], DISH + v) for u, v in sec] for i in range(n)]
    for i in range(n):
        A, B = rings[i], rings[(i + 1) % n]
        for k in range(K):
            mb.face([A[k], B[k], B[(k + 1) % K], A[(k + 1) % K]])
    part(mb.obj('rim-suede'), 'mv-suede-black', 80)


# ------------------------------------------------------------------ F2 spokes
def spoke(dense, axis, sign, name):
    K = 32
    mb = MB()
    rings = []
    for pos, c, w, t, f, p in dense:
        zc = Z_SP0 + f * (DISH - Z_SP0)
        ids = []
        for k in range(K):
            ph = 2 * math.pi * k / K
            u, v = (w / 2) * sgnpow(math.cos(ph), 2 / p), (t / 2) * sgnpow(math.sin(ph), 2 / p)
            ids.append(mb.vert(sign * pos, c + u, zc + v) if axis == 'x' else mb.vert(c + u, pos, zc + v))
        rings.append(ids)
    for A, B in zip(rings, rings[1:]):
        for k in range(K):
            mb.face([A[k], B[k], B[(k + 1) % K], A[(k + 1) % K]])
    mb.face(rings[0])
    mb.face(rings[-1][::-1])
    part(mb.obj(name), 'mv-suede-black', 50)


def build_spokes():
    spoke(S['spoke_h_dense'], 'x', 1, 'spoke-suede-right')
    spoke(S['spoke_h_dense'], 'x', -1, 'spoke-suede-left')
    spoke(S['spoke_b_dense'], 'y', 1, 'spoke-suede-bottom')


# ------------------------------------------------------------------ F3 wheel plate + bolts + print
def build_plate():
    pc = S['plate_ch']
    assert len(pc['insets']) == 1
    ext, ins, c = pc['ext'], pc['insets'][0], pc['c']
    mb = stack(MB(), [(ins, 0.0), (ext, c), (ext, T_PLATE - c), (ins, T_PLATE)], holes=[circle(0, 0, R_PLATE_HOLE, 96)])
    part(mb.obj('wheel-plate'), 'mv-brushed-black', 25)

    b = S['bolts']
    zp = T_PLATE
    prof = [(0, zp - 0.2), (5.4, zp - 0.2), (5.4, zp + 0.3), (5.25, zp + 0.65), (4.95, zp + 0.9), (4.6, zp + 1.0),
            (4.3, zp + 0.95), (3.5, zp + 0.5), (3.38, zp + 0.55), (0, zp + 0.55)]
    for i, deg in enumerate(b['angles']):
        a = math.radians(deg)
        x, y = 0.5 * b['pcd'] * math.cos(a), 0.5 * b['pcd'] * math.sin(a)
        ob = lathe(MB(), prof, x, y, 40).obj(f'bolt-{i + 1}')
        rot = 0.37 + 1.13 * i
        star = [(x + (1.5 + 0.27 * math.cos(6 * t)) * math.cos(t + rot), y + (1.5 + 0.27 * math.cos(6 * t)) * math.sin(t + rot))
                for t in (2 * math.pi * k / 60 for k in range(60))]
        cut = stack(MB(), [(star, zp + 0.55 - 1.2), (star, zp + 3)]).obj('torx')
        boolean(ob, cut, 'DIFFERENCE')
        part(ob, 'mv-bolt-black', 30)

    mb = MB()
    for g in S['logo']:
        cap(mb, ccw(g['ext']), T_PLATE + 0.06, True, [ccw(h) for h in g['holes']])
    part(mb.obj('logo-sparco'), 'mv-logo-white', 30)


# ------------------------------------------------------------------ F8 display
def build_display():
    zt, zf = Z_DISP, Z_DISP - 0.6
    prof = ([(0, T_PLATE - 0.3), (26.5, T_PLATE - 0.3), (26.5, zt - 1.0)] + arc(25.5, zt - 1.0, 1.0, 1.0, 0, 90, 5)[1:] +
            [(24.3, zt), (24.0, zt - 0.1), (23.75, zt - 0.35), (23.7, zf), (23.0, zf), (22.9, zf - 0.25), (22.5, zf - 0.25),
             (22.4, zf), (0, zf)])
    ob = lathe(MB(), prof, 0, 0, 96).obj('display-housing')
    d = S['display']
    x0, x1 = -d['screen_w'] / 2, d['screen_w'] / 2
    y0, y1 = d['screen_y'] - d['screen_h'] / 2, d['screen_y'] + d['screen_h'] / 2
    cut = stack(MB(), [(rrect_off(x0, y0, x1, y1, 1.6, -0.45), zf - 0.45), (rrect_off(x0, y0, x1, y1, 1.6, 0.3), zf + 0.3),
                       (rrect_off(x0, y0, x1, y1, 1.6, 0.3), zf + 4)])
    sr = d['sensor_r']
    lathe(cut, [(0, zf - 0.4), (sr, zf - 0.4), (sr + 0.5, zf + 0.1), (sr + 0.5, zf + 4), (0, zf + 4)], 0, d['sensor_y'], 24)
    boolean(ob, cut.obj('disp-cut'), 'DIFFERENCE')
    part(ob, 'mv-plastic-black', 30)
    mb = MB()
    cap(mb, ccw(rrect_off(x0, y0, x1, y1, 1.6, -0.45)), zf - 0.45 + 0.04, True)
    part(mb.obj('display-screen'), 'mv-screen', 30)
    mb = MB()
    cap(mb, ccw(circle(0, d['sensor_y'], sr, 24)), zf - 0.4 + 0.04, True)
    part(mb.obj('display-sensor'), 'mv-knob-black', 30)


# ------------------------------------------------------------------ F4 hub body
def cap_profile(rc, zb, zt):
    return ([(0, zb), (rc, zb), (rc, zt - 1.3)] + arc(rc - 1.3, zt - 1.3, 1.3, 1.3, 0, 90, 6)[1:] +
            [(rc * 0.45, zt + 0.18), (0, zt + 0.25)])


def button(i, cx, cy, r_cap, r_bore, z_floor, z_top):
    """Frosted cap + the black switch body it sits on."""
    base = lathe(MB(), [(0, z_floor - 0.1), (r_bore - 0.3, z_floor - 0.1), (r_bore - 0.3, z_floor + 1.0),
                        (r_cap + 1.1, z_floor + 1.5), (r_cap + 1.1, z_floor + 1.9), (0, z_floor + 1.9)], cx, cy, 48)
    part(base.obj(f'button-bore-{i}'), 'mv-plastic-black', 30)
    part(lathe(MB(), cap_profile(r_cap, z_floor + 1.8, z_top), cx, cy, 48).obj(f'button-cap-{i}'), 'mv-cap-frost', 40)


def build_hub():
    # back cover (rounded rear edge) + the seam strip, one object, two closed shells
    rd = S['body_rd']
    n = len(rd['rings']) - 1
    lv = [(rd['rings'][k], Z_BACK + rd['drop'][k]) for k in range(n, -1, -1)] + [(rd['rings'][0], Z_SEAM_B)]
    mb = stack(MB(), lv)
    stack(mb, [(S['body_seam'], Z_SEAM_B - 0.05), (S['body_seam'], Z_SEAM_T + 0.05)])
    part(mb.obj('hub-back-cover'), 'mv-anodized-black', 30)

    # front shell: core under the wheel plate, top band, two lower pods (closed shells, no coplanar unions)
    core = stack(MB(), [(S['base_core'], Z_SEAM_T), (S['base_core'], 0.0)]).obj('core')

    rd = S['top_band_rd']
    n = len(rd['rings']) - 1
    lv = [(rd['rings'][0], Z_SEAM_T)] + [(rd['rings'][k], Z_BAND - rd['drop'][k]) for k in range(n + 1)]
    band = stack(MB(), lv).obj('band')
    # apron: slope from the band top down to the wheel-plate edge
    r2 = S['ramp2']
    sl = (Z_BAND - Z_FOOT) / r2['w']
    boolean(band, stack(MB(), [(r2['inner'], Z_FOOT - r2['ov'] * sl), (r2['outer'], Z_BAND + r2['ov'] * sl), (r2['outer'], 40)]).obj('ramp'),
            'DIFFERENCE')
    # saddles: concave scoop between the LED ledge and each upper pod
    sx, hw, R = S['saddle']['x'], 7.5, 4.0
    cutm = MB()
    for sg in (1, -1):
        poly = ([(sx - hw, 40.0)] + arc(sx - hw + R, Z_NECK + R, R, R, 180, 270, 8) + arc(sx + hw - R, Z_NECK + R, R, R, 270, 360, 8) +
                [(sx + hw, 40.0)])
        prism_y(cutm, [(sg * x, z) for x, z in poly], 25.0, 95.0)
    boolean(band, cutm.obj('scoops'), 'DIFFERENCE')
    # LED pad (raised lozenge) + lenses
    L = S['led']
    px0, px1, py0, py1 = -L['slot_w'] / 2, L['slot_w'] / 2, L['y'] - 3.2, L['y'] + 3.2
    pad = stack(MB(), [(rrect(px0, py0, px1, py1, 3.2, 12), Z_BAND - 2.0), (rrect(px0, py0, px1, py1, 3.2, 12), Z_PAD - 0.45),
                       (rrect_off(px0, py0, px1, py1, 3.2, -0.45, 12), Z_PAD)]).obj('pad')
    boolean(band, pad, 'UNION')
    for k in range(L['n']):
        x = (k - (L['n'] - 1) / 2) * L['pitch']
        prof = [(0, Z_PAD - 0.3), (L['r'], Z_PAD - 0.3), (L['r'], Z_PAD + 0.5), (L['r'] - 0.22, Z_PAD + 0.72), (0, Z_PAD + 0.72)]
        part(lathe(MB(), prof, x, L['y'], 24).obj(f'led-lens-{k + 1}'), 'mv-led-lens', 30)
    # upper counterbores (countersunk) + buttons
    cutm = MB()
    bi = 0
    for c in S['caps_right']:
        if c['zone'] != 'upper':
            continue
        rb, cs = c['r_bore'], 1.2
        zf = Z_BAND - 4.5
        for sg in (1, -1):
            lathe(cutm, [(0, zf), (rb, zf), (rb, Z_BAND - cs), (rb + cs + 0.5, Z_BAND + 0.5), (rb + cs + 0.5, 40), (0, 40)], sg * c['x'], c['y'], 64)
            bi += 1
            button(bi, sg * c['x'], c['y'], c['r_cap'], rb, zf, Z_BAND + CAP_UP_UPPER)
    boolean(band, cutm.obj('upper-bores'), 'DIFFERENCE')

    # lower pod, right side; the left is its mirror
    pc = S['pod_right_ch']
    ext, ins, ch = pc['ext'], pc['insets'][0], pc['c']
    pod = stack(MB(), [(ext, Z_SEAM_T), (ext, Z_POD - ch), (ins, Z_POD)]).obj('pod')
    pk = S['pocket2_right']
    sl = (Z_POD - Z_PFLOOR) / pk['slope']
    boolean(pod, stack(MB(), [(pk['floor'], Z_PFLOOR), (pk['over'], Z_POD + pk['ov'] * sl), (pk['over'], 40)]).obj('pocket'), 'DIFFERENCE')
    tur = MB()
    lows = [c for c in S['caps_right'] if c['zone'] == 'lower']
    for c in lows:
        rb = c['r_bore']
        prof = ([(0, Z_POD - 4.5), (rb + 4.6, Z_POD - 4.5)] + arc(rb + 4.6, Z_PFLOOR + 2.6, 2.3, 2.9, 270, 180, 8) +
                [(rb + 2.0, Z_COLLAR - 0.4), (rb + 1.6, Z_COLLAR), (0, Z_COLLAR)])
        lathe(tur, prof, c['x'], c['y'], 72)
    kn = S['knob']
    z_boss = Z_POD + 0.3
    prof = ([(0, Z_POD - 4.5), (kn['r'] + 2.8, Z_POD - 4.5)] + arc(kn['r'] + 2.8, z_boss, 2.3, z_boss - Z_PFLOOR + 0.3, 270, 180, 6) +
            [(0, z_boss)])
    lathe(tur, prof, kn['x'], kn['y'], 72)
    tur = tur.obj('turrets')
    boolean(tur, stack(MB(), [(S['pod_right_tall'], -6.0), (S['pod_right_tall'], 40.0)]).obj('pod-env'), 'INTERSECT')
    boolean(pod, tur, 'UNION')
    cutm = MB()
    for c in lows:
        rb, zf = c['r_bore'], Z_COLLAR - 5.5
        lathe(cutm, [(0, zf), (rb, zf), (rb, Z_COLLAR - 0.5), (rb + 1.5, Z_COLLAR + 1.0), (rb + 1.5, 40), (0, 40)], c['x'], c['y'], 72)
    boolean(pod, cutm.obj('lower-bores'), 'DIFFERENCE')
    pod_l = mirrored(pod, 'pod-l')
    for sg in (1, -1):
        for c in lows:
            bi += 1
            button(bi, sg * c['x'], c['y'], c['r_cap'], c['r_bore'], Z_COLLAR - 5.5, Z_COLLAR + CAP_UP_LOWER)
    REPORT['shells'] = {o.name: stats(o) for o in (core, band, pod)}
    part(join([core, band, pod, pod_l], 'hub-body'), 'mv-anodized-black', 30)

    # F6 joystick knobs
    for sg, name, mat in ((1, 'knob-right', 'mv-knob-red'), (-1, 'knob-left', 'mv-knob-black')):
        z0 = z_boss - 0.1
        r = kn['r']
        prof = ([(0, z0), (r, z0), (r, z0 + 0.8), (r - 1.3, z0 + 5.0)] + arc(r - 1.9, z0 + 5.0, 0.6, 0.6, 0, 90, 3)[1:] +
                [(r - 2.5, z0 + 5.6), (r - 2.7, z0 + 5.35), (r - 2.6, z0 + 5.9), (r - 2.6, z0 + 7.6)] +
                [((r - 2.6) * sgnpow(math.cos(a), 2 / 2.6), z0 + 7.6 + 3.2 * sgnpow(math.sin(a), 2 / 2.6))
                 for a in (math.radians(90 * k / 10) for k in range(1, 11))])
        prof[-1] = (0, prof[-1][1])
        ob = lathe(MB(), prof, sg * kn['x'], kn['y'], 72).obj(name)
        cut = MB()
        for k in range(8):
            radial_box(cut, sg * kn['x'], kn['y'], 2 * math.pi * (k + 0.5) / 8, r - 1.45, r + 2.0, 2.3, z0 + 1.0, z0 + 3.9)
        boolean(ob, cut.obj('notches'), 'DIFFERENCE')
        part(ob, mat, 30)

    # F10 quick release / adapter: UNKNOWN, plain
    prof = [(0, QR_Z), (QR_R - 2, QR_Z), (QR_R, QR_Z + 2), (QR_R, Z_BACK - 2.5), (QR_R - 2.5, Z_BACK + 0.5), (0, Z_BACK + 0.5)]
    part(lathe(MB(), prof, 0, 0, 96).obj('qr-hub'), 'mv-anodized-black', 30)


# ------------------------------------------------------------------ F9 paddles
def build_paddles():
    x0, y0, x1, y1 = S['paddle_module_left']
    for sg, side in ((1, 'left'), (-1, 'right')):
        f = (lambda r: ccw(r)) if sg == 1 else mir
        for nm in ('upper', 'lower'):
            pc = S[f'paddle_left_{nm}_ch']
            assert len(pc['insets']) == 1, nm
            ext, ins, c = f(pc['ext']), f(pc['insets'][0]), pc['c']
            mb = stack(MB(), [(ins, BLADE_Z0), (ext, BLADE_Z0 + c), (ext, BLADE_Z1 - c), (ins, BLADE_Z1)])
            part(mb.obj(f'paddle-{side}-{nm}'), 'mv-paddle-black', 30)
        R, n = 1.6, 3
        lv = [(f(rrect(x0, y0, x1, y1, 3.5)), MOD_Z0), (f(rrect(x0, y0, x1, y1, 3.5)), MOD_Z1 - R)]
        for k in range(1, n + 1):
            t = math.pi / 2 * k / n
            lv.append((f(rrect_off(x0, y0, x1, y1, 3.5, -R * (1 - math.cos(t)))), MOD_Z1 - R * (1 - math.sin(t))))
        part(stack(MB(), lv).obj(f'paddle-module-{side}'), 'mv-plastic-black', 30)
        mb = MB()
        for sx_, sy_ in S['paddle_screws_left']:
            lathe(mb, [(0, BLADE_Z1 - 0.2), (1.35, BLADE_Z1 - 0.2), (1.35, BLADE_Z1 + 0.35), (1.0, BLADE_Z1 + 0.6), (0, BLADE_Z1 + 0.6)],
                  sg * sx_ if sg == 1 else -sx_, sy_, 20)
        part(mb.obj(f'paddle-screws-{side}'), 'mv-bolt-black', 30)


# ------------------------------------------------------------------ materials (first pass; tuned in the materials stage)
def make_materials():
    spec = {
        'mv-suede-black': dict(base=(0.018, 0.018, 0.020), metal=0.0, rough=0.95, sheen=0.5),
        'mv-anodized-black': dict(base=(0.045, 0.045, 0.048), metal=1.0, rough=0.42),
        'mv-brushed-black': dict(base=(0.040, 0.040, 0.043), metal=1.0, rough=0.38),
        'mv-cap-frost': dict(base=(0.72, 0.73, 0.74), metal=0.0, rough=0.45),
        'mv-plastic-black': dict(base=(0.022, 0.022, 0.024), metal=0.0, rough=0.55),
        'mv-knob-black': dict(base=(0.030, 0.030, 0.032), metal=1.0, rough=0.30),
        'mv-knob-red': dict(base=(0.55, 0.035, 0.03), metal=1.0, rough=0.28),
        'mv-led-lens': dict(base=(0.55, 0.56, 0.57), metal=0.0, rough=0.40),
        'mv-screen': dict(base=(0.02, 0.02, 0.03), metal=0.0, rough=0.12, emit=(0.16, 0.18, 0.42), emit_k=1.0),
        'mv-bolt-black': dict(base=(0.035, 0.035, 0.037), metal=1.0, rough=0.45),
        'mv-logo-white': dict(base=(0.86, 0.86, 0.86), metal=0.0, rough=0.6),
        'mv-paddle-black': dict(base=(0.035, 0.035, 0.038), metal=1.0, rough=0.5),
    }
    mats = {}
    for name, s in spec.items():
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        b.inputs['Base Color'].default_value = (*s['base'], 1.0)
        b.inputs['Metallic'].default_value = s['metal']
        b.inputs['Roughness'].default_value = s['rough']
        if 'sheen' in s:
            b.inputs['Sheen Weight'].default_value = s['sheen']
            b.inputs['Sheen Roughness'].default_value = 0.6
        if 'emit' in s:
            b.inputs['Emission Color'].default_value = (*s['emit'], 1.0)
            b.inputs['Emission Strength'].default_value = s['emit_k']
        m.diffuse_color = (*s['base'], 1.0)
        mats[name] = m
    return mats


# ------------------------------------------------------------------ finish: UV, axis map, shading
AXIS = Matrix(((0.001, 0, 0, 0), (0, 0, -0.001, 0), (0, 0.001, 0, 0), (0, 0, 0, 1)))
FLAT_UP = {'logo-sparco', 'display-screen', 'display-sensor'}


def triplanar_uv(me):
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
    uv = np.where((ax == 2)[:, None], co[:, [0, 1]], np.where((ax == 0)[:, None], co[:, [1, 2]], co[:, [0, 2]])) / UV_TILE
    layer = me.uv_layers.new(name='UVMap')
    layer.data.foreach_set('uv', uv.astype(np.float32).ravel())


def finalize(ob, mat, sharp):
    me = ob.data
    fix(ob)
    if ob.name in FLAT_UP:      # open decal sheets: recalc cannot know which way is out
        nz = sum(p.normal.z * p.area for p in me.polygons)
        if nz < 0:
            me.flip_normals()
            me.update()
    triplanar_uv(me)
    me.transform(AXIS)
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


# ------------------------------------------------------------------ run
build_rim()
build_spokes()
build_plate()
build_display()
build_hub()
build_paddles()
MATS = make_materials()
total = 0
for ob, mat, sharp in PARTS:
    st = stats(ob)
    REPORT[ob.name] = {**st, 'material': mat}
    total += st['tris']
    finalize(ob, MATS[mat], sharp)
REPORT['_total_tris'] = total
REPORT['_params'] = {'dish': DISH, 'z_pod': Z_POD, 'z_disp': Z_DISP, 'qr_r': QR_R, 'qr_z': QR_Z}
print(f'objects {len(PARTS)}  triangles {total}')
bad = {k: v['open_edges'] for k, v in REPORT.items() if isinstance(v, dict) and v.get('open_edges')}
print('objects with open / non-manifold edges:', bad)
(OUT / f'{TAG}-report.json').write_text(json.dumps(REPORT, indent=1))
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / f'{TAG}.blend'))
bpy.ops.export_scene.gltf(filepath=str(OUT / f'{TAG}.glb'), export_format='GLB', export_apply=True, export_yup=True,
                          export_normals=True, export_texcoords=True, export_materials='EXPORT')
print('wrote', OUT / f'{TAG}.glb')
