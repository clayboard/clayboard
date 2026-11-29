import json

import pytest

import calibrate
import grade
import panel
import paths
import settings
from test_new_modules import _make_pack


@pytest.fixture
def cal(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for attr, val in (("BUILTIN_PACKS", tmp_path / "builtin"), ("USER_PACKS", tmp_path / "user"), ("HOME", home),
                      ("CALIBRATION_DIR", home / "calibration"), ("GRADER_JSON", home / "grader.json"),
                      ("BLENDER", tmp_path / "blender.exe")):
        monkeypatch.setattr(paths, attr, val)
    (tmp_path / "builtin").mkdir()
    _make_pack(tmp_path / "builtin", control=True)
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {})
    monkeypatch.setattr(panel, "available", lambda which=None: {"claude-cli": True, "codex-cli": False})
    return tmp_path


def fake_box(out, sizes_mm):
    out.write_bytes(b"box %d" % sizes_mm["x"])
    return out


def fake_render(ok=True):
    def render_views(glb, out_dir, sizes_mm, focus_points_mm):
        out_dir.mkdir(parents=True, exist_ok=True)
        pngs = [out_dir / "front.png", out_dir / "rear.png"]
        for p in pngs:
            p.write_bytes(b"png")
        return {"ok": ok, "scale": 1.0, "axis_error": [0, 0, 0], "reason": "" if ok else "fit error 60%"}, pngs if ok else []
    return render_views


def _version():
    """The version grade_run stamps for a calibration run (no builder model) under the grader.json in place."""
    g = grade.load_grader()
    return grade.grader_version(g, panel=grade.panel_for(g, None)[0])


def skipping_grades(scores, graded):
    """Like the real grade_run: stamps the current version, skips parts already graded, grades the rest (a score of
    None pauses that part). Every part it really grades is appended to `graded`."""
    def grade_run(run_id, calibration=False):
        f = paths.CALIBRATION_DIR / run_id / "run.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["grader_version"] = _version()
        for pid, p in d["parts"].items():
            if (p.get("grade") or {}).get("status") == "graded":
                continue
            graded.append(pid)
            s = scores[pid]
            p["grade"] = ({"status": "graded", "overall": s, "spread": 0} if s is not None
                          else {"status": "paused", "overall": None})
        f.write_text(json.dumps(d), encoding="utf-8")
        return 0
    return grade_run


def fake_grades(cube, control, control_status="graded"):
    def grade_run(run_id, calibration=False):
        assert calibration
        assert json.loads(paths.GRADER_JSON.read_text(encoding="utf-8"))["anchors"] == []   # old anchors never judge it
        f = paths.CALIBRATION_DIR / run_id / "run.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["grader_version"] = _version()
        d["parts"]["cube"]["grade"] = {"status": "graded", "overall": cube, "spread": 0}
        d["parts"]["control"]["grade"] = {"status": control_status, "spread": 1,
                                          "overall": control if control_status == "graded" else None}
        f.write_text(json.dumps(d), encoding="utf-8")
        return 0
    return grade_run


def test_prepare_writes_a_two_part_calibration_run(cal):
    run_dir = calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    assert run_dir == paths.CALIBRATION_DIR / "cal-1"
    j = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert j["calibration"] is True and j["mode"] == "calibration" and j["model"] is None and j["contestant"] is None
    assert j["exam_version"] == "demo-v1" and set(j["parts"]) == {"cube", "control"}
    for name, p in j["parts"].items():
        assert p["status"] == "done" and p["exam_part"] == "flange" and not p["contaminated"] and not p["resume"]
        assert p["renders"] == [f"{name}/renders/front.png", f"{name}/renders/rear.png"]
    assert (run_dir / "control" / "part.glb").read_bytes() == b"glb-bytes"       # the pack's own control
    assert (run_dir / "cube" / "part.glb").read_bytes() == b"box 100"            # a box of the part's size


def test_prepare_refuses_without_a_control_or_on_a_bad_fit(cal):
    _make_pack(cal / "builtin", pack_id="bare-v1")
    with pytest.raises(calibrate.CalibrationRefused, match="no control"):
        calibrate.prepare("bare-v1", "cal-1", box=fake_box, renderer=fake_render())
    with pytest.raises(calibrate.CalibrationRefused, match="size check"):
        calibrate.prepare("demo-v1", "cal-2", box=fake_box, renderer=fake_render(ok=False))
    calibrate.prepare("demo-v1", "cal-3", box=fake_box, renderer=fake_render())
    with pytest.raises(calibrate.CalibrationRefused, match="already exists"):
        calibrate.prepare("demo-v1", "cal-3", box=fake_box, renderer=fake_render())


def test_a_clear_gap_passes_and_the_control_becomes_the_anchor(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    rec = calibrate.judge("cal-1", grade_run=fake_grades(cube=0.5, control=7.0))
    assert rec["passed"] and rec["gap"] == 6.5 and rec["run"] == "calibration/cal-1" and rec["pack"] == "demo-v1"
    g = json.loads(paths.GRADER_JSON.read_text(encoding="utf-8"))
    assert panel.calibrated(g) and g["calibration"]["cube"]["overall"] == 0.5
    assert g["anchors"] == [{"run": "calibration/cal-1", "part": "control", "overall": 7.0,
                             "grader_version": _version(), "basis": "this PC's calibration control"}]


def test_a_small_gap_fails_and_leaves_no_anchor(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    rec = calibrate.judge("cal-1", grade_run=fake_grades(cube=4.0, control=6.0))
    g = json.loads(paths.GRADER_JSON.read_text(encoding="utf-8"))
    assert not rec["passed"] and rec["gap"] == 2.0 and g["anchors"] == [] and not panel.calibrated(g)


def test_a_paused_judging_is_unfinished_not_failed(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    rec = calibrate.judge("cal-1", grade_run=fake_grades(cube=0, control=0, control_status="paused"))
    assert rec["unfinished"] and not rec["passed"] and "gap" not in rec
    rec = calibrate.judge("cal-1", grade_run=fake_grades(cube=0, control=7.0))          # the same run, judged again
    assert rec["passed"] and not rec.get("unfinished")


def test_judges_that_could_not_sign_in_leave_it_unfinished_with_their_own_words(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())

    def no_sign_in(run_id, calibration=False):
        f = paths.CALIBRATION_DIR / run_id / "run.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["grader_version"] = _version()
        d["parts"]["cube"]["grade"] = {"status": "judge unreachable", "overall": None, "valid_calls": 0,
                                       "error": "claude-grader: Failed to authenticate. API Error: 403"}
        f.write_text(json.dumps(d), encoding="utf-8")
        return 0
    rec = calibrate.judge("cal-1", grade_run=no_sign_in)
    assert rec["unfinished"] and not rec["passed"] and "gap" not in rec and "interrupted" not in rec
    assert rec["cube"]["status"] == "judge unreachable" and "403" in rec["cube"]["error"]
    stored = json.loads(paths.GRADER_JSON.read_text(encoding="utf-8"))
    plan = panel.unfinished_plan(panel.unfinished(stored))
    assert plan["resume"] == "cal-1" and "403" in plan["why"] and "real model: not reached yet" in plan["why"]
    rec = calibrate.judge("cal-1", grade_run=fake_grades(cube=0, control=7.0))          # sign-in works again
    assert rec["passed"] and "error" not in rec["cube"]


def test_the_record_keeps_an_error_only_for_a_stand_in_that_was_not_graded():
    said = "no result line; the tool said: error: unknown option '--restricted'"
    assert calibrate._brief({"status": "ungraded", "overall": None, "error": said})["error"] == said
    assert calibrate._brief({"status": "judge unreachable", "error": "x" * 900})["error"] == "x" * 300
    assert "error" not in calibrate._brief({"status": "graded", "overall": 7, "spread": 0, "error": "stale"})
    assert "error" not in calibrate._brief({"status": "ungraded", "overall": None})


def test_a_resume_after_the_judge_setup_changed_grades_both_again(cal, monkeypatch):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    graded = []
    rec = calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": None}, graded))
    assert rec["unfinished"] and graded == ["cube", "control"]
    monkeypatch.setattr(panel, "available", lambda which=None: {"claude-cli": True, "codex-cli": True})
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: True)
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {"panel": "reference"})    # a new judge setup
    graded.clear()
    rec = calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": 7.0}, graded))
    assert graded == ["cube", "control"]                 # the old judges' cube grade never counts
    assert rec["passed"] and rec["grader_version"] == _version() and rec["grader_version"].startswith("v2-")


def test_a_resume_with_the_same_setup_keeps_the_finished_part(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    graded = []
    calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": None}, graded))
    graded.clear()
    rec = calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": 7.0}, graded))
    assert graded == ["control"] and rec["passed"]       # a usage-limit pause wastes no calls


def test_a_judging_cut_short_leaves_a_record_that_can_be_resumed(cal):
    """Review finding: judge() cleared the calibration record before the first judge call, so a process that ended
    while the judges were at work (PC shut down, job killed) left nothing to resume: a part already graded was
    thrown away and the next step read as a bare `calibrate`."""
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    graded = []
    calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": None}, graded))   # paused once

    def killed(run_id, calibration=False):
        during = json.loads(paths.GRADER_JSON.read_text(encoding="utf-8"))
        assert during["anchors"] == [] and not panel.calibrated(during)
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        calibrate.judge("cal-1", grade_run=killed)
    g = grade.load_grader()
    left = panel.unfinished(g)
    assert left and left["interrupted"] and left["run"] == "calibration/cal-1" and left["cube"]["status"] == "graded"
    assert left["grader_version"] == _version() and not panel.calibrated(g)
    plan = panel.unfinished_plan(left)
    assert plan["resume"] == "cal-1" and plan["why"] == "real model: not judged yet"
    graded.clear()
    rec = calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": 7.0}, graded))
    assert graded == ["control"] and rec["passed"] and "interrupted" not in rec
    assert "interrupted" not in grade.load_grader()["calibration"]


def test_a_first_judging_cut_short_can_be_resumed_too(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    with pytest.raises(KeyboardInterrupt):
        calibrate.judge("cal-1", grade_run=_boom(KeyboardInterrupt()))
    plan = panel.unfinished_plan(panel.unfinished(grade.load_grader()))
    assert plan["resume"] == "cal-1" and "cut short" in plan["fix"]


def test_a_refused_judging_leaves_no_record_that_offers_to_resume_it(cal):
    """A run that cannot be judged (damaged, or the judge file is gone) must not keep being offered for resume:
    the refusal says to start a new one, and so must doctor afterwards."""
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    calibrate.judge("cal-1", grade_run=skipping_grades({"cube": 0.5, "control": None}, []))       # paused: resumable
    assert panel.unfinished(grade.load_grader())
    f = paths.CALIBRATION_DIR / "cal-1" / "run.json"
    f.write_text(json.dumps({"run_id": "cal-1"}), encoding="utf-8")                              # now damaged
    with pytest.raises(calibrate.CalibrationRefused, match="start a new"):
        calibrate.judge("cal-1", grade_run=fake_grades(0, 7))
    assert grade.load_grader()["calibration"] is None
    calibrate.prepare("demo-v1", "cal-2", box=fake_box, renderer=fake_render())
    with pytest.raises(calibrate.CalibrationRefused):
        calibrate.judge("cal-2", grade_run=_boom(grade.GraderChanged("grade.md changed (run calibrate again)")))
    assert grade.load_grader()["calibration"] is None


def test_new_run_id_never_reuses_a_folder(cal):
    first = calibrate.new_run_id("demo-v1")
    (paths.CALIBRATION_DIR / first).mkdir(parents=True)
    assert calibrate.new_run_id("demo-v1") == first + "-2"


def test_judge_needs_a_prepared_run(cal):
    with pytest.raises(calibrate.CalibrationRefused, match="no calibration run"):
        calibrate.judge("nope", grade_run=fake_grades(0, 7))


def test_a_blender_failure_making_the_box_is_a_refusal(cal, monkeypatch):
    import subprocess
    import types
    out = "\n".join(f"line {i}" for i in range(40))
    monkeypatch.setattr(calibrate.subprocess, "run",
                        lambda cmd, **kw: types.SimpleNamespace(returncode=1, stdout=out, stderr="Error: no GPU"))
    with pytest.raises(calibrate.CalibrationRefused, match="Blender could not make") as e:
        calibrate.make_box(cal / "box.glb", {"x": 1, "y": 2, "z": 3})
    assert "Error: no GPU" in str(e.value) and "line 39" in str(e.value) and "line 10" not in str(e.value)

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 300)
    monkeypatch.setattr(calibrate.subprocess, "run", slow)
    with pytest.raises(calibrate.CalibrationRefused, match="Blender"):
        calibrate.make_box(cal / "box.glb", {"x": 1, "y": 2, "z": 3})


def _boom(exc):
    def grade_run(run_id, calibration=False):
        raise exc
    return grade_run


@pytest.mark.parametrize("exc", [grade.GraderChanged("grade.md changed (run calibrate again)"),
                                 grade.NoGrader("no judge setup (run calibrate first)"), KeyError("parts")])
def test_judge_turns_grading_errors_into_a_refusal(cal, exc):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    with pytest.raises(calibrate.CalibrationRefused, match="calibrate"):
        calibrate.judge("cal-1", grade_run=_boom(exc))


def test_judge_refuses_when_no_panel_can_run(cal, monkeypatch):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    paths.GRADER_JSON.parent.mkdir(parents=True, exist_ok=True)
    paths.GRADER_JSON.write_text("{broken", encoding="utf-8")
    with pytest.raises(calibrate.CalibrationRefused, match="delete it"):
        calibrate.judge("cal-1", grade_run=fake_grades(0, 7))
    assert paths.GRADER_JSON.read_text(encoding="utf-8") == "{broken"


def test_judge_refuses_a_half_written_run(cal):
    calibrate.prepare("demo-v1", "cal-1", box=fake_box, renderer=fake_render())
    f = paths.CALIBRATION_DIR / "cal-1" / "run.json"
    f.write_text(json.dumps({"run_id": "cal-1"}), encoding="utf-8")
    with pytest.raises(calibrate.CalibrationRefused, match="cal-1"):
        calibrate.judge("cal-1", grade_run=fake_grades(0, 7))
