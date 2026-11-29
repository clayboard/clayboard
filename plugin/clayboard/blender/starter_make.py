# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Starter pack part: a generic bolt-on wheel spacer with studs (5x120, 25 mm), made entirely by this script (CC0).

blender -b --factory-startup --python-exit-code 1 -P starter_make.py -- <out.glb> <out_sizes.json>

Part frame = Blender frame: +X car forward, +Y car left (the spacer's axis; outboard face toward +Y, as fitted on the
car's LEFT side), +Z up. Built in millimetres, exported in metres, the bounding-box centre on the origin.
<out_sizes.json> = {"x", "y", "z"} (exact overall size, mm) plus "focus_points_mm": [stud tip, counterbore pocket,
hub lip] measured from the bounding-box centre. The size is also printed as one JSON line: SIZES_MM {...}.
"""
import json
import math
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

OUT_GLB, OUT_SIZES = sys.argv[sys.argv.index("--") + 1:][:2]

# ---- design (mm). Profiles are (radius, y): y = 0 inboard face, y = BODY_T outboard face.
SEG = 128                   # segments round the big circles
HOLE_SEG = 48               # segments round holes and studs
BODY_R, BODY_T, CHAMFER = 75.0, 25.0, 1.0
BORE_R = 32.0               # through bore, outboard part (= lip inner, 64 mm)
HUB_RECESS_R, HUB_RECESS_D = 36.3, 12.0     # 72.6 mm hub recess from the inboard face
LIP_R_OUT, LIP_H = 36.25, 10.0              # 72.5 mm hub-centric lip on the outboard face
BOLT_R = 60.0               # 120 mm bolt circle
HOLE_R = 7.0                # 14 mm through-holes
CBORE_R, CBORE_D = 12.5, 12.0               # counterbore pocket from the outboard face (25 x 12)
STUD_R, STUD_HOLE_R = 7.0, 7.1              # 14 mm stud, pressed through a 14.2 mm hole
HEAD_R_IN, HEAD_R_OUT, HEAD_TEETH = 9.7, 10.3, 36   # knurled head
HEAD_POCKET_R, HEAD_POCKET_D = 11.0, 3.0    # shallow pocket on the inboard face
HEAD_T = 4.0                # head thickness: sits in the 3 mm pocket, stands 1 mm proud of the inboard face
STICK_OUT = 28.0            # stud past the outboard face
TIP_CHAMFER = 1.0
STUD_ANGLE0 = 36.0          # studs rotated 36 deg from the holes

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def revolve(name, profile, seg=SEG, closed=True):
    """Closed solid of revolution about the Y axis from an (r, y) polygon (r > 0 everywhere). closed=False: the
    profile is an open polyline whose two end rings are capped with flat n-gons (a solid rod)."""
    bm = bmesh.new()
    verts = [bm.verts.new((r, y, 0.0)) for r, y in profile]
    n = len(verts) if closed else len(verts) - 1
    edges = [bm.edges.new((verts[i], verts[(i + 1) % len(verts)])) for i in range(n)]
    bmesh.ops.spin(bm, geom=verts + edges, cent=(0, 0, 0), axis=(0, 1, 0),
                   angle=2 * math.pi, steps=seg, use_merge=True)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    if not closed:
        bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    return ob


def prism(name, ring_xz, y0, y1):
    """Closed prism along Y from a closed polygon in the XZ plane."""
    bm = bmesh.new()
    lo = [bm.verts.new((x, y0, z)) for x, z in ring_xz]
    hi = [bm.verts.new((x, y1, z)) for x, z in ring_xz]
    n = len(ring_xz)
    bm.faces.new(list(reversed(lo)))
    bm.faces.new(hi)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    return ob


def circle(cx, cz, r, seg=HOLE_SEG):
    return [(cx + r * math.cos(2 * math.pi * i / seg), cz + r * math.sin(2 * math.pi * i / seg)) for i in range(seg)]


def cutter(cx, cz, r, y0, y1):
    return prism("cutter", circle(cx, cz, r), y0, y1)


_SOLVERS = [i.identifier for i in bpy.types.BooleanModifier.bl_rna.properties["solver"].enum_items]
SOLVER = "MANIFOLD" if "MANIFOLD" in _SOLVERS else "EXACT"     # Manifold (Blender 4.5+) keeps solids closed


def boolean(target, tools, op="DIFFERENCE"):
    for t in tools:
        m = target.modifiers.new("bool", "BOOLEAN")
        m.operation = op
        m.solver = SOLVER
        m.object = t
        bpy.context.view_layer.objects.active = target
        bpy.ops.object.modifier_apply(modifier=m.name)
        bpy.data.objects.remove(t, do_unlink=True)


def bolt_xz(angle_deg):
    a = math.radians(angle_deg)
    return BOLT_R * math.cos(a), BOLT_R * math.sin(a)


# ---- body: chamfered disc, hub recess (inboard), through bore (outboard part)
c = CHAMFER
body = revolve("spacer-body", [
    (BORE_R, HUB_RECESS_D), (BORE_R, BODY_T), (BODY_R - c, BODY_T), (BODY_R, BODY_T - c),
    (BODY_R, c), (BODY_R - c, 0.0), (HUB_RECESS_R, 0.0), (HUB_RECESS_R, HUB_RECESS_D)])
e = 0.5                                                  # cutters overshoot the faces they cut through
cuts = []
for k in range(5):
    hx, hz = bolt_xz(72 * k)                             # wheel-bolt holes with counterbores
    cuts += [cutter(hx, hz, HOLE_R, -e, BODY_T + e),
             cutter(hx, hz, CBORE_R, BODY_T - CBORE_D, BODY_T + e)]
    sx, sz = bolt_xz(STUD_ANGLE0 + 72 * k)               # stud holes with head pockets
    cuts += [cutter(sx, sz, STUD_HOLE_R, -e, BODY_T + e),
             cutter(sx, sz, HEAD_POCKET_R, -e, HEAD_POCKET_D)]
boolean(body, cuts)

# ---- hub-centric lip ring on the outboard face (own object, sits on the face)
lc = 0.5
lip = revolve("spacer-lip", [
    (BORE_R, BODY_T), (LIP_R_OUT, BODY_T), (LIP_R_OUT, BODY_T + LIP_H - lc),
    (LIP_R_OUT - lc, BODY_T + LIP_H), (BORE_R, BODY_T + LIP_H)])

# ---- studs: knurled head in the inboard pocket + shaft through to STICK_OUT past the outboard face
head_y0 = HEAD_POCKET_D - HEAD_T                         # -1: stands 1 mm proud of the inboard face
tip_y = BODY_T + STICK_OUT
studs = []
for k in range(5):
    sx, sz = bolt_xz(STUD_ANGLE0 + 72 * k)
    shaft = revolve(f"stud-{k + 1}", [
        (STUD_R, HEAD_POCKET_D), (STUD_R, tip_y - TIP_CHAMFER),
        (STUD_R - TIP_CHAMFER, tip_y)], seg=HOLE_SEG, closed=False)
    teeth = []
    for i in range(2 * HEAD_TEETH):
        a = 2 * math.pi * i / (2 * HEAD_TEETH)
        r = HEAD_R_OUT if i % 2 == 0 else HEAD_R_IN
        teeth.append((r * math.cos(a), r * math.sin(a)))
    head = prism("head", teeth, head_y0, HEAD_POCKET_D + 0.01)     # tiny overlap for a clean union
    boolean(shaft, [head], "UNION")
    shaft.location = (sx, 0.0, sz)
    studs.append(shaft)

def check_closed(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bad = [e for e in bm.edges if len(e.link_faces) != 2]
    where = [tuple(round(c, 2) for c in (e.verts[0].co + e.verts[1].co) / 2) for e in bad[:6]]
    bm.free()
    if bad:
        raise SystemExit(f"{o.name}: {len(bad)} open / non-manifold edges, e.g. at {where}")


parts = [body, lip] + studs
bpy.context.view_layer.update()
for o in parts:                                          # bake object transforms into the meshes
    o.data.transform(o.matrix_world)
    o.matrix_world = Matrix.Identity(4)

# ---- clean up: weld the tiny-overlap seam on stud axes, smooth shading with sharp edges kept
for o in parts:
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(o.data)
    bm.free()
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(35))


for o in parts:
    check_closed(o)

# ---- materials (names only: the photo script and any viewer can tell metal body from steel studs)
mat_body = bpy.data.materials.new("spacer-aluminium")
mat_stud = bpy.data.materials.new("stud-steel")
for o in parts:
    o.data.materials.clear()
    o.data.materials.append(mat_stud if o.name.startswith("stud") else mat_body)

# ---- bounding-box centre on the origin, then mm -> m
lo = Vector((math.inf,) * 3)
hi = Vector((-math.inf,) * 3)
for o in parts:
    for v in o.data.vertices:
        lo = Vector(map(min, lo, v.co))
        hi = Vector(map(max, hi, v.co))
centre = (lo + hi) / 2
size = hi - lo
for o in parts:
    o.data.transform(Matrix.Translation(-centre))
    o.data.transform(Matrix.Scale(0.001, 4))
    o.data.update()

sx, sz = bolt_xz(STUD_ANGLE0)
hx, hz = bolt_xz(0)
focus = [
    [sx, tip_y, sz],                                     # a stud tip
    [hx, BODY_T - CBORE_D / 2, hz],                      # a counterbore pocket (inside it, half depth)
    [0.0, BODY_T + LIP_H, LIP_R_OUT],                    # the hub lip, top rim
]
focus = [[round(a - b, 3) + 0.0 for a, b in zip(p, centre)] for p in focus]
sizes = {"x": round(size.x, 3), "y": round(size.y, 3), "z": round(size.z, 3)}
tris = sum(len(p.vertices) - 2 for o in parts for p in o.data.polygons)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(filepath=OUT_GLB, export_format="GLB", export_cameras=False, export_lights=False)
with open(OUT_SIZES, "w", encoding="utf-8", newline="\n") as f:
    json.dump({**sizes, "focus_points_mm": focus}, f, indent=2)
    f.write("\n")
print("SIZES_MM", json.dumps(sizes))
print("PARTS", len(parts), "TRIANGLES", tris)
