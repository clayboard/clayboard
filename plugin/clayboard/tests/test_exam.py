import json, shutil, pytest
from exam import load_exam, freeze_exam, ExamTampered


def make_part(root, pid="p1"):
    d = root / "v1" / pid
    (d / "photos").mkdir(parents=True)
    (d / "photos" / "a.jpg").write_bytes(b"AAA")
    (d / "photos" / "b.jpg").write_bytes(b"BBB")
    (d / "exam.json").write_text(json.dumps({
        "part_id": pid, "part_type": "wheel", "product": "X",
        "sizes_mm": {"x": 1, "y": 2, "z": 3}, "sizes_source": "s",
        "builder_photos": ["photos/a.jpg"], "heldout_photos": ["photos/b.jpg"],
        "cameras": {}, "focus_points_mm": [[0, 0, 0]] * 3, "hashes": {}}))
    return d


def test_freeze_then_load_ok(tmp_path):
    make_part(tmp_path)
    freeze_exam(tmp_path / "v1")
    parts = load_exam(tmp_path / "v1")
    assert [p["part_id"] for p in parts] == ["p1"]
    assert parts[0]["dir"].name == "p1"


def test_changed_photo_refuses(tmp_path):
    d = make_part(tmp_path)
    freeze_exam(tmp_path / "v1")
    (d / "photos" / "a.jpg").write_bytes(b"CHANGED")
    with pytest.raises(ExamTampered, match="a.jpg"):
        load_exam(tmp_path / "v1")


def test_changed_exam_json_refuses(tmp_path):
    d = make_part(tmp_path)
    freeze_exam(tmp_path / "v1")
    j = json.loads((d / "exam.json").read_text()); j["product"] = "Y"
    (d / "exam.json").write_text(json.dumps(j))
    with pytest.raises(ExamTampered, match="exam.json"):
        load_exam(tmp_path / "v1")


def test_builder_and_heldout_never_overlap(tmp_path):
    d = make_part(tmp_path)
    j = json.loads((d / "exam.json").read_text()); j["heldout_photos"] = ["photos/a.jpg"]
    (d / "exam.json").write_text(json.dumps(j))
    with pytest.raises(ValueError, match="held-out"):
        freeze_exam(tmp_path / "v1")


def test_second_freeze_refuses(tmp_path):
    make_part(tmp_path)
    freeze_exam(tmp_path / "v1")
    with pytest.raises(FileExistsError):
        freeze_exam(tmp_path / "v1")


def test_removed_part_refuses(tmp_path):
    make_part(tmp_path, "p1")
    d2 = make_part(tmp_path, "p2")
    freeze_exam(tmp_path / "v1")
    shutil.rmtree(d2)
    with pytest.raises(ExamTampered, match="p2"):
        load_exam(tmp_path / "v1")


def test_part_added_after_freeze_refuses(tmp_path):
    make_part(tmp_path, "p1")
    freeze_exam(tmp_path / "v1")
    make_part(tmp_path, "p2")
    with pytest.raises(ExamTampered, match="p2"):
        load_exam(tmp_path / "v1")


def test_freeze_writes_lf_only(tmp_path):
    d = make_part(tmp_path)
    freeze_exam(tmp_path / "v1")
    assert b"\r\n" not in (d / "exam.json").read_bytes()
    assert b"\r\n" not in (tmp_path / "v1" / "MANIFEST.sha256").read_bytes()


def test_empty_version_refuses(tmp_path):
    (tmp_path / "v1").mkdir()
    with pytest.raises(ValueError, match="no parts"):
        freeze_exam(tmp_path / "v1")
    assert not (tmp_path / "v1" / "MANIFEST.sha256").exists()
    (tmp_path / "v1" / "MANIFEST.sha256").write_text("", encoding="utf-8")
    with pytest.raises(ExamTampered, match="no parts"):
        load_exam(tmp_path / "v1")


def test_freeze_validates_all_before_writing(tmp_path):
    good = make_part(tmp_path, "a-good")
    before = (good / "exam.json").read_bytes()
    bad = make_part(tmp_path, "b-bad")
    j = json.loads((bad / "exam.json").read_text()); j["heldout_photos"] = ["photos/a.jpg"]
    (bad / "exam.json").write_text(json.dumps(j))
    with pytest.raises(ValueError):
        freeze_exam(tmp_path / "v1")
    assert (good / "exam.json").read_bytes() == before
    assert not (tmp_path / "v1" / "MANIFEST.sha256").exists()


@pytest.mark.parametrize("bad", [r"photos\a.jpg", "/abs/a.jpg", "C:/x/a.jpg", "../a.jpg"])
def test_bad_photo_paths_refuse(tmp_path, bad):
    d = make_part(tmp_path)
    j = json.loads((d / "exam.json").read_text()); j["builder_photos"] = [bad]
    (d / "exam.json").write_text(json.dumps(j))
    with pytest.raises(ValueError, match="photo path"):
        freeze_exam(tmp_path / "v1")
