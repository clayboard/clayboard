"""Exam set: load with hash check, freeze once. A changed file = refuse to run.

Files are written with LF line endings on every OS (and the exam folder is `-text` in .gitattributes),
so a hash taken on Windows matches an LF checkout.
"""
import hashlib
import json
import pathlib
import re


class ExamTampered(RuntimeError):
    pass


_DRIVE = re.compile(r"^[A-Za-z]:")


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_lf(path: pathlib.Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _part_dirs(version_dir: pathlib.Path):
    return sorted(p for p in version_dir.iterdir() if (p / "exam.json").exists())


def _check_photo_path(part: str, rel) -> None:
    """A photo path is relative, forward-slash, and stays inside the part folder."""
    ok = (isinstance(rel, str) and rel and "\\" not in rel and not rel.startswith("/")
          and not _DRIVE.match(rel) and ".." not in rel.split("/"))
    if not ok:
        raise ValueError(f"{part}: bad photo path {rel!r} (relative, forward slashes, no '..')")


def _validate(d: pathlib.Path, j: dict) -> None:
    for rel in j["builder_photos"] + j["heldout_photos"]:
        _check_photo_path(d.name, rel)
    overlap = set(j["builder_photos"]) & set(j["heldout_photos"])
    if overlap:
        raise ValueError(f"{d.name}: photo both builder and held-out: {sorted(overlap)}")


def freeze_exam(version_dir: pathlib.Path) -> None:
    """Write photo hashes into each exam.json, then the MANIFEST of exam.json hashes.

    Every part is validated before any file is written. A frozen version is never re-frozen:
    make a new version folder instead.
    """
    version_dir = pathlib.Path(version_dir)
    if (version_dir / "MANIFEST.sha256").exists():
        raise FileExistsError(f"{version_dir} is already frozen; make a new version folder")
    dirs = _part_dirs(version_dir)
    if not dirs:
        raise ValueError(f"{version_dir}: no parts (no <part>/exam.json) to freeze")
    loaded = []
    for d in dirs:
        j = json.loads((d / "exam.json").read_text(encoding="utf-8"))
        _validate(d, j)
        j["hashes"] = {rel: _sha(d / rel) for rel in j["builder_photos"] + j["heldout_photos"]}
        loaded.append((d, j))
    lines = []
    for d, j in loaded:
        _write_lf(d / "exam.json", json.dumps(j, indent=2) + "\n")
        lines.append(f"{_sha(d / 'exam.json')}  {d.name}/exam.json")
    _write_lf(version_dir / "MANIFEST.sha256", "\n".join(lines) + "\n")


def load_exam(version_dir: pathlib.Path) -> list[dict]:
    """Return every part's exam.json (plus "dir"), or raise ExamTampered on any change since freeze."""
    version_dir = pathlib.Path(version_dir)
    manifest = {}
    for line in (version_dir / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            manifest[rel] = h
    if not manifest:
        raise ExamTampered(f"{version_dir}: MANIFEST lists no parts")
    dirs = _part_dirs(version_dir)
    if not dirs:
        raise ExamTampered(f"{version_dir}: no parts on disk")
    missing = sorted(set(manifest) - {f"{d.name}/exam.json" for d in dirs})
    if missing:
        raise ExamTampered(f"parts removed since freeze: {missing}")
    parts = []
    for d in dirs:
        rel = f"{d.name}/exam.json"
        if rel not in manifest:
            raise ExamTampered(f"{rel} added since freeze")
        if manifest[rel] != _sha(d / "exam.json"):
            raise ExamTampered(f"{rel} changed since freeze")
        j = json.loads((d / "exam.json").read_text(encoding="utf-8"))
        for photo, h in j["hashes"].items():
            p = d / photo
            if not p.exists() or _sha(p) != h:
                raise ExamTampered(f"{d.name}/{photo} changed since freeze")
        j["dir"] = d
        parts.append(j)
    return parts
