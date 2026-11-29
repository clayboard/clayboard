import json
import pathlib
import sys

import pytest

import harness
from harness import build_command, parse_claude, parse_codex, fill_prompt, count_tool_calls, sweep_orphans

FIX = pathlib.Path(__file__).parent / "fixtures"
EXAM = {"product": "X", "part_type": "wheel", "sizes_mm": {"x": 1, "y": 2, "z": 3},
        "focus_points_mm": [[1, 2, 3]] * 3, "sizes_source": "s", "heldout_photos": ["photos/secret.jpg"]}


def test_claude_command_isolated_and_capped(tmp_path):
    cmd = build_command({"harness": "claude-cli", "model": "claude-fable-5-2"}, tmp_path, max_turns=60)
    assert cmd[1] == "-p" and "-" not in cmd and "60" in cmd and "claude-fable-5-2" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "stream-json" and "--verbose" in cmd
    for flag in ("--setting-sources", "--strict-mcp-config", "--disable-slash-commands", "--restricted"):
        assert flag in cmd                       # --restricted: user CLAUDE.md leaks without it (probes 2026-11-12)
    assert "--safe-mode" not in cmd              # safe mode turns hooks off, so the kill guard would not run
    assert "--bare" not in cmd


def test_claude_read_only_tools(tmp_path):
    cmd = build_command({"harness": "claude-cli", "model": "m"}, tmp_path, max_turns=5, read_only=True)
    assert cmd[cmd.index("--allowedTools") + 1] == "Read"
    assert cmd[cmd.index("--tools") + 1] == "Read"              # nothing else exists (no web, no subagents, no Glob)
    assert "--restricted" in cmd and cmd[cmd.index("--permission-mode") + 1] == "dontAsk"


def test_claude_builder_may_use_either_shell(tmp_path):
    cmd = build_command({"harness": "claude-cli", "model": "m"}, tmp_path, max_turns=5)
    assert set(cmd[cmd.index("--tools") + 1].split(",")) >= {"Bash", "PowerShell", "Write"}


def test_claude_builder_gets_kill_guard(tmp_path):
    """2026-11-12 incident: a builder ran taskkill //F //IM python.exe. Hook + deny rules ride --settings."""
    cmd = build_command({"harness": "claude-cli", "model": "m"}, tmp_path, max_turns=5)
    s = json.loads(cmd[cmd.index("--settings") + 1])
    assert "killguard.py" in s["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert s["permissions"]["deny"]
    i = cmd.index("--add-dir")                   # --restricted confines file tools: the method and helpers, read-only
    assert cmd[i + 1:i + 3] == [str(harness.TOOL_DIR), str(harness.SKILL_SCRIPTS)] and cmd[i + 3].startswith("--")
    deny = s["permissions"]["deny"]
    for d in (harness.TOOL_DIR, harness.SKILL_SCRIPTS):
        assert f"Write({d.as_posix()}/**)" in deny and f"Edit({d.as_posix()}/**)" in deny


def test_claude_judge_has_no_shell(tmp_path):
    cmd = build_command({"harness": "claude-cli", "model": "m"}, tmp_path, max_turns=5, read_only=True)
    tools = set(cmd[cmd.index("--tools") + 1].split(","))
    assert not tools & {"Bash", "PowerShell"} and "--settings" in cmd


def test_codex_command_uses_resolved_exe_and_stdin(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\npm\codex.cmd")
    cmd = build_command({"harness": "codex-cli", "model": "gpt-x"}, tmp_path, max_turns=60)
    assert cmd[0].endswith("codex.cmd") and cmd[-1] == "-" and str(tmp_path) in cmd
    assert "--ignore-user-config" in cmd and "--skip-git-repo-check" in cmd


def test_unknown_harness(tmp_path):
    with pytest.raises(ValueError):
        build_command({"harness": "nope", "model": "m"}, tmp_path, max_turns=1)


def test_parse_claude_ok():
    r = parse_claude((FIX / "claude_ok.jsonl").read_text(encoding="utf-8"))
    assert r["status"] == "done" and r["turns"] == 1 and r["usage"]["output_tokens"] > 0


def test_parse_claude_usage_limit():
    r = parse_claude(json.dumps({"type": "result", "is_error": True, "result": "Claude usage limit reached",
                                 "num_turns": 3}))
    assert r["status"] == "paused"


def test_parse_claude_max_turns():
    r = parse_claude(json.dumps({"type": "result", "is_error": True, "subtype": "error_max_turns", "num_turns": 60}))
    assert r["status"] == "failed: cap"


def test_parse_claude_no_result_line():
    with pytest.raises(ValueError):
        parse_claude('{"type": "assistant"}\n')


def test_parse_codex_fixture():
    r = parse_codex((FIX / "codex_ok.jsonl").read_text(encoding="utf-8"))
    assert r["status"] == "done" and r["turns"] == 0 and r["usage"]["output_tokens"] > 0


def test_parse_codex_failed_turn():
    assert parse_codex('{"type":"turn.failed","error":{"message":"boom"}}\n')["status"] == "failed: crash"


def test_count_tool_calls_uses_real_event_names():
    lines = (FIX / "codex_ok.jsonl").read_text(encoding="utf-8").splitlines()
    assert count_tool_calls(lines) == 0          # agent_message items are not tool calls
    tool = json.dumps({"type": "item.completed", "item": {"id": "item_1", "type": "command_execution",
                                                          "command": "echo hi", "exit_code": 0}})
    assert count_tool_calls(lines + [tool]) == 1
    started = json.dumps({"type": "item.started", "item": {"id": "item_1", "type": "command_execution"}})
    assert count_tool_calls([started]) == 0      # one call counts once (on completion)


def test_prompt_never_names_heldout():
    p = fill_prompt(EXAM, max_turns=60, max_minutes=45)
    assert "secret" not in p and "{" not in p and "+X" in p
    assert "--sizes 1,2,3" in p and '--focus "1,2,3;1,2,3;1,2,3"' in p and "at most 60 turns" in p


def test_sweep_orphans_kills_only_job_blenders(tmp_path):
    job = tmp_path / "jobs" / "run" / "wheel"
    procs = [
        {"pid": 11, "cmd": f'"blender.exe" -b -P "{job}\\build.py"'},
        {"pid": 12, "cmd": f'blender.exe -b -P {str(job).replace(chr(92), "/").upper()}/x.py'},
        {"pid": 13, "cmd": 'blender.exe -b -P C:\\other\\job\\x.py'},
        {"pid": 15, "cmd": 'blender.exe -P C:\\Users\\a\\Packages\\Claude_x\\LocalCache\\Local\\clayboard\\jobs\\run\\wheel\\b.py'},
        {"pid": 16, "cmd": 'blender.exe -P C:\\jobs\\run\\wheel2\\b.py'},
        {"pid": 14, "cmd": None},
    ]
    killed = []
    n = sweep_orphans(job, lister=lambda: procs, killer=killed.append)
    assert killed == [11, 12, 15] and n == 3


def test_run_cli_time_cap_kills_tree(tmp_path):
    script = tmp_path / "slow.py"
    script.write_text("import sys, time\nsys.stdin.read()\nprint('{\"type\": \"x\"}', flush=True)\ntime.sleep(60)\n")
    out, err, why = harness.run_cli([sys.executable, str(script)], "hi", tmp_path, max_minutes=0.05)
    assert why == "time" and '"x"' in out


def test_run_cli_codex_cap(tmp_path):
    line = json.dumps({"type": "item.completed", "item": {"type": "command_execution"}})
    script = tmp_path / "chatty.py"
    script.write_text(f"import sys, time\nsys.stdin.read()\nfor _ in range(50):\n    print({line!r}, flush=True)\n"
                      "    time.sleep(0.05)\n")
    out, err, why = harness.run_cli([sys.executable, str(script)], "hi", tmp_path, max_minutes=1, codex_cap=3)
    assert why == "cap" and count_tool_calls(out.splitlines()) == 4


def test_run_builder_marks_missing_glb(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: (json.dumps(
        {"type": "result", "is_error": False, "num_turns": 2, "usage": {}}), "", None))
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    r = harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    assert r["status"] == "failed: no glb" and (tmp_path / "builder-log.txt").exists()


def test_run_builder_garbage_output_is_crash_not_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: ("not json at all", "boom", None))
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    r = harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    assert r["status"] == "failed: crash"


@pytest.mark.slow
def test_real_tiny_fable_build(monkeypatch):
    """One real claude-fable-5-2 call, max 3 turns: 'done' or 'failed: cap', never an exception, no orphans.
    Run on its own, with nothing else heavy running: py -m pytest tests/test_harness.py -m slow"""
    import datetime as dt
    from paths import JOBS_ROOT
    job = JOBS_ROOT / f"slowtest-{dt.datetime.now():%Y%m%d-%H%M%S}"
    (job / "out").mkdir(parents=True)
    monkeypatch.setattr(harness, "fill_prompt", lambda exam, mt, mm, **kw: (
        f"Write out/part.glb in this folder: a 100 mm cube, built with headless Blender "
        f'("{harness.paths.BLENDER}" -b --factory-startup -P make_cube.py). Be quick; you have {mt} turns.'))
    import os
    names = ("blender.exe", "claude.exe")
    before = {p["pid"] for n in names for p in harness._list_procs(n)}
    r = harness.run_builder({"harness": "claude-cli", "model": "claude-fable-5-2"}, EXAM, job, 3, 10)
    print(r)
    assert r["status"] in ("done", "failed: cap", "failed: no glb")
    # Leftovers judged by parentage, not command line (claude.exe's command line never names the job):
    # a process still parented to this test, or a NEW one whose parent is gone (an orphan of the run).
    after = [p for n in names for p in harness._list_procs(n)]
    alive = {p["pid"] for p in after} | {os.getpid()}
    import psutil
    left = [p for p in after if p["ppid"] == os.getpid()
            or (p["pid"] not in before and not psutil.pid_exists(p["ppid"]) and p["ppid"] not in alive)]
    assert left == []


# --- review fixes (2026-11-12) ---

def test_prompt_points_to_bench_method_not_the_skill():
    p = fill_prompt(EXAM, max_turns=60, max_minutes=45)
    assert str(harness.TOOL_DIR / "prompts" / "method.md") in p and "SKILL.md" not in p
    assert str(harness.SKILL_SCRIPTS) in p                   # helper scripts stay an absolute path


def test_bench_method_has_no_repo_pointers():
    m = (harness.TOOL_DIR / "prompts" / "method.md").read_text(encoding="utf-8").lower()
    for bad in ("parts-v2", ".tmp", "images or models", "tools/", "memcap", "docs/", "mod" + "vision"):
        assert bad not in m, bad
    assert "<scripts>" in m


def test_parse_claude_limit_text_on_non_error_result():
    r = parse_claude(json.dumps({"type": "result", "is_error": False, "result": "Claude usage limit reached.",
                                 "num_turns": 1}))
    assert r["status"] == "paused"


def test_parse_codex_limit_only_from_error_events_or_stderr():
    msg = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "no rate limit here"}})
    assert parse_codex(msg + "\n")["status"] == "done"
    failed = json.dumps({"type": "turn.failed", "error": {"message": "You've hit your usage limit"}})
    assert parse_codex(failed + "\n")["status"] == "paused"
    assert parse_codex(msg + "\n", stderr="ERROR: usage limit reached")["status"] == "paused"


def test_run_builder_garbage_limit_only_from_stderr(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: ("I read about the rate limit docs", "", None))
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    r = harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    assert r["status"] == "failed: crash"
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: ("", "Claude usage limit reached", None))
    assert harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)["status"] == "paused"


# Seen live 2026-11-13 (judge calls): the CLI's result when its sign-in was blocked.
SIGN_IN_403 = "Failed to authenticate. API Error: 403 Attention Required! | Cloudflare"


@pytest.mark.parametrize("text, expected", [
    (SIGN_IN_403, True),
    ('API Error: 401 {"type":"error","error":{"type":"authentication_error"}}', True),
    ("Invalid API key · Please run /login", True),
    ("API Error: Connection error.", True),
    ("request to https://example.invalid failed, reason: getaddrinfo ENOTFOUND", True),
    ("unexpected status 401 Unauthorized", True),
    ("stream disconnected before completion: error sending request for url (https://example.invalid/v1)", True),
    ("Your access token could not be refreshed. Please sign in again.", True),
    ("", False),
    (None, False),
    ("the flange has 403 holes and the hub reads 401", False),
    ("API Error: 529 Overloaded", False),                      # the service is busy: asking again can help
    ("Claude usage limit reached", False),                     # a limit is a limit (harness._limited), not this
    # review findings: none of these is a sign-in or a dead connection
    ('API Error: 403 {"type":"error","error":{"type":"permission_error","message":"no access to this model"}}', False),
    ("MCP server files failed to start: connection error", False),
    ("Reconnecting... 1/5 (stream disconnected before completion: Transport error: network error)", False),
])
def test_unreachable_is_sign_in_and_connection_errors_only(text, expected):
    assert harness.unreachable(text) is expected


def test_a_codex_build_whose_turn_finished_is_never_held_for_a_connection_notice():
    """Review finding: a reconnect notice is an error event too. With the turn finished, holding the part would
    throw the finished model away and spend a second build (run --resume)."""
    notice = json.dumps({"type": "error", "message": "Reconnecting... 1/5 (error sending request for url (x))"})
    done = json.dumps({"type": "turn.completed", "usage": {}})
    r = parse_codex("\n".join([notice, done]) + "\n", stderr="warn: getaddrinfo ENOTFOUND update.example.invalid")
    assert r["status"] != "paused" and "error" not in r
    r = parse_codex(notice + "\n")                             # the turn never finished: held, to be built again
    assert r["status"] == "paused" and "could not sign in or connect" in r["error"]


def test_a_builder_that_could_not_sign_in_is_held_not_scored_zero(tmp_path, monkeypatch):
    """A failed build counts 0 for its model. A sign-in or connection error is not the model's doing: the part is
    held like a usage-limit pause (run --resume builds it again) and says why."""
    r = parse_claude(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": SIGN_IN_403,
                                 "num_turns": 0}))
    assert r["status"] == "paused" and "could not sign in or connect" in r["error"] and "403" in r["error"]
    said = json.dumps({"type": "result", "is_error": False, "result": "The docs say: Failed to authenticate.",
                       "num_turns": 4})
    assert parse_claude(said)["status"] == "done"              # the model's own words are never an error
    crash = parse_claude(json.dumps({"type": "result", "is_error": True, "result": "boom", "num_turns": 2}))
    assert crash["status"] == "failed: crash" and "error" not in crash
    failed = json.dumps({"type": "turn.failed", "error": {"message": "unexpected status 401 Unauthorized"}})
    r = parse_codex(failed + "\n")
    assert r["status"] == "paused" and "could not sign in or connect" in r["error"]
    msg = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "401 Unauthorized"}})
    assert parse_codex(msg + "\n")["status"] == "done"
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: ("", "Error: " + SIGN_IN_403, None))
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    r = harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    assert r["status"] == "paused" and "403" in r["error"]


def test_run_builder_writes_the_full_log(tmp_path, monkeypatch):
    first = '{"type": "assistant", "first": true}\n'
    big = first + ("x" * 999 + "\n") * 700 + json.dumps({"type": "result", "num_turns": 1}) + "\n"
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: (big, "err", None))
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    log = (tmp_path / "builder-log.txt").read_text(encoding="utf-8")
    assert log.startswith(first) and len(log) > 700_000


def test_sweep_error_never_turns_a_done_build_into_a_crash(tmp_path, monkeypatch):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "part.glb").write_bytes(b"glb")
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: (json.dumps({"type": "result", "num_turns": 1}), "", None))

    def boom(job, **k):
        raise RuntimeError("powershell gone")
    monkeypatch.setattr(harness, "sweep_orphans", boom)
    r = harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    assert r["status"] == "done" and "powershell gone" in r["sweep_error"]


def test_run_cli_grandchild_holding_stdout_does_not_hang(tmp_path):
    """The child exits at once but leaves a grandchild holding stdout open; the time cap must still end the read."""
    pidfile = tmp_path / "gc.pid"
    script = tmp_path / "leaver.py"
    script.write_text(
        "import subprocess, sys\nsys.stdin.read()\n"
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(40)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(p.pid))\nprint('{{\"type\": \"x\"}}', flush=True)\n")
    t0 = __import__("time").time()
    try:
        out, err, why = harness.run_cli([sys.executable, str(script)], "hi", tmp_path, max_minutes=0.05)
        assert why == "time" and __import__("time").time() - t0 < 25
    finally:
        if pidfile.exists():
            harness._kill_tree(int(pidfile.read_text()))


def test_run_cli_codex_cap_zero_kills_on_first_tool_call(tmp_path):
    """Judges run with cap 0: any tool call at all ends the call (0 must not read as 'no cap')."""
    line = json.dumps({"type": "item.completed", "item": {"type": "command_execution"}})
    script = tmp_path / "chatty.py"
    script.write_text(f"import sys, time\nsys.stdin.read()\nfor _ in range(50):\n    print({line!r}, flush=True)\n"
                      "    time.sleep(0.05)\n")
    out, err, why = harness.run_cli([sys.executable, str(script)], "hi", tmp_path, max_minutes=1, codex_cap=0)
    assert why == "cap" and count_tool_calls(out.splitlines()) == 1


def test_build_command_exe_override_is_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: None)
    cmd = build_command({"harness": "codex-cli", "model": "gpt-x"}, tmp_path, max_turns=5, exe="<codex>")
    assert cmd[0] == "<codex>"


def test_prompt_done_rule_needs_overlays_on_every_builder_photo():
    p = fill_prompt(EXAM, max_turns=60, max_minutes=45)
    assert "camera_fit" in p and "./out/overlays/" in p and "./out/checks.md" in p
    assert "held" not in p.lower() and "heldout" not in p.lower()       # never hints at the judges' photos
    assert "Stop when it is your best" not in p


def test_camera_fit_reachable_where_the_prompt_points():
    for name in ("camera_fit.py", "photo_trace.py", "shape_prep.py", "solid_helpers.py"):
        assert (harness.SKILL_SCRIPTS / name).is_file(), name
    cmd = build_command({"harness": "claude-cli", "model": "m"}, harness.TOOL_DIR, 60)
    tools = cmd[cmd.index("--tools") + 1].split(",")
    assert "Bash" in tools and "Read" in tools                # runs `py` with the helpers, opens the overlay PNGs


# --- context (2026-11-12): this runner builds from scratch only ---


def test_scratch_prompt_never_mentions_a_car_file():
    p = fill_prompt(EXAM, max_turns=60, max_minutes=45)
    assert "car.glb" not in p


def test_build_prompt_sha_folds_line_endings(tmp_path, monkeypatch):
    (tmp_path / "prompts").mkdir()
    for name, text in (("build.md", b"b\n"), ("method.md", b"m\n")):
        (tmp_path / "prompts" / name).write_bytes(text)
    monkeypatch.setattr(harness, "TOOL_DIR", tmp_path)
    build = harness.build_prompt_sha()
    assert len(build) == 8
    (tmp_path / "prompts" / "method.md").write_bytes(b"m\r\n")
    assert harness.build_prompt_sha() == build
    (tmp_path / "prompts" / "method.md").write_bytes(b"m2\n")
    assert harness.build_prompt_sha() != build


def test_run_builder_passes_the_brief_to_the_cli(tmp_path, monkeypatch):
    seen = {}

    def fake_cli(cmd, prompt, cwd, max_minutes, codex_cap=None, env=None):
        seen["prompt"] = prompt
        return json.dumps({"type": "result", "is_error": False, "num_turns": 2, "usage": {}}), "", None

    monkeypatch.setattr(harness, "run_cli", fake_cli)
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    harness.run_builder({"harness": "claude-cli", "model": "m"}, EXAM, tmp_path, 5, 1)
    assert seen["prompt"] == fill_prompt(EXAM, 5, 1)


def test_brief_names_the_running_python_not_the_launcher():
    import sys
    p = fill_prompt(EXAM, 60, 45)
    assert f'"{sys.executable}" "{harness.TOOL_DIR / "look.py"}"' in p
    assert 'py "' not in p and "{python}" not in p
    assert str(harness.TOOL_DIR / "method_scripts") in p


def test_fill_prompt_has_no_context_argument():
    with pytest.raises(TypeError):
        fill_prompt(EXAM, 60, 45, context="scratch")


def test_run_cli_never_hands_a_per_use_key_to_the_ai_tool(tmp_path, monkeypatch):
    import settings
    for k in settings.PAID_ENV + settings.CODEX_KEY_ENV:
        monkeypatch.setenv(k, "k")
    seen = {}

    class Started(Exception):
        pass

    def fake_popen(cmd, **kw):
        seen.update(kw)
        raise Started
    monkeypatch.setattr(harness.subprocess, "Popen", fake_popen)
    with pytest.raises(Started):
        harness.run_cli(["claude", "-p"], "hi", tmp_path, max_minutes=1)
    env = seen["env"]
    assert not [k for k in env if k.upper() in settings.PAID_ENV + settings.CODEX_KEY_ENV]
    assert "PATH" in {k.upper() for k in env}


# Seen on a tester's laptop, 2026-11-13 (Claude Code 2.1.323): one builder session wrote TWO result lines. The first
# is the build (35 turns, 18 minutes); the second is a 22-second turn the tool starts by itself when a background
# task of the builder reports back. Taking the last line recorded the build as "2 turns".
def _result(**kw):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok", **kw})


def test_parse_claude_counts_every_result_line_of_the_session():
    out = "\n".join([_result(num_turns=35, usage={"input_tokens": 10, "output_tokens": 18883, "service_tier": "standard"}),
                     _result(num_turns=2, origin="task-notification", usage={"input_tokens": 3, "output_tokens": 40})])
    r = parse_claude(out)
    assert r["status"] == "done" and r["turns"] == 37
    assert r["usage"]["output_tokens"] == 18923 and r["usage"]["input_tokens"] == 13


def test_parse_claude_turn_cap_on_an_earlier_result_line_is_still_the_cap():
    out = "\n".join([json.dumps({"type": "result", "is_error": True, "subtype": "error_max_turns", "num_turns": 60}),
                     _result(num_turns=2, origin="task-notification")])
    r = parse_claude(out)
    assert r["status"] == "failed: cap" and r["turns"] == 62


def test_parse_claude_lost_connection_after_a_working_turn_keeps_its_usage():
    out = "\n".join([_result(num_turns=30, usage={"output_tokens": 18883}),
                     json.dumps({"type": "result", "subtype": "success", "is_error": True, "num_turns": 1,
                                 "result": "API Error: Can't reach the API server (ENOTFOUND)",
                                 "usage": {"output_tokens": 0}})])
    r = parse_claude(out)
    assert r["status"] == "paused" and "could not sign in or connect" in r["error"]
    assert r["turns"] == 31 and r["usage"]["output_tokens"] == 18883


def test_parse_claude_an_error_line_decides_even_when_a_later_line_is_fine():
    out = "\n".join([json.dumps({"type": "result", "is_error": True, "result": "boom", "num_turns": 4}),
                     _result(num_turns=2, origin="task-notification")])
    assert parse_claude(out)["status"] == "failed: crash"


def test_parse_claude_one_result_line_hands_its_usage_on_unchanged():
    u = {"output_tokens": 5, "service_tier": "standard", "cache_creation": {"a": 1}}
    assert parse_claude(_result(num_turns=3, usage=u))["usage"] == u
