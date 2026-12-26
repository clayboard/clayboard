"""Mesh hygiene numbers on the ORIGINAL builder GLB: separate solids, open edges, triangles.

Vertices are merged first (Blender exports split vertices at flat-shaded edges and UV seams; unmerged, a plain
cube reads as 6 solids and 24 open edges). Instanced nodes count once per instance.
"""
import trimesh


def hygiene(glb) -> dict:
    scene = trimesh.load(str(glb), force="scene")
    solids = open_edges = triangles = 0
    for m in scene.dump(concatenate=False):
        if not isinstance(m, trimesh.Trimesh) or len(m.faces) == 0:
            continue                                   # points / lines carry no surface
        m = m.copy()
        m.merge_vertices(merge_tex=True, merge_norm=True)
        solids += len(m.split(only_watertight=False, repair=False))
        open_edges += len(trimesh.grouping.group_rows(m.edges_sorted, require_count=1))
        triangles += len(m.faces)
    return {"solids": solids, "open_edges": open_edges, "triangles": triangles}
