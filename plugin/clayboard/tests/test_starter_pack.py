import hashlib
import json
import pathlib

import pytest

import exam as exam_mod
import packs
import paths
import starter_pack

SIZES = {"x": 150.0, "y": 54.0, "z": 150.0}
FOCUS = [[48.5, 27.0, 35.3], [60.0, -7.0, 0.0], [0.0, 9.0, 36.25]]
CAMS = {f"photos/0{i}.jpg": {"fov_deg": 28.0, "matrix_world": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 600 + i],
                                                              [0, 0, 0, 1]]} for i in (7, 8)}


def fake_blender(calls):
    """Stands in for run_blender: writes small dummy files where the real scripts write theirs."""
    def run(blender, script, args, timeout_s=None):
        calls.append((pathlib.Path(script).name, [str(a) for a in args]))
        if pathlib.Path(script).name == "starter_make.py":
            glb, sizes = map(pathlib.Path, args)
            glb.write_bytes(b"glTF-fake-model")
            sizes.write_text(json.dumps({**SIZES, "focus_points_mm": FOCUS}))
        elif pathlib.Path(script).name == "starter_photos.py":
            _glb, out_dir, cams = map(pathlib.Path, args)
            (out_dir / "photos").mkdir(parents=True, exist_ok=True)
            for i in range(1, 9):
                (out_dir / "photos" / f"{i:02d}.jpg").write_bytes(b"\xff\xd8 fake photo %d" % i)
            cams.write_text(json.dumps(CAMS))
        else:
            raise AssertionError(f"unexpected script {script}")
        return ""
    return run


@pytest.fixture
def fake(monkeypatch):
    calls = []
    monkeypatch.setattr(starter_pack, "run_blender", fake_blender(calls))
    return calls


def test_pack_contents(fake, tmp_path):
    out = starter_pack.build(tmp_path / "packs", blender="C:/fake/blender.exe")
    assert out == tmp_path / "packs" / "starter-v1"
    assert [c[0] for c in fake] == ["starter_make.py", "starter_photos.py"]
    pack = json.loads((out / "pack.json").read_text(encoding="utf-8"))
    glb = out / "control" / "control.glb"
    assert pack == {
        "id": "starter-v1", "title": "Starter pack: wheel spacer", "kind": "open", "licence": "CC0-1.0",
        "subject": "car parts",
        "made_by": "blender/starter_make.py + starter_photos.py (procedural; no third-party material)",
        "contamination_words": [],
        "control": {"part": "wheel-spacer", "glb": "control/control.glb",
                    "sha256": hashlib.sha256(glb.read_bytes()).hexdigest(),
                    "basis": "the script-made model the photos were rendered from"}}
    ex = json.loads((out / "wheel-spacer" / "exam.json").read_text(encoding="utf-8"))
    assert ex["part_id"] == "wheel-spacer" and ex["part_type"] == "wheel spacer"
    assert "5x120" in ex["product"] and "+Y" in ex["product"]
    assert ex["sizes_mm"] == SIZES and ex["sizes_source"].startswith("exact")
    assert ex["builder_photos"] == [f"photos/0{i}.jpg" for i in range(1, 7)]
    assert ex["heldout_photos"] == ["photos/07.jpg", "photos/08.jpg"]
    assert ex["cameras"] == CAMS and ex["focus_points_mm"] == FOCUS and ex["focus_note"]
    assert sorted(ex["hashes"]) == sorted(ex["builder_photos"] + ex["heldout_photos"])
    assert sorted(p.name for p in out.iterdir()) == ["MANIFEST.sha256", "control", "pack.json", "wheel-spacer"]
    assert b"\r\n" not in (out / "pack.json").read_bytes() + (out / "wheel-spacer" / "exam.json").read_bytes()
    assert not list((tmp_path / "packs").glob(".starter-v1-building-*"))


def test_pack_is_frozen_and_loads(fake, tmp_path, monkeypatch):
    out = starter_pack.build(tmp_path / "packs", blender="C:/fake/blender.exe")
    [part] = exam_mod.load_exam(out)
    assert part["part_id"] == "wheel-spacer"
    with pytest.raises(FileExistsError):
        exam_mod.freeze_exam(out)
    monkeypatch.setattr(paths, "BUILTIN_PACKS", tmp_path / "packs")
    monkeypatch.setattr(paths, "USER_PACKS", tmp_path / "user")
    assert packs.load_pack("starter-v1")["kind"] == "open"
    assert packs.control("starter-v1")["glb"] == out / "control" / "control.glb"
    (out / "wheel-spacer" / "photos" / "07.jpg").write_bytes(b"changed")
    with pytest.raises(exam_mod.ExamTampered):
        exam_mod.load_exam(out)


def test_refuses_when_pack_exists(fake, tmp_path):
    (tmp_path / "packs" / "starter-v1").mkdir(parents=True)
    with pytest.raises(FileExistsError, match="already exists"):
        starter_pack.build(tmp_path / "packs", blender="C:/fake/blender.exe")
    assert fake == []
    assert starter_pack.main([str(tmp_path / "packs")]) == 1


def test_clear_error_when_blender_not_found(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "BLENDER", None)
    with pytest.raises(starter_pack.BlenderMissing, match="Blender not found.*CLAYBOARD_BLENDER"):
        starter_pack.build(tmp_path / "packs")
    assert fake == [] and not (tmp_path / "packs" / "starter-v1").exists()


def test_real_runner_names_a_missing_blender(tmp_path):
    with pytest.raises(starter_pack.BlenderMissing, match="not found at"):
        starter_pack.run_blender(tmp_path / "no-blender.exe", starter_pack.MAKE_SCRIPT, [])


def test_failed_step_leaves_nothing(tmp_path, monkeypatch):
    def broken(blender, script, args, timeout_s=None):
        raise RuntimeError("starter_photos.py failed")
    monkeypatch.setattr(starter_pack, "run_blender", broken)
    with pytest.raises(RuntimeError):
        starter_pack.build(tmp_path / "packs", blender="C:/fake/blender.exe")
    assert list((tmp_path / "packs").iterdir()) == []


@pytest.mark.slow
def test_real_build_loads(tmp_path, monkeypatch):
    if paths.BLENDER is None or not pathlib.Path(paths.BLENDER).exists():
        pytest.skip("Blender not installed")
    out = starter_pack.build(tmp_path / "packs")
    [part] = exam_mod.load_exam(out)
    assert part["sizes_mm"]["x"] == pytest.approx(150.0) and part["sizes_mm"]["z"] == pytest.approx(150.0)
    monkeypatch.setattr(paths, "BUILTIN_PACKS", tmp_path / "packs")
    monkeypatch.setattr(paths, "USER_PACKS", tmp_path / "user")
    assert packs.control("starter-v1")["glb"].stat().st_size > 10_000
    for rel in part["builder_photos"] + part["heldout_photos"]:
        assert (out / "wheel-spacer" / rel).read_bytes()[:2] == b"\xff\xd8"
