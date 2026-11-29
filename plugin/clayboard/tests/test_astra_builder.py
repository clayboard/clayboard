"""Astra (OpenAI gpt-6.2-astra through the Codex command-line tool) as the builder: the Windows Codex fixes proven
live on the private bench 2026-11-16..18, the plain-word choice, doctor's must-fix lines for it, and what a run and
an export record about who built it."""
import json
import os
import sys
import types

import pytest

import cli
import doctor
import export
import harness
import joblimit
import paths
import run
import settings

ASTRA = json.loads((paths.TOOL_DIR / "contestants" / "codex-gpt-6-2-astra.json").read_text(encoding="utf-8"))
BUDGET = {"runs_per_week": 3, "part_max_turns": 60, "part_max_minutes": 45}
EXAM = {"product": "X", "part_type": "wheel", "sizes_mm": {"x": 1, "y": 2, "z": 3},
        "focus_points_mm": [[1, 2, 3]] * 3, "sizes_source": "s", "heldout_photos": ["photos/secret.jpg"]}


def _run(by_cmd):
    """A stand-in for subprocess.run: the answer is picked by the command's second word."""
    def run_(cmd, **_kw):
        code, out = by_cmd.get(cmd[1], (0, ""))
        return types.SimpleNamespace(returncode=code, stdout=out, stderr="")
    return run_


def _which(*names):
    return lambda exe: f"C:/tools/{exe}.exe" if exe in names else None


def _opts(cmd, **_kw):
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")


# ---- the contestant file

def test_astra_contestant_is_the_codex_builder_at_high_effort():
    assert ASTRA["id"] == "codex-gpt-6-2-astra" and ASTRA["vendor"] == "codex" and ASTRA["model"] == "gpt-6.2-astra"
    assert ASTRA["harness"] == "codex-cli" and ASTRA["effort"] == "high" and ASTRA["tool_calls_per_turn"] == 4
    assert ASTRA["min_cli_version"] == "0.170.0" and "astra" in ASTRA["names"] and ASTRA["note"]


def test_plain_words_pick_the_builder():
    assert run.resolve_builder("Astra") == "codex-gpt-6-2-astra" == run.resolve_builder(" codex ")
    assert run.resolve_builder("claude") == "claude-fable-5-2" == run.resolve_builder("claude-fable-5-2")
    with pytest.raises(run.RunRefused, match="Astra"):
        run.resolve_builder("gemini")


# ---- the command line (fixes 1 and 3)

@pytest.mark.skipif(sys.platform != "win32", reason="the elevated sandbox is a Windows setting")
def test_a_codex_builder_gets_the_elevated_windows_sandbox_and_its_own_effort(tmp_path):
    cmd = harness.build_command(ASTRA, tmp_path, 60, exe="<codex>")
    overrides = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-c"]
    assert 'windows.sandbox="elevated"' in overrides and 'model_reasoning_effort="high"' in overrides
    assert cmd[cmd.index("-m") + 1] == "gpt-6.2-astra" and cmd[cmd.index("-s") + 1] == "workspace-write"
    assert cmd.index("-c") < cmd.index("--ignore-user-config")


def test_a_codex_judge_keeps_its_read_only_sandbox_and_one_effort(tmp_path):
    cmd = harness.build_command({**ASTRA, "effort": "medium"}, tmp_path, 4, read_only=True,
                                config=['model_reasoning_effort="medium"'], exe="<codex>")
    overrides = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-c"]
    assert overrides == ['model_reasoning_effort="medium"'] and cmd[cmd.index("-s") + 1] == "read-only"


def test_the_codex_step_cap_scales_so_the_clock_binds():
    assert harness.step_cap(ASTRA, 60) == 240
    assert harness.step_cap({"harness": "codex-cli"}, 60) == 60
    assert harness.step_cap({"harness": "claude-cli", "tool_calls_per_turn": 4}, 60) == 60


# ---- the environment (fix 2)

@pytest.mark.skipif(sys.platform != "win32", reason="the py shim is for Codex's Windows sandbox")
def test_a_codex_builder_finds_py_through_a_shim_beside_the_job_folders(tmp_path, monkeypatch):
    for k in settings.PAID_ENV + settings.CODEX_KEY_ENV:
        monkeypatch.setenv(k, "k")
    job = tmp_path / "run1" / "part"
    job.mkdir(parents=True)
    env = harness.builder_env(job, is_codex=True)
    shim = tmp_path / "run1" / "_py-shim"
    assert (shim / "py.cmd").read_text(encoding="utf-8") == f'@"{sys.executable}" %*\n'
    path = next(v for k, v in env.items() if k.upper() == "PATH")
    assert path.split(os.pathsep)[0] == str(shim) and not list(job.iterdir())      # nothing inside the job folder
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert not [k for k in env if k.upper() in settings.PAID_ENV + settings.CODEX_KEY_ENV]


def test_a_claude_builder_gets_no_shim(tmp_path):
    job = tmp_path / "run1" / "part"
    job.mkdir(parents=True)
    env = harness.builder_env(job, is_codex=False)
    assert env["PYTHONDONTWRITEBYTECODE"] == "1" and not (tmp_path / "run1" / "_py-shim").exists()


def test_run_builder_hands_codex_its_scaled_cap_and_the_builder_environment(tmp_path, monkeypatch):
    seen = {}

    def fake_cli(cmd, prompt, cwd, max_minutes, codex_cap=None, env=None):
        seen.update(cap=codex_cap, env=env)
        return '{"type":"turn.completed","usage":{}}\n', "", None

    monkeypatch.setattr(harness, "run_cli", fake_cli)
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    monkeypatch.setattr(harness.shutil, "which", lambda n: "C:/tools/codex.exe")
    job = tmp_path / "run1" / "part"
    job.mkdir(parents=True)
    harness.run_builder(ASTRA, EXAM, job, 60, 45)
    assert seen["cap"] == 240 and seen["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


# ---- doctor: only when Astra is chosen, and then a must

def test_doctor_checks_codex_for_the_builder_only_when_astra_is_chosen(monkeypatch):
    for name in ("check_python", "check_parts", "check_home", "check_disk", "check_memory", "check_no_paid_keys",
                 "check_blender", "check_claude_signin", "check_codex_signin", "check_pack", "check_judges",
                 "check_tool", "check_cli_options"):
        monkeypatch.setattr(doctor, name, lambda *a, _n=name, **k: doctor._c(_n, True, ""))
    asked = []
    monkeypatch.setattr(doctor, "check_codex_builder", lambda c, **k: asked.append(c["id"]) or [
        doctor._c("Codex for the Astra builder", False, "not installed", "install it")])
    assert doctor.all_required_ok(doctor.run_all(quick=True)) and asked == []
    checks = doctor.run_all(quick=True, builder=ASTRA)
    assert asked == ["codex-gpt-6-2-astra"] and not doctor.all_required_ok(checks)
    assert doctor.all_required_ok(doctor.run_all(quick=True, builder={"id": "c", "harness": "claude-cli"}))


def test_the_astra_builder_needs_codex_installed():
    [c] = doctor.check_codex_builder(ASTRA, _which(), _run({}))
    assert not c["ok"] and c["required"] and "codex login" in c["fix"] and "ChatGPT" in c["fix"]


def test_the_astra_builder_needs_a_codex_new_enough_for_its_model():
    old = doctor.check_codex_builder(ASTRA, _which("codex"), _run({"--version": (0, "codex-cli 0.156.0"),
                                                                 "login": (0, "Logged in using ChatGPT")}))
    assert not old[0]["ok"] and old[0]["required"] and "0.170.0" in old[0]["detail"] and "update" in old[0]["fix"]
    new = doctor.check_codex_builder(ASTRA, _which("codex"), _run({"--version": (0, "codex-cli 0.170.0"),
                                                                 "login": (0, "Logged in using ChatGPT")}))
    assert all(c["ok"] for c in new) and len(new) == 3            # version, sign-in, options


def test_the_astra_builder_refuses_a_codex_signed_in_with_an_api_key():
    checks = doctor.check_codex_builder(ASTRA, _which("codex"), _run({
        "--version": (0, "codex-cli 0.171.2"), "login": (0, "Logged in using an API key - sk-proj-***ABCD")}))
    signin = next(c for c in checks if "sign-in" in c["name"])
    assert not signin["ok"] and signin["required"] and "sk-proj" not in signin["detail"]
    assert "codex logout" in signin["fix"] and "ChatGPT" in signin["fix"]


def test_the_astra_builder_needs_codex_signed_in():
    checks = doctor.check_codex_builder(ASTRA, _which("codex"), _run({
        "--version": (0, "codex-cli 0.170.0"), "login": (1, "Not logged in")}))
    signin = next(c for c in checks if "sign-in" in c["name"])
    assert not signin["ok"] and signin["required"] and "against that sign-in" in signin["fix"]


def test_a_new_run_with_astra_refuses_while_codex_is_not_ready(monkeypatch):
    monkeypatch.setattr(paths, "BLENDER", sys.executable)                  # any program file that exists
    monkeypatch.setattr(doctor, "check_codex_builder", lambda c: [
        doctor._c("Codex sign-in (Astra builder)", False, "Not logged in", "run `codex login`")])
    with pytest.raises(run.RunRefused, match="Astra builder cannot start.*codex login"):
        run.preflight("codex-gpt-6-2-astra", "cold", "all", "starter-v1")


# ---- the plain-word choice through the command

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
    monkeypatch.setattr(panel, "codex_signed_in", lambda which=None: False)
    return h


def test_run_check_with_astra_names_the_codex_sign_in_and_the_tool_call_cap(home, monkeypatch, capsys):
    seen = []

    def fake_preflight(c, m, p, k):
        seen.append(c)
        cfile = paths.TOOL_DIR / "contestants" / f"{c}.json"
        return json.loads(cfile.read_text(encoding="utf-8")), dict(BUDGET), [{"part_id": "p0"}]

    monkeypatch.setattr(run, "preflight", fake_preflight)
    monkeypatch.setattr(run, "start_run", lambda *a, **k: pytest.fail("--check must not start a run"))
    assert cli.main(["run", "--check", "--builder", "astra"]) == 0
    out = capsys.readouterr().out
    assert seen == ["codex-gpt-6-2-astra"]
    assert "gpt-6.2-astra" in out and "Codex sign-in" in out and "240 tool calls" in out and "45 minutes" in out
    assert cli.main(["run", "--check", "--builder", "nobody"]) == 2
    assert "no builder called" in capsys.readouterr().err


def test_the_claude_usage_note_is_unchanged():
    note = cli.usage_note(1, BUDGET, contestant={"harness": "claude-cli", "model": "m"})
    assert "Claude subscription" in note and "60 turns" in note and "Codex" not in note


# ---- the record: who built it travels with the run and its export

def test_a_run_and_its_export_name_the_builder(tmp_path):
    rec = run.builder_record(ASTRA)
    assert rec == {"id": "codex-gpt-6-2-astra", "label": "Astra", "vendor": "codex", "model": "gpt-6.2-astra",
                   "effort": "high", "harness": "codex-cli"}
    (tmp_path / "run.json").write_text(json.dumps({"contestant": ASTRA["id"], "model": ASTRA["model"],
                                                   "builder": rec, "exam_version": "starter-v1"}), encoding="utf-8")
    assert export.stamp(tmp_path)["builder"] == {"id": "codex-gpt-6-2-astra", "vendor": "codex",
                                                 "model": "gpt-6.2-astra", "effort": "high"}
    (tmp_path / "run.json").write_text(json.dumps({"contestant": "claude-fable-5-2", "model": "claude-fable-5-2"}),
                                       encoding="utf-8")                  # a run made before the builder record
    assert export.stamp(tmp_path)["builder"]["model"] == "claude-fable-5-2"
