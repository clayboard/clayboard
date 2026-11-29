"""agy-cli (Google Antigravity CLI, Gemini) judge harness: command line, stream-json answer, blindness audit,
quota pause, grader version."""
import json

import pytest

import grade
import harness
import paths

AGY = {"id": "gemini-grader", "harness": "agy-cli", "model": "gemini-3.8-flash-high", "calls": 2}
CLAUDE = {"id": "claude-grader", "harness": "claude-cli", "model": "claude-opus-5-5", "calls": 2}
CODEX = {"id": "gpt-grader", "harness": "codex-cli", "model": "gpt-x", "calls": 2, "effort": "high"}
DEFECTS = json.loads((paths.DEFAULTS / "defect-types.json").read_text(encoding="utf-8"))
FILES = ["renders/abc123/front.png", "photos/p1.jpg"]


def _step(i, state, name="read_file", **params):
    return {"event": "step_update", "step_update": {"conversation_id": "c", "step_index": i, "state": state,
                                                    "step_type": "tool", "tool_name": name,
                                                    "tool_info": {"name": name, "parameters": params}}}


def _stream(packet, answer="the answer", reads=FILES, extra=(), status="SUCCESS"):
    ev = [{"event": "init", "conversation_id": "c", "init": {"model": "m", "tools": ["view_file"]}}]
    i = 2
    for f in reads:
        p = str(packet / f).replace("/", "\\")              # agy reports Windows paths as the model wrote them
        ev += [_step(i, "ACTIVE", Path=p), _step(i, "DONE", Path=p)]
        i += 1
    ev += list(extra)
    ev.append({"event": "result", "result": {"conversation_id": "c", "status": status, "response": answer,
                                             "num_turns": 1, "usage": {}}})
    return "\n".join(json.dumps(e) for e in ev)


# ---------------------------------------------------------------- command line

def test_agy_command_line(tmp_path):
    cmd = grade.grade_command(AGY, tmp_path, FILES, max_turns=15, exe="agy.exe")
    assert cmd[0] == "agy.exe" and cmd[cmd.index("--model") + 1] == "gemini-3.8-flash-high"
    assert cmd[cmd.index("--output-format") + 1] == "stream-json" and "--disable-slash-commands" in cmd
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert settings == grade.AGY_JUDGE_SETTINGS
    assert {"command(*)", "write_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)"} <= set(
        settings["permissions"]["deny"])
    assert not settings["permissions"].get("allow")         # read_file is never widened by an allow rule
    assert not any(a.startswith(("-p", "--print", "--dangerously")) for a in cmd)   # prompt: call_judge adds it
    assert not any(f in cmd for f in FILES) and "--effort" not in cmd


def test_agy_command_effort_only_when_set(tmp_path):
    cmd = grade.grade_command(dict(AGY, effort="high"), tmp_path, FILES, 15, exe="agy.exe")
    assert cmd[cmd.index("--effort") + 1] == "high"


def test_agy_exe_resolution(monkeypatch):
    monkeypatch.setenv("CLAYBOARD_AGY_EXE", r"D:\x\agy.exe")
    monkeypatch.setattr("shutil.which", lambda n: r"C:\path\agy.exe")
    assert grade.agy_exe() == r"D:\x\agy.exe"
    monkeypatch.delenv("CLAYBOARD_AGY_EXE")
    assert grade.agy_exe() == r"C:\path\agy.exe"
    monkeypatch.setattr("shutil.which", lambda n: None)
    assert grade.agy_exe() == str(paths.AGY_EXE_DEFAULT) and grade.agy_exe().endswith("agy.exe")


def test_agy_prompt_tells_it_to_open_every_image():
    p = grade.fill_grade_prompt(AGY, "abc123", FILES, DEFECTS)
    assert "view_file" in p and "every" in p and all(f in p for f in FILES)


def test_call_judge_agy_passes_prompt_as_argument(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\agy.exe")
    monkeypatch.delenv("CLAYBOARD_AGY_EXE", raising=False)
    seen = {}

    def fake_run(cmd, prompt, cwd, max_minutes, codex_cap=None):
        seen.update(cmd=cmd, stdin=prompt, cap=codex_cap, cwd=cwd)
        return _stream(tmp_path.resolve(), answer="graded"), "", None
    monkeypatch.setattr(grade.harness, "run_cli", fake_run)
    assert grade.call_judge(AGY, tmp_path, "abc123", FILES, DEFECTS, 15, 5) == "graded"
    last = seen["cmd"][-1]
    assert last.startswith("--print=") and "abc123" in last and "view_file" in last
    assert seen["stdin"] == "" and seen["cap"] is None and seen["cwd"] == tmp_path
    assert seen["cmd"][:-1] == grade.grade_command(AGY, tmp_path, FILES, 15)


# ---------------------------------------------------------------- answer + blindness audit

def test_agy_answer_ok(tmp_path):
    pk = tmp_path.resolve()
    assert grade.answer_text(AGY, _stream(pk, answer='{"x": 1}'), "", packet=pk, files=FILES) == '{"x": 1}'
    assert grade.agy_opened(_stream(pk), pk) == set(FILES)


def test_agy_answer_relative_and_forward_slash_paths(tmp_path):
    pk = tmp_path.resolve()
    extra = [_step(9, "DONE", Path="photos/p1.jpg"), _step(10, "DONE", "list_dir", DirectoryPath=str(pk))]
    out = _stream(pk, reads=FILES[:1], extra=extra)
    assert grade.answer_text(AGY, out, packet=pk, files=FILES) == "the answer"


def test_agy_answer_rejects_read_outside_packet(tmp_path):
    pk = (tmp_path / "pk").resolve()
    pk.mkdir()
    outside = [_step(9, "DONE", Path=str(tmp_path / "builder-log.txt"))]
    with pytest.raises(ValueError, match="outside the packet"):
        grade.answer_text(AGY, _stream(pk, extra=outside), packet=pk, files=FILES)
    sneaky = [_step(9, "DONE", Path="..\\builder-log.txt")]
    with pytest.raises(ValueError, match="outside the packet"):
        grade.answer_text(AGY, _stream(pk, extra=sneaky), packet=pk, files=FILES)


def test_agy_answer_denied_outside_read_is_harmless(tmp_path):
    pk = (tmp_path / "pk").resolve()
    pk.mkdir()
    denied = [_step(9, "ACTIVE", Path=str(tmp_path / "x.txt")), _step(9, "ERROR", Path=str(tmp_path / "x.txt"))]
    assert grade.answer_text(AGY, _stream(pk, extra=denied), packet=pk, files=FILES) == "the answer"


def test_agy_answer_rejects_other_tools(tmp_path):
    pk = tmp_path.resolve()
    for name in ("search_web", "generate_image", "run_command", "invoke_subagent", "open_browser_url"):
        with pytest.raises(ValueError, match="used tool"):
            grade.answer_text(AGY, _stream(pk, extra=[_step(9, "DONE", name, Query="x")]), packet=pk, files=FILES)


def test_agy_answer_rejects_unopened_image(tmp_path):
    pk = tmp_path.resolve()
    with pytest.raises(ValueError, match="did not open 1 of 2"):
        grade.answer_text(AGY, _stream(pk, reads=FILES[:1]), packet=pk, files=FILES)


@pytest.mark.parametrize("out", ["", "not json\n", json.dumps({"event": "init", "init": {}})])
def test_agy_answer_without_result(out, tmp_path):
    with pytest.raises(ValueError):
        grade.answer_text(AGY, out, packet=tmp_path, files=FILES)


def test_agy_answer_empty_response_after_soft_deny(tmp_path):
    pk = tmp_path.resolve()
    out = _stream(pk, answer="")
    with pytest.raises(ValueError, match="empty answer"):
        grade.answer_text(AGY, out, "jetski: no output produced - a tool required the \"command\" permission",
                          packet=pk, files=FILES)


def test_agy_answer_quota_word_in_the_model_answer_is_not_a_limit(tmp_path):
    pk = tmp_path.resolve()
    text = '{"why": "the quota of spokes hit a rate limit of 429 per wheel"}'
    assert grade.answer_text(AGY, _stream(pk, answer=text), packet=pk, files=FILES) == text


# ---------------------------------------------------------------- usage limit -> paused

@pytest.mark.parametrize("msg", ["You have exhausted your quota on this model.", "RESOURCE_EXHAUSTED",
                                 "QUOTA_EXHAUSTED", "HTTP 429 Too Many Requests", "rate limit exceeded",
                                 "model gemini-3.8-flash-high is out of quota until 21:00"])
def test_agy_limited_words(msg):
    assert harness.agy_limited(msg)


@pytest.mark.parametrize("msg", ["", "jetski: no output produced", "permission check failed", "port 4290"])
def test_agy_not_limited(msg):
    assert not harness.agy_limited(msg)


def test_agy_failed_result_with_quota_is_a_pause(tmp_path):
    out = json.dumps({"event": "result", "result": {"status": "ERROR", "response": "",
                                                    "error": "RESOURCE_EXHAUSTED: quota"}})
    with pytest.raises(grade.LimitHit):
        grade.answer_text(AGY, out, packet=tmp_path, files=FILES)


def test_agy_error_event_with_quota_is_a_pause(tmp_path):
    out = "\n".join([json.dumps({"event": "error", "error": {"message": "You have exhausted your quota on this model."}}),
                     json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": ""}})])
    with pytest.raises(grade.LimitHit):
        grade.answer_text(AGY, out, packet=tmp_path, files=FILES)


def test_agy_failed_result_without_quota_is_malformed(tmp_path):
    out = json.dumps({"event": "result", "result": {"status": "ERROR", "error": "internal"}})
    with pytest.raises(ValueError, match="judge error"):
        grade.answer_text(AGY, out, packet=tmp_path, files=FILES)


@pytest.mark.parametrize("events", [
    [{"event": "error", "error": {"message": "401 Unauthorized: Failed to authenticate"}},
     {"event": "result", "result": {"status": "ERROR", "response": ""}}],
    [{"event": "result", "result": {"status": "ERROR", "error": "getaddrinfo ENOTFOUND example.invalid"}}],
])
def test_agy_sign_in_or_connection_error_is_unreachable_not_a_bad_answer(tmp_path, events):
    """Review finding: the agy judge still counted a refused sign-in as a bad answer (retried, then "too few
    usable answers"). Its real wording is not known yet; the shared patterns are matched in its error events,
    failed results and stderr, never in the model's answer."""
    out = "\n".join(json.dumps(e) for e in events)
    with pytest.raises(grade.JudgeUnreachable):
        grade.answer_text(AGY, out, packet=tmp_path, files=FILES)


def test_agy_no_result_and_a_sign_in_error_on_stderr_is_unreachable(tmp_path):
    with pytest.raises(grade.JudgeUnreachable):
        grade.answer_text(AGY, json.dumps({"event": "init"}), "Error: Failed to authenticate", packet=tmp_path,
                          files=FILES)


def test_call_judge_agy_stderr_quota_with_no_output_pauses(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\agy.exe")
    monkeypatch.setattr(grade.harness, "run_cli",
                        lambda *a, **k: ("", "Error: 429 RESOURCE_EXHAUSTED: You have exhausted your quota", None))
    with pytest.raises(grade.LimitHit):
        grade.call_judge(AGY, tmp_path, "abc123", FILES, DEFECTS, 15, 5)


def test_run_panel_pauses_on_agy_quota(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\agy.exe")
    monkeypatch.setattr(grade.harness, "run_cli",
                        lambda *a, **k: (json.dumps({"event": "result", "result": {
                            "status": "ERROR", "error": "QUOTA_EXHAUSTED"}}), "", None))
    r = grade.run_panel(tmp_path, "abc123", FILES, {"panel": [AGY]}, DEFECTS)
    assert r["paused"] is True and r["raw"][0]["error"] == "usage limit" and r["grades"] == []


# ---------------------------------------------------------------- grader version

def _grader(tmp_path, panel):
    rubric = tmp_path / "grade.md"
    rubric.write_text("rubric {code}\n{how_to_open}\n", encoding="utf-8")
    dfile = tmp_path / "defect-types.json"
    dfile.write_text(json.dumps(DEFECTS), encoding="utf-8")
    return {"version": 2, "panel": panel}, rubric, dfile


def test_grader_version_covers_agy_knobs(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: None)
    g, rubric, dfile = _grader(tmp_path, [CLAUDE, CODEX])
    base = grade.grader_version(g, rubric, dfile)
    g["panel"] = [CLAUDE, CODEX, dict(AGY)]
    v = grade.grader_version(g, rubric, dfile)
    assert v != base
    g["panel"][2]["model"] = "gemini-3.7-flash"
    assert grade.grader_version(g, rubric, dfile) != v
    g["panel"][2]["model"] = AGY["model"]
    assert grade.grader_version(g, rubric, dfile) == v
    monkeypatch.setattr(grade, "AGY_JUDGE_SETTINGS", {"permissions": {"deny": ["command(*)"]}})
    assert grade.grader_version(g, rubric, dfile) != v
    monkeypatch.undo()
    monkeypatch.setattr("shutil.which", lambda n: None)
    monkeypatch.setattr(grade, "AGY_JUDGE_TOOLS", grade.AGY_JUDGE_TOOLS + ("search_web",))
    assert grade.grader_version(g, rubric, dfile) != v
    monkeypatch.undo()
    monkeypatch.setitem(grade.HOW_TO_OPEN, "agy-cli", "Look.")
    assert grade.grader_version(g, rubric, dfile) != v


def test_agy_knobs_do_not_move_a_panel_without_agy(tmp_path, monkeypatch):
    g, rubric, dfile = _grader(tmp_path, [CLAUDE, CODEX])
    monkeypatch.setattr("shutil.which", lambda n: None)
    base = grade.grader_version(g, rubric, dfile)
    monkeypatch.setattr(grade, "AGY_JUDGE_SETTINGS", {})
    monkeypatch.setitem(grade.HOW_TO_OPEN, "agy-cli", "Look.")
    assert grade.grader_version(g, rubric, dfile) == base


def test_grader_version_independent_of_agy_exe_location(tmp_path, monkeypatch):
    g, rubric, dfile = _grader(tmp_path, [AGY])
    monkeypatch.setenv("CLAYBOARD_AGY_EXE", r"D:\one\agy.exe")
    v = grade.grader_version(g, rubric, dfile)
    monkeypatch.setenv("CLAYBOARD_AGY_EXE", r"E:\two\agy.exe")
    assert grade.grader_version(g, rubric, dfile) == v
