"""Make a 300 x 100 x 200 mm box GLB, optionally with a bright point light and a camera (KHR_lights_punctual).
blender -b --factory-startup --python-exit-code 1 -P make_light_box.py -- <out.glb> <with_light 0|1>"""
import sys

import bpy

out, with_light = sys.argv[sys.argv.index("--") + 1:][:2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1)
box = bpy.context.object
box.scale = (0.3, 0.1, 0.2)
bpy.ops.object.transform_apply(scale=True)
if with_light == "1":
    light = bpy.data.objects.new("builder-light", bpy.data.lights.new("builder-light", "POINT"))
    light.data.energy = 5000
    light.location = (0.5, -0.5, 0.5)
    bpy.context.scene.collection.objects.link(light)
    cam = bpy.data.objects.new("builder-cam", bpy.data.cameras.new("builder-cam"))
    cam.location = (2, 2, 2)
    bpy.context.scene.collection.objects.link(cam)
bpy.ops.export_scene.gltf(filepath=out, export_lights=with_light == "1", export_cameras=with_light == "1")
