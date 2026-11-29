import os
import pathlib
import sys
import types

import pytest

import envsetup
import settings


def _fake_run(made, fail=None, broken=False):
    """broken: the environment's python exists but does not start (OSError) until `venv --clear` remakes it."""
    state = {"broken": broken}

    def run(cmd, **_kw):
        made.append(cmd)
        if cmd[1:3] == ["-m", "venv"]:                               # "create" the environment's python
            py = envsetup.venv_python(pathlib.Path(cmd[-1]).parent)
            py.parent.mkdir(parents=True, exist_ok=True)
            py.write_text("")
            state["broken"] = False
        elif cmd[1:2] == ["-c"] and state["broken"]:
            raise OSError("not a valid application")
        return types.SimpleNamespace(returncode=1 if fail and fail in cmd else 0)
    return run


def test_setup_makes_the_environment_then_installs_the_parts(tmp_path):
    made = []
    vp = envsetup.setup(tmp_path, run=_fake_run(made), log=lambda *_: None)
    assert vp == envsetup.venv_python(tmp_path) and vp.parent.parent == tmp_path / "venv"
    assert made[0] == [sys.executable, "-m", "venv", str(tmp_path / "venv")]
    assert made[1][:4] == [str(vp), "-m", "pip", "install"] and made[1][-2:] == ["-r", str(envsetup.REQUIREMENTS)]
    assert envsetup.REQUIREMENTS.exists() and "scipy" in envsetup.REQUIREMENTS.read_text(encoding="utf-8")
    made.clear()
    envsetup.setup(tmp_path, run=_fake_run(made), log=lambda *_: None)             # second time: no new environment
    assert [c[1:3] for c in made] == [["-c", "import sys"], ["-m", "pip"]]       # (it was checked, then reused)


@pytest.mark.parametrize("how", ["does not start", "starts and fails"])
def test_setup_remakes_an_environment_whose_python_is_broken(tmp_path, how):
    envsetup.setup(tmp_path, run=_fake_run([]), log=lambda *_: None)
    made = []
    run = _fake_run(made, broken=True) if how == "does not start" else _fake_run(made, fail="import sys")
    vp = envsetup.setup(tmp_path, run=run, log=lambda *_: None)
    assert made[1] == [sys.executable, "-m", "venv", "--clear", str(tmp_path / "venv")]
    assert made[-1][:4] == [str(vp), "-m", "pip", "install"]


def test_setup_says_so_when_pip_fails(tmp_path):
    with pytest.raises(RuntimeError, match="pip"):
        envsetup.setup(tmp_path, run=_fake_run([], fail="pip"), log=lambda *_: None)


def test_reexec_only_when_an_environment_exists_and_we_are_outside_it(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAYBOARD_NO_VENV", raising=False)
    assert envsetup.reexec_argv(["doctor"], tmp_path) is None                      # not set up yet: run as we are
    envsetup.setup(tmp_path, run=_fake_run([]), log=lambda *_: None)
    vp = envsetup.venv_python(tmp_path)
    assert envsetup.reexec_argv(["run", "--detach"], tmp_path) == [
        str(vp), str(pathlib.Path(envsetup.__file__).resolve().parent / "cli.py"), "run", "--detach"]
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))                     # as if already inside it
    assert envsetup.reexec_argv(["doctor"], tmp_path) is None
    monkeypatch.setattr(sys, "prefix", "somewhere-else")
    monkeypatch.setenv("CLAYBOARD_NO_VENV", "1")                                     # a developer's own Python
    assert envsetup.reexec_argv(["doctor"], tmp_path) is None


def test_reexec_never_twice_and_never_for_setup(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAYBOARD_NO_VENV", raising=False)
    monkeypatch.delenv(envsetup.REEXEC_FLAG, raising=False)
    envsetup.setup(tmp_path, run=_fake_run([]), log=lambda *_: None)
    assert envsetup.reexec_argv(["status"], tmp_path)
    assert envsetup.reexec_argv(["setup"], tmp_path) is None                       # the repair runs where it is
    monkeypatch.setenv(envsetup.REEXEC_FLAG, "1")                                  # already the re-run copy
    assert envsetup.reexec_argv(["status"], tmp_path) is None
    assert envsetup.reexec_env({"PATH": "x"}) == {"PATH": "x", envsetup.REEXEC_FLAG: "1"}


def test_paid_env_names_what_would_bill():
    assert settings.paid_env({}) == []
    assert settings.paid_env({"ANTHROPIC_API_KEY": "x", "PATH": "y", "CLAUDE_CODE_USE_BEDROCK": ""}) == ["ANTHROPIC_API_KEY"]
    assert set(settings.PAID_ENV) >= {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                                      "CLAUDE_CODE_USE_VERTEX"}
