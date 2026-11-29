# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Inside Blender: blender -b --factory-startup --python-exit-code 1 -P render_views.py --
    <glb> <out_dir> <sizes_json> <focus_json> [only_view]
    <glb> <out_dir> <sizes_json> <focus_json> --mask <cameras_json_file>

Measures, fit-checks, scales the part to metres around its bbox centre, renders the fixed clay views.
Always writes <out_dir>/fit.json first; a failed fit renders nothing.
Part frame = Blender frame: +X forward, +Y left, +Z up. Exam sizes and focus points are mm, focus points measured
from the part's bounding-box centre.

Mask mode: the cameras file holds [{"name", "fov_deg" (horizontal), "matrix_world" (4x4 rows, Blender camera: looks down
local -Z, local +Y up; translation in exam mm from the bbox centre), "width", "height"}]. Each writes
<out_dir>/<name>.png: flat black part on a transparent background (the alpha is the silhouette).
"""
import json
import math
import pathlib
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fitcheck import close_distance, fit, frame_view, view_dir  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
MASKS = None
if "--mask" in argv:
    i = argv.index("--mask")
    MASKS = json.loads(pathlib.Path(argv[i + 1]).read_text())
    argv = argv[:i] + argv[i + 2:]
GLB, OUT = argv[0], pathlib.Path(argv[1])
SIZES, FOCUS = json.loads(argv[2]), json.loads(argv[3])
ONLY = argv[4] if len(argv) > 4 else None
OUT.mkdir(parents=True, exist_ok=True)

RES_X, RES_Y = 1600, 1200
FILL = 0.85                       # whole-part views: the part spans 85 % of the frame on its limiting axis
CLOSE_FRAC = 0.35                 # close views: frame width ~ 35 % of the part's largest size

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
scene = bpy.context.scene
# The rig is fixed: a builder's own lights and cameras never take part.
for o in [o for o in scene.objects if o.type in ("LIGHT", "CAMERA")]:
    bpy.data.objects.remove(o, do_unlink=True)
meshes = [o for o in scene.objects if o.type == "MESH"]

# Output settings shared by the clay views and the masks: no stamp, no date / file / render-time metadata.
scene.render.image_settings.file_format = "PNG"
scene.render.use_stamp = False
for attr in dir(scene.render):
    if attr.startswith("use_stamp_"):
        try:
            setattr(scene.render, attr, False)
        except (AttributeError, TypeError):
            pass


def _local_verts():
    """Evaluated (modifiers applied) vertex positions of every mesh, in object space, read once."""
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for o in meshes:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        ev.to_mesh_clear()
        out.append((o, co.reshape(-1, 3)))
    return out


def bounds():
    """World-space bbox of the real vertices (a rotated node's local bound_box would inflate it up to 41 %)."""
    bpy.context.view_layer.update()
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for o, co in VERTS:
        if not len(co):
            continue
        m = np.array(o.matrix_world)
        w = co @ m[:3, :3].T + m[:3, 3]
        lo, hi = np.minimum(lo, w.min(0)), np.maximum(hi, w.max(0))
    return Vector(lo.tolist()), Vector(hi.tolist())


VERTS = _local_verts()
if not any(len(co) for _, co in VERTS):
    meshes = []


if not meshes:
    report = {"ok": False, "scale": 0.0, "axis_error": [9.9, 9.9, 9.9], "reason": "no mesh in the GLB"}
else:
    lo, hi = bounds()
    report = fit(tuple(hi - lo), SIZES)
(OUT / "fit.json").write_text(json.dumps(report, indent=2))
if not report["ok"]:
    sys.exit(0)

# Scale to metres (exam mm / 1000) around the bbox centre; the centre lands on the origin.
k = report["scale"] / 1000.0
root = bpy.data.objects.new("bench-root", None)
scene.collection.objects.link(root)
centre = (lo + hi) / 2
for o in list(scene.objects):
    if o.parent is None and o is not root:
        o.parent = root                       # root is identity here, so no parent-inverse is needed
root.location = -centre * k
root.scale = (k, k, k)
lo, hi = bounds()
corners = [(x, y, z) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
largest = max(SIZES.values()) / 1000.0


def render_masks(cams):
    """Silhouettes through solved photo cameras: Workbench, flat black, transparent film, no colour transform."""
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "FLAT"
    sh.color_type = "SINGLE"
    sh.single_color = (0, 0, 0)
    sh.show_shadows = sh.show_cavity = sh.show_object_outline = False
    sh.show_xray = False
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.resolution_percentage = 100
    cam = bpy.data.objects.new("bench-mask-cam", bpy.data.cameras.new("bench-mask-cam"))
    cam.data.sensor_fit = "HORIZONTAL"
    scene.collection.objects.link(cam)
    scene.camera = cam
    diag = (hi - lo).length
    for c in cams:
        m = Matrix(c["matrix_world"])
        m.translation = m.translation / 1000.0            # exam mm -> metres; rotation unchanged
        cam.matrix_world = m
        cam.data.angle = math.radians(c["fov_deg"])
        d = m.translation.length
        cam.data.clip_start = max(d / 1000.0, 1e-5)
        cam.data.clip_end = d + 4 * diag
        scene.render.resolution_x, scene.render.resolution_y = int(c["width"]), int(c["height"])
        scene.render.filepath = str(OUT / f"{c['name']}.png")
        bpy.ops.render.render(write_still=True)


if MASKS is not None:
    render_masks(MASKS)
    sys.exit(0)

# One plain clay material on every face (polygon indices reset so no face falls back to an old slot).
mat = bpy.data.materials.new("bench-clay")
mat.use_nodes = True
bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Base Color"].default_value = (0.6, 0.6, 0.6, 1)
bsdf.inputs["Roughness"].default_value = 0.5
for o in meshes:
    o.data.materials.clear()
    o.data.materials.append(mat)
    for p in o.data.polygons:
        p.material_index = 0

engines = [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
for eng in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"):
    if eng in engines:
        try:
            scene.render.engine = eng
            break
        except TypeError:
            pass
scene.render.resolution_x, scene.render.resolution_y = RES_X, RES_Y
scene.render.resolution_percentage = 100
scene.render.film_transparent = False
world = bpy.data.worlds.new("bench-world")
scene.world = world
world.use_nodes = True                                # deprecation warning in 5.0 is fine
bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
bg.inputs["Color"].default_value = (0.25, 0.25, 0.25, 1)      # ambient light on the part
bg.inputs["Strength"].default_value = 1.0
# The camera sees a darker backdrop than the ambient light, so a face lit by ambient + fill alone never
# matches the background (it did in the rear view with one shared grey).
nt = world.node_tree
backdrop = nt.nodes.new("ShaderNodeBackground")
backdrop.inputs["Color"].default_value = (0.05, 0.05, 0.05, 1)
path = nt.nodes.new("ShaderNodeLightPath")
mix = nt.nodes.new("ShaderNodeMixShader")
wout = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
nt.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
nt.links.new(bg.outputs[0], mix.inputs[1])
nt.links.new(backdrop.outputs[0], mix.inputs[2])
nt.links.new(mix.outputs[0], wout.inputs["Surface"])


def add_sun(name, energy, toward_light):
    """Sun light shining from `toward_light` (unit vector from the part toward the light)."""
    sun = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
    sun.data.energy = energy
    sun.rotation_euler = (-Vector(toward_light)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(sun)


# Key from front-left-top at unequal angles, so top, front and left faces each get a different brightness
# (a key at equal angles to all three makes a box read flat). Weak fill from right-rear, also off the diagonal, so
# the rear and right faces read and differ from each other.
add_sun("bench-key", 3.0, view_dir(35, 55))
add_sun("bench-fill", 0.8, view_dir(250, 20))

cam = bpy.data.objects.new("bench-cam", bpy.data.cameras.new("bench-cam"))
cam.data.lens = 35
cam.data.sensor_fit = "HORIZONTAL"
scene.collection.objects.link(cam)
scene.camera = cam
tan_h = cam.data.sensor_width / (2 * cam.data.lens)
tan_v = tan_h * RES_Y / RES_X

# az 0 = in front, 90 = left side, 180 = behind, 270 = right side.
DIRS = {"front": view_dir(0, 10), "rear": view_dir(180, 10), "side": view_dir(270, 10),
        "q-fl": view_dir(45, 30), "q-rr": view_dir(225, 30)}


CAMERAS = {"bbox": [list(lo), list(hi)]}


def shot(name, direction, target, dist_, shift=(0.0, 0.0)):
    if ONLY and name != ONLY:
        return
    CAMERAS[name] = {"location": list(target + Vector(direction).normalized() * dist_), "target": list(target)}
    (OUT / "cameras.json").write_text(json.dumps(CAMERAS, indent=2))
    # Lens shift is in units of the frame width (sensor fit HORIZONTAL); it re-centres without changing perspective.
    cam.data.shift_x, cam.data.shift_y = shift[0] / (2 * tan_h), shift[1] / (2 * tan_h)
    direction = Vector(direction).normalized()
    cam.location = target + direction * dist_
    cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    cam.data.clip_start = dist_ / 1000.0
    cam.data.clip_end = dist_ + 4 * (hi - lo).length
    scene.render.filepath = str(OUT / f"{name}.png")
    bpy.ops.render.render(write_still=True)


origin = Vector((0, 0, 0))
for name, dv in DIRS.items():
    dist_, cx, cy = frame_view(corners, dv, (0, 0, 0), tan_h, tan_v, FILL)
    shot(name, dv, origin, dist_, (cx, cy))

half = [max(h / 2000.0, 1e-6) for h in (SIZES["x"], SIZES["y"], SIZES["z"])]
close_dist = CLOSE_FRAC * largest / (2 * tan_h)
for i, f in enumerate(FOCUS[:3], 1):
    target = Vector(f) / 1000.0
    # Look at the feature from the outside: the direction from the centre toward the focus point (in
    # half-size units), nudged toward the front-left quarter. A point at the centre uses the q-fl view.
    out = Vector([c / h for c, h in zip(target, half)])
    dv = Vector(DIRS["q-fl"])
    if out.length > 0.3:
        dv = out.normalized() + 0.5 * dv
    dv = tuple(dv.normalized())
    shot(f"close-{i}", dv, target, close_distance(tuple(target), dv, tuple(lo), tuple(hi), close_dist))
