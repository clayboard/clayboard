import pytest

import grade
import panel
import settings


@pytest.fixture
def gfile(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {})
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: True)   # never ask the real tool in a test
    return tmp_path / "grader.json"


def _which(*names):
    return lambda exe: f"/bin/{exe}" if exe in names else None


def _passed(g) -> dict:
    """A passed calibration made by this grader (the version a calibration run is stamped with)."""
    return {"passed": True, "grader_version": grade.grader_version(g, panel=grade.panel_for(g, None)[0])}


def test_available_reads_the_path():
    assert panel.available(_which("claude")) == {"claude-cli": True, "codex-cli": False}


def test_choose_prefers_two_vendors_then_one():
    p = panel.load_panels()
    label, members = panel.choose({"claude-cli": True, "codex-cli": True}, p)
    assert label == "reference" and [m["harness"] for m in members] == ["claude-cli", "codex-cli"]
    assert sum(m["calls"] for m in members) == 4
    label, members = panel.choose({"claude-cli": True, "codex-cli": False}, p)
    assert label == "one-vendor" and members == [
        {"id": "claude-grader", "harness": "claude-cli", "model": "claude-opus-5-5", "calls": 4}]
    with pytest.raises(panel.NoPanel, match="claude"):
        panel.choose({"claude-cli": False, "codex-cli": True}, p)


def test_users_choice_wins_and_is_checked():
    p = panel.load_panels()
    assert panel.choose({"claude-cli": True, "codex-cli": True}, p, want="one-vendor")[0] == "one-vendor"
    with pytest.raises(panel.NoPanel, match="needs"):
        panel.choose({"claude-cli": True, "codex-cli": False}, p, want="reference")
    with pytest.raises(panel.NoPanel, match="no panel"):
        panel.choose({"claude-cli": True, "codex-cli": True}, p, want="nope")


def test_ensure_grader_writes_a_grader_that_grade_py_accepts(gfile):
    g, changed = panel.ensure_grader(_which("claude"), gfile)
    assert changed and g["label"] == "one-vendor" and g["version"] == 1 and g["anchors"] == []
    assert grade.load_grader(gfile)["panel"] == g["panel"]            # its fingerprints match the shipped files
    assert grade.grader_version(g).startswith("v1-") and not panel.calibrated(g)
    assert panel.ensure_grader(_which("claude"), gfile) == (g, False)  # same setup: file untouched


def test_a_calibrated_panel_stays_until_something_real_changes(gfile, monkeypatch):
    g, _ = panel.ensure_grader(_which("claude"), gfile)
    g["calibration"] = _passed(g)
    g["anchors"] = [{"run": "calibration/x", "part": "control", "overall": 7}]
    panel.save_grader(g, gfile)
    kept, changed = panel.ensure_grader(_which("claude", "codex"), gfile)      # a second tool appearing changes nothing
    assert not changed and kept["label"] == "one-vendor" and panel.calibrated(kept)
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {"panel": "reference"})     # the user asks for it
    g2, changed = panel.ensure_grader(_which("claude", "codex"), gfile)
    assert changed and g2["label"] == "reference" and g2["version"] == 2
    assert g2["anchors"] == [] and not panel.calibrated(g2)                    # a new setup calibrates again


def test_a_panel_whose_tool_is_gone_is_refused_and_the_calibration_kept(gfile, monkeypatch):
    g, _ = panel.ensure_grader(_which("claude", "codex"), gfile)
    assert g["label"] == "reference"
    g["calibration"] = _passed(g)
    panel.save_grader(g, gfile)
    before = gfile.read_bytes()
    with pytest.raises(panel.NoPanel) as e:                    # a PATH change must not wipe a calibration
        panel.ensure_grader(_which("claude"), gfile)
    assert "Codex is not installed" in str(e.value) and "run: panel one-vendor" in str(e.value)
    assert "Codex is not installed" in e.value.problem and "one-vendor" in e.value.fix
    assert gfile.read_bytes() == before
    with pytest.raises(panel.NoPanel, match="Claude Code is not installed"):
        panel.ensure_grader(_which("codex"), gfile)
    assert gfile.read_bytes() == before
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {"panel": "one-vendor"})    # the user chose it
    g2, changed = panel.ensure_grader(_which("claude"), gfile)
    assert changed and g2["label"] == "one-vendor" and g2["version"] == 2 and not panel.calibrated(g2)


def test_plan_grader_writes_nothing(gfile):
    g, old = panel.plan_grader(_which("claude"), gfile)
    assert old is None and g["label"] == "one-vendor" and not gfile.exists()
    saved, _ = panel.ensure_grader(_which("claude"), gfile)
    g, old = panel.plan_grader(_which("claude"), gfile)
    assert g is old and g == saved
    saved["rubric_sha"] = "0" * 64
    panel.save_grader(saved, gfile)
    before = gfile.read_bytes()
    g, old = panel.plan_grader(_which("claude"), gfile)
    assert g is not old and g["version"] == 2 and gfile.read_bytes() == before


@pytest.mark.parametrize("text, why", [("{not json", "not readable"), ("[1, 2]", "not a JSON object"),
                                       ('{"label": "one-vendor"}', "missing")])
def test_a_damaged_grader_file_is_refused_never_overwritten(gfile, text, why):
    gfile.write_text(text, encoding="utf-8")
    for call in (panel.ensure_grader, panel.plan_grader):
        with pytest.raises(panel.GraderBroken) as e:
            call(_which("claude"), gfile)
        assert isinstance(e.value, panel.NoPanel) and str(gfile) in str(e.value) and why in str(e.value)
        assert "delete it" in e.value.fix and "calibrate" in e.value.fix
    assert gfile.read_text(encoding="utf-8") == text


def test_a_changed_rubric_starts_over(gfile, monkeypatch):
    g, _ = panel.ensure_grader(_which("claude"), gfile)
    g["rubric_sha"] = "0" * 64                                         # as if grade.md was edited since
    panel.save_grader(g, gfile)
    g2, changed = panel.ensure_grader(_which("claude"), gfile)
    assert changed and g2["version"] == 2 and g2["rubric_sha"] != "0" * 64


def test_swap_never_lets_a_model_judge_itself(gfile):
    g, _ = panel.ensure_grader(_which("claude"), gfile)
    members, swaps = grade.panel_for(g, "claude-opus-5-5")
    assert members[0]["model"] == "claude-fable-5-2" and swaps == {"claude-grader": "claude-fable-5-2"}


def test_first_pick_skips_a_second_judge_that_is_not_signed_in(gfile, monkeypatch):
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: False)
    g, _ = panel.ensure_grader(_which("claude", "codex"), gfile)
    assert g["label"] == "one-vendor"                   # installed but logged out: calibration would fail on it
    assert panel.not_ready(g, _which("claude", "codex")) == []


def test_a_lapsed_sign_in_keeps_the_panel_and_is_named(gfile, monkeypatch):
    g, _ = panel.ensure_grader(_which("claude", "codex"), gfile)
    assert g["label"] == "reference" and panel.not_ready(g, _which("claude", "codex")) == []
    g["calibration"] = _passed(g)
    panel.save_grader(g, gfile)
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: False)
    kept, changed = panel.ensure_grader(_which("claude", "codex"), gfile)
    assert not changed and kept["label"] == "reference" and panel.calibrated(kept)   # the calibration is not wiped
    [problem] = panel.not_ready(kept, _which("claude", "codex"))
    assert "Codex" in problem and "codex login" in problem
    assert panel.not_ready(kept, _which("codex"))[0] == "Claude Code is not installed"
    assert panel.not_ready({"label": "x"}, _which()) == []                      # a grader with no panel list


def test_codex_signed_in_asks_the_tool_and_any_failure_is_a_no(monkeypatch):
    import doctor
    seen = []
    monkeypatch.setattr(doctor, "check_codex_signin", lambda which=None: seen.append(1) or {"ok": True})
    assert panel.codex_signed_in(_which("codex")) is True and seen == [1]
    monkeypatch.setattr(doctor, "check_codex_signin", lambda which=None: None)             # not installed
    assert panel.codex_signed_in(_which()) is False


def test_calibrated_needs_a_pass_made_by_this_grader(gfile):
    g, _ = panel.ensure_grader(_which("claude"), gfile)
    assert panel.calibrated({**g, "calibration": _passed(g)})
    assert not panel.calibrated({**g, "calibration": {"passed": True}})                         # no version: hand-made
    assert not panel.calibrated({**g, "calibration": {**_passed(g), "grader_version": "v1-00000000"}})   # stale
    assert not panel.calibrated({**g, "version": 2, "calibration": _passed(g)})                # made by version 1
    assert not panel.calibrated({**g, "calibration": {**_passed(g), "passed": False}})
    assert not panel.calibrated({"label": "x", "calibration": {"passed": True, "grader_version": "v1-x"}})  # broken


def _fresh(label):
    p = panel.load_panels()
    return panel.fresh_grader(label, [dict(m) for m in p["panels"][label]["panel"]], p)


def test_usage_text_says_whose_sign_in_the_judge_calls_use():
    """Asked for by the owner, 2026-11-13: his Codex allowance was nearly used up, and nothing said that half of a
    calibration's judge calls would be Codex calls."""
    assert panel.usage_text(_fresh("one-vendor")) == "about 8 judge calls on your Claude subscription"
    assert panel.usage_text(_fresh("reference")) == ("about 8 judge calls: 4 on your Claude subscription, "
                                                     "4 on your Codex sign-in")
    assert not panel.uses_codex(_fresh("one-vendor")) and panel.uses_codex(_fresh("reference"))


def _stopped(cube, control, run="calibration/cal-1"):
    return {"run": run, "pack": "starter-v1", "passed": False, "unfinished": True,
            "cube": {"status": cube}, "control": {"status": control}}


def test_unfinished_is_a_stopped_calibration_whose_folder_is_still_here(tmp_path, monkeypatch):
    import paths
    monkeypatch.setattr(paths, "HOME", tmp_path)
    g = {**_fresh("one-vendor"), "calibration": _stopped("paused", None)}
    assert panel.unfinished(g) is None                                   # the folder is gone: nothing to resume
    (tmp_path / "calibration" / "cal-1").mkdir(parents=True)
    (tmp_path / "calibration" / "cal-1" / "run.json").write_text("{}", encoding="utf-8")
    assert panel.unfinished(g) == g["calibration"]
    assert panel.unfinished(None) is None and panel.unfinished(_fresh("one-vendor")) is None
    assert panel.unfinished({**g, "calibration": {"passed": True, "run": "calibration/cal-1"}}) is None
    assert panel.unfinished({**g, "calibration": {"unfinished": True}}) is None      # a record with no run named


@pytest.mark.parametrize("cube, control, why, fix, resume", [
    ("paused", None, "plain box: paused by a usage limit; real model: not reached yet",
     "When the usage limit resets: calibrate --resume cal-1", "cal-1"),
    ("graded", "exam photos missing", "real model: its exam photos are missing",
     "Fetch the photos (packs fetch starter-v1), then: calibrate --resume cal-1", "cal-1"),
    ("ungraded", "graded", "plain box: the judges gave too few usable answers",
     "Ask the judges again: calibrate --resume cal-1", "cal-1"),
    ("no renders", "graded", "plain box: its pictures are missing", "Start a new calibration: calibrate", None),
    ("judge unreachable", None, "plain box: the judges could not sign in or connect; real model: not reached yet",
     "Check the judges' sign-in and your internet connection, then: calibrate --resume cal-1", "cal-1"),
])
def test_unfinished_plan_says_why_and_the_one_step_that_finishes_it(cube, control, why, fix, resume):
    plan = panel.unfinished_plan(_stopped(cube, control))
    assert plan == {"why": why, "fix": fix, "resume": resume}


def test_unfinished_plan_quotes_what_the_judge_tool_said_about_its_sign_in():
    """`doctor` can read "signed in" while the calls are refused (seen live: a Cloudflare 403), so the tool's own
    words are the one thing that says what is wrong."""
    rec = _stopped("graded", "judge unreachable")
    rec["control"]["error"] = "claude-grader: Failed to authenticate. API Error: 403 Attention Required! | Cloudflare"
    plan = panel.unfinished_plan(rec)
    assert plan["why"] == ('real model: the judges could not sign in or connect ("claude-grader: Failed to '
                           'authenticate. API Error: 403 Attention Required! | Cloudflare")')
    assert plan["resume"] == "cal-1" and "sign-in" in plan["fix"]
    rec["control"]["error"] = "x" * 500 + "\nsecond line"
    assert len(panel.unfinished_plan(rec)["why"]) < 260 and "\n" not in panel.unfinished_plan(rec)["why"]
    rec["control"]["error"] = ["not", "text"]                              # a hand-edited record
    assert panel.unfinished_plan(rec)["why"] == "real model: the judges could not sign in or connect"
    plan = panel.unfinished_plan(_stopped("judge unreachable", None), setup_changed=True)
    assert plan["fix"] == "Finish it with the judges set now: calibrate --resume cal-1"


def test_unfinished_plan_quotes_the_last_error_behind_too_few_usable_answers():
    rec = _stopped("ungraded", "ungraded")
    rec["cube"]["error"] = "no result line; the tool said: error: unknown option '--restricted'"
    plan = panel.unfinished_plan(rec)
    assert plan["why"] == ("plain box: the judges gave too few usable answers (\"no result line; the tool said: "
                           "error: unknown option '--restricted'\"); real model: the judges gave too few usable "
                           "answers")
    assert plan["fix"] == "Ask the judges again: calibrate --resume cal-1"


def test_unfinished_plan_after_the_judges_changed_waits_for_no_limit():
    """New judges grade both stand-ins again, so the old judges' usage limit is not theirs to wait for. Missing
    photos are still missing."""
    plan = panel.unfinished_plan(_stopped("paused", None), setup_changed=True)
    assert plan["fix"] == "Finish it with the judges set now: calibrate --resume cal-1" and plan["resume"] == "cal-1"
    plan = panel.unfinished_plan(_stopped("graded", "exam photos missing"), setup_changed=True)
    assert plan["fix"].startswith("Fetch the photos (packs fetch starter-v1)")
    assert panel.unfinished_plan(_stopped("no renders", "graded"), setup_changed=True)["resume"] is None


def test_a_calibration_cut_short_can_be_finished():
    """Review finding: a calibration whose process ended while the judges were at work (PC shut down, job
    killed) left no record at all, so the next step read as a bare `calibrate`. calibrate.judge now writes this
    record before the first judge call."""
    plan = panel.unfinished_plan({**_stopped("graded", None), "interrupted": True})
    assert plan == {"why": "real model: not judged yet",
                    "fix": "It was cut short; finish it: calibrate --resume cal-1", "resume": "cal-1"}
    plan = panel.unfinished_plan({**_stopped("graded", "graded"), "interrupted": True})     # ended before the verdict
    assert plan["why"] == "its result was not written down" and plan["resume"] == "cal-1"
    plan = panel.unfinished_plan({**_stopped("no renders", None), "interrupted": True})
    assert plan["resume"] is None and plan["fix"] == "Start a new calibration: calibrate"


@pytest.mark.parametrize("cube, control", [("paused", None), (["x"], {"status": ["y"]}), (7, "graded"), (None, None)])
def test_a_badly_shaped_record_is_a_new_start_not_a_crash(cube, control, tmp_path, monkeypatch):
    """Review finding: `"cube": "paused"` (a word where an object belongs) crashed `panel` with a traceback and
    made doctor's Judges line a must-fix with the fix 'install Claude Code'."""
    import paths
    monkeypatch.setattr(paths, "HOME", tmp_path)
    rec = {"run": "calibration/cal-1", "unfinished": True, "passed": False, "cube": cube, "control": control}
    plan = panel.unfinished_plan(rec)
    assert plan["resume"] is None and plan["fix"] == "Start a new calibration: calibrate" and plan["why"]
    assert panel.unfinished({**_fresh("one-vendor"), "calibration": "soon"}) is None
    assert panel.unfinished({**_fresh("one-vendor"), "calibration": {"unfinished": True, "run": 7}}) is None


def test_finish_text_puts_at_most_before_the_whole_count():
    """Review finding: '... 4 on your Codex sign-in at most' read as if only the Codex half were capped."""
    plan = panel.unfinished_plan(_stopped("paused", None))
    assert panel.finish_text(_fresh("reference"), plan).endswith(
        "calibrate --resume cal-1 (at most about 8 judge calls: 4 on your Claude subscription, "
        "4 on your Codex sign-in)")
    new = panel.unfinished_plan(_stopped("no renders", None))
    assert panel.finish_text(_fresh("one-vendor"), new).endswith(
        "calibrate (about 8 judge calls on your Claude subscription)")


def _here(tmp_path, monkeypatch):
    import paths
    monkeypatch.setattr(paths, "HOME", tmp_path)
    monkeypatch.setattr(paths, "HEAVY_LOCK", tmp_path / "heavy.lock")
    (tmp_path / "calibration" / "cal-1").mkdir(parents=True)
    (tmp_path / "calibration" / "cal-1" / "run.json").write_text("{}", encoding="utf-8")


def test_standing_is_the_one_answer_to_where_the_judges_stand(tmp_path, monkeypatch):
    import joblimit
    import paths
    _here(tmp_path, monkeypatch)
    g = _fresh("one-vendor")
    assert panel.standing(g, None)["state"] == "new" and panel.standing(g, g)["state"] == "new"
    assert panel.standing({**g, "calibration": _passed(g)}, None)["state"] == "new"       # a file nobody wrote yet
    done = {**g, "calibration": _passed(g)}
    assert panel.standing(done, done)["state"] == "calibrated"
    changed = {**g, "version": 2}
    assert panel.standing(changed, done)["state"] == "changed"
    left = {**g, "calibration": _stopped("paused", None)}
    st = panel.standing(left, left)
    assert st["state"] == "unfinished" and st["resume"] == "cal-1" and "usage limit resets" in st["fix"]
    st = panel.standing(changed, left)                       # other judges now: no limit of the old ones to wait for
    assert st["state"] == "unfinished" and st["changed"] and "judges set now" in st["fix"]
    with joblimit.heavy_job(paths.HEAVY_LOCK, "calibrate cal-1"):
        st = panel.standing(left, left)
        assert st["state"] == "running" and st["since"]      # never "resume it" while it is still at work
        assert panel.standing(done, done)["state"] == "calibrated"
    with joblimit.heavy_job(paths.HEAVY_LOCK, "run r2"):     # another kind of job says nothing about the judges
        assert panel.standing(left, left)["state"] == "unfinished"
