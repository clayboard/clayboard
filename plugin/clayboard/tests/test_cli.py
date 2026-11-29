import json
import subprocess
import sys
import zipfile

import pytest

import cli
import joblimit
import paths
import settings

BUDGET = {"runs_per_week": 3, "part_max_turns": 60, "part_max_minutes": 45}


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    for attr, val in (("HOME", h), ("RUNS_DIR", h / "runs"), ("JOBS_ROOT", h / "jobs"), ("LOGS_DIR", h / "logs"),
                      ("EXPORTS_DIR", h / "exports"), ("HEAVY_LOCK", h / "heavy.lock"), ("SCOREBOARD_DIR", h),
                      ("GRADER_JSON", h / "grader.json"), ("CALIBRATION_DIR", h / "calibration")):
        monkeypatch.setattr(paths, attr, val)
    monkeypatch.setattr(joblimit, "free_ram_gb", lambda: 16.0)
    for k in settings.PAID_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(cli.envsetup, "reexec_argv", lambda argv, home=None: None)
    import panel
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: False)   # never ask the real tool in a test
    return h


def _fake_preflight(monkeypatch, n_parts=1):
    import run
    monkeypatch.setattr(run, "preflight", lambda c, m, p, k: (
        {"id": c, "model": c}, dict(BUDGET), [{"part_id": f"p{i}"} for i in range(n_parts)]))


def test_a_claude_code_that_does_not_know_an_option_refuses_every_job_before_it_starts(home, monkeypatch, capsys):
    """First test on a second PC: the judges were started 24 times with an option that Claude Code did not know."""
    import types

    import cliprobe
    monkeypatch.setattr(cliprobe, "RUN", lambda cmd, **kw: types.SimpleNamespace(
        returncode=1, stdout="", stderr="error: unknown option '--restricted'"))
    monkeypatch.setattr(cliprobe.shutil, "which", lambda exe: f"C:/tools/{exe}.exe")
    for argv in (["run"], ["grade", "r1"], ["calibrate"]):
        assert cli.main(argv) == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and "--restricted" in err and "claude update" in err
    assert not (home / "heavy.lock").exists() and not (home / "runs").exists()


def test_an_api_key_refuses_every_job(home, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    for argv in (["run"], ["grade", "r1"], ["calibrate"]):
        assert cli.main(argv) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_the_background_copy_still_refuses_an_api_key(home, monkeypatch, capsys):
    import grade
    import run
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "k")
    monkeypatch.setattr(run, "start_run", lambda *a, **k: pytest.fail("must not build"))
    monkeypatch.setattr(run, "resume_run", lambda *a, **k: pytest.fail("must not build"))
    monkeypatch.setattr(grade, "main", lambda *a, **k: pytest.fail("must not grade"))
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    for argv in (["run", "--run-id", "r-1", "--foreground"], ["run", "--resume", "r1", "--foreground"],
                 ["grade", "r1", "--foreground"], ["calibrate", "--foreground"]):
        assert cli.main(argv) == 2
        assert "ANTHROPIC_AUTH_TOKEN" in capsys.readouterr().err


def test_detach_checks_first_then_starts_a_background_copy(home, monkeypatch, capsys):
    _fake_preflight(monkeypatch)
    seen = {}
    monkeypatch.setattr(cli, "spawn_detached", lambda argv, log: seen.update(argv=argv, log=log) or 4242)
    assert cli.main(["run", "--pack", "v1", "--detach"]) == 0
    out = capsys.readouterr().out
    run_id = seen["argv"][seen["argv"].index("--run-id") + 1]
    assert seen["argv"][:3] == ["run", "--pack", "v1"] and "--detach" not in seen["argv"]
    assert run_id.endswith("claude-fable-5-2-cold") and seen["log"].parent == paths.LOGS_DIR
    assert "60 turns" in out and "45 minutes" in out and "background" in out and run_id in out


def test_low_memory_and_a_busy_lock_are_refusals(home, monkeypatch, capsys):
    _fake_preflight(monkeypatch)
    monkeypatch.setattr(joblimit, "free_ram_gb", lambda: 1.0)
    assert cli.main(["run", "--detach"]) == 2 and "memory" in capsys.readouterr().err
    monkeypatch.setattr(joblimit, "free_ram_gb", lambda: 16.0)
    with joblimit.heavy_job(paths.HEAVY_LOCK, "run somebody-else"):
        assert cli.main(["run", "--detach"]) == 2
    assert "somebody-else" in capsys.readouterr().err


def test_foreground_run_holds_the_lock_while_it_builds(home, monkeypatch):
    import run
    _fake_preflight(monkeypatch)

    def start_run(contestant, mode, parts, pack, run_id=None):
        with pytest.raises(joblimit.Busy):
            with joblimit.heavy_job(paths.HEAVY_LOCK, "intruder"):
                pass
        assert (contestant, mode, parts, pack, run_id) == ("claude-fable-5-2", "cold", "all", "v1", "r-7")
        return 0
    monkeypatch.setattr(run, "start_run", start_run)
    assert cli.main(["run", "--pack", "v1", "--run-id", "r-7", "--foreground"]) == 0
    with joblimit.heavy_job(paths.HEAVY_LOCK, "after"):          # released afterwards
        pass


def test_spawn_detached_outlives_the_shell_and_shows_no_window(home):
    seen = {}

    class FakePopen:
        pid = 99

        def __init__(self, cmd, **kw):
            seen.update(cmd=cmd, **kw)
    assert cli.spawn_detached(["grade", "r1"], paths.LOGS_DIR / "grade-r1.log", popen=FakePopen) == 99
    assert seen["cmd"] == [sys.executable, str(cli.HERE / "cli.py"), "grade", "r1", "--foreground"]
    assert seen["stdin"] == subprocess.DEVNULL and seen["stderr"] == subprocess.STDOUT
    assert seen["env"]["PYTHONUNBUFFERED"] == "1" and (paths.LOGS_DIR / "grade-r1.log").exists()
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8"          # a non-ASCII path or judge text never crashes the log
    if sys.platform == "win32":
        assert seen["creationflags"] == subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP


def test_grade_needs_a_run_and_calibrated_judges(home, monkeypatch, capsys):
    assert cli.main(["grade", "nope"]) == 2 and "no run" in capsys.readouterr().err
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    import panel
    g = {"label": "one-vendor", "calibration": None}
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    assert cli.main(["grade", "r1"]) == 2 and "calibrate" in capsys.readouterr().err


def test_status_says_what_runs_and_lists_runs(home, capsys):
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text(json.dumps({
        "run_id": "r1", "overall": 6.5, "parts": {"wheel-spacer": {"status": "done", "grade": {"overall": 6.5}}}}),
        encoding="utf-8")
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Nothing is running" in out and "r1" in out and "wheel-spacer done 6.5" in out
    (paths.LOGS_DIR).mkdir(parents=True)
    (paths.LOGS_DIR / "run-r2.log").write_text("[r2] wheel-spacer: building\n", encoding="utf-8")
    with joblimit.heavy_job(paths.HEAVY_LOCK, "run r2"):
        cli.main(["status"])
    out = capsys.readouterr().out
    assert "Running now: run r2" in out and "wheel-spacer: building" in out


def test_export_writes_a_zip_and_uploads_nothing(home, tmp_path, monkeypatch, capsys):
    from test_new_modules import _make_run
    run_dir, job = _make_run(tmp_path)
    monkeypatch.setattr(paths, "RUNS_DIR", run_dir.parent)
    monkeypatch.setattr(paths, "JOBS_ROOT", job.parent)
    assert cli.main(["export", run_dir.name]) == 0
    out = capsys.readouterr().out
    z = paths.EXPORTS_DIR / f"{run_dir.name}.zip"
    assert z.exists() and "Nothing was uploaded" in out and str(z) in out
    assert "EXPORT.json" in zipfile.ZipFile(z).namelist()
    assert cli.main(["export", "no-such-run"]) == 2


def test_board_open_hands_the_page_to_the_browser(home, monkeypatch, capsys):
    """Seen on the first live run: the slash command opened the page with `explorer.exe`, which reports an error
    code even when the page opens. The command now opens the page itself."""
    seen = []
    monkeypatch.setattr(cli, "open_page", lambda p: seen.append(p) or True)
    assert cli.main(["board", "--open"]) == 0
    out = capsys.readouterr().out
    page = paths.SCOREBOARD_DIR / "scoreboard.html"
    assert seen == [page] and page.exists()
    assert f"Scoreboard: {page}" in out and "Opened" in out


def test_board_alone_opens_nothing(home, monkeypatch, capsys):
    monkeypatch.setattr(cli, "open_page", lambda p: 1 / 0)
    assert cli.main(["board"]) == 0
    out = capsys.readouterr().out
    assert "Scoreboard:" in out and "Opened" not in out


def test_board_says_so_when_the_page_cannot_be_opened(home, monkeypatch, capsys):
    monkeypatch.setattr(cli, "open_page", lambda p: False)
    assert cli.main(["board", "--open"]) == 0
    out = capsys.readouterr().out
    assert "Opened" not in out and "open that file yourself" in out


def test_open_page_never_raises(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("no program for .html")
    monkeypatch.setattr(cli.os, "startfile", boom, raising=False)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", boom)
    assert cli.open_page(tmp_path / "scoreboard.html") is False


def test_missing_python_parts_point_to_setup(home, monkeypatch, capsys):
    def boom(a):
        raise ModuleNotFoundError("No module named 'numpy'")
    monkeypatch.setattr(cli, "cmd_board", boom)
    assert cli.main(["board"]) == 3 and "setup" in capsys.readouterr().err


def test_commands_run_again_on_the_runners_own_python(home, monkeypatch):
    monkeypatch.setattr(cli.envsetup, "reexec_argv", lambda argv, home=None: ["venv-python", "cli.py", *argv])
    seen = {}

    def call(cmd, env=None):
        seen.update(env=env)
        return 7 if cmd == ["venv-python", "cli.py", "status"] else 1
    monkeypatch.setattr(cli.subprocess, "call", call)
    assert cli.main(["status"]) == 7
    assert seen["env"][cli.envsetup.REEXEC_FLAG] == "1"                   # the copy never re-runs itself


def test_a_broken_environment_python_falls_back_to_this_python(home, monkeypatch, capsys):
    monkeypatch.setattr(cli.envsetup, "reexec_argv", lambda argv, home=None: ["venv-python", "cli.py", *argv])

    def call(cmd, env=None):
        raise OSError("not a valid application")
    monkeypatch.setattr(cli.subprocess, "call", call)
    assert cli.main(["status"]) == 0
    out = capsys.readouterr()
    assert "Nothing is running" in out.out
    assert "broken" in out.err and "setup" in out.err and len(out.err.strip().splitlines()) == 1


def test_packs_list_shows_the_shipped_pack(home, capsys):
    assert cli.main(["packs"]) == 0 and "starter-v1" in capsys.readouterr().out


def test_run_check_prints_the_usage_note_and_starts_nothing(home, monkeypatch, capsys):
    import run
    _fake_preflight(monkeypatch, n_parts=2)
    monkeypatch.setattr(run, "start_run", lambda *a, **k: pytest.fail("--check must not start a run"))
    monkeypatch.setattr(cli, "spawn_detached", lambda *a, **k: pytest.fail("--check must not start a job"))
    assert cli.main(["run", "--check"]) == 0
    out = capsys.readouterr().out
    assert "2 parts" in out and "60 turns" in out and "Nothing was started" in out
    assert not (home / "runs").exists() or not any((home / "runs").iterdir())


def test_run_check_still_refuses_what_a_run_would_refuse(home, monkeypatch, capsys):
    import run

    def refuse(c, m, p, k):
        raise run.RunRefused("no pack nope")
    monkeypatch.setattr(run, "preflight", refuse)
    assert cli.main(["run", "--check", "--pack", "nope"]) == 2
    assert "no pack nope" in capsys.readouterr().err


def test_run_check_with_resume_is_refused(home, capsys):
    assert cli.main(["run", "--check", "--resume", "r1"]) == 2
    assert "--check" in capsys.readouterr().err


def test_jobs_refuse_a_judge_panel_that_cannot_run(home, monkeypatch, capsys):
    import calibrate
    import panel
    g = {"label": "reference", "panel": [{"harness": "claude-cli"}, {"harness": "codex-cli"}],
         "calibration": {"passed": True}}
    monkeypatch.setattr(panel, "plan_grader", lambda: (g, g))
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: ["Codex is not signed in (run `codex login`)"])
    monkeypatch.setattr(calibrate, "calibrate", lambda *a, **k: pytest.fail("must not start"))
    monkeypatch.setattr(cli, "spawn_detached", lambda *a, **k: pytest.fail("must not start"))
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    for argv in (["grade", "r1"], ["calibrate"], ["calibrate", "--detach"]):
        assert cli.main(argv) == 2
        err = capsys.readouterr().err
        assert "codex login" in err and "one-vendor" in err


def test_no_judge_at_all_is_a_refusal_not_a_crash(home, monkeypatch, capsys):
    import panel

    def none():
        raise panel.NoPanel("no judge can run on this PC")
    monkeypatch.setattr(panel, "plan_grader", none)
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    for argv in (["grade", "r1"], ["calibrate"]):
        assert cli.main(argv) == 2 and "no judge can run" in capsys.readouterr().err


def test_status_and_checks_never_take_the_lock(home, monkeypatch, capsys):
    """A --detach child starting at the same moment must never find the lock held by a status or a check."""
    _fake_preflight(monkeypatch)
    monkeypatch.setattr(joblimit, "heavy_job", lambda *a, **k: pytest.fail("a probe, never the lock"))
    monkeypatch.setattr(cli, "spawn_detached", lambda argv, log: 1)
    assert cli.main(["status"]) == 0 and "Nothing is running" in capsys.readouterr().out
    assert cli.main(["run", "--detach"]) == 0
    assert not paths.HEAVY_LOCK.exists()


def test_the_background_copy_waits_a_moment_for_the_lock(home, monkeypatch):
    import run
    seen = {}
    real = joblimit.heavy_job

    def heavy_job(lock, label, **kw):
        seen.update(kw)
        return real(lock, label, **kw)
    monkeypatch.setattr(joblimit, "heavy_job", heavy_job)
    monkeypatch.setattr(run, "start_run", lambda *a, **k: 0)
    assert cli.main(["run", "--run-id", "r-1", "--foreground"]) == 0
    assert 1 <= seen["wait_s"] <= 3
    seen.clear()
    assert cli.main(["run"]) == 0 and not seen.get("wait_s")         # a person waiting at the prompt: no wait


def _unfinished(cube, control):
    return {"run": "calibration/cal-1", "pack": "starter-v1", "passed": False, "unfinished": True,
            "cube": {"status": cube, "overall": None}, "control": {"status": control, "overall": None}}


@pytest.mark.parametrize("cube, control, says, resume", [
    ("paused", "paused", "usage limit", True),
    ("graded", "exam photos missing", "packs fetch starter-v1", True),
    ("ungraded", "graded", "usable", True),
    ("no renders", "graded", "pictures", False),
    (None, "graded", "not graded", False),
])
def test_an_unfinished_calibration_says_why(home, monkeypatch, capsys, cube, control, says, resume):
    import calibrate
    monkeypatch.setattr(calibrate, "calibrate", lambda *a, **k: _unfinished(cube, control))
    assert cli.main(["calibrate", "--foreground"]) == 1
    out = capsys.readouterr().out
    assert says in out
    assert ("calibrate --resume cal-1" in out) == resume
    assert ("usage limit" in out) == (cube == "paused" or control == "paused")
    if not resume:
        assert "calibrate" in out.splitlines()[-1]                    # the fix: start a new one


def test_a_pause_on_the_first_part_still_offers_resume(home, monkeypatch, capsys):
    """Seen live 2026-11-13: the box paused on a usage limit, so the real model was never reached (no status).
    The advice was "start a new calibration", which throws the run away; resuming finishes it."""
    import calibrate
    monkeypatch.setattr(calibrate, "calibrate", lambda *a, **k: _unfinished("paused", None))
    assert cli.main(["calibrate", "--foreground"]) == 1
    out = capsys.readouterr().out
    assert "calibrate --resume cal-1" in out and "usage limit" in out and "not reached" in out
    assert "Start a new calibration" not in out


def _two_tools(monkeypatch):
    import panel
    monkeypatch.setattr(panel, "available", lambda which=None: {"claude-cli": True, "codex-cli": True})
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: True)
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: [])
    monkeypatch.setattr(settings, "home", lambda: paths.HOME)
    return panel


def test_panel_shows_the_judges_and_whose_sign_in_they_use(home, monkeypatch, capsys):
    _two_tools(monkeypatch)
    assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "reference" in out and "4 on your Codex sign-in" in out and "panel one-vendor" in out
    assert not paths.GRADER_JSON.exists() and not (paths.HOME / "settings.json").exists()      # it only reads


def test_panel_one_vendor_is_claude_alone_from_then_on(home, monkeypatch, capsys):
    """One step instead of editing settings.json by hand; every other setting in the file is kept."""
    panel = _two_tools(monkeypatch)
    settings.save({"runs_per_week": 5}, paths.HOME)
    assert cli.main(["panel", "one-vendor"]) == 0
    out = capsys.readouterr().out
    assert settings.load(paths.HOME) == {"runs_per_week": 5, "panel": "one-vendor"}
    assert "one-vendor" in out and "Codex" not in out and "calibrate" in out
    assert panel.plan_grader()[0]["label"] == "one-vendor"
    assert not paths.GRADER_JSON.exists()                    # the judge file changes when a job runs, not here


def test_panel_refuses_a_name_it_does_not_have_and_a_panel_that_cannot_run(home, monkeypatch, capsys):
    panel = _two_tools(monkeypatch)
    assert cli.main(["panel", "nope"]) == 2
    assert "one-vendor" in capsys.readouterr().err and not (paths.HOME / "settings.json").exists()
    # review finding: a Codex that is installed but signed out was accepted, and calibrate refused afterwards
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: (
        ["Codex is not signed in (run `codex login`)"] if panel.uses_codex(grader) else []))
    assert cli.main(["panel", "reference"]) == 2
    assert "codex login" in capsys.readouterr().err and not (paths.HOME / "settings.json").exists()
    assert cli.main(["panel", "one-vendor"]) == 0            # Claude alone stays a choice


def test_a_codex_that_does_not_know_an_option_refuses_a_job_whose_panel_uses_it(home, monkeypatch, capsys):
    """Review finding 2026-11-13: nothing held this pre-check in place (the test setup's stand-in always agrees)."""
    import types

    import cliprobe
    _two_tools(monkeypatch)
    monkeypatch.setattr(cli, "_job", lambda a, label, argv, work: pytest.fail("the job must not start"))
    monkeypatch.setattr(cliprobe.shutil, "which", lambda exe: f"C:/tools/{exe}.exe")
    monkeypatch.setattr(cliprobe, "RUN", lambda cmd, **kw: types.SimpleNamespace(
        returncode=2 if "exec" in cmd else 0, stdout="",
        stderr="error: unexpected argument '--ephemeral' found" if "exec" in cmd else ""))
    assert cli.main(["calibrate"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "--ephemeral" in err and "Codex" in err and "panel one-vendor" in err
    assert cli.main(["panel", "one-vendor"]) == 0            # the way out it names
    capsys.readouterr()
    monkeypatch.setattr(cli, "_job", lambda a, label, argv, work: 0)
    assert cli.main(["calibrate"]) == 0                      # Claude alone: Codex is not asked any more


def test_calibrate_says_whose_sign_in_its_judge_calls_use(home, monkeypatch, capsys):
    _two_tools(monkeypatch)
    monkeypatch.setattr(cli, "_job", lambda a, label, argv, work: 0)
    assert cli.main(["calibrate"]) == 0
    assert "4 on your Codex sign-in" in capsys.readouterr().out


def test_panel_tells_not_calibrated_from_changed(home, monkeypatch, capsys):
    """Review finding: a judge file that exists but never passed (a paused or failed calibration) read as 'the
    judge setup changed', while doctor said 'not calibrated yet' for the same state."""
    panel = _two_tools(monkeypatch)
    panel.ensure_grader()                                    # what the first calibrate writes
    assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "Not calibrated yet" in out and "changed" not in out
    settings.save({"panel": "one-vendor"}, paths.HOME)       # now the setup really changed
    assert cli.main(["panel"]) == 0
    assert "changed since the last calibration" in capsys.readouterr().out


def test_panel_name_changes_nothing_when_the_judge_file_is_damaged(home, monkeypatch, capsys):
    """Review finding: settings.json was written first, then the damaged judge file refused the command."""
    _two_tools(monkeypatch)
    paths.GRADER_JSON.parent.mkdir(parents=True, exist_ok=True)
    paths.GRADER_JSON.write_text("{ not json", encoding="utf-8")
    assert cli.main(["panel", "one-vendor"]) == 2
    cap = capsys.readouterr()
    assert "damaged" in cap.err and "Judges set" not in cap.out
    assert not (paths.HOME / "settings.json").exists()


def test_panel_says_when_the_kept_judges_cannot_run_now(home, monkeypatch, capsys):
    panel = _two_tools(monkeypatch)
    panel.ensure_grader()                                    # the reference panel, kept from here on
    monkeypatch.setattr(panel, "not_ready", lambda grader, which=None: ["Codex is not signed in (run `codex login`)"])
    assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "cannot run" in out and "codex login" in out


def test_panel_warns_that_leaving_calibrated_judges_means_calibrating_again(home, monkeypatch, capsys):
    import grade
    panel = _two_tools(monkeypatch)
    g, _ = panel.ensure_grader()
    g["calibration"] = {"passed": True, "date": "2026-11-13",
                        "grader_version": grade.grader_version(g, panel=grade.panel_for(g, None)[0])}
    panel.save_grader(g)
    assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "Calibrated 2026-11-13" in out and "panel one-vendor" in out and "calibrated again" in out


def test_run_check_says_when_grading_will_use_codex(home, monkeypatch, capsys):
    """Review finding: a grading on the two-judge panel spends half its calls on Codex and nothing said so."""
    import run
    _two_tools(monkeypatch)
    _fake_preflight(monkeypatch)
    monkeypatch.setattr(run, "start_run", lambda *a, **k: pytest.fail("--check must not start a run"))
    assert cli.main(["run", "--check"]) == 0
    assert "half of them on your Codex sign-in" in capsys.readouterr().out
    settings.save({"panel": "one-vendor"}, paths.HOME)
    assert cli.main(["run", "--check"]) == 0
    assert "Codex" not in capsys.readouterr().out
    assert not paths.GRADER_JSON.exists()                    # --check only reads


def _pause_a_calibration(panel, cube="paused", control=None):
    """What a calibration stopped by a usage limit leaves: its record in grader.json and its folder."""
    g, _ = panel.ensure_grader()
    g["calibration"] = _unfinished(cube, control)
    panel.save_grader(g)
    (paths.CALIBRATION_DIR / "cal-1").mkdir(parents=True)
    (paths.CALIBRATION_DIR / "cal-1" / "run.json").write_text("{}", encoding="utf-8")


def test_panel_names_resume_while_a_calibration_is_paused(home, monkeypatch, capsys):
    """Seen live 2026-11-13 on doctor's Judges line; `panel` prints the same state and said the same `calibrate`."""
    panel = _two_tools(monkeypatch)
    _pause_a_calibration(panel)
    assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "Calibration unfinished" in out and "calibrate --resume cal-1" in out and "Not calibrated yet" not in out
    assert "usage limit resets" in out and "4 on your Codex sign-in" in out and "at most" in out
    settings.save({"panel": "one-vendor"}, paths.HOME)       # the judges were changed during the pause
    assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "changed since the last calibration" in out and "calibrate --resume cal-1" in out
    assert "usage limit" not in out and "Codex" not in out.split("Judges:", 1)[1].split("\n", 1)[1]


def test_grade_names_resume_while_a_calibration_is_paused(home, monkeypatch, capsys):
    panel = _two_tools(monkeypatch)
    _pause_a_calibration(panel)
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    assert cli.main(["grade", "r1"]) == 2
    err = capsys.readouterr().err
    assert "calibrate --resume cal-1" in err and "run calibrate first" not in err


def _judges_changed_mid_pause(monkeypatch):
    panel = _two_tools(monkeypatch)
    _pause_a_calibration(panel)
    settings.save({"panel": "one-vendor"}, paths.HOME)
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    return paths.GRADER_JSON.read_bytes()


def test_a_refused_grade_never_rewrites_the_judge_file(home, monkeypatch, capsys):
    """Review finding: with the judges changed during a pause, a refused `grade` first wrote a fresh judge file and
    so deleted the unfinished calibration's record; `panel` and doctor then said a bare `calibrate`."""
    before = _judges_changed_mid_pause(monkeypatch)
    assert cli.main(["grade", "r1"]) == 2
    err = capsys.readouterr().err
    assert "calibrate --resume cal-1" in err and "judges set now" in err and "usage limit" not in err
    assert paths.GRADER_JSON.read_bytes() == before
    assert cli.main(["panel"]) == 0 and "calibrate --resume cal-1" in capsys.readouterr().out


def test_a_refused_calibrate_never_rewrites_the_judge_file(home, monkeypatch, capsys):
    """The same hole from the other side: the checks before a calibration wrote the judge file, then the job
    itself was refused (another job running), and the record of the paused one was gone."""
    before = _judges_changed_mid_pause(monkeypatch)

    def busy(a, label, argv, work):
        raise cli.Refused("another heavy job is running")
    monkeypatch.setattr(cli, "_job", busy)
    assert cli.main(["calibrate", "--resume", "cal-1", "--detach"]) == 2
    assert "at most about 8 judge calls" in capsys.readouterr().out
    assert paths.GRADER_JSON.read_bytes() == before


def test_panel_says_when_a_calibration_is_running_now(home, monkeypatch, capsys):
    panel = _two_tools(monkeypatch)
    panel.ensure_grader()
    with joblimit.heavy_job(paths.HEAVY_LOCK, "calibrate starter-v1"):
        assert cli.main(["panel"]) == 0
    out = capsys.readouterr().out
    assert "running now" in out and "status" in out and "Not calibrated yet" not in out and "calibrate (" not in out


def test_panel_survives_a_badly_shaped_calibration_record(home, monkeypatch, capsys):
    """Review finding: `"cube": "paused"` in the judge file ended `panel` in a traceback."""
    panel = _two_tools(monkeypatch)
    _pause_a_calibration(panel)
    g = json.loads(paths.GRADER_JSON.read_text(encoding="utf-8"))
    g["calibration"]["cube"] = "paused"
    paths.GRADER_JSON.write_text(json.dumps(g), encoding="utf-8")
    assert cli.main(["panel"]) == 0
    assert "Start a new calibration: calibrate (about 8" in capsys.readouterr().out
    (paths.RUNS_DIR / "r1").mkdir(parents=True)
    (paths.RUNS_DIR / "r1" / "run.json").write_text('{"parts": {}}', encoding="utf-8")
    assert cli.main(["grade", "r1"]) == 2 and "Start a new calibration" in capsys.readouterr().err


def test_status_says_since_when_on_this_pcs_clock(home, capsys):
    """The lock's note holds UTC; a person reads the clock on the wall."""
    import clock
    with joblimit.heavy_job(paths.HEAVY_LOCK, "run r2"):
        at = joblimit.probe(paths.HEAVY_LOCK)["at"]
        cli.main(["status"])
    out = capsys.readouterr().out
    assert at.endswith("+00:00") and f"(since {clock.local(at)})" in out and "+00:00" not in out


def test_a_resumed_calibration_does_not_promise_all_eight_calls(home, monkeypatch, capsys):
    _two_tools(monkeypatch)
    monkeypatch.setattr(cli, "_job", lambda a, label, argv, work: 0)
    assert cli.main(["calibrate", "--resume", "some-run"]) == 0
    assert "at most" in capsys.readouterr().out


def test_open_page_starts_no_text_browser_without_a_desktop(tmp_path, monkeypatch):
    """Review finding: on a Linux PC with no display the system opener can start a text browser in the same
    terminal and never return."""
    import webbrowser
    monkeypatch.delattr(cli.os, "startfile", raising=False)
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: pytest.fail("would block on a text browser"))
    assert cli.open_page(tmp_path / "scoreboard.html") is False
