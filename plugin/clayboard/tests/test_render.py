import json
import math
import pathlib

import pytest
import trimesh
from PIL import Image, ImageChops, ImageStat

from render import VIEWS, render_views


def box_glb(path, L, W, H):
    trimesh.creation.box(extents=[L, H, W]).export(path)   # glTF Y-up -> Blender Z-up: Blender (L, W, H)
    return path


def object_bbox(png):
    """Bounding box of every pixel that differs from the flat background (read at the corners)."""
    im = Image.open(png).convert("RGB")
    bg = Image.new("RGB", im.size, im.getpixel((2, 2)))
    diff = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 6 else 0)
    return im.size, diff.getbbox()


@pytest.mark.slow
@pytest.mark.parametrize("size", [(150, 60, 130), (300, 100, 200), (4900, 2100, 600)])   # caliper .. widebody
def test_renders_8_non_blank_framed_views(tmp_path, size):
    L, W, H = size
    glb = box_glb(tmp_path / "box.glb", L, W, H)
    sizes = {"x": L, "y": W, "z": H}
    rep, pngs = render_views(glb, tmp_path / "out", sizes, focus_points_mm=[[L / 2, 0, H / 2]] * 3)
    assert rep["ok"], rep
    assert [p.stem for p in pngs] == list(VIEWS)
    for p in pngs:                                   # a clipped or empty frame is flat grey
        assert ImageStat.Stat(Image.open(p).convert("L")).stddev[0] > 8, p.name
    for p in pngs[:5]:                               # whole-part views: inside the frame, filling most of it
        (w, h), b = object_bbox(p)
        assert b and b[0] > 0 and b[1] > 0 and b[2] < w and b[3] < h, (p.name, b)
        assert max((b[2] - b[0]) / w, (b[3] - b[1]) / h) > 0.8, (p.name, b)
        assert abs((b[0] + b[2]) / 2 - w / 2) < 0.03 * w and abs((b[1] + b[3]) / 2 - h / 2) < 0.03 * h, (p.name, b)


@pytest.mark.slow
def test_wrong_axes_no_renders(tmp_path):
    glb = box_glb(tmp_path / "box.glb", 100, 300, 200)
    rep, pngs = render_views(glb, tmp_path / "out", {"x": 300, "y": 100, "z": 200}, [[0, 0, 0]] * 3)
    assert not rep["ok"] and "wrong axes" in rep["reason"] and pngs == []


@pytest.mark.slow
def test_look_one_view(tmp_path, capsys):
    import look
    glb = box_glb(tmp_path / "box.glb", 300, 100, 200)
    out = tmp_path / "me" / "side.png"
    assert look.main([str(glb), "side", str(out), "--sizes", "300,100,200", "--focus", "0,0,0;0,0,0;0,0,0"]) == 0
    assert ImageStat.Stat(Image.open(out).convert("L")).stddev[0] > 8
    assert "fit ok" in capsys.readouterr().out


@pytest.mark.slow
def test_look_wrong_axes(tmp_path, capsys):
    import look
    glb = box_glb(tmp_path / "box.glb", 100, 300, 200)
    out = tmp_path / "side.png"
    assert look.main([str(glb), "side", str(out), "--sizes", "300,100,200", "--focus", "0,0,0;0,0,0;0,0,0"]) == 2
    assert "wrong axes" in capsys.readouterr().out and not out.exists()


def test_look_parses_args():
    import look
    a = look.parse_args(["p.glb", "close-2", "o.png", "--sizes", "300, 100,200", "--focus", "1,2,3;4,5,6;7,8,9"])
    assert a.sizes == {"x": 300.0, "y": 100.0, "z": 200.0}
    assert a.focus == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]


def test_too_few_focus_points_fail_fast(tmp_path):
    import look
    with pytest.raises(ValueError, match="3 focus points"):
        render_views(tmp_path / "x.glb", tmp_path / "out", {"x": 1, "y": 1, "z": 1}, [[0, 0, 0]] * 2)
    with pytest.raises(SystemExit):
        look.parse_args(["p.glb", "front", "o.png", "--sizes", "3,1,2", "--focus", "0,0,0;0,0,0"])


def _blender_fixture(tmp_path, name, with_light):
    import subprocess
    from paths import BLENDER
    out = tmp_path / name
    script = pathlib.Path(__file__).parent / "fixtures" / "make_light_box.py"
    subprocess.run([str(BLENDER), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--",
                    str(out), "1" if with_light else "0"], check=True, capture_output=True, timeout=300)
    return out


def _pixels(png):
    return Image.open(png).convert("RGBA").tobytes()


@pytest.mark.slow
def test_builder_lights_and_cameras_are_ignored(tmp_path):
    plain = _blender_fixture(tmp_path, "plain.glb", False)
    lit = _blender_fixture(tmp_path, "lit.glb", True)
    sizes, focus = {"x": 300, "y": 100, "z": 200}, [[0, 0, 0]] * 3
    _, a = render_views(plain, tmp_path / "a", sizes, focus, only="q-fl")
    _, b = render_views(lit, tmp_path / "b", sizes, focus, only="q-fl")
    assert _pixels(a[0]) == _pixels(b[0])


@pytest.mark.slow
def test_rotated_node_fits_true_extents(tmp_path):
    cyl = trimesh.creation.cylinder(radius=0.1, height=0.3, sections=32)          # axis on glTF Z
    cyl.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, [1, 0, 0]))   # axis on glTF Y = up
    scene = trimesh.Scene()
    scene.add_geometry(cyl, node_name="c", transform=trimesh.transformations.rotation_matrix(math.pi / 4, [0, 1, 0]))
    scene.export(tmp_path / "cyl.glb")
    rep, _ = render_views(tmp_path / "cyl.glb", tmp_path / "out", {"x": 200, "y": 200, "z": 300},
                          [[0, 0, 0]] * 3, only="front")
    assert rep["ok"] and max(rep["axis_error"]) < 1e-3, rep               # local bound_box would read 41 % wide


@pytest.mark.slow
def test_centre_focus_close_camera_outside_part(tmp_path):
    glb = box_glb(tmp_path / "box.glb", 150, 100, 130)
    rep, _ = render_views(glb, tmp_path / "out", {"x": 150, "y": 100, "z": 130}, [[0, 0, 0]] * 3, only="close-1")
    cams = json.loads((tmp_path / "out" / "cameras.json").read_text())
    loc, lo, hi = cams["close-1"]["location"], cams["bbox"][0], cams["bbox"][1]
    assert any(c < l or c > h for c, l, h in zip(loc, lo, hi)), cams


@pytest.mark.slow
def test_renders_are_deterministic(tmp_path):
    from render import render_masks
    glb = box_glb(tmp_path / "box.glb", 300, 100, 200)
    sizes, focus = {"x": 300, "y": 100, "z": 200}, [[150, 0, 100], [0, 50, 0], [-150, 0, -100]]
    cam = [{"name": "m", "fov_deg": 30, "width": 400, "height": 300,
            "matrix_world": [[1, 0, 0, 0], [0, 0, -1, -900], [0, 1, 0, 0], [0, 0, 0, 1]]}]
    runs = []
    for k in ("a", "b"):
        _, pngs = render_views(glb, tmp_path / k, sizes, focus)
        _, masks = render_masks(glb, tmp_path / f"m{k}", sizes, cam)
        runs.append([p.read_bytes() for p in pngs] + [masks["m"].read_bytes()])
    assert runs[0] == runs[1]
