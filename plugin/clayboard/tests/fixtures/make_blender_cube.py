"""Make blender_cube.glb (default cube, flat shading, glTF defaults). Run once:
blender -b --factory-startup --python-exit-code 1 -P make_blender_cube.py -- <out.glb>"""
import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
bpy.ops.object.shade_flat()
bpy.ops.export_scene.gltf(filepath=out)
