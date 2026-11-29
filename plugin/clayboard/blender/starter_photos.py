# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Starter pack "product photos" of the script-made wheel spacer (as a shop would show them).

blender -b --factory-startup --python-exit-code 1 -P starter_photos.py -- <part.glb> <out_dir> <out_cameras.json>

Writes <out_dir>/photos/01.jpg .. 08.jpg (1600 x 1200, JPEG quality 92, no stamp): 01-06 builder photos, 07-08
held-out photos from angles the builder photos do not use. <out_cameras.json> holds the two held-out cameras:
{"photos/07.jpg": {"fov_deg": horizontal field of view, "matrix_world": 4x4 rows}, ...}: Blender camera convention
(looks down local -Z, local +Y up), rotation unchanged, translation in millimetres from the part's bounding-box
centre (the GLB is centred on it, so world origin = bbox centre).

The backdrop is a plain light colour composited behind a transparent render; the floor is a shadow catcher whose
shadow is kept light, so a corner-colour silhouette (silhouette_measure.ref_mask, tolerance 40) finds the part's
outline and not the shadow.
"""
import json
import math
import pathlib
import sys

import bpy
import numpy as np
from mathutils import Vector

GLB, OUT_DIR, OUT_CAMS = sys.argv[sys.argv.index("--") + 1:][:3]
OUT = pathlib.Path(OUT_DIR)
PHOTOS = OUT / "photos"
PHOTOS.mkdir(parents=True, exist_ok=True)
TMP = OUT / "_render_tmp"
TMP.mkdir(parents=True, exist_ok=True)

RES_X, RES_Y = 1600, 1200
FOV_DEG = 28.0                    # horizontal
FILL = 0.80                       # whole-part shots: the bbox spans at most 80 % of the frame
BACKDROP = (238, 238, 236)        # sRGB 0-255
SHADOW_GAIN, SHADOW_MAX = 0.45, 0.14   # shadow alpha x gain, capped: at most 14 % (33 levels) darker than the
                                       # backdrop, under the outline tolerance (40), so never part of the outline
EXPOSURE = -1.0                   # keeps the grey metal clear of the light backdrop (outline tolerance 40)
HIGHLIGHT_KNEE, HIGHLIGHT_CAP = 0.58, 0.70   # display values (0-1): above the knee a reflection is squeezed so the
                                             # part never gets lighter than 70 % (178 of 255), 60 levels under the
                                             # backdrop: a bright reflection is never read as backdrop
SAMPLES = 64

# name, azimuth (0 = car forward +X, 90 = outboard +Y), elevation, distance factor, target (mm from bbox centre)
SHOTS = [
    ("01", 55, 22, 1.0, (0, 0, 0)),          # outboard three-quarter
    ("02", 90, 0, 1.0, (0, 0, 0)),           # straight-on outboard face
    ("03", 235, 22, 1.0, (0, 0, 0)),         # inboard face three-quarter
    ("04", 0, 3, 1.0, (0, 0, 0)),            # edge-on side view
    ("05", 72, 34, 0.62, (0, 18, 22)),       # closer three-quarter: studs and pockets
    ("06", 128, 6, 1.0, (0, 0, 0)),          # low three-quarter from the other side
    ("07", 18, 56, 1.0, (0, 0, 0)),          # HELD-OUT: high, from the front
    ("08", 292, 38, 1.0, (0, 0, 0)),         # HELD-OUT: inboard, from the rear, high
]
HELDOUT = ("07", "08")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
scene = bpy.context.scene
for o in [o for o in scene.objects if o.type in ("LIGHT", "CAMERA")]:
    bpy.data.objects.remove(o, do_unlink=True)
meshes = [o for o in scene.objects if o.type == "MESH"]
if not meshes:
    raise SystemExit("no mesh in the GLB")
bpy.context.view_layer.update()

lo = Vector((math.inf,) * 3)
hi = Vector((-math.inf,) * 3)
for o in meshes:
    for v in o.data.vertices:
        w = o.matrix_world @ v.co
        lo = Vector(map(min, lo, w))
        hi = Vector(map(max, hi, w))
centre = (lo + hi) / 2
if centre.length > 1e-5:
    raise SystemExit(f"the part's bounding-box centre is not the origin: {tuple(centre)}")
corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]

# ---- render settings: Cycles (shadow catcher), transparent film, no stamp / metadata
try:                                  # the engine enum under-reports add-on engines: assign and read the error
    scene.render.engine = "CYCLES"
except TypeError as err:
    raise SystemExit(f"Cycles is needed for the floor shadow: {err}")
try:                                                     # a GPU when there is one; CPU otherwise
    prefs = bpy.context.preferences.addons["cycles"].preferences
    kinds = [i.identifier for i in prefs.bl_rna.properties["compute_device_type"].enum_items]
    for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        if kind in kinds:
            prefs.compute_device_type = kind
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == kind]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == kind
                scene.cycles.device = "GPU"
                break
except Exception as err:                                 # noqa: BLE001 - any failure means CPU
    print("GPU not used:", err)
print("RENDER DEVICE", scene.cycles.device)
scene.cycles.samples = SAMPLES
scene.cycles.use_denoising = True
scene.cycles.seed = 7
scene.render.resolution_x, scene.render.resolution_y = RES_X, RES_Y
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
try:                                  # the view enum is filled at run time: assign, fall back to Standard
    scene.view_settings.view_transform = "AgX"
except TypeError:
    scene.view_settings.view_transform = "Standard"
scene.render.image_settings.file_format = "PNG"
scene.view_settings.exposure = EXPOSURE
scene.render.image_settings.color_mode = "RGBA"
scene.render.image_settings.color_depth = "8"
scene.render.use_stamp = False
for attr in dir(scene.render):
    if attr.startswith("use_stamp_"):
        try:
            setattr(scene.render, attr, False)
        except (AttributeError, TypeError):
            pass


# ---- materials
def principled(name, base, metallic, rough, aniso=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*base, 1)
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = rough
    if aniso and b.inputs.get("Anisotropic") is not None:
        b.inputs["Anisotropic"].default_value = aniso
        tan = nt.nodes.new("ShaderNodeTangent")          # brushed in circles round the spacer's axis (Y)
        tan.direction_type = "RADIAL"
        tan.axis = "Y"
        nt.links.new(tan.outputs[0], b.inputs["Tangent"])
    return m


body_mat = principled("photo-brushed-alu", (0.12, 0.124, 0.132), 1.0, 0.36, aniso=0.7)
stud_mat = principled("photo-dark-steel", (0.035, 0.035, 0.04), 1.0, 0.45)
for o in meshes:
    m = stud_mat if o.name.lower().startswith("stud") else body_mat
    o.data.materials.clear()
    o.data.materials.append(m)
    for p in o.data.polygons:
        p.material_index = 0

# ---- floor: shadow catcher under the part (it stands on its rim, as on a shop table)
bpy.ops.mesh.primitive_plane_add(size=4.0, location=(0, 0, lo.z))
floor = bpy.context.object
floor.name = "photo-floor"
floor.is_shadow_catcher = True

# ---- world: soft grey studio ambient for the metal to reflect (never seen: the film is transparent)
world = bpy.data.worlds.new("photo-world")
scene.world = world
world.use_nodes = True
wnt = world.node_tree
bg = next(n for n in wnt.nodes if n.type == "BACKGROUND")
grad = wnt.nodes.new("ShaderNodeTexGradient")            # lighter above, darker below: reads as a studio
coord = wnt.nodes.new("ShaderNodeTexCoord")
mapping = wnt.nodes.new("ShaderNodeMapping")
ramp = wnt.nodes.new("ShaderNodeValToRGB")
mapping.inputs["Rotation"].default_value = (0, math.radians(-90), 0)
wnt.links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
wnt.links.new(mapping.outputs[0], grad.inputs["Vector"])
wnt.links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
ramp.color_ramp.elements[0].color = (0.10, 0.10, 0.10, 1)
ramp.color_ramp.elements[1].color = (0.55, 0.55, 0.55, 1)
wnt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
bg.inputs["Strength"].default_value = 0.08


def area_light(name, energy, az, el, dist, size):
    d = Vector((math.cos(math.radians(el)) * math.cos(math.radians(az)),
                math.cos(math.radians(el)) * math.sin(math.radians(az)), math.sin(math.radians(el))))
    lt = bpy.data.objects.new(name, bpy.data.lights.new(name, "AREA"))
    lt.data.energy = energy
    lt.data.size = size
    lt.location = d * dist
    lt.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lt)


area_light("photo-key", 120, 60, 50, 1.2, 1.2)           # big soft key, high on the outboard front side
area_light("photo-fill", 45, 200, 30, 1.2, 1.5)          # fill from the inboard rear
area_light("photo-top", 35, 0, 85, 1.0, 1.0)             # soft top light
area_light("photo-rim", 30, 300, 15, 1.2, 0.8)           # low rim from the inboard front

# ---- camera
cam = bpy.data.objects.new("photo-cam", bpy.data.cameras.new("photo-cam"))
cam.data.sensor_fit = "HORIZONTAL"
cam.data.angle = math.radians(FOV_DEG)
scene.collection.objects.link(cam)
scene.camera = cam
tan_h = math.tan(math.radians(FOV_DEG) / 2)
tan_v = tan_h * RES_Y / RES_X


def direction(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)))


def place(d, target, dist):
    cam.location = target + d * dist
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()


def fits(dist, d, target):
    place(d, target, dist)
    inv = cam.matrix_world.inverted()
    for p in corners:
        q = inv @ p
        if q.z >= 0:
            return False
        if abs(q.x / -q.z) > tan_h * FILL or abs(q.y / -q.z) > tan_v * FILL:
            return False
    return True


def framing_distance(d, target):
    near, far = 0.01, 0.05
    while not fits(far, d, target):
        far *= 1.5
    for _ in range(60):
        mid = (near + far) / 2
        near, far = (near, mid) if fits(mid, d, target) else (mid, far)
    return far


def composite_jpeg(png, jpg):
    """Transparent render over the plain backdrop; the shadow catcher's alpha (black, partial) is kept light."""
    img = bpy.data.images.load(str(png))
    w, h = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
    bpy.data.images.remove(img)
    rgb, a = px[..., :3], px[..., 3:4]
    bgc = np.array(BACKDROP, dtype=np.float32) / 255.0
    v = rgb.max(axis=2, keepdims=True)                    # soft cap on reflections (see HIGHLIGHT_CAP)
    span = HIGHLIGHT_CAP - HIGHLIGHT_KNEE
    soft = HIGHLIGHT_KNEE + span * (1.0 - np.exp(-(v - HIGHLIGHT_KNEE) / span))
    rgb = np.where(v > HIGHLIGHT_KNEE, rgb * (soft / np.maximum(v, 1e-6)), rgb)
    shadow =(a < 0.995) & (rgb.max(axis=2, keepdims=True) < 0.02)    # shadow catcher: black, partial alpha
    a = np.where(shadow, np.minimum(a * SHADOW_GAIN, SHADOW_MAX), a)
    out = rgb * a + bgc * (1 - a)
    rgba = np.concatenate([np.clip(out, 0, 1), np.ones((h, w, 1), np.float32)], axis=2)
    res = bpy.data.images.new("photo-out", w, h, alpha=False)
    res.colorspace_settings.name = img_colorspace
    res.pixels[:] = rgba.ravel()
    res.filepath_raw = str(jpg)
    res.file_format = "JPEG"
    try:
        res.save(filepath=str(jpg), quality=92)
    except TypeError:                                     # older API: quality from the scene settings
        scene.render.image_settings.file_format = "JPEG"
        scene.render.image_settings.quality = 92
        res.save_render(str(jpg), scene=scene)
    bpy.data.images.remove(res)


img_colorspace = "sRGB"
cameras = {}
for name, az, el, factor, target_mm in SHOTS:
    d = direction(az, el)
    target = Vector(target_mm) / 1000.0
    dist = framing_distance(d, target) * factor
    place(d, target, dist)
    cam.data.clip_start = dist / 1000.0
    cam.data.clip_end = dist + 10.0
    png = TMP / f"{name}.png"
    scene.render.filepath = str(png)
    bpy.ops.render.render(write_still=True)
    composite_jpeg(png, PHOTOS / f"{name}.jpg")
    if name in HELDOUT:
        m = [list(row) for row in cam.matrix_world]
        for r in range(3):
            m[r][3] = (m[r][3] - centre[r]) * 1000.0      # mm from the bbox centre
        cameras[f"photos/{name}.jpg"] = {"fov_deg": round(math.degrees(cam.data.angle), 6),
                                         "matrix_world": [[round(v, 6) for v in row] for row in m]}

for f in TMP.iterdir():
    f.unlink()
TMP.rmdir()
with open(OUT_CAMS, "w", encoding="utf-8", newline="\n") as f:
    json.dump(cameras, f, indent=2)
    f.write("\n")
print("PHOTOS", sorted(p.name for p in PHOTOS.iterdir()))
