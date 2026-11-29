"""The pack that ships in the plugin: loads, fingerprints hold, every photo is there, the control is the known-good
model. The slow test proves the control against the pack's own held-out photos."""
import json

import pytest

import exam as exam_mod
import packs
import paths

PACK = "starter-v1"


def test_starter_pack_loads_and_is_complete():
    pack = packs.load_pack(PACK)
    assert pack["kind"] == "open" and pack["licence"] == "CC0-1.0" and pack["dir"] == paths.BUILTIN_PACKS / PACK
    parts = exam_mod.load_exam(pack["dir"])                          # raises ExamTampered on any changed byte
    assert [p["part_id"] for p in parts] == ["wheel-spacer"]
    part = parts[0]
    assert len(part["builder_photos"]) == 6 and len(part["heldout_photos"]) == 2
    assert set(part["cameras"]) == set(part["heldout_photos"])       # solved cameras for the held-out photos only
    assert len(part["focus_points_mm"]) == 3 and all(v > 0 for v in part["sizes_mm"].values())
    assert packs.missing_photos(PACK) == []
    control = packs.control(PACK)                                    # fingerprint checked inside
    assert control["part"] == "wheel-spacer" and control["glb"].stat().st_size > 10_000


def test_the_builder_never_gets_a_held_out_photo(tmp_path):
    import jobdir
    part = exam_mod.load_exam(packs.pack_dir(PACK))[0]
    job = jobdir.make_job_dir(tmp_path, part, "brief")
    got = sorted(p.relative_to(job).as_posix() for p in job.rglob("*") if p.is_file())
    assert got == sorted(["BRIEF.md", *part["builder_photos"]])


@pytest.mark.slow
def test_control_matches_its_own_photos(tmp_path):
    """Needs Blender. The control is the object that was photographed: it must pass the size check exactly and
    overlap both held-out photos almost fully. A low number means the pack's cameras are wrong."""
    import iou
    import render
    part = exam_mod.load_exam(packs.pack_dir(PACK))[0]
    glb = packs.control(PACK)["glb"]
    report, pngs = render.render_views(glb, tmp_path / "renders", part["sizes_mm"], part["focus_points_mm"])
    assert report["ok"] and max(report["axis_error"]) < 0.01 and len(pngs) == 8
    scores = iou.heldout_iou(glb, part, tmp_path / "iou")
    assert all(isinstance(v, float) and v >= 0.90 for v in scores.values()), json.dumps(scores)
