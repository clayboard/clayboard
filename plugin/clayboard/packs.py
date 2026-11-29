"""Exam packs. A pack is a folder: pack.json, one folder per part (exam.json + photos), and MANIFEST.sha256 written
by exam.freeze_exam. An OPEN pack ships its photos. A LINK pack ships only links and fingerprints: fetch() downloads
each photo into the user's data folder and checks its fingerprint before the photo is ever used.

pack.json: {"id", "title", "kind": "open" | "link", "licence", "subject",
            "contamination_words": [..],                      (optional: path words a builder must never touch)
            "control": {"part", "glb", "sha256", "basis"}}    (optional: a known-good model for calibration)
A link pack's exam.json also has "sources": {"<photo path>": {"url": "https://...", "licence": "..."}}.
"""
import hashlib
import json
import pathlib
import re
import shutil
import urllib.request

import exam as exam_mod
import paths

MAX_PHOTO_BYTES = 20 * 1024 * 1024
USER_AGENT = "clayboard-pack-fetch/0.1"
KINDS = ("open", "link")
_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class PackMissing(RuntimeError):
    pass


class PackBroken(RuntimeError):
    pass


def _check_id(pack_id: str) -> str:
    if not isinstance(pack_id, str) or not _ID.match(pack_id):
        raise PackMissing(f"bad pack name {pack_id!r} (lower-case letters, digits, '.', '_' and '-')")
    return pack_id


def _is_pack(d: pathlib.Path) -> bool:
    return (d / "pack.json").exists() and (d / "MANIFEST.sha256").exists()


def pack_dir(pack_id: str) -> pathlib.Path:
    """The user's copy first (a fetched link pack), then the shipped packs."""
    _check_id(pack_id)
    for base in (paths.USER_PACKS, paths.BUILTIN_PACKS):
        if _is_pack(base / pack_id):
            return base / pack_id
    raise PackMissing(f"no pack {pack_id!r} (have {[p['id'] for p in list_packs()]})")


def list_packs() -> list[dict]:
    seen, out = set(), []
    for base in (paths.USER_PACKS, paths.BUILTIN_PACKS):
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if _is_pack(d) and d.name not in seen:
                seen.add(d.name)
                out.append(load_pack(d.name))
    return out


def load_pack(pack_id: str) -> dict:
    d = pack_dir(pack_id)
    j = json.loads((d / "pack.json").read_text(encoding="utf-8"))
    if j.get("id") != d.name:
        raise PackBroken(f"{d}: pack.json id {j.get('id')!r} is not the folder name")
    if j.get("kind") not in KINDS:
        raise PackBroken(f"{d}: kind must be one of {KINDS}")
    for key in ("title", "licence"):
        if not j.get(key):
            raise PackBroken(f"{d}: pack.json needs {key!r}")
    j["dir"] = d
    return j


def contamination_words(part_dir) -> list[str]:
    """Extra forbidden path words for a part of this pack (run.py adds them to its own data-folder needles)."""
    f = pathlib.Path(part_dir).parent / "pack.json"
    if not f.exists():
        return []
    return [str(w).lower() for w in json.loads(f.read_text(encoding="utf-8")).get("contamination_words") or []]


def control(pack_id: str):
    """{"part", "glb": Path, "sha256", "basis"} of the pack's known-good model, fingerprint checked; None if the
    pack has no control."""
    pack = load_pack(pack_id)
    c = pack.get("control")
    if not c:
        return None
    glb = pack["dir"] / c["glb"]
    if not glb.exists() or hashlib.sha256(glb.read_bytes()).hexdigest() != c["sha256"]:
        raise PackBroken(f"{pack_id}: control model {c['glb']} is missing or changed")
    return {**c, "glb": glb}


def _part_jsons(d: pathlib.Path):
    return sorted(p for p in d.glob("*/exam.json"))


def missing_photos(pack_id: str) -> list[str]:
    """'<part>/<photo>' for every photo the pack lists that is not on disk (a link pack before fetch)."""
    d = pack_dir(pack_id)
    out = []
    for f in _part_jsons(d):
        j = json.loads(f.read_text(encoding="utf-8"))
        out += [f"{f.parent.name}/{rel}" for rel in j["builder_photos"] + j["heldout_photos"]
                if not (f.parent / rel).exists()]
    return out


def _download(url: str) -> bytes:
    if not url.startswith("https://"):
        raise PackBroken(f"photo link must be https: {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:                      # noqa: S310 - https only, checked
        data = r.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise PackBroken(f"photo larger than {MAX_PHOTO_BYTES // 1024 // 1024} MB: {url}")
    return data


def fetch(pack_id: str, opener=None, log=print) -> int:
    """Download a link pack's photos into the user's data folder, checking each fingerprint. A photo that does not
    match is never written. Returns how many photos were downloaded (0 = already complete). opener(url) -> bytes."""
    opener = opener or _download
    src = paths.BUILTIN_PACKS / _check_id(pack_id)
    dst = paths.USER_PACKS / pack_id
    if not _is_pack(src) and not _is_pack(dst):
        raise PackMissing(f"no pack {pack_id!r}")
    if _is_pack(src) and not _is_pack(dst):
        dst.mkdir(parents=True, exist_ok=True)
        for f in [src / "pack.json", src / "MANIFEST.sha256", *_part_jsons(src)]:
            (dst / f.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dst / f.relative_to(src))
    n = 0
    for f in _part_jsons(dst):
        j = json.loads(f.read_text(encoding="utf-8"))
        sources = j.get("sources") or {}
        for rel in j["builder_photos"] + j["heldout_photos"]:
            target = f.parent / rel
            want = j["hashes"][rel]
            if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == want:
                continue
            if rel not in sources:
                raise PackBroken(f"{pack_id}: {f.parent.name}/{rel} is missing and has no link")
            data = opener(sources[rel]["url"])
            if hashlib.sha256(data).hexdigest() != want:
                raise PackBroken(f"{pack_id}: {f.parent.name}/{rel} does not match its fingerprint "
                                 f"(the picture at the link has changed): {sources[rel]['url']}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            n += 1
            log(f"fetched {f.parent.name}/{rel}")
    exam_mod.load_exam(dst if _is_pack(dst) else src)       # the full freeze check, or ExamTampered
    return n
