# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job. Left whole (scene setup only, nothing to extract).
# WHEEL-SPECIFIC: the VIEWS table (targets, distances, hide lists), the key light position.
# REUSABLE AS IS: clay rig (world grey 0.82 at strength 0.36, ONE area key 7.5 W size 0.14 m, clay 0.58 grey
# roughness 0.72 via view_layer.material_override, Standard view transform), OptiX/CUDA setup, m2b axis map.
# Do not raise the key toward 260 W: it blew the clay to white.
"""Evidence renders of out/<tag>.blend.

blender --background --factory-startup --python src/render.py -- --tag wheel [--mode clay|mat] [--views front,q34l] [--res 1400]
Clay = matte light grey on a bright neutral background with a small strong angled key (the skill's geometry-test rig).
View angles are in the MODEL frame: az about +y (positive = camera toward +x), el up, target in mm.
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

J = Path(__file__).resolve().parents[1]
ARGV = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []


def opt(name, default, cast=str):
    return cast(ARGV[ARGV.index(name) + 1]) if name in ARGV else default


TAG = opt('--tag', 'wheel')
MODE = opt('--mode', 'clay')
RES = opt('--res', 1400, int)
SAMPLES = opt('--samples', 64, int)

VIEWS = {
    'front': dict(az=0, el=0, tgt=(0, 0, 10), dist=930, lens=85),
    'q34l': dict(az=-33, el=-12, tgt=(0, 0, 10), dist=930, lens=85),
    'q34r': dict(az=40, el=24, tgt=(0, 0, 10), dist=930, lens=85),
    'side': dict(az=90, el=0, tgt=(0, 0, -10), dist=930, lens=85),
    'rear': dict(az=152, el=18, tgt=(0, 0, -10), dist=930, lens=85),
    'top': dict(az=0, el=80, tgt=(0, 0, 10), dist=930, lens=85),
    'centre': dict(az=0, el=0, tgt=(0, 0, 8), dist=560, lens=85),
    'pod-ll': dict(az=-38, el=-30, tgt=(-58, -52, 8), dist=330, lens=85, hide=('rim-suede', 'spoke-suede')),
    'pod-lr': dict(az=30, el=-34, tgt=(58, -52, 8), dist=330, lens=85, hide=('rim-suede', 'spoke-suede')),
    'pod-ur': dict(az=-20, el=42, tgt=(62, 56, 8), dist=300, lens=85, hide=('rim-suede', 'spoke-suede')),
    'ledge': dict(az=0, el=0, tgt=(0, 50, 8), dist=330, lens=85, hide=('rim-suede', 'spoke-suede')),
    'ledge-34': dict(az=-22, el=-38, tgt=(0, 48, 8), dist=330, lens=85, hide=('rim-suede', 'spoke-suede')),
    'paddle': dict(az=0, el=0, tgt=(105, 8, -8), dist=420, lens=85),
    'spoke-end': dict(az=35, el=20, tgt=(80, 12, 6), dist=330, lens=85),
}
want = opt('--views', 'front,q34l,q34r,side,rear,top').split(',')

bpy.ops.wm.open_mainfile(filepath=str(J / 'out' / f'{TAG}.blend'))
sc = bpy.context.scene


def m2b(p):
    """Model mm -> Blender m."""
    return Vector((p[0], -p[2], p[1])) * 0.001


sc.render.engine = 'CYCLES'
try:
    prefs = bpy.context.preferences.addons['cycles'].preferences
    for kind in ('OPTIX', 'CUDA'):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                sc.cycles.device = 'GPU'
                break
        except TypeError:
            continue
except Exception as e:  # CPU fallback
    print('gpu setup failed:', e)
print('cycles device', sc.cycles.device)
sc.cycles.samples = SAMPLES
sc.cycles.use_denoising = True
sc.render.resolution_x = sc.render.resolution_y = RES
sc.render.film_transparent = False
sc.view_settings.view_transform = 'Standard'
sc.view_settings.look = 'None'

w = bpy.data.worlds.new('w')
sc.world = w
w.use_nodes = True
bg = next(n for n in w.node_tree.nodes if n.type == 'BACKGROUND')
bg.inputs[0].default_value = (0.82, 0.82, 0.82, 1) if MODE == 'clay' else (0.9, 0.9, 0.9, 1)
bg.inputs[1].default_value = 0.36 if MODE == 'clay' else 0.9


def light(name, pos, power, size, kind='AREA'):
    d = bpy.data.lights.new(name, kind)
    d.energy = power
    if kind == 'AREA':
        d.size = size
    o = bpy.data.objects.new(name, d)
    sc.collection.objects.link(o)
    o.location = m2b(pos)
    o.rotation_euler = (Vector((0, 0, 0)) - o.location).to_track_quat('-Z', 'Y').to_euler()
    return o


if MODE == 'clay':
    light('key', (-520, 620, 760), 7.5, 0.14)
    clay = bpy.data.materials.new('clay')
    clay.use_nodes = True
    b = next(n for n in clay.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.58, 0.58, 0.58, 1)
    b.inputs['Roughness'].default_value = 0.72
    bpy.context.view_layer.material_override = clay
else:
    light('key', (-420, 520, 900), 300, 0.9)
    light('rim', (600, 300, 500), 120, 0.6)

cam_d = bpy.data.cameras.new('cam')
cam = bpy.data.objects.new('cam', cam_d)
sc.collection.objects.link(cam)
sc.camera = cam
cam_d.clip_start, cam_d.clip_end = 0.01, 10
(J / 'renders').mkdir(exist_ok=True)
for v in want:
    s = VIEWS[v]
    az, el = math.radians(s['az']), math.radians(s['el'])
    d = Vector((math.sin(az) * math.cos(el), math.sin(el), math.cos(az) * math.cos(el)))
    tgt = Vector(s['tgt'])
    pos = tgt + d * s['dist']
    cam.location = m2b(pos)
    up = Vector((0, 0, 1)) if abs(s['el']) < 75 else Vector((0, 1, 0))
    look = (m2b(tgt) - cam.location).normalized()
    cam.rotation_euler = look.to_track_quat('-Z', 'Y').to_euler()
    if abs(s['el']) >= 75:      # near-vertical views: keep model +z (driver side) toward the bottom of the frame
        cam.rotation_euler = look.to_track_quat('-Z', 'Y').to_euler()
    cam_d.lens = s['lens']
    for o in sc.objects:
        if o.type == 'MESH':
            o.hide_render = any(o.name.startswith(h) for h in s.get('hide', ()))
    cam_d.sensor_width = 36
    sc.render.filepath = str(J / 'renders' / f'{TAG}-{MODE}-{v}.png')
    bpy.ops.render.render(write_still=True)
    print('rendered', v)
