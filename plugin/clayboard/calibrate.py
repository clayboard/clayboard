"""Prove this PC's judges can tell a bad model from a good one before any score is trusted.

Two stand-ins for one exam part are rendered and graded blind by the panel: a plain box with the part's outer size
(it must score near 0) and the pack's control model (the known-good model). Pass rule: control overall - box overall
>= 4. The verdict is stored in grader.json, and on a pass the control becomes the anchor that every later grading
re-checks, so a judge that drifts is noticed. One round = two blind gradings (8 judge calls with the shipped panels).

prepare() renders and calls no AI. judge() calls the judges and may be run again on the same run after a usage limit.
"""
import datetime as dt
import json
import pathlib
import shutil
import subprocess

import exam as exam_mod
import grade
import packs
import panel
import paths
import render
import run as run_mod

MIN_GAP = 4.0
BOX_SCRIPT = paths.TOOL_DIR / "blender" / "make_box.py"


class CalibrationRefused(RuntimeError):
    pass


def make_box(out_glb, sizes_mm: dict, timeout_s: int = 300) -> pathlib.Path:
    """A box with exactly the part's outer size (blender/make_box.py)."""
    if paths.BLENDER is None:
        raise CalibrationRefused("Blender not found: run doctor")
    out_glb = pathlib.Path(out_glb)
    cmd = [str(paths.BLENDER), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(BOX_SCRIPT), "--",
           str(out_glb), str(sizes_mm["x"]), str(sizes_mm["y"]), str(sizes_mm["z"])]
    try:
        p = subprocess.run(cmd, timeout=timeout_s, capture_output=True, text=True, errors="replace")
    except subprocess.TimeoutExpired:
        raise CalibrationRefused(f"Blender could not make the plain box in {timeout_s // 60} minutes: run doctor, "
                                 "then calibrate again") from None
    if p.returncode != 0 or not out_glb.exists():
        tail = "\n".join(((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-6:])
        raise CalibrationRefused(f"Blender could not make the plain box (exit {p.returncode}): run doctor, then "
                                 f"calibrate again. Blender's last lines:\n{tail}")
    return out_glb


def new_run_id(pack_id: str) -> str:
    base = f"{dt.date.today():%Y-%m-%d}-calibration-{pack_id}"
    run_id, n = base, 1
    while (paths.CALIBRATION_DIR / run_id).exists():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _render_pair(run_dir: pathlib.Path, control: dict, exam: dict, box, renderer) -> dict:
    parts = {}
    for name in ("cube", "control"):
        d = run_dir / name
        d.mkdir(parents=True)
        glb = d / "part.glb"
        if name == "cube":
            box(glb, exam["sizes_mm"])
        else:
            shutil.copyfile(control["glb"], glb)
        report, pngs = renderer(glb, d / "renders", exam["sizes_mm"], exam["focus_points_mm"])
        if not report.get("ok"):
            raise CalibrationRefused(f"the {name} failed the size check: {report.get('reason')}")
        parts[name] = {**run_mod._empty_part(), "status": "done", "exam_part": control["part"], "alignment": report,
                       "renders": [pathlib.Path(p).relative_to(run_dir).as_posix() for p in pngs]}
    return parts


def prepare(pack_id: str, run_id: str, box=make_box, renderer=render.render_views) -> pathlib.Path:
    """Render the box and the control into CALIBRATION_DIR/<run_id> and write its run.json. A failure part way
    (bad fit, Blender error) removes the half-made folder, so the same run id can be prepared again."""
    control = packs.control(pack_id)
    if not control:
        raise CalibrationRefused(f"pack {pack_id} has no control model, so it cannot calibrate judges")
    exam = {e["part_id"]: e for e in exam_mod.load_exam(packs.pack_dir(pack_id))}[control["part"]]
    run_dir = paths.CALIBRATION_DIR / run_id
    if run_dir.exists():
        raise CalibrationRefused(f"{run_dir} already exists")
    try:
        parts = _render_pair(run_dir, control, exam, box, renderer)
    except BaseException:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    run_mod.write_run_json(run_dir, {
        "run_id": run_id, "contestant": None, "model": None, "mode": "calibration", "exam_version": pack_id,
        "context": "scratch", "grader_version": None, "started": now, "finished": now, "calibration": True,
        "parts": parts})
    return run_dir


def _brief(g: dict) -> dict:
    brief = {"status": g.get("status"), "overall": g.get("overall"), "spread": g.get("spread")}
    if g.get("status") in (grade.JUDGE_UNREACHABLE, "ungraded") and g.get("error"):
        brief["error"] = str(g["error"])[:300]          # the judge CLI's own words: the one clue to what is wrong
    return brief


def _forget_other_judges(run_dir: pathlib.Path, grader: dict) -> None:
    """A grade made under another judge setup never counts: clear every part's grade so both are graded again.
    grade_run stamps the run's grader_version before it writes any grade, so the stamp names who made them."""
    data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    members, _ = grade.panel_for(grader, data.get("model"))
    if data.get("grader_version") == grade.grader_version(grader, panel=members):
        return                                           # same judges: a part finished before a pause is kept
    for p in data["parts"].values():
        p["grade"] = None
    data["grader_version"] = None
    run_mod.write_run_json(run_dir, data)


def _where(run_dir: pathlib.Path) -> str:
    """How grader.json names a calibration run: its path under the data folder."""
    home, where = paths.HOME.resolve(), run_dir.resolve()
    return where.relative_to(home).as_posix() if home in where.parents else str(where)


def _record(run_dir: pathlib.Path) -> dict:
    """What grader.json keeps about a calibration run, read from the run's own file as far as it is graded."""
    data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    cube = data["parts"]["cube"].get("grade") or {}
    control = data["parts"]["control"].get("grade") or {}
    return {"run": _where(run_dir), "pack": data["exam_version"],
            "control_part": data["parts"]["control"].get("exam_part"), "date": f"{dt.date.today():%Y-%m-%d}",
            "grader_version": data.get("grader_version"), "cube": _brief(cube), "control": _brief(control),
            "pass_rule": f"control overall - cube overall >= {MIN_GAP:g}"}


def _forget_run(grader: dict, run_dir: pathlib.Path) -> None:
    """A run that cannot be judged must not stay on offer for `calibrate --resume`: its unfinished record goes.
    Another run's record, or a passed one, is not this refusal's to touch."""
    cal = grader.get("calibration")
    if isinstance(cal, dict) and cal.get("run") == _where(run_dir) and not cal.get("passed"):
        panel.save_grader({**grader, "calibration": None})


def judge(run_id: str, grade_run=None) -> dict:
    """Grade the prepared pair blind and store the verdict in grader.json. Returns the calibration record:
    {"passed", "gap"} when both were graded, {"passed": False, "unfinished": True} when a usage limit paused it."""
    grade_run = grade_run or grade.grade_run
    run_dir = paths.CALIBRATION_DIR / run_id
    if not (run_dir / "run.json").exists():
        raise CalibrationRefused(f"no calibration run {run_id}")
    try:
        grader, _ = panel.ensure_grader()
    except panel.NoPanel as e:
        raise CalibrationRefused(str(e)) from e
    try:
        _forget_other_judges(run_dir, grader)
        # This run replaces whatever stood before. Its record goes in BEFORE the first judge call, marked
        # interrupted: if this process ends while the judges are at work (PC switched off, job killed), that
        # is what doctor and `calibrate --resume` find, and a stand-in already graded is kept. A normal end
        # overwrites it below.
        begun = _record(run_dir)
        begun.update(passed=False, unfinished=True, interrupted=True,
                     grader_version=grade.grader_version(grader, panel=grade.panel_for(grader, None)[0]))
        grader = {**grader, "calibration": begun, "anchors": []}
        panel.save_grader(grader)
        grade_run(run_id, calibration=True)
        record = _record(run_dir)
    except (grade.GraderChanged, grade.NoGrader) as e:
        _forget_run(grader, run_dir)
        raise CalibrationRefused(str(e)) from e
    except (KeyError, ValueError) as e:                  # ValueError: run.json is not readable JSON
        _forget_run(grader, run_dir)
        raise CalibrationRefused(f"the calibration run {run_id} is damaged ({type(e).__name__}: {e}): start a new "
                                 "one with calibrate (without --resume)") from e
    cube, control = record["cube"], record["control"]
    if cube.get("status") != "graded" or control.get("status") != "graded":
        record.update(passed=False, unfinished=True)
    else:
        record["gap"] = control["overall"] - cube["overall"]
        record["passed"] = record["gap"] >= MIN_GAP
    grader["calibration"] = record
    if record["passed"]:
        grader["anchors"] = [{"run": record["run"], "part": "control", "overall": control["overall"],
                              "grader_version": record["grader_version"],
                              "basis": "this PC's calibration control"}]
    panel.save_grader(grader)
    return record


def calibrate(pack_id: str = "starter-v1", resume: str | None = None, log=print) -> dict:
    """The whole thing: prepare (unless resuming a paused one), then judge."""
    run_id = resume or new_run_id(pack_id)
    if not resume:
        log(f"[{run_id}] rendering the box and the control model")
        prepare(pack_id, run_id)
    log(f"[{run_id}] the judges are grading both, blind")
    return judge(run_id)
