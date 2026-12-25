# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Clay or stripe pictures of npz / GLB files, from named views, any point, or a solved photo camera.

    blender -b --factory-startup --python render.py -- parts.npz --out shots/a --view front left front-left
    blender -b --factory-startup --python render.py -- out/hood.glb neighbours.glb@.3,.3,.35 --hide hood --out shots/b --view 2,1,4,.3,.5,2.2,1.1
    blender -b --factory-startup --python render.py -- out/hood.glb --cam cams.json:ref7 --scale .5 --out shots/c
    blender -b --factory-startup --python render.py -- parts.npz --style stripe --out shots/s --view top

Named views frame the FIRST file: front rear left right top bottom front-left front-right rear-left rear-right.
Own view: eye x,y,z, target x,y,z, picture width in metres (no perspective).
--style clay | stripe (level lines) | stripev (upright lines).  file@r,g,b colours a file.  --hide drops neighbour meshes.
Files are written as <out>_<view>.png.  Metres, glTF Y-up, front +Z, left +X.
"""
import argparse
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assemble

SIDES = dict(front=(0, 0, 1), rear=(0, 0, -1), left=(1, 0, 0), right=(-1, 0, 0), top=(0, 1, .001), bottom=(0, -1, .001))
SIDES.update({f'{a}-{b}': (x * .8, .3, z) for a, z in (('front', 1), ('rear', -1)) for b, x in (('left', 1), ('right', -1))})
COLOURS = {'paint': (.35, .37, .4), 'black-trim': (.10, .10, .11), 'mesh': (.2, .2, .21), 'rubber': (.05, .05, .05)}
TO_BLENDER = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def load(spec, hide):
    path, _, colour = spec.partition('@')
    before = set(bpy.data.objects)
    if path.lower().endswith('.npz'):
        d = np.load(path)
        for name in assemble.pieces(d):
            o = assemble.make_object(d, name)
            o.color = (*COLOURS.get(str(d[name + '|m']) if name + '|m' in d.files else '', (.4, .4, .42)), 1)
    else:
        bpy.ops.import_scene.gltf(filepath=os.path.abspath(path))
        for o in set(bpy.data.objects) - before:
            if o.type == 'MESH':
                m = o.data.materials[0].name.split('.')[0] if o.data.materials and o.data.materials[0] else ''
                o.color = (*COLOURS.get(m, (.5, .5, .52)), 1)
    new = [o for o in set(bpy.data.objects) - before if o.type == 'MESH']
    for o in new:
        if colour:
            o.color = (*map(float, colour.split(',')), 1)
        o.hide_render = o.name in hide
    return [o for o in new if not o.hide_render]


def bounds(objects):
    """Box in glTF axes"""
    bpy.context.view_layer.update()
    P = np.array([o.matrix_world @ Vector(c) for o in objects for c in o.bound_box])
    P = np.c_[P[:, 0], P[:, 2], -P[:, 1]]
    return P.min(0), P.max(0)


def aim(cam, view, box, aspect):
    cam.data.type = 'ORTHO'
    if view in SIDES:
        d = Vector(SIDES[view]).normalized()
        target = Vector(((box[0] + box[1]) / 2).tolist())
        eye = target + d * 8
        turn = (TO_BLENDER @ -d).to_track_quat('-Z', 'Y').to_matrix().transposed() @ TO_BLENDER
        P = np.array([[box[i][0], box[j][1], box[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
        w, h, _ = np.ptp(P @ np.array(turn).T, axis=0)
        width = max(w, h * aspect) * 1.08
    else:
        x = [float(t) for t in view.split(',')]
        eye, target, width = Vector(x[:3]), Vector(x[3:6]), x[6]
    cam.data.ortho_scale = width
    cam.location = TO_BLENDER @ eye
    cam.rotation_euler = (TO_BLENDER @ (target - eye)).to_track_quat('-Z', 'Y').to_euler()


def aim_photo(cam, C, render, scale):
    W, H = C['W'], C['H']
    render.resolution_x, render.resolution_y = round(W * scale), round(H * scale)
    cam.data.type, cam.data.sensor_fit, cam.data.sensor_width = 'PERSP', 'HORIZONTAL', 36
    cam.data.lens = C['f'] / W * 36
    cam.data.shift_x, cam.data.shift_y = (W / 2 - C['cx']) / W, (C['cy'] - H / 2) / W
    far = Vector(C['pos']).length
    cam.data.clip_start, cam.data.clip_end = max(.05, far - 20), far + 20
    M = (Matrix.Diagonal((1, -1, -1)) @ Matrix(C['R']) @ TO_BLENDER.transposed()).transposed().to_4x4()
    M.translation = TO_BLENDER @ Vector(C['pos'])
    cam.matrix_world = M


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--out', required=True, help='start of the picture names')
    ap.add_argument('--view', nargs='+', default=[])
    ap.add_argument('--cam', nargs='+', default=[], help='cams.json:name')
    ap.add_argument('--scale', type=float, default=1, help='picture size for --cam, 1 = photo size')
    ap.add_argument('--style', choices=['clay', 'stripe', 'stripev'], default='clay')
    ap.add_argument('--hide', nargs='+', default=[], help='mesh names to leave out')
    ap.add_argument('--size', type=int, nargs=2, default=[1500, 950])
    words = sys.argv[sys.argv.index('--') + 1:]
    a = ap.parse_args([' ' + w if w[0] == '-' and ',' in w else w for w in words])     # views may start with a minus
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    groups = [load(f, set(a.hide)) for f in a.files]
    box = bounds(groups[0])
    r, sh = scene.render, scene.display.shading
    r.engine, scene.display.render_aa = 'BLENDER_WORKBENCH', '8'
    scene.view_settings.view_transform = 'Standard'
    scene.world = bpy.data.worlds.new('w')
    scene.world.color = (.8, .8, .8)
    r.image_settings.file_format = 'PNG'
    if a.style == 'clay':
        sh.light, sh.color_type, sh.show_cavity, sh.cavity_type = 'STUDIO', 'OBJECT', True, 'BOTH'
        sh.show_specular_highlight = True
    else:
        sh.light, sh.color_type, sh.single_color = 'MATCAP', 'SINGLE', (.8, .8, .8)
        sh.studio_light = f'check_reflection_{"vertical" if a.style == "stripev" else "horizontal"}.exr'
    cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))
    scene.collection.objects.link(cam)
    scene.camera = cam

    def shoot(label):
        r.filepath = os.path.abspath(f'{a.out}_{label}.png')
        bpy.ops.render.render(write_still=True)
        print('PICTURE', r.filepath)

    r.resolution_x, r.resolution_y = a.size
    cam.data.clip_end = 50
    for i, view in enumerate(a.view):
        aim(cam, view, box, a.size[0] / a.size[1])
        shoot(view if view in SIDES else f'view{i}')
    r.film_transparent = bool(a.cam)
    for spec in a.cam:
        path, name = spec.rsplit(':', 1)
        aim_photo(cam, json.load(open(path))[name], r, a.scale)
        shoot(name)


main()
