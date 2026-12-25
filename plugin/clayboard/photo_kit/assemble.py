# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Part npz (from surf.save_parts) + materials -> .blend and .glb: one root empty at the origin, one mesh per piece.

    blender -b --factory-startup --python assemble.py -- parts.npz --name part --out out/ [--materials materials.json] [--empty hinge=0,0.8,0.965]

materials.json adds to or replaces the table below:
    {"paint": {"color": [0.02, 0.02, 0.02], "roughness": 0.5, "metallic": 0}}        linear colour, 0-1
     "carbon": {"color": [...], "roughness": 0.28, "image": "work/weave.png", "tile": 0.008}}      path as seen from where you run it; picture repeats every 8 mm, UVs in metres
A piece with "|n" (one exact normal per vertex, from a surface function) keeps those normals. --empty adds a named point (hinge), Y-up metres.
Prints triangles and megabytes.  Check the result with verify.py, which reads the exported file from scratch.
"""
import argparse
import json
import math
import os
import sys

import bpy
import numpy as np

MATERIALS = {
    'paint': dict(color=(.017, .017, .018), roughness=.50),
    'black-trim': dict(color=(.009, .009, .0095), roughness=.40),
    'mesh': dict(color=(.011, .011, .012), roughness=.58),
    'rubber': dict(color=(.02, .02, .02), roughness=.75),
}


def pieces(d):
    return [k[:-2] for k in d.files if k.endswith('|v')]


def make_object(d, name):
    """Blender object from one npz piece: Y-up to Z-up, UVs, smooth shading with sharp creases"""
    v, f = d[name + '|v'], d[name + '|f']
    me = bpy.data.meshes.new(name)
    me.from_pydata(np.c_[v[:, 0], -v[:, 2], v[:, 1]].tolist(), [], f.tolist())
    me.polygons.foreach_set('use_smooth', [True] * len(f))
    if name + '|u' in d.files:
        me.uv_layers.new(name='UVMap').data.foreach_set('uv', d[name + '|u'].reshape(-1).astype(np.float32))
    me.update()
    me.set_sharp_from_angle(angle=math.radians(float(d[name + '|a']) if name + '|a' in d.files else 40))
    if name + '|s' in d.files and len(d[name + '|s']):
        crease = {tuple(e) for e in np.sort(d[name + '|s'], 1).tolist()}
        for e in me.edges:
            if tuple(sorted(e.vertices)) in crease:
                e.use_edge_sharp = True
    if me.validate():
        print('WARNING Blender had to repair', name)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    if name + '|n' in d.files:   # exact normals from the surface function
        n = d[name + '|n']
        for e in me.edges:
            e.use_edge_sharp = False
        me.normals_split_custom_set_from_vertices(np.c_[n[:, 0], -n[:, 2], n[:, 1]].tolist())
        return o
    # big faces decide the shading, so a small rolled edge does not smear its bend into the panel
    w = o.modifiers.new('weighted', 'WEIGHTED_NORMAL')
    w.mode, w.weight, w.keep_sharp = 'FACE_AREA_WITH_ANGLE', 50, True
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=w.name)
    return o


def make_material(name, spec):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    node = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    node.inputs['Base Color'].default_value = (*spec['color'], 1)
    node.inputs['Roughness'].default_value = spec['roughness']
    node.inputs['Metallic'].default_value = spec.get('metallic', 0)
    if spec.get('image'):   # repeats every spec['tile'] metres
        t = m.node_tree
        img, mp, uv = (t.nodes.new(k) for k in ('ShaderNodeTexImage', 'ShaderNodeMapping', 'ShaderNodeUVMap'))
        img.image = bpy.data.images.load(os.path.abspath(spec['image']))
        img.image.pack()
        mp.inputs['Scale'].default_value = (1 / spec['tile'],) * 3
        t.links.new(uv.outputs[0], mp.inputs[0])
        t.links.new(mp.outputs[0], img.inputs[0])
        t.links.new(img.outputs[0], node.inputs['Base Color'])
    m.diffuse_color = (*[c ** .45 for c in spec['color']], 1)
    m.use_backface_culling = False
    return m


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('parts')
    ap.add_argument('--name', required=True, help='root name and file name')
    ap.add_argument('--out', default='.')
    ap.add_argument('--materials')
    ap.add_argument('--empty', action='append', default=[], help='name=x,y,z')
    a = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    table = dict(MATERIALS, **(json.load(open(a.materials)) if a.materials else {}))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    d, made, total = np.load(a.parts), {}, 0
    root = bpy.data.objects.new(a.name, None)
    bpy.context.scene.collection.objects.link(root)
    for name in pieces(d):
        o, m = make_object(d, name), str(d[name + '|m'])
        if m not in table:
            raise SystemExit(f'{name}: material "{m}" is not in the table')
        made[m] = made.get(m) or make_material(m, table[m])
        o.data.materials.append(made[m])
        o.parent = root
        total += len(o.data.polygons)
    for name, at in (e.split('=') for e in a.empty):
        x, y, z = map(float, at.split(','))
        point = bpy.data.objects.new(name, None)
        point.parent, point.location = root, (x, -z, y)
        bpy.context.scene.collection.objects.link(point)
    os.makedirs(a.out, exist_ok=True)
    base = os.path.abspath(os.path.join(a.out, a.name))
    bpy.ops.wm.save_as_mainfile(filepath=base + '.blend')
    bpy.ops.export_scene.gltf(filepath=base + '.glb', export_format='GLB', export_yup=True, export_apply=False,
                              export_animations=False, export_draco_mesh_compression_enable=False)
    print(f'{base}.glb  {total} triangles  {os.path.getsize(base + ".glb") / 1e6:.2f} MB  materials {sorted(made)}')


if __name__ == '__main__':
    main()
