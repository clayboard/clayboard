"""Clean fresh builds: each part starts in an empty folder with only the allowed inputs.

The builder may see only the exam brief, the builder photos, look.py and the skill scripts (the last two
by absolute path, read-only, never copied). Held-out photos are never copied in.
"""
import pathlib
import shutil


class DirtyJobDir(RuntimeError):
    pass


def assert_clean(job: pathlib.Path, allowed: set[str]) -> None:
    job = pathlib.Path(job)
    extra = [p.relative_to(job).as_posix() for p in job.rglob("*")
             if p.is_file() and p.relative_to(job).as_posix() not in allowed]
    if extra:
        raise DirtyJobDir(f"{job}: unexpected files {extra[:5]}")


def make_job_dir(jobs_root: pathlib.Path, exam: dict, brief: str) -> pathlib.Path:
    job = pathlib.Path(jobs_root) / exam["part_id"]
    if job.exists():
        raise DirtyJobDir(f"{job} already exists; a run never reuses a job folder")
    job.mkdir(parents=True)
    allowed = {"BRIEF.md"}
    (job / "BRIEF.md").write_text(brief, encoding="utf-8")
    for rel in exam["builder_photos"]:
        rel = pathlib.PurePath(rel).as_posix()
        (job / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pathlib.Path(exam["dir"]) / rel, job / rel)
        allowed.add(rel)
    assert_clean(job, allowed)
    return job
