"""The environment handed to an AI tool never carries a per-use key."""
import os

import settings


def test_subscription_env_drops_every_per_use_key():
    env = {"PATH": "x", "ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "k", "CLAUDE_CODE_USE_BEDROCK": "1",
           "CLAUDE_CODE_USE_VERTEX": "1", "OPENAI_API_KEY": "k", "CODEX_API_KEY": "k", "openai_api_key": "k"}
    assert settings.subscription_env(env) == {"PATH": "x"}


def test_subscription_env_covers_every_listed_key():
    env = {k: "1" for k in settings.PAID_ENV + settings.CODEX_KEY_ENV}
    assert settings.subscription_env(env) == {}


def test_subscription_env_is_a_copy_of_the_real_environment(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("CLAYBOARD_KEEP_ME", "1")
    out = settings.subscription_env()
    assert "OPENAI_API_KEY" not in out and out["CLAYBOARD_KEEP_ME"] == "1"
    assert os.environ["OPENAI_API_KEY"] == "k"           # the caller's own environment is left alone


# ------------------------------------------------------------------ a damaged settings.json

import pathlib  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402

HERE = pathlib.Path(settings.__file__).resolve().parent
DAMAGED = {"not JSON": "{oops", "not an object": "[1, 2]", "a cap that is not a whole number": '{"runs_per_week": 1.5}',
           "a cap below 1": '{"part_max_turns": 0}', "a Blender that is not a path": '{"blender": 7}',
           "a panel that is not a name": '{"panel": ["one-vendor"]}'}


@pytest.mark.parametrize("why", DAMAGED)
def test_a_damaged_settings_file_is_one_named_error_with_the_fix(tmp_path, monkeypatch, why):
    monkeypatch.delenv("CLAYBOARD_BLENDER", raising=False)
    f = tmp_path / "settings.json"
    f.write_text(DAMAGED[why], encoding="utf-8")
    with pytest.raises(settings.SettingsBroken) as e:
        settings.check(tmp_path)
    assert str(f) in str(e.value) and "delete it" in str(e.value)
    assert isinstance(e.value, ValueError)


def test_check_passes_a_good_or_missing_file(tmp_path):
    settings.check(tmp_path)
    settings.save({"runs_per_week": 2, "blender": "B"}, tmp_path)
    settings.check(tmp_path)


def _cli(tmp_path, *argv):
    (tmp_path / "settings.json").write_text("{oops", encoding="utf-8")
    env = {k: v for k, v in settings.subscription_env().items() if k not in ("CLAYBOARD_BLENDER",)}
    env.update(CLAYBOARD_HOME=str(tmp_path), CLAYBOARD_NO_VENV="1")
    return subprocess.run([sys.executable, str(HERE / "cli.py"), *argv], capture_output=True, text=True, env=env,
                          timeout=60)


@pytest.mark.parametrize("argv", [["status"], ["board"], ["run", "--check"], ["grade", "r1"], ["packs"]])
def test_every_command_refuses_a_damaged_settings_file_without_a_traceback(tmp_path, argv):
    """Also at import time: paths.py looks for Blender (settings.json "blender") when it is imported."""
    p = _cli(tmp_path, *argv)
    assert p.returncode == 2, p.stderr
    assert p.stderr.startswith("refused:") and "settings.json" in p.stderr and "Traceback" not in p.stderr


def test_doctor_still_runs_and_names_the_damaged_file(monkeypatch, tmp_path, capsys):
    import cli
    import doctor
    monkeypatch.setattr(settings, "home", lambda: tmp_path)
    (tmp_path / "settings.json").write_text("{oops", encoding="utf-8")
    monkeypatch.setattr(cli.envsetup, "reexec_argv", lambda argv, home=None: None)
    monkeypatch.setattr(doctor, "run_all", lambda quick=False: [doctor._c("Python", True, "3.12")])
    assert cli.main(["doctor", "--quick"]) == 1
    out = capsys.readouterr().out
    assert "[ok] Python" in out and "settings.json" in out and "delete it" in out


def test_render_reads_blender_when_it_runs(monkeypatch, tmp_path):
    import paths
    import render
    monkeypatch.setattr(paths, "BLENDER", None)
    with pytest.raises(RuntimeError, match="Blender not found"):
        render._blender([], tmp_path, 1)
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        (tmp_path / "fit.json").write_text('{"ok": true}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(paths, "BLENDER", tmp_path / "my-blender")
    monkeypatch.setattr(render.subprocess, "run", fake_run)
    assert render._blender([], tmp_path, 1) == {"ok": True} and seen["cmd"][0] == str(tmp_path / "my-blender")
