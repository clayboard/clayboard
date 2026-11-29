"""Build the starter exam pack (starter-v1): one script-made part, a bolt-on wheel spacer with studs, its eight
"product photos" and the model they were rendered from (the control). Everything is made here by our own scripts,
so the pack is CC0.

    py starter_pack.py <out_packs_dir>          -> <out_packs_dir>/starter-v1/

Steps (each a headless Blender run): blender/starter_make.py (model + exact sizes), blender/starter_photos.py
(8 photos + the two held-out cameras). Then pack.json and <part>/exam.json are written and exam.freeze_exam
hashes everything. The pack is built in a staging folder and moved into place only when complete; an existing
starter-v1 is never overwritten.
"""
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

import exam as exam_mod
import paths

PACK_ID = "starter-v1"
PART_ID = "wheel-spacer"
BLENDER_SCRIPTS = paths.TOOL_DIR / "blender"
MAKE_SCRIPT = BLENDER_SCRIPTS / "starter_make.py"
PHOTOS_SCRIPT = BLENDER_SCRIPTS / "starter_photos.py"
BUILDER_PHOTOS = [f"photos/{i:02d}.jpg" for i in range(1, 7)]
HELDOUT_PHOTOS = ["photos/07.jpg", "photos/08.jpg"]
TIMEOUT_S = 1800

PACK_JSON = {
    "id": PACK_ID,
    "title": "Starter pack: wheel spacer",
    "kind": "open",
    "licence": "CC0-1.0",
    "subject": "car parts",
    "made_by": "blender/starter_make.py + starter_photos.py (procedural; no third-party material)",
    "contamination_words": [],
}
EXAM_JSON = {
    "part_id": PART_ID,
    "part_type": "wheel spacer",
    "product": "Bolt-on wheel spacer with studs, 5x120, 25 mm (generic; as fitted on the car's left side: "
               "outboard face toward +Y)",
    "sizes_source": "exact: made by the pack's own script",
    "builder_photos": BUILDER_PHOTOS,
    "heldout_photos": HELDOUT_PHOTOS,
    "focus_note": "1: a stud tip (the studs stick out of the outboard face); 2: a counterbore pocket round a "
                  "wheel-bolt hole, outboard face; 3: the hub-centric lip ring on the outboard face.",
}


class BlenderMissing(RuntimeError):
    pass


def run_blender(blender, script, args, timeout_s=TIMEOUT_S):
    """Run one Blender script headless. The only place this module starts Blender (tests replace it)."""
    blender = pathlib.Path(blender)
    if not blender.exists():
        raise BlenderMissing(f"Blender not found at {blender}: install Blender, or set CLAYBOARD_BLENDER "
                             "(or \"blender\" in settings.json) to its program file")
    cmd = [str(blender), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--",
           *[str(a) for a in args]]
    p = subprocess.run(cmd, timeout=timeout_s, capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"{pathlib.Path(script).name} failed (exit {p.returncode}):\n"
                           f"{(p.stdout + p.stderr)[-2000:]}")
    return p.stdout


def _write_json(path: pathlib.Path, data) -> None:
    exam_mod._write_lf(path, json.dumps(data, indent=2) + "\n")


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(out_packs_dir, blender=None) -> pathlib.Path:
    """Make <out_packs_dir>/starter-v1 and return its path. Refuses when it already exists."""
    out_packs_dir = pathlib.Path(out_packs_dir)
    final = out_packs_dir / PACK_ID
    if final.exists():
        raise FileExistsError(f"{final} already exists; a pack is never rebuilt in place (delete it or use a new "
                              "version)")
    blender = blender or paths.BLENDER
    if blender is None:
        raise BlenderMissing("Blender not found: install Blender (blender.org), or set CLAYBOARD_BLENDER "
                             "(or \"blender\" in settings.json) to its program file")
    out_packs_dir.mkdir(parents=True, exist_ok=True)
    stage = pathlib.Path(tempfile.mkdtemp(prefix=f".{PACK_ID}-building-", dir=out_packs_dir))
    try:
        work = stage / "_work"
        part = stage / PART_ID
        control = stage / "control" / "control.glb"
        for d in (work, part, control.parent):
            d.mkdir(parents=True)
        sizes_file, cams_file = work / "sizes.json", work / "cameras.json"

        run_blender(blender, MAKE_SCRIPT, [control, sizes_file])
        made = json.loads(sizes_file.read_text(encoding="utf-8"))
        sizes = {k: float(made[k]) for k in ("x", "y", "z")}
        focus = made["focus_points_mm"]
        if len(focus) != 3:
            raise RuntimeError(f"starter_make.py gave {len(focus)} focus points, need 3")

        run_blender(blender, PHOTOS_SCRIPT, [control, part, cams_file])
        missing = [p for p in BUILDER_PHOTOS + HELDOUT_PHOTOS if not (part / p).is_file()]
        if missing:
            raise RuntimeError(f"starter_photos.py did not write {missing}")
        cameras = json.loads(cams_file.read_text(encoding="utf-8"))
        if sorted(cameras) != sorted(HELDOUT_PHOTOS):
            raise RuntimeError(f"starter_photos.py cameras are for {sorted(cameras)}, need {HELDOUT_PHOTOS}")

        _write_json(stage / "pack.json", {**PACK_JSON, "control": {
            "part": PART_ID, "glb": "control/control.glb", "sha256": _sha(control),
            "basis": "the script-made model the photos were rendered from"}})
        e = dict(EXAM_JSON)
        exam_json = {"part_id": e.pop("part_id"), "part_type": e.pop("part_type"), "product": e.pop("product"),
                     "sizes_mm": sizes, "sizes_source": e.pop("sizes_source"),
                     "builder_photos": e.pop("builder_photos"), "heldout_photos": e.pop("heldout_photos"),
                     "cameras": cameras, "focus_points_mm": focus, **e}
        _write_json(part / "exam.json", exam_json)
        shutil.rmtree(work)
        exam_mod.freeze_exam(stage)
        exam_mod.load_exam(stage)                       # the same check a run does
        stage.rename(final)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return final


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: py starter_pack.py <out_packs_dir>", file=sys.stderr)
        return 2
    try:
        out = build(argv[0])
    except (FileExistsError, BlenderMissing) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    print(f"made {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
