import math

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

import iou


def _mask(box, size=(40, 30)):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rectangle(box, fill=255)
    return m


def test_identical_masks_one():
    m = _mask((5, 5, 20, 20))
    assert iou.mask_iou(m, m) == 1.0


def test_disjoint_masks_zero():
    assert iou.mask_iou(_mask((0, 0, 9, 9)), _mask((20, 20, 30, 29))) == 0.0


def test_null_camera_skipped_without_blender(tmp_path, monkeypatch):
    monkeypatch.setattr(iou, "render_masks", lambda *a, **k: pytest.fail("no camera, no render"))
    exam = {"dir": tmp_path, "sizes_mm": {"x": 3, "y": 1, "z": 2},
            "heldout_photos": ["photos/a.jpg", "photos/b.jpg"], "cameras": {"photos/a.jpg": None}}
    assert iou.heldout_iou(tmp_path / "p.glb", exam, tmp_path / "out") == {
        "photos/a.jpg": "skipped", "photos/b.jpg": "skipped"}


def _look_at(eye, target=(0, 0, 0)):
    """Blender camera matrix_world (looks down local -Z, local +Y up) at eye, aimed at target, world +Z up."""
    eye, target = np.array(eye, float), np.array(target, float)
    back = eye - target
    back /= np.linalg.norm(back)
    right = np.cross([0, 0, 1], back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = right, up, back, eye
    return m


def _hull(pts):
    pts = sorted(map(tuple, pts))

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(reversed(pts))


@pytest.mark.slow
def test_box_through_mm_camera_matches_pinhole_photo(tmp_path):
    """The part is delivered in metres and off-centre; the camera is given in exam mm from the bbox centre.
    An independent pinhole projection of the exam-size box must match the Blender mask."""
    L, W, H = 300.0, 100.0, 200.0
    box = trimesh.creation.box(extents=[L / 1000, H / 1000, W / 1000])     # glTF Y-up, metres
    box.apply_translation([0.7, -0.2, 0.4])
    box.export(tmp_path / "box.glb")

    eye = 900 * np.array([math.cos(math.radians(20)) * math.cos(math.radians(30)),
                          math.cos(math.radians(20)) * math.sin(math.radians(30)),
                          math.sin(math.radians(20))])
    mw = _look_at(eye)
    fov = 30.0
    pw, ph = 1200, 900                                   # photo is smaller than the 1600 px mask: resized
    f = (pw / 2) / math.tan(math.radians(fov) / 2)
    inv = np.linalg.inv(mw)
    px = []
    for c in np.array(np.meshgrid([-L / 2, L / 2], [-W / 2, W / 2], [-H / 2, H / 2])).T.reshape(-1, 3):
        x, y, z = (inv @ np.append(c, 1))[:3]
        px.append((pw / 2 + f * x / -z, ph / 2 - f * y / -z))
    photo = Image.new("RGB", (pw, ph), (255, 255, 255))
    ImageDraw.Draw(photo).polygon(_hull(px), fill=(0, 0, 0))
    (tmp_path / "photos").mkdir()
    photo.save(tmp_path / "photos" / "h.png")

    exam = {"dir": tmp_path, "sizes_mm": {"x": L, "y": W, "z": H}, "heldout_photos": ["photos/h.png", "photos/n.png"],
            "cameras": {"photos/h.png": {"fov_deg": fov, "matrix_world": mw.tolist()}, "photos/n.png": None}}
    r = iou.heldout_iou(tmp_path / "box.glb", exam, tmp_path / "out")
    assert r["photos/n.png"] == "skipped"
    assert r["photos/h.png"] > 0.98, r


def test_exif_rotated_photo_read_upright(tmp_path, monkeypatch):
    upright = Image.new("RGB", (400, 300), (255, 255, 255))
    ImageDraw.Draw(upright).rectangle((50, 40, 250, 200), fill=(0, 0, 0))
    stored = upright.transpose(Image.Transpose.ROTATE_90)            # camera stored it sideways ...
    exif = Image.Exif()
    exif[0x0112] = 6                                                 # ... and tagged "rotate 90 CW to show"
    (tmp_path / "photos").mkdir()
    stored.save(tmp_path / "photos" / "h.jpg", exif=exif, quality=95)

    def fake_masks(glb, out_dir, sizes, cams):
        (c,) = cams
        assert (c["width"], c["height"]) == (1600, 1200)             # upright aspect, not the stored 3:4
        m = Image.new("RGBA", (1600, 1200), (0, 0, 0, 0))
        ImageDraw.Draw(m).rectangle((200, 160, 1000, 800), fill=(0, 0, 0, 255))
        p = tmp_path / "m.png"
        m.save(p)
        return {"ok": True}, {c["name"]: p}
    monkeypatch.setattr(iou, "render_masks", fake_masks)
    exam = {"dir": tmp_path, "sizes_mm": {}, "heldout_photos": ["photos/h.jpg"],
            "cameras": {"photos/h.jpg": {"fov_deg": 30, "matrix_world": []}}}
    assert iou.heldout_iou(tmp_path / "p.glb", exam, tmp_path / "out")["photos/h.jpg"] > 0.97
