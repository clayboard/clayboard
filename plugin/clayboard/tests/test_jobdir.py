import pytest
from jobdir import make_job_dir, assert_clean, DirtyJobDir


def make_exam(tmp_path):
    part = tmp_path / "part"; (part / "photos").mkdir(parents=True)
    (part / "photos" / "a.jpg").write_bytes(b"A"); (part / "photos" / "h.jpg").write_bytes(b"H")
    return {"part_id": "p", "dir": part, "builder_photos": ["photos/a.jpg"], "heldout_photos": ["photos/h.jpg"]}


def test_job_dir_has_only_allowed(tmp_path):
    job = make_job_dir(tmp_path / "jobs", make_exam(tmp_path), brief="BRIEF")
    names = sorted(p.relative_to(job).as_posix() for p in job.rglob("*") if p.is_file())
    assert names == ["BRIEF.md", "photos/a.jpg"]   # held-out photo never copied
    assert (job / "BRIEF.md").read_text(encoding="utf-8") == "BRIEF"


def test_existing_folder_refuses(tmp_path):
    job = tmp_path / "jobs" / "p"; job.mkdir(parents=True); (job / "old.glb").write_bytes(b"x")
    with pytest.raises(DirtyJobDir):
        assert_clean(job, allowed={"BRIEF.md"})


def test_make_job_dir_never_reuses(tmp_path):
    exam = make_exam(tmp_path)
    make_job_dir(tmp_path / "jobs", exam, brief="B")
    with pytest.raises(DirtyJobDir):
        make_job_dir(tmp_path / "jobs", exam, brief="B")


def test_allowed_names_normalised(tmp_path):
    exam = make_exam(tmp_path)
    exam["builder_photos"] = ["photos/./a.jpg"]
    job = make_job_dir(tmp_path / "jobs", exam, brief="B")
    assert (job / "photos" / "a.jpg").exists()


def test_scratch_job_has_no_car(tmp_path):
    job = make_job_dir(tmp_path / "jobs", make_exam(tmp_path), brief="B")
    assert not (job / "car").exists()
