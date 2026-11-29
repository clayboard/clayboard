"""The person's own API key: never used by surprise, never forbidden.

Claude Code's rules say a product that runs it may not remove, disable or restrict a sign-in method built into it,
the person's own API key included. The bench's default stays "subscription only" (a key in the shell stops a job, so
nobody is billed per use by surprise), and one explicit choice turns that off: `own-key on` writes
"use_my_api_key": true to settings.json. With it, the key is handed to Claude Code and jobs start.
"""
import json
import types

import pytest

import cli
import doctor
import joblimit
import settings

KEY_ENV = {"ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "o", "PATH": "x"}


def _choose(home, value=True):
    home.mkdir(parents=True, exist_ok=True)
    (home / "settings.json").write_text(json.dumps({"use_my_api_key": value}), encoding="utf-8")


def test_the_default_is_subscription_only(tmp_path):
    assert settings.own_key(tmp_path) is False
    assert settings.blocking_paid(KEY_ENV, tmp_path) == ["ANTHROPIC_API_KEY"]
    assert settings.subscription_env(KEY_ENV, tmp_path) == {"PATH": "x"}


def test_the_choice_lets_the_key_through_to_claude_code_and_stops_nothing(tmp_path):
    _choose(tmp_path)
    assert settings.own_key(tmp_path) is True
    assert settings.blocking_paid(KEY_ENV, tmp_path) == []
    # Claude Code's own variables stay; another vendor's key is still never handed over
    assert settings.subscription_env(KEY_ENV, tmp_path) == {"ANTHROPIC_API_KEY": "k", "PATH": "x"}
    every = {k: "1" for k in settings.PAID_ENV}
    assert settings.subscription_env(every, tmp_path) == every


def test_switching_it_off_again_is_the_default_again(tmp_path):
    _choose(tmp_path, False)
    assert settings.own_key(tmp_path) is False and settings.blocking_paid(KEY_ENV, tmp_path) == ["ANTHROPIC_API_KEY"]


@pytest.mark.parametrize("bad", ["yes", 1, None, []])
def test_only_true_or_false_is_a_choice(tmp_path, bad):
    _choose(tmp_path, bad)
    with pytest.raises(settings.SettingsBroken, match="use_my_api_key"):
        settings.own_key(tmp_path)
    with pytest.raises(settings.SettingsBroken, match="use_my_api_key"):
        settings.check(tmp_path)


def test_the_refusal_says_how_to_choose_the_key_on_purpose():
    with pytest.raises(joblimit.PaidKey) as e:
        joblimit.refuse_paid(["ANTHROPIC_API_KEY"])
    said = str(e.value)
    assert "ANTHROPIC_API_KEY" in said and "own-key on" in said and "bill" in said


def test_doctor_names_the_choice_instead_of_a_fault(tmp_path):
    off = doctor.check_no_paid_keys({"ANTHROPIC_API_KEY": "k"}, own=False)
    assert not off["ok"] and off["required"] and "own-key on" in off["fix"]
    on = doctor.check_no_paid_keys({"ANTHROPIC_API_KEY": "k"}, own=True)
    assert on["ok"] and "billed per use" in on["detail"] and "ANTHROPIC_API_KEY" in on["detail"]
    assert "k" not in on["detail"].replace("key", "").replace("ANTHROPIC_API_KEY", "")     # never the key itself
    quiet = doctor.check_no_paid_keys({}, own=True)
    assert quiet["ok"] and "own-key" in quiet["detail"]            # chosen, but no key set: say what would happen


def _signed_in_with(method):
    out = json.dumps({"loggedIn": True, "authMethod": method, "email": "someone@example.org"})
    return lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=out, stderr="")


def test_doctor_accepts_a_key_sign_in_only_after_the_choice():
    which = lambda name: "C:/x/claude.exe"                                              # noqa: E731
    off = doctor.check_claude_signin(which, _signed_in_with("api_key"), own=False)
    assert not off["ok"] and "own-key on" in off["fix"]
    on = doctor.check_claude_signin(which, _signed_in_with("api_key"), own=True)
    assert on["ok"] and "billed per use" in on["detail"] and "example.org" not in json.dumps(on)
    sub = doctor.check_claude_signin(which, _signed_in_with("claude.ai"), own=True)
    assert sub["ok"] and "subscription" in sub["detail"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setattr(settings, "home", lambda: h)
    return h


def test_the_command_shows_writes_and_removes_the_choice(home, capsys):
    assert cli.main(["own-key"]) == 0
    assert "off" in capsys.readouterr().out and not (home / "settings.json").exists()      # showing writes nothing
    assert cli.main(["own-key", "on"]) == 0
    out = capsys.readouterr().out
    assert "billed per use" in out and settings.own_key(home) is True
    assert cli.main(["own-key", "off"]) == 0
    assert "subscription" in capsys.readouterr().out and settings.own_key(home) is False


def test_the_command_keeps_every_other_setting(home):
    home.mkdir(parents=True)
    (home / "settings.json").write_text(json.dumps({"panel": "one-vendor", "runs_per_week": 5}), encoding="utf-8")
    assert cli.main(["own-key", "on"]) == 0
    assert json.loads((home / "settings.json").read_text(encoding="utf-8")) == {
        "panel": "one-vendor", "runs_per_week": 5, "use_my_api_key": True}


def test_a_job_refuses_a_key_by_default_and_starts_after_the_choice(home, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    with pytest.raises(cli.Refused, match="own-key on"):
        cli.refuse_paid()
    assert cli.main(["own-key", "on"]) == 0
    cli.refuse_paid()                                                                   # no refusal
    lock = home / "heavy.lock"
    with joblimit.direct_job(lock, "grade r1"):
        pass


# ---- second reader's findings, 2026-11-14 ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", ['{"use_my_api_key": "yes"}', "not json", "[1]"])
def test_a_damaged_settings_file_is_the_safe_default_wherever_a_tool_is_started(tmp_path, text):
    """subscription_env runs for every builder and judge call, mid-job too: it must never raise, and a file that
    cannot be read is never a yes."""
    (tmp_path / "settings.json").write_text(text, encoding="utf-8")
    assert settings.own_key_or_off(tmp_path) is False
    assert settings.subscription_env(KEY_ENV, tmp_path) == {"PATH": "x"}
    assert settings.blocking_paid(KEY_ENV, tmp_path) == ["ANTHROPIC_API_KEY"]
    assert settings.billed_per_use(KEY_ENV, tmp_path) is False


@pytest.mark.parametrize("text", ['{"use_my_api_key": "yes"}', "not json"])
def test_doctor_still_runs_on_a_damaged_settings_file(home, monkeypatch, capsys, text):
    home.mkdir(parents=True)
    (home / "settings.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr(doctor, "run_all", lambda quick=False: [doctor.check_no_paid_keys({"ANTHROPIC_API_KEY": "k"})])
    assert cli.main(["doctor", "--quick"]) == 1
    out = capsys.readouterr()
    assert "Settings file" in out.out and "refused" not in out.err and "Nothing that bills" in out.out


def test_the_command_repairs_a_damaged_choice(home, capsys):
    home.mkdir(parents=True)
    (home / "settings.json").write_text('{"use_my_api_key": "yes", "panel": "one-vendor"}', encoding="utf-8")
    assert cli.main(["own-key"]) == 2                                   # only showing: the damage is named
    assert "use_my_api_key" in capsys.readouterr().err
    assert cli.main(["own-key", "off"]) == 0
    assert json.loads((home / "settings.json").read_text(encoding="utf-8")) == {
        "use_my_api_key": False, "panel": "one-vendor"}


def test_saving_never_leaves_a_half_written_file(tmp_path, monkeypatch):
    settings.save({"panel": "one-vendor"}, tmp_path)
    import os
    real = os.replace
    seen = []

    def replace(src, dst):
        seen.append(json.loads((tmp_path / "settings.json").read_text(encoding="utf-8")))   # old file, whole
        real(src, dst)
    monkeypatch.setattr(os, "replace", replace)
    settings.save({"use_my_api_key": True}, tmp_path)
    assert seen == [{"panel": "one-vendor"}]
    assert settings.load(tmp_path) == {"panel": "one-vendor", "use_my_api_key": True}
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


def test_every_listed_key_of_another_vendor_is_dropped_whatever_its_case(tmp_path):
    _choose(tmp_path)
    env = {"openai_api_key": "o", "CODEX_API_KEY": "c", "Anthropic_Api_Key": "k", "PATH": "x"}
    assert settings.subscription_env(env, tmp_path) == {"Anthropic_Api_Key": "k", "PATH": "x"}
    _choose(tmp_path, False)
    assert settings.subscription_env(env, tmp_path) == {"PATH": "x"}


def test_what_a_run_uses_names_the_key_when_it_will_be_billed(home, monkeypatch):
    budget = {"runs_per_week": 3, "part_max_turns": 60, "part_max_minutes": 45}
    assert "your own Claude subscription" in cli.usage_note(1, budget)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert "your own Claude subscription" in cli.usage_note(1, budget)      # a key alone changes nothing: jobs refuse
    assert cli.main(["own-key", "on"]) == 0
    said = cli.usage_note(1, budget)
    assert "billed per use" in said and "API key" in said and "subscription" not in said
    import panel
    grader = {"panel": [{"harness": "claude-cli", "calls": 4}]}
    assert "billed per use" in panel.usage_text(grader) and "subscription" not in panel.usage_text(grader)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert "Claude subscription" in panel.usage_text(grader)
