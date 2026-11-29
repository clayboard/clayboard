import json
import types

import pytest

import doctor
import paths


def _run(code=0, out=""):
    return lambda cmd, **_kw: types.SimpleNamespace(returncode=code, stdout=out, stderr="")


def _which(*names):
    return lambda exe: f"C:/tools/{exe}.exe" if exe in names else None


def test_python_version():
    assert doctor.check_python((3, 12, 10))["ok"] and not doctor.check_python((3, 10, 4))["ok"]


def test_missing_parts_are_named_with_the_fix():
    def importer(name):
        if name in ("cv2", "scipy"):
            raise ModuleNotFoundError(name)
    c = doctor.check_parts(importer)
    assert not c["ok"] and "opencv-python" in c["detail"] and "scipy" in c["detail"] and "setup" in c["fix"]
    assert doctor.check_parts(lambda name: None)["ok"]


def test_blender_missing_wrong_version_and_right_version(tmp_path):
    assert "blender.org" in doctor.check_blender(None)["fix"]
    exe = tmp_path / "blender.exe"
    exe.write_text("")
    assert doctor.check_blender(exe, _run(0, "Blender 5.0.1\n\tbuild date: x"))["ok"]
    old = doctor.check_blender(exe, _run(0, "Blender 4.2.3 LTS"))
    assert not old["ok"] and "4.2" in old["detail"] and "5.0" in old["fix"]
    assert not doctor.check_blender(exe, _run(1, "crash"))["ok"]


def test_test_picture_reports_a_failed_render(tmp_path):
    png = tmp_path / "front.png"
    png.write_bytes(b"x" * 5000)
    assert doctor.check_render(lambda *a, **k: ({"ok": True}, [png]))["ok"]
    assert not doctor.check_render(lambda *a, **k: ({"ok": False, "reason": "no mesh"}, []))["ok"]

    def boom(*a, **k):
        raise RuntimeError("Blender render failed (exit 1)")
    assert "Blender render failed" in doctor.check_render(boom)["detail"]


def test_claude_signin_never_shows_who_and_refuses_an_api_key():
    status = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "email": "someone@example.org",
              "orgName": "someone's Organization"}
    c = doctor.check_claude_signin(_which("claude"), _run(0, json.dumps(status)))
    assert c["ok"] and "max" in c["detail"] and "someone" not in json.dumps(c)
    key = doctor.check_claude_signin(_which("claude"), _run(0, json.dumps({**status, "authMethod": "api_key"})))
    assert not key["ok"] and key["required"] and "billed" in key["fix"]
    out = doctor.check_claude_signin(_which("claude"), _run(0, json.dumps({"loggedIn": False})))
    assert not out["ok"] and "sign in" in out["fix"]
    odd = doctor.check_claude_signin(_which("claude"), _run(1, "unknown command"))
    assert not odd["ok"] and not odd["required"]                       # cannot check is not a failure
    assert not doctor.check_claude_signin(_which(), _run())["ok"]


def test_a_sign_in_whose_date_has_passed_is_flagged_but_blocks_nothing():
    """First test on a second PC: a sign-in that had run out months before still read "signed in, subscription".
    The date in the tool's own answer is the one thing that says so. Seen on a healthy PC: about a week ahead."""
    import datetime as dt
    now = dt.datetime(2026, 11, 13, 12, 0, tzinfo=dt.timezone.utc)
    status = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "email": "someone@example.org"}
    old = doctor.check_claude_signin(_which("claude"), _run(0, json.dumps({**status, "loginExpiresAt":
                                                                           "2026-05-02T12:00:00.238Z"})), now=now)
    assert not old["ok"] and not old["required"] and "2026-05-02" in old["detail"] and "/login" in old["fix"]
    assert "someone" not in json.dumps(old)
    for stamp in ("2026-11-20T12:00:00.238Z", "not a date", None, 5):
        c = doctor.check_claude_signin(_which("claude"), _run(0, json.dumps({**status, "loginExpiresAt": stamp})),
                                       now=now)
        assert c["ok"] and "max" in c["detail"], stamp


def test_options_line_names_the_option_and_how_to_update():
    def refuses(option, words):
        return lambda cmd, **_kw: types.SimpleNamespace(returncode=1 if option in cmd else 0, stdout="",
                                                        stderr=words if option in cmd else "")
    bad = doctor.check_cli_options("claude-cli", _which("claude"), refuses("--restricted",
                                                                          "error: unknown option '--restricted'"))
    assert not bad["ok"] and bad["required"] and "--restricted" in bad["detail"] and "claude update" in bad["fix"]
    assert bad["name"] == "Claude Code options"
    good = doctor.check_cli_options("claude-cli", _which("claude"), _run(0, "{}"))
    assert good["ok"] and good["fix"] == ""
    assert doctor.check_cli_options("claude-cli", _which(), _run()) is None        # the tool line says "not installed"
    codex = doctor.check_cli_options("codex-cli", _which("codex"),
                                     refuses("--ephemeral", "error: unexpected argument '--ephemeral' found"))
    assert not codex["ok"] and not codex["required"] and "panel one-vendor" in codex["fix"]
    assert doctor.check_cli_options("codex-cli", _which(), _run()) is None


def test_run_all_asks_each_tool_for_its_options_right_under_its_own_line(monkeypatch):
    """Review finding 2026-11-13: taking the two options lines out of run_all left every test green."""
    for name in ("check_python", "check_parts", "check_home", "check_disk", "check_memory", "check_no_paid_keys",
                 "check_blender", "check_claude_signin", "check_codex_signin", "check_pack", "check_judges"):
        monkeypatch.setattr(doctor, name, lambda *a, _n=name, **k: doctor._c(_n, True, ""))
    monkeypatch.setattr(doctor, "check_tool", lambda name, exe, required, **k: doctor._c(name, True, ""))
    asked = []

    def options(harness_name="claude-cli", **k):
        asked.append(harness_name)
        if harness_name == "codex-cli":
            return None                                          # not installed: nothing to say
        return doctor._c("Claude Code options", False, "does not know --restricted", "update Claude Code")
    monkeypatch.setattr(doctor, "check_cli_options", options)
    checks = doctor.run_all(quick=True)
    names = [c["name"] for c in checks]
    assert asked == ["claude-cli", "codex-cli"] and None not in checks
    assert names.index("Claude Code options") == names.index("Claude Code") + 1
    assert not doctor.all_required_ok(checks) and "1 thing(s) to fix" in doctor.render_text(checks)


def test_tools_required_and_optional():
    assert doctor.check_tool("Claude Code", "claude", True, _which("claude"), _run(0, "2.1.321 (Claude Code)"))["ok"]
    gone = doctor.check_tool("Codex", "codex", False, _which(), _run())
    assert not gone["ok"] and not gone["required"]
    assert doctor.check_codex_signin(_which(), _run()) is None
    assert doctor.check_codex_signin(_which("codex"), _run(0, "Logged in using ChatGPT"))["ok"]
    assert not doctor.check_codex_signin(_which("codex"), _run(1, "Error loading configuration"))["ok"]


def test_codex_signed_in_with_an_api_key_is_not_ok():
    c = doctor.check_codex_signin(_which("codex"), _run(0, "Logged in using an API key - sk-proj-***ABCD"))
    assert not c["ok"] and "API key" in c["detail"] and "bills" in c["detail"] and "sk-" not in json.dumps(c)
    assert "codex logout" in c["fix"] and "codex login" in c["fix"] and "ChatGPT" in c["fix"]
    assert not doctor.check_codex_signin(_which("codex"), _run(0, "Logged in using an api key"))["ok"]


def test_a_logged_out_codex_that_mentions_api_keys_is_not_called_signed_in():
    c = doctor.check_codex_signin(_which("codex"), _run(1, "Not logged in. Run codex login, or set an API key"))
    assert not c["ok"] and "signed in with" not in c["detail"] and "codex login" in c["fix"]
    assert "codex logout" not in c["fix"]


def test_sign_in_checks_see_what_a_judge_call_sees(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    seen = []

    def run(cmd, **kw):
        seen.append(kw.get("env"))
        return types.SimpleNamespace(returncode=0, stdout='{"loggedIn": true, "authMethod": "claude.ai"} Logged in',
                                     stderr="")
    doctor.check_claude_signin(_which("claude"), run)
    doctor.check_codex_signin(_which("codex"), run)
    assert len(seen) == 2
    for env in seen:
        assert env is not None and "OPENAI_API_KEY" not in env and "ANTHROPIC_API_KEY" not in env and "PATH" in env


def test_paid_key_memory_disk(monkeypatch, tmp_path):
    assert doctor.check_no_paid_keys({})["ok"]
    bad = doctor.check_no_paid_keys({"ANTHROPIC_API_KEY": "k"})
    assert not bad["ok"] and bad["required"] and "ANTHROPIC_API_KEY" in bad["detail"]
    assert doctor.check_memory(lambda: 8.0)["ok"] and not doctor.check_memory(lambda: 1.2)["ok"]
    monkeypatch.setattr(paths, "HOME", tmp_path / "home")
    assert doctor.check_home()["ok"] and (tmp_path / "home").is_dir()
    assert not doctor.check_disk(lambda p: types.SimpleNamespace(free=1 * 1024 ** 3))["ok"]


def test_a_memory_reading_that_fails_is_a_line_not_a_crash():
    def broken():
        raise OSError("no /proc/meminfo")
    c = doctor.check_memory(broken)
    assert not c["ok"] and "could not" in c["detail"] and c["fix"]


def test_shipped_pack_passes_and_text_is_plain():
    assert doctor.check_pack("starter-v1")["ok"]
    assert not doctor.check_pack("no-such-pack")["ok"]
    checks = [{"name": "A", "ok": True, "required": True, "detail": "fine", "fix": ""},
              {"name": "B", "ok": False, "required": True, "detail": "broken", "fix": "do this"},
              {"name": "C", "ok": False, "required": False, "detail": "not installed", "fix": "optional"}]
    text = doctor.render_text(checks)
    assert "[ok] A: fine" in text and "[!!] B: broken" in text and "fix: do this" in text and "[--] C" in text
    assert "1 thing(s) to fix" in text and not doctor.all_required_ok(checks)
    assert doctor.all_required_ok([checks[0], checks[2]]) and "Ready." in doctor.render_text([checks[0], checks[2]])


def _calibrated_grader():
    import grade
    import graderfix
    g = graderfix.grader()
    g["calibration"] = {"passed": True, "date": "d", "grader_version": grade.grader_version(g)}
    return g


def test_judges_line_names_a_panel_that_cannot_run(monkeypatch):
    import panel
    g = _calibrated_grader()
    monkeypatch.setattr(panel, "ensure_grader", lambda *a, **k: pytest.fail("doctor must not write grader.json"))
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: ["Codex is not signed in (run `codex login`)"])
    c = doctor.check_judges()
    assert not c["ok"] and not c["required"] and "cannot run" in c["detail"] and "codex login" in c["detail"]
    assert "one-vendor" in c["fix"]
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    assert doctor.check_judges()["ok"]


def test_judges_line_says_not_calibrated_or_setup_changed(monkeypatch):
    import panel
    g = _calibrated_grader()
    monkeypatch.setattr(panel, "ensure_grader", lambda *a, **k: pytest.fail("doctor must not write grader.json"))
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "plan_grader", lambda: ({**g, "calibration": None}, None))      # no grader file yet
    c = doctor.check_judges()
    assert not c["ok"] and "not calibrated yet" in c["detail"] and "calibrate" in c["fix"]
    monkeypatch.setattr(panel, "plan_grader", lambda: ({**g, "version": 2, "calibration": None}, g))
    c = doctor.check_judges()
    assert not c["ok"] and "setup changed" in c["detail"] and "calibrate" in c["fix"]


def test_judges_line_shows_a_refusal_with_its_fix(monkeypatch):
    import panel

    def broken():
        raise panel.GraderBroken("the judge setup file x/grader.json is damaged (it is not readable JSON)",
                                 "delete it and run calibrate again")
    monkeypatch.setattr(panel, "plan_grader", broken)
    c = doctor.check_judges()
    assert not c["ok"] and "damaged" in c["detail"] and "delete it" not in c["detail"] and "delete it" in c["fix"]


def test_judges_line_never_creates_a_grader_file(monkeypatch, tmp_path):
    import panel
    import settings
    monkeypatch.setattr(paths, "GRADER_JSON", tmp_path / "grader.json")
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {})
    monkeypatch.setattr(panel, "available", lambda which=None: {"claude-cli": True, "codex-cli": False})
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: False)
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    c = doctor.check_judges()
    assert not c["ok"] and "one-vendor" in c["detail"] and not (tmp_path / "grader.json").exists()


def test_judges_line_says_when_codex_would_be_used_and_how_to_judge_with_claude_alone(monkeypatch, tmp_path):
    import panel
    import settings
    monkeypatch.setattr(paths, "GRADER_JSON", tmp_path / "grader.json")
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {})
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: True)
    monkeypatch.setattr(panel, "available", lambda which=None: {"claude-cli": True, "codex-cli": True})
    c = doctor.check_judges()
    assert "reference" in c["detail"] and "4 on your Codex sign-in" in c["fix"] and "panel one-vendor" in c["fix"]
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {"panel": "one-vendor"})
    c = doctor.check_judges()
    assert "one-vendor" in c["detail"] and "Codex" not in c["fix"] and "panel one-vendor" not in c["fix"]


def test_judges_line_for_a_wrong_panel_setting_names_the_setting_not_an_install(monkeypatch, tmp_path):
    """Review finding: `"panel": "nope"` in settings.json came with the fix 'install Claude Code'."""
    import panel
    import settings
    monkeypatch.setattr(paths, "GRADER_JSON", tmp_path / "grader.json")
    monkeypatch.setattr(panel, "available", lambda which=None: {"claude-cli": True, "codex-cli": False})
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {"panel": "nope"})
    c = doctor.check_judges()
    assert not c["ok"] and "nope" in c["detail"] and "settings.json" in c["fix"] and "install Claude" not in c["fix"]
    monkeypatch.setattr(settings, "load", lambda home_dir=None: {"panel": "reference"})     # Codex is not installed
    c = doctor.check_judges()
    assert not c["ok"] and "reference" in c["detail"] and "panel one-vendor" in c["fix"]
    assert "install Claude" not in c["fix"]


def _paused(g, cube="paused", control=None):
    return {**g, "calibration": {"run": "calibration/cal-1", "pack": "starter-v1", "passed": False,
                                 "unfinished": True, "cube": {"status": cube}, "control": {"status": control}}}


def _keep_run(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "HOME", tmp_path)
    (tmp_path / "calibration" / "cal-1").mkdir(parents=True, exist_ok=True)
    (tmp_path / "calibration" / "cal-1" / "run.json").write_text("{}", encoding="utf-8")


def test_judges_line_names_resume_while_a_calibration_is_paused(monkeypatch, tmp_path):
    """Seen live 2026-11-13: with a calibration paused by a usage limit, the fix line said `run: calibrate`, which
    starts a new one (pictures made again, a part already graded thrown away)."""
    import panel
    _keep_run(monkeypatch, tmp_path)
    g = _paused(_calibrated_grader())
    monkeypatch.setattr(panel, "ensure_grader", lambda *a, **k: pytest.fail("doctor must not write grader.json"))
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    c = doctor.check_judges()
    assert not c["ok"] and not c["required"]
    assert "unfinished" in c["detail"] and "usage limit" in c["detail"] and "not calibrated yet" not in c["detail"]
    assert "calibrate --resume cal-1" in c["fix"] and "usage limit resets" in c["fix"]
    assert "4 on your Codex sign-in" in c["fix"] and "at most" in c["fix"] and "panel one-vendor" in c["fix"]


def test_judges_line_offers_resume_after_the_judges_were_changed_mid_pause(monkeypatch, tmp_path):
    """The live path of 2026-11-13: paused on the two-judge panel, `panel one-vendor`, then resume. The pictures
    are kept and both stand-ins are graded again; nothing waits for a limit that was the other judge's."""
    import panel
    _keep_run(monkeypatch, tmp_path)
    old = _paused(_calibrated_grader())
    new = {**old, "version": 2, "label": "one-vendor", "calibration": None,
           "panel": [{"id": "claude-grader", "harness": "claude-cli", "model": "claude-opus-5-5", "calls": 4}]}
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "plan_grader", lambda: (new, old))
    c = doctor.check_judges()
    assert not c["ok"] and "setup changed" in c["detail"] and "unfinished" in c["detail"]
    assert "calibrate --resume cal-1" in c["fix"] and "usage limit" not in c["fix"] and "Codex" not in c["fix"]


def test_judges_line_does_not_offer_to_resume_what_cannot_be_resumed(monkeypatch, tmp_path):
    import panel
    monkeypatch.setattr(paths, "HOME", tmp_path)                       # the calibration's folder is gone
    g = _paused(_calibrated_grader())
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    c = doctor.check_judges()
    assert "not calibrated yet" in c["detail"] and "--resume" not in c["fix"] and "run: calibrate (" in c["fix"]
    _keep_run(monkeypatch, tmp_path)
    g = _paused(_calibrated_grader(), cube="no renders", control="graded")     # its pictures are gone
    c = doctor.check_judges()
    assert "pictures are missing" in c["detail"] and "--resume" not in c["fix"] and "run: calibrate (" in c["fix"]


def test_judges_line_says_when_a_calibration_is_running_now(monkeypatch, tmp_path):
    """Review finding: `/clayboard:doctor` is how a person checks on a calibration running in the background, and
    while it ran the Judges line said 'not calibrated yet, run: calibrate'."""
    import joblimit
    import panel
    _keep_run(monkeypatch, tmp_path)
    monkeypatch.setattr(paths, "HEAVY_LOCK", tmp_path / "heavy.lock")
    g = {**_paused(_calibrated_grader()), "calibration": None}
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    with joblimit.heavy_job(paths.HEAVY_LOCK, "calibrate starter-v1"):
        c = doctor.check_judges()
    assert not c["ok"] and not c["required"] and "running now" in c["detail"]
    assert "calibrate" not in c["fix"] and "status" in c["fix"]
    assert "not calibrated yet" in doctor.check_judges()["detail"]          # it ended: the usual line again


def test_judges_line_survives_a_badly_shaped_calibration_record(monkeypatch, tmp_path):
    """Review finding: `"cube": "paused"` made the Judges line a must-fix with the fix 'install Claude Code'."""
    import panel
    _keep_run(monkeypatch, tmp_path)
    g = _paused(_calibrated_grader())
    g["calibration"]["cube"] = "paused"
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    c = doctor.check_judges()
    assert not c["ok"] and not c["required"] and "install" not in c["fix"] and "object has no" not in c["detail"]
    assert "run: calibrate (" in c["fix"]
