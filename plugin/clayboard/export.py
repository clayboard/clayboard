"""Make a zip of one run that is safe to hand to someone else: the 3D files, the standard pictures, the scores and
the build scripts, with this PC's user name, home folder and machine name removed. Nothing is uploaded: the zip is
written to the user's data folder and they send it by hand.

Never in the zip: the person's photos, the judges' written comments (only numbers and mistakes from the fixed list
travel), the blind-grading key, and the builder's conversation log (unless with_logs, and then scrubbed).
"""
import datetime as dt
import getpass
import hashlib
import io
import json
import pathlib
import re
import socket
import zipfile

from PIL import Image

TEXT_EXT = {".json", ".txt", ".md", ".py", ".log", ".csv", ".sh", ".ps1"}
SKIP_DIRS = {"raw", "photos", "__pycache__"}          # grading/raw = the judges' written comments
SKIP_NAMES = {"key.json", "anchor-key.json", "BRIEF.md", "builder-log.txt", "last.txt"}
RECIPE_EXT = {".py", ".md", ".json"}                  # what is taken from a builder's job folder
MIN_BARE_NAME = 5                                     # shorter names give false alarms inside binary files


class ExportRefused(RuntimeError):
    pass


def _path_pattern(home: pathlib.Path) -> str:
    """One pattern for every way a log spells the home folder: C:\\Users\\x, C:/Users/x, C:\\\\Users\\\\x (JSON),
    /c/Users/x (Git Bash), any letter case."""
    parts = [p for p in re.split(r"[\\/]+", str(home)) if p]
    sep = r"[\\/]+"
    if re.fullmatch(r"[A-Za-z]:", parts[0]):
        drive = parts[0][0]
        head = rf"(?:{drive}:|/{drive}(?=[\\/]))"
        return head + sep + sep.join(re.escape(p) for p in parts[1:])
    return sep + sep.join(re.escape(p) for p in parts)


def identity(home=None, user=None, host=None) -> list[tuple[str, str]]:
    """(pattern, replacement) pairs, the home folder first so its user name is not replaced on its own first."""
    home = pathlib.Path(home or pathlib.Path.home())
    user = getpass.getuser() if user is None else user
    host = socket.gethostname() if host is None else host
    pairs = [(_path_pattern(home), "<home>")]
    for word, repl in ((user, "<user>"), (host, "<host>")):
        if word and len(word) >= 3:
            pairs.append((rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", repl))
    return pairs


def scrub_text(text: str, pairs) -> str:
    for pattern, repl in pairs:
        text = re.sub(pattern, lambda _m, r=repl: r, text, flags=re.IGNORECASE)
    return text


def _binary_hits(data: bytes, home, user) -> list[str]:
    """Identity strings found in a binary file (plain bytes and UTF-16), lower-cased comparison."""
    low = data.lower()
    words = [f"users/{user}", f"users\\{user}", f"home/{user}"] if user else []
    if user and len(user) >= MIN_BARE_NAME:
        words.append(user)
    words.append(str(home))
    hits = []
    for w in dict.fromkeys(x.lower() for x in words if x):
        if w.encode("utf-8") in low or w.encode("utf-16-le") in low:
            hits.append(w)
    return hits


def _clean_png(data: bytes) -> bytes:
    """Re-save a PNG so text chunks (a render can carry a file path or a date) are dropped."""
    out = io.BytesIO()
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        im.save(out, format="PNG")
    return out.getvalue()


def _clean_grade(doc: dict) -> dict:
    """A part's grading record with only numbers and fixed-list mistakes: no written comments."""
    calls = []
    for c in doc.get("calls") or []:
        calls.append({"member": c.get("_member"),
                      "scores": {k: (v or {}).get("score") for k, v in (c.get("scores") or {}).items()},
                      "overall": c.get("overall"),
                      "defects": sorted({d.get("type") for d in c.get("defects") or [] if d.get("type")}),
                      "pass_2m": c.get("pass_2m"), "pass_05m": c.get("pass_05m")})
    return {"part_id": doc.get("part_id"), "result": doc.get("result"), "calls": calls}


def _run_files(run_dir: pathlib.Path):
    for p in sorted(run_dir.rglob("*")):
        rel = p.relative_to(run_dir)
        if p.is_file() and not (set(rel.parts[:-1]) & SKIP_DIRS) and p.name not in SKIP_NAMES \
                and not p.name.endswith(".tmp"):
            yield p, rel.as_posix()


def _job_files(job_root: pathlib.Path, with_logs: bool):
    if not job_root.is_dir():
        return
    for p in sorted(job_root.rglob("*")):
        rel = p.relative_to(job_root)
        if not p.is_file() or set(rel.parts[:-1]) & SKIP_DIRS:
            continue
        if p.name == "builder-log.txt":
            if with_logs:
                yield p, "jobs/" + rel.as_posix()
            continue
        if p.name in SKIP_NAMES or p.suffix.lower() not in RECIPE_EXT:
            continue
        yield p, "jobs/" + rel.as_posix()


def stamp(run_dir) -> dict:
    """What made this run, for whoever reads the zip elsewhere: the bench's version, the pack's name, the
    fingerprint of the pack's file list as this PC has it now (None when the pack is not here) and the builder
    (contestant id, vendor, model, effort)."""
    import packs
    import paths
    try:
        version = json.loads((paths.ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        version = None
    try:
        run = json.loads((pathlib.Path(run_dir) / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        run = {}
    run = run if isinstance(run, dict) else {}
    pack = run.get("exam_version")
    builder = run.get("builder") if isinstance(run.get("builder"), dict) else {}
    builder = {"id": builder.get("id") or run.get("contestant"), "vendor": builder.get("vendor"),
               "model": builder.get("model") or run.get("model"), "effort": builder.get("effort")}
    sha = None
    if isinstance(pack, str):
        try:
            sha = hashlib.sha256((packs.pack_dir(pack) / "MANIFEST.sha256").read_bytes()).hexdigest()
        except Exception:                                    # noqa: BLE001 - an unknown pack is not an export failure
            sha = None
    return {"clayboard_version": version, "pack": pack if isinstance(pack, str) else None,
            "pack_manifest_sha256": sha, "builder": builder}


def export_run(run_dir, job_root, out_zip, with_logs=False, home=None, user=None, host=None, stamp=None) -> dict:
    """Write out_zip. Returns the manifest that is also stored inside as EXPORT.json. Raises ExportRefused (and
    writes nothing) if a binary file carries this PC's identity, or if the finished zip still does."""
    run_dir, out_zip = pathlib.Path(run_dir), pathlib.Path(out_zip)
    if not (run_dir / "run.json").exists():
        raise ExportRefused(f"no run at {run_dir}")
    home = pathlib.Path(home or pathlib.Path.home())
    user = getpass.getuser() if user is None else user
    pairs = identity(home, user, host)
    members, refused = {}, []
    for p, name in [*_run_files(run_dir), *_job_files(pathlib.Path(job_root), with_logs)]:
        data = p.read_bytes()
        if p.suffix.lower() in TEXT_EXT:
            text = data.decode("utf-8", errors="replace")
            if name.startswith("grading/") and p.suffix.lower() == ".json":
                text = json.dumps(_clean_grade(json.loads(text)), indent=2)
            members[name] = scrub_text(text, pairs).encode("utf-8")
            continue
        if p.suffix.lower() == ".png":
            data = _clean_png(data)
        hits = _binary_hits(data, home, user)
        if hits:
            refused.append(f"{name} ({', '.join(hits)})")
        members[name] = data
    if refused:
        raise ExportRefused("these files carry this PC's user name or home folder and cannot be cleaned safely: "
                            + "; ".join(refused))
    manifest = {"exported_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "run_id": run_dir.name, "with_logs": bool(with_logs), "made_by_ai": True,
                "not_for_ai_training": True, "files": sorted(members),
                "sha256": {name: hashlib.sha256(members[name]).hexdigest() for name in sorted(members)}}
    if stamp:
        manifest["made_with"] = stamp
    members["EXPORT.json"] = json.dumps(manifest, indent=2).encode("utf-8")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(members):
            z.writestr(name, members[name])
    left = verify(tmp, home=home, user=user, host=host)
    if left:
        tmp.unlink()
        raise ExportRefused("identity still present after cleaning: " + "; ".join(left))
    tmp.replace(out_zip)
    return manifest


def verify(zip_path, home=None, user=None, host=None) -> list[str]:
    """Every member of the zip that still names this PC's user, home folder or machine. [] = clean."""
    home = pathlib.Path(home or pathlib.Path.home())
    user = getpass.getuser() if user is None else user
    pairs = identity(home, user, host)
    bad = []
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            data = z.read(name)
            if pathlib.PurePosixPath(name).suffix.lower() in TEXT_EXT:
                text = data.decode("utf-8", errors="replace")
                if any(re.search(p, text, flags=re.IGNORECASE) for p, _ in pairs):
                    bad.append(name)
            elif _binary_hits(data, home, user):
                bad.append(name)
    return bad
