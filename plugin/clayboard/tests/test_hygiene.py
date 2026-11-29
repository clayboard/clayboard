import pathlib

import numpy as np
import trimesh

from hygiene import hygiene

FIX = pathlib.Path(__file__).parent / "fixtures"


def test_blender_flat_cube_is_one_closed_solid():
    # Blender splits vertices at flat-shaded edges and UV seams; merged first, it is 1 solid, 0 open edges
    assert hygiene(FIX / "blender_cube.glb") == {"solids": 1, "open_edges": 0, "triangles": 12}


def test_two_boxes_two_solids(tmp_path):
    a = trimesh.creation.box(extents=[1, 1, 1])
    b = trimesh.creation.box(extents=[1, 1, 1])
    b.apply_translation([3, 0, 0])
    scene = trimesh.Scene()
    scene.add_geometry(a, node_name="a")
    scene.add_geometry(b, node_name="b")
    scene.export(tmp_path / "two.glb")
    assert hygiene(tmp_path / "two.glb") == {"solids": 2, "open_edges": 0, "triangles": 24}


def test_instanced_mesh_counts_each_copy(tmp_path):
    box = trimesh.creation.box(extents=[1, 1, 1])
    scene = trimesh.Scene()
    scene.add_geometry(box, geom_name="box", node_name="n1")
    scene.add_geometry(box, geom_name="box", node_name="n2", transform=trimesh.transformations.translation_matrix([3, 0, 0]))
    scene.export(tmp_path / "inst.glb")
    assert hygiene(tmp_path / "inst.glb")["solids"] == 2


def test_missing_triangle_three_open_edges(tmp_path):
    box = trimesh.creation.box(extents=[1, 1, 1])
    mask = np.ones(len(box.faces), dtype=bool)
    mask[0] = False
    box.update_faces(mask)
    box.export(tmp_path / "holed.glb")
    r = hygiene(tmp_path / "holed.glb")
    assert r["open_edges"] == 3 and r["triangles"] == 11 and r["solids"] == 1
