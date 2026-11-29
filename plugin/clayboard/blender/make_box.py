# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""One box with exactly the given extents, centred on the origin: the "cube" for judge calibration
(a box with the part's outer size must score near 0).

blender -b --factory-startup --python-exit-code 1 -P make_box.py -- <out.glb> <x_mm> <y_mm> <z_mm>
Sizes are millimetres; the GLB is in metres (a 300 mm side is 0.3).
"""
import sys

import bpy

out, x_mm, y_mm, z_mm = sys.argv[sys.argv.index("--") + 1:][:4]
size = [float(v) for v in (x_mm, y_mm, z_mm)]
if min(size) <= 0:
    raise SystemExit(f"sizes must be positive, got {size}")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1)                  # 1 m cube, centred on the origin
box = bpy.context.object
box.name = box.data.name = "box"
box.scale = tuple(v / 1000.0 for v in size)
bpy.ops.object.transform_apply(scale=True)
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_cameras=False, export_lights=False)
print("BOX_MM", {"x": size[0], "y": size[1], "z": size[2]})
