import json
import pathlib
import re

import pytest
from PIL import Image, PngImagePlugin

import grade
import graderfix
import paths
from render import VIEWS

RUN_ID = "2026-11-12-claude-fable-5-2-cold"
FORBIDDEN = ("claude", "fable", "cold", "warm", RUN_ID.lower(), "heldout", "held-out", "2026-11-12")


def _png_with_text(p, text="claude-fable-5-2"):
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", text)
    info.add_text("Source", f"Blender {RUN_ID}")
    Image.new("RGB", (8, 8), "gray").save(p, pnginfo=info)


def _jpeg_with_exif(p, text="claude-fable-5-2 cold"):
    exif = Image.Exif()
    exif[0x010E] = text            # ImageDescription
    exif[0x0131] = "claude-fable-5-2"   # Software
    Image.new("RGB", (8, 8), "white").save(p, exif=exif.tobytes())


def make_run(tmp, part="caliper"):
    run_dir = tmp / "runs" / RUN_ID
    rd = run_dir / part / "renders"
    rd.mkdir(parents=True)
    for v in VIEWS:
        _png_with_text(rd / f"{v}.png")
    ex = tmp / "exam" / part
    (ex / "photos").mkdir(parents=True)
    _jpeg_with_exif(ex / "photos" / "builder-claude.jpg")
    _jpeg_with_exif(ex / "photos" / "heldout-1.jpg")
    Image.new("RGBA", (8, 8)).save(ex / "photos" / "heldout-2.png", pnginfo=PngImagePlugin.PngInfo())
    exam = {"part_id": part, "dir": ex, "builder_photos": ["photos/builder-claude.jpg"],
            "heldout_photos": ["photos/heldout-1.jpg", "photos/heldout-2.png"]}
    return run_dir, exam


@pytest.fixture
def packets(tmp_path, monkeypatch):
    root = tmp_path / "bench-tmp" / "packets"
    monkeypatch.setattr(paths, "PACKETS_ROOT", root)
    return root


def test_packet_is_blind(tmp_path, packets):
    run_dir, exam = make_run(tmp_path)
    assert b"claude-fable-5-2" in (run_dir / "caliper" / "renders" / "front.png").read_bytes()   # inputs leak
    assert b"claude-fable-5-2" in (exam["dir"] / "photos" / "heldout-1.jpg").read_bytes()
    packet, code = grade.make_packet(run_dir, "caliper", exam)
    files = [p for p in packet.rglob("*") if p.is_file()]
    assert len(files) == 8 + 3
    for p in files:
        rel = p.relative_to(packet).as_posix().lower()
        assert not any(f in rel for f in FORBIDDEN), rel
        raw = p.read_bytes().lower()
        assert not any(f.encode() in raw for f in FORBIDDEN), rel     # text chunks, EXIF, XMP, anything
        with Image.open(p) as im:
            assert len(im.getexif()) == 0, rel
            assert not getattr(im, "text", {}), rel
    assert sorted(p.name for p in (packet / "photos").iterdir()) == ["p1.jpg", "p2.jpg", "p3.jpg"]
    assert sorted(p.name for p in (packet / "renders" / code).iterdir()) == sorted(f"{v}.png" for v in VIEWS)


def test_key_outside_packet_maps_code_back(tmp_path, packets):
    run_dir, exam = make_run(tmp_path)
    packet, code = grade.make_packet(run_dir, "caliper", exam)
    key = run_dir / "grading" / "key.json"
    assert not key.resolve().is_relative_to(packet.resolve())
    assert json.loads(key.read_text(encoding="utf-8"))[code] == {"run_id": RUN_ID, "part_id": "caliper"}


def test_two_packets_differ_and_live_outside_home(tmp_path, packets):
    run_dir, exam = make_run(tmp_path)
    p1, c1 = grade.make_packet(run_dir, "caliper", exam)
    p2, c2 = grade.make_packet(run_dir, "caliper", exam)
    assert c1 != c2 and p1 != p2
    key = json.loads((run_dir / "grading" / "key.json").read_text(encoding="utf-8"))
    assert set(key) >= {c1, c2}
    assert not paths.PACKETS_ROOT.is_relative_to(paths.HOME)


def test_real_packets_root_outside_home():
    assert not paths.PACKETS_ROOT.is_relative_to(paths.HOME)


def test_real_packets_root_not_beside_builder_jobs():
    """A packet must not sit next to jobs/<run>/builder-log.txt (its first line names the builder's model)."""
    jobs_parent = paths.JOBS_ROOT.parent.resolve()
    root = paths.PACKETS_ROOT.resolve()
    assert not root.is_relative_to(jobs_parent) and not jobs_parent.is_relative_to(root)
    assert "bench" not in root.as_posix().lower()


def test_packet_folder_is_random_under_root(tmp_path, packets):
    run_dir, exam = make_run(tmp_path)
    p1, _ = grade.make_packet(run_dir, "caliper", exam)
    assert p1.parent == packets and len(p1.name) >= 8


def test_packet_removed_when_copy_fails(tmp_path, packets, monkeypatch):
    run_dir, exam = make_run(tmp_path)
    real = grade._clean_copy
    n = []

    def flaky(src, dst, photo):
        n.append(1)
        if len(n) == 3:
            raise OSError("disk full")
        real(src, dst, photo)
    monkeypatch.setattr(grade, "_clean_copy", flaky)
    with pytest.raises(OSError):
        grade.make_packet(run_dir, "caliper", exam)
    assert not packets.exists() or not any(packets.iterdir())
    assert not (run_dir / "grading" / "key.json").exists()


def test_missing_exam_photo_is_not_missing_renders(tmp_path, packets):
    run_dir, exam = make_run(tmp_path)
    (exam["dir"] / "photos" / "heldout-1.jpg").unlink()
    with pytest.raises(grade.ExamPhotosMissing):
        grade.make_packet(run_dir, "caliper", exam)
    assert not issubclass(grade.ExamPhotosMissing, FileNotFoundError)


def test_packet_refuses_missing_render(tmp_path, packets):
    run_dir, exam = make_run(tmp_path)
    (run_dir / "caliper" / "renders" / "close-3.png").unlink()
    with pytest.raises(FileNotFoundError):
        grade.make_packet(run_dir, "caliper", exam)


# ---------------------------------------------------------------- Task 14: parse, combine, panel

DEFECTS = json.loads((paths.DEFAULTS / "defect-types.json").read_text(encoding="utf-8"))
ITEMS = ("proportions", "real_parts", "depth", "surface", "features", "completeness")


def answer(overall=6, item=5, defects=("faceted",), p2=True, p05=False, code="abc123"):
    return {"code": code, "scores": {k: {"score": item, "why": "w"} for k in ITEMS}, "overall": overall,
            "defects": [{"type": t, "what": "x"} for t in defects], "pass_2m": p2, "pass_05m": p05}


def test_parse_grade_finds_json_after_chatter():
    text = "I opened every file.\n```json\n" + json.dumps(answer(overall=7)) + "\n```\nDone {not json}"
    g = grade.parse_grade(text, DEFECTS)
    assert g["overall"] == 7 and g["scores"]["depth"]["score"] == 5


def test_parse_grade_takes_last_object():
    text = json.dumps(answer(overall=2)) + "\nOn reflection:\n" + json.dumps(answer(overall=4))
    assert grade.parse_grade(text, DEFECTS)["overall"] == 4


@pytest.mark.parametrize("bad", [
    lambda a: a.update(overall=11),
    lambda a: a["scores"]["depth"].update(score=11),
    lambda a: a["scores"]["depth"].update(score=-1),
    lambda a: a["scores"]["depth"].update(score=True),
    lambda a: a["scores"].pop("surface"),
    lambda a: a["defects"].append({"type": "ugly", "what": "x"}),
    lambda a: a.update(pass_2m="yes"),
    lambda a: a.pop("pass_05m"),
])
def test_parse_grade_rejects(bad):
    a = answer()
    bad(a)
    with pytest.raises(ValueError):
        grade.parse_grade(json.dumps(a), DEFECTS)


def test_parse_grade_no_json():
    with pytest.raises(ValueError):
        grade.parse_grade("I could not open the files.", DEFECTS)


def test_combine_medians_and_spread():
    gs = [answer(overall=o, item=i, defects=d) for o, i, d in
          [(4, 3, ("faceted",)), (6, 5, ("faceted", "no-depth")), (7, 6, ("no-depth",)), (8, 9, ("faceted",))]]
    r = grade.combine(gs)
    assert r["status"] == "graded" and r["valid_calls"] == 4
    assert r["overall"] == 6.5 and r["spread"] == 4
    assert r["scores"]["depth"] == 5.5
    assert r["defects"] == {"faceted": 3, "no-depth": 2}


def test_combine_counts_a_defect_once_per_call():
    r = grade.combine([answer(defects=("faceted", "faceted"))] * 3)
    assert r["defects"] == {"faceted": 3}


def test_combine_two_valid_is_ungraded():
    r = grade.combine([answer(), answer()])
    assert r["status"] == "ungraded" and r["valid_calls"] == 2 and r.get("overall") is None


def test_combine_pass_needs_strict_majority():
    gs = [answer(p2=True, p05=True), answer(p2=True, p05=True), answer(p2=False, p05=True), answer(p2=False)]
    r = grade.combine(gs)
    assert r["pass_2m"] is False            # 2-2 tie
    assert r["pass_05m"] is True            # 3-1
    assert grade.combine(gs[:3])["pass_2m"] is True   # 2-1


def test_flag_unstable():
    assert grade.flag_unstable(9, {"unstable_spread": None}) is False
    assert grade.flag_unstable(3, {"unstable_spread": 2}) is True
    assert grade.flag_unstable(2, {"unstable_spread": 2}) is False


CODEX = {"id": "gpt-grader", "harness": "codex-cli", "model": "gpt-x", "calls": 2, "effort": "high"}
CLAUDE = {"id": "claude-grader", "harness": "claude-cli", "model": "claude-opus-5-5", "calls": 2}


def test_codex_grade_command_images_before_flags(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\npm\codex.cmd")
    files = ["renders/abc123/front.png", "renders/abc123/rear.png", "photos/p1.jpg"]
    cmd = grade.grade_command(CODEX, tmp_path, files, max_turns=15)
    idx = [i for i, a in enumerate(cmd) if a == "-i"]
    assert [cmd[i + 1] for i in idx] == files
    last = idx[-1] + 1
    assert last < cmd.index("--json") and last < cmd.index("-m")
    assert cmd[last + 1].startswith("-")                          # a flag ends the -i list
    assert not any(a in files for a in cmd[last + 1:])
    assert cmd[-1] == "-" and cmd[cmd.index("-s") + 1] == "read-only"
    assert 'model_reasoning_effort="high"' in cmd and cmd[cmd.index("-m") + 1] == "gpt-x"
    assert "-o" not in cmd       # nothing written into the packet: a later judge could read an earlier answer


def test_claude_grade_command_read_only(tmp_path):
    cmd = grade.grade_command(CLAUDE, tmp_path, ["photos/p1.jpg"], max_turns=15)
    assert cmd[cmd.index("--tools") + 1] == "Read" and "-i" not in cmd     # the files are listed: no Glob
    assert cmd[cmd.index("--allowedTools") + 1] == "Read"
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5" and "--safe-mode" in cmd
    assert "--restricted" in cmd                     # file tools confined to the working dir (the packet)
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"             # anything else is denied, never asked
    assert "acceptEdits" not in cmd and "Glob" not in " ".join(cmd)


def test_codex_grade_command_has_no_tools(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\npm\codex.cmd")
    cmd = grade.grade_command(CODEX, tmp_path, ["photos/p1.jpg"], max_turns=15)
    off = {cmd[i + 1] for i, a in enumerate(cmd) if a == "--disable"}
    assert {"shell_tool", "unified_exec", "view_image", "browser_use", "computer_use", "apps", "plugins"} <= off
    assert cmd[cmd.index("-s") + 1] == "read-only"


def test_call_judge_codex_cap_is_zero(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: r"C:\npm\codex.cmd")
    seen = {}

    def fake_run(cmd, prompt, cwd, max_minutes, codex_cap=None):
        seen.update(cap=codex_cap, cwd=cwd)
        return json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "hi"}}), "", None
    monkeypatch.setattr(grade.harness, "run_cli", fake_run)
    assert grade.call_judge(CODEX, tmp_path, "abc123", ["photos/p1.jpg"], DEFECTS, 15, 5) == "hi"
    assert seen == {"cap": 0, "cwd": tmp_path}


def _grader_files(tmp_path, defects=None):
    rubric = tmp_path / "grade.md"
    rubric.write_text("rubric {code}\n", encoding="utf-8")
    dfile = tmp_path / "defect-types.json"
    dfile.write_text(json.dumps(defects or DEFECTS), encoding="utf-8")
    g = {"version": 1, "panel": [CLAUDE, CODEX], "rubric_sha": grade.text_sha(rubric),
         "defects_sha": grade.text_sha(dfile), "unstable_spread": None, "drift_delta": None, "anchors": []}
    gfile = tmp_path / "grader.json"
    gfile.write_text(json.dumps(g), encoding="utf-8")
    return gfile, rubric, dfile


def test_grader_version_changes_with_defects(tmp_path):
    gfile, rubric, dfile = _grader_files(tmp_path)
    g = json.loads(gfile.read_text(encoding="utf-8"))
    v1 = grade.grader_version(g, rubric, dfile)
    assert v1.startswith("v1-") and len(v1) == 3 + 8
    dfile.write_text(json.dumps(DEFECTS + ["new-type"]), encoding="utf-8")
    assert grade.grader_version(g, rubric, dfile) != v1


def test_grader_version_changes_with_panel_model(tmp_path):
    gfile, rubric, dfile = _grader_files(tmp_path)
    g = json.loads(gfile.read_text(encoding="utf-8"))
    v1 = grade.grader_version(g, rubric, dfile)
    g["panel"][1] = {**CODEX, "model": "gpt-y"}
    assert grade.grader_version(g, rubric, dfile) != v1


def test_grader_version_changes_with_how_to_open(tmp_path, monkeypatch):
    gfile, rubric, dfile = _grader_files(tmp_path)
    rubric.write_text("rubric {code}\n{how_to_open}\n", encoding="utf-8")
    g = json.loads(gfile.read_text(encoding="utf-8"))
    v1 = grade.grader_version(g, rubric, dfile)
    monkeypatch.setitem(grade.HOW_TO_OPEN, "codex-cli", "Something else.")
    assert grade.grader_version(g, rubric, dfile) != v1


@pytest.mark.parametrize("change", [
    lambda g, m: g["panel"][1].update(calls=3),
    lambda g, m: g["panel"][1].update(effort="low"),
    lambda g, m: g["panel"][0].update(harness="codex-cli"),
    lambda g, m: m.setattr(grade, "MIN_VALID", 2),
    lambda g, m: m.setattr(grade, "TRIES", 5),
    lambda g, m: m.setattr(grade, "JUDGE_CODEX_CAP", 1),
    lambda g, m: m.setattr(grade.harness, "build_command", lambda *a, **k: ["x", "--new-flag"]),
])
def test_grader_version_covers_calls_harness_and_constants(tmp_path, monkeypatch, change):
    monkeypatch.setattr("shutil.which", lambda n: None)
    gfile, rubric, dfile = _grader_files(tmp_path)
    g = json.loads(gfile.read_text(encoding="utf-8"))
    v1 = grade.grader_version(g, rubric, dfile)
    change(g, monkeypatch)
    assert grade.grader_version(g, rubric, dfile) != v1


def test_grader_version_is_for_the_effective_panel(tmp_path):
    gfile, rubric, dfile = _grader_files(tmp_path)
    g = {**json.loads(gfile.read_text(encoding="utf-8")), "swap": {"claude-opus-5-5": "claude-fable-5-2"}}
    opus_panel, _ = grade.panel_for(g, "claude-opus-5-5")
    fable_panel, _ = grade.panel_for(g, "claude-fable-5-2")
    v_opus = grade.grader_version(g, rubric, dfile, panel=opus_panel)
    assert v_opus != grade.grader_version(g, rubric, dfile, panel=fable_panel)
    assert grade.grader_version(g, rubric, dfile, panel=fable_panel) == grade.grader_version(g, rubric, dfile)


def test_line_endings_do_not_change_sha(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"x\ny\n")
    b.write_bytes(b"x\r\ny\r\n")
    assert grade.text_sha(a) == grade.text_sha(b)


def test_load_grader_refuses_changed_rubric(tmp_path):
    gfile, rubric, dfile = _grader_files(tmp_path)
    assert grade.load_grader(gfile, rubric, dfile)["version"] == 1
    rubric.write_text("rubric changed {code}\n", encoding="utf-8")
    with pytest.raises(grade.GraderChanged):
        grade.load_grader(gfile, rubric, dfile)


def test_test_grader_matches_shipped_files(tmp_path):
    gfile = tmp_path / "grader.json"
    gfile.write_text(json.dumps(graderfix.grader()), encoding="utf-8")
    g = grade.load_grader(gfile)
    assert g["panel"][0]["model"] == "claude-opus-5-5"
    assert all(m["model"] and "<" not in m["model"] for m in g["panel"])


def test_no_grader_file_is_a_clear_refusal(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "GRADER_JSON", tmp_path / "grader.json")
    with pytest.raises(grade.NoGrader, match="calibrate"):
        grade.load_grader()
    monkeypatch.setattr(paths, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs" / "r1").mkdir(parents=True)
    (tmp_path / "runs" / "r1" / "run.json").write_text('{"parts": {}, "exam_version": "v1"}', encoding="utf-8")
    assert grade.main(["r1"]) == 2 and "calibrate" in capsys.readouterr().err


def test_answer_text_claude_and_codex():
    claude_out = "\n".join([json.dumps({"type": "system"}),
                            json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                        "result": "the answer", "num_turns": 3})])
    assert grade.answer_text(CLAUDE, claude_out) == "the answer"
    codex_out = "\n".join([json.dumps({"type": "thread.started"}),
                           json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "one"}}),
                           json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "two"}}),
                           json.dumps({"type": "turn.completed", "usage": {}})])
    assert grade.answer_text(CODEX, codex_out) == "one\ntwo"


def test_answer_text_usage_limit_raises():
    out = json.dumps({"type": "result", "is_error": True, "result": "Claude usage limit reached", "num_turns": 1})
    with pytest.raises(grade.LimitHit):
        grade.answer_text(CLAUDE, out)


def test_fill_grade_prompt_lists_files_and_keeps_json_braces():
    p = grade.fill_grade_prompt(CODEX, "abc123", ["renders/abc123/front.png", "photos/p1.jpg"], DEFECTS)
    assert "renders/abc123/front.png" in p and "photos/p1.jpg" in p and "attached" in p
    assert '"code": "abc123"' in p and "{code}" not in p and "{defect_types}" not in p
    assert "wrong-feature-shape" in p
    assert "Read tool" in grade.fill_grade_prompt(CLAUDE, "abc123", ["photos/p1.jpg"], DEFECTS)


def test_judge_is_told_what_was_asked_so_a_set_in_the_photos_is_not_counted_missing():
    """Owner check 2026-11-30: judges marked a single canard down as 'one of a set of four' because they never saw
    the brief. The exam's product line goes into the prompt; without one the block is left out entirely."""
    asked = "AutoTecknic canard: ONE piece only, the lower left one"
    p = grade.fill_grade_prompt(CLAUDE, "abc123", ["photos/p1.jpg"], DEFECTS, asked)
    assert asked in p and "do not count the others as missing" in p and "{asked}" not in p
    bare = grade.fill_grade_prompt(CLAUDE, "abc123", ["photos/p1.jpg"], DEFECTS)
    assert "{asked}" not in bare and "was asked to build" not in bare and "{product}" not in bare


def test_asked_text_is_one_short_line():
    t = grade.asked_text("line one\nline two\n\n" + "x" * 2000)
    product = t.split("asked to build: ", 1)[1].split("\n", 1)[0]
    assert "\n" not in product and len(product) == grade.MAX_ASKED and product.startswith("line one line two")


def test_run_panel_passes_the_brief_to_the_real_judge_call(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(grade, "call_judge", lambda *a, product=None: seen.append(product) or (_ for _ in ()).throw(
        grade.LimitHit("stop")))
    grade.run_panel(tmp_path, "abc123", ["photos/p1.jpg"], {"panel": [CLAUDE]}, DEFECTS, product="one canard")
    assert seen == ["one canard"]


def test_answer_template_has_no_sample_values():
    """The JSON template must not show values a judge can copy (0, false, ""): placeholders only."""
    t = (paths.TOOL_DIR / "prompts" / "grade.md").read_text(encoding="utf-8")
    tpl = t[t.index('{"code"'):]
    assert not re.search(r'"(score|overall)":\s*\d', tpl)
    assert not re.search(r'"pass_(2m|05m)":\s*(true|false)', tpl)
    assert '""' not in tpl


PANEL_G = {"panel": [CLAUDE, CODEX], "max_turns": 15, "call_max_minutes": 15}


def _scripted(script):
    calls = []

    def fake(member, *a, **k):
        calls.append(member["id"])
        item = script[member["id"]].pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    return fake, calls


def test_run_panel_retries_twice_then_drops(tmp_path):
    good = json.dumps(answer())
    script = {"claude-grader": ["junk", "junk", "junk", good],   # call 1 dropped after 3 tries; call 2 ok
              "gpt-grader": [good, "junk", good]}
    fake, calls = _scripted(script)
    r = grade.run_panel(tmp_path, "abc123", ["photos/p1.jpg"], PANEL_G, DEFECTS, call=fake)
    assert len(r["grades"]) == 3 and r["paused"] is False and r["dropped"] == 1
    assert calls.count("claude-grader") == 4 and calls.count("gpt-grader") == 3
    assert len(r["raw"]) == 7 and all(set(x) >= {"member", "call", "try", "text"} for x in r["raw"])


def test_run_panel_crash_counts_as_malformed(tmp_path):
    good = json.dumps(answer())
    fake, calls = _scripted({"claude-grader": [RuntimeError("boom"), good, good],
                             "gpt-grader": [good, good]})
    r = grade.run_panel(tmp_path, "abc123", ["photos/p1.jpg"], PANEL_G, DEFECTS, call=fake)
    assert len(r["grades"]) == 4


def test_run_panel_pauses_on_usage_limit(tmp_path):
    fake, _ = _scripted({"claude-grader": [grade.LimitHit("usage limit reached")],
                         "gpt-grader": [json.dumps(answer())] * 2})
    r = grade.run_panel(tmp_path, "abc123", ["photos/p1.jpg"], PANEL_G, DEFECTS, call=fake)
    assert r["paused"] is True


# Seen live 2026-11-13: every judge call of a calibration came back like this (is_error true, subtype "success").
SIGN_IN_403 = "Failed to authenticate. API Error: 403 Attention Required! | Cloudflare"


def test_answer_text_sign_in_error_is_unreachable_not_a_bad_answer():
    out = json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": SIGN_IN_403})
    with pytest.raises(grade.JudgeUnreachable, match="403"):
        grade.answer_text(CLAUDE, out)
    quoted = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                         "result": 'The part is stamped "Failed to authenticate". ' + json.dumps(answer())})
    assert "scores" in grade.answer_text(CLAUDE, quoted)            # a judge's own words are never an error
    crashed = json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "boom"})
    with pytest.raises(ValueError, match="judge error"):            # any other error: still a bad answer, retried
        grade.answer_text(CLAUDE, crashed)
    with pytest.raises(grade.JudgeUnreachable):                     # plain text, no events: the CLI's own error
        grade.answer_text(CLAUDE, "Invalid API key · Please run /login")
    talk = json.dumps({"type": "assistant", "message": "I could not log in: Failed to authenticate"})
    with pytest.raises(ValueError, match="no result line"):         # events but no result: a model's words, a crash
        grade.answer_text(CLAUDE, talk)


def test_answer_text_codex_sign_in_error_only_from_error_events():
    with pytest.raises(grade.JudgeUnreachable):
        grade.answer_text(CODEX, json.dumps({"type": "error", "message": "unexpected status 401 Unauthorized"}))
    with pytest.raises(ValueError, match="no agent_message"):
        grade.answer_text(CODEX, json.dumps({"type": "error", "message": "the model produced nothing"}))
    said = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "401 Unauthorized"}})
    assert grade.answer_text(CODEX, said) == "401 Unauthorized"


def test_call_judge_sign_in_error_on_stderr_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(grade.harness, "run_cli", lambda *a, **k: ("", "Error: " + SIGN_IN_403, None))
    with pytest.raises(grade.JudgeUnreachable):
        grade.call_judge(CLAUDE, tmp_path, "abc123", ["photos/p1.jpg"], DEFECTS, 5, 1)


def test_call_judge_sign_in_error_on_stderr_after_the_first_line(tmp_path, monkeypatch):
    """Review finding: with --verbose the CLI prints its init line first; a sign-in error that then arrives on
    stderr alone was still a bad answer. No result line + the tool's own stderr = the tool's failure."""
    init = json.dumps({"type": "system", "subtype": "init", "session_id": "s"}) + "\n"
    monkeypatch.setattr(grade.harness, "run_cli", lambda *a, **k: (init, "Error: " + SIGN_IN_403, None))
    with pytest.raises(grade.JudgeUnreachable):
        grade.call_judge(CLAUDE, tmp_path, "abc123", ["photos/p1.jpg"], DEFECTS, 5, 1)


def test_call_judge_with_no_answer_keeps_what_the_tool_said(tmp_path, monkeypatch):
    """A tool that never got as far as an answer (an option it does not know, a crash at start) used to leave only
    "no result line" behind. Its own words are the one clue, so they go into the error."""
    monkeypatch.setattr(grade.harness, "run_cli",
                        lambda *a, **k: ("", "error: unknown option '--restricted'\n(did you mean --strict?)", None))
    with pytest.raises(ValueError, match="no result line; the tool said: error: unknown option '--restricted'"):
        grade.call_judge(CLAUDE, tmp_path, "abc123", ["photos/p1.jpg"], DEFECTS, 5, 1)
    monkeypatch.setattr(grade.harness, "run_cli", lambda *a, **k: ("", "", None))
    with pytest.raises(ValueError, match="no result line$"):
        grade.call_judge(CLAUDE, tmp_path, "abc123", ["photos/p1.jpg"], DEFECTS, 5, 1)
    # a result with some other error is the judge's failure, whatever a warning on stderr says
    crashed = json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "boom"})
    monkeypatch.setattr(grade.harness, "run_cli", lambda *a, **k: (crashed, "warn: Failed to authenticate", None))
    with pytest.raises(ValueError, match="judge error"):
        grade.call_judge(CLAUDE, tmp_path, "abc123", ["photos/p1.jpg"], DEFECTS, 5, 1)


def test_run_panel_stops_at_once_when_a_judge_cannot_sign_in(tmp_path):
    """The live calibration made 24 calls against that error (4 calls x 3 tries x 2 stand-ins) and then read
    "too few usable answers". One failed call is enough to know: no retry, no further call."""
    fake, calls = _scripted({"claude-grader": [grade.JudgeUnreachable(SIGN_IN_403)] + [json.dumps(answer())] * 5,
                             "gpt-grader": [json.dumps(answer())] * 2})
    r = grade.run_panel(tmp_path, "abc123", ["photos/p1.jpg"], PANEL_G, DEFECTS, call=fake)
    assert calls.count("claude-grader") == 1
    assert "claude-grader" in r["unreachable"] and "403" in r["unreachable"]
    assert r["paused"] is False and r["dropped"] == 0
    assert [x["error"] for x in r["raw"] if x["member"] == "claude-grader"] == ["judge unreachable"]


def test_run_panel_names_no_unreachable_judge_when_all_answered(tmp_path):
    fake, _ = _scripted({"claude-grader": [json.dumps(answer())] * 2, "gpt-grader": [json.dumps(answer())] * 2})
    assert grade.run_panel(tmp_path, "abc123", ["photos/p1.jpg"], PANEL_G, DEFECTS, call=fake)["unreachable"] is None


def test_swap_builder_model_out_of_panel():
    g = {"panel": [CLAUDE, CODEX], "swap": {"claude-opus-5-5": "claude-fable-5-2"}}
    panel, swaps = grade.panel_for(g, builder_model="claude-opus-5-5")
    assert panel[0]["model"] == "claude-fable-5-2" and swaps == {"claude-grader": "claude-fable-5-2"}
    assert g["panel"][0]["model"] == "claude-opus-5-5"                 # config untouched
    panel, swaps = grade.panel_for(g, builder_model="claude-fable-5-2")
    assert panel[0]["model"] == "claude-opus-5-5" and swaps == {}
    with pytest.raises(ValueError):
        grade.panel_for(g, builder_model="gpt-x")          # no swap known: refuse, never self-grade


# ---------------------------------------------------------------- Task 15: grade.py CLI, unblind, result line

from exam import freeze_exam  # noqa: E402

CLI_PARTS = ("caliper", "wheel", "hood", "seat", "wing")


def _result_lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith("overall ")]


def _cli_env(tmp_path, monkeypatch, base_attr="RUNS_DIR"):
    exam_v = tmp_path / "exam" / "v1"
    exam_v.mkdir(parents=True)
    (exam_v / "pack.json").write_text(json.dumps({"id": "v1", "title": "test", "kind": "open",
                                                  "licence": "CC0-1.0"}), encoding="utf-8")
    for pid in CLI_PARTS:
        d = exam_v / pid
        (d / "photos").mkdir(parents=True)
        Image.new("RGB", (8, 8), "white").save(d / "photos" / "a.jpg")
        Image.new("RGB", (8, 8), "black").save(d / "photos" / "h.jpg")
        (d / "exam.json").write_text(json.dumps({
            "part_id": pid, "part_type": pid, "product": pid, "sizes_mm": {"x": 1, "y": 1, "z": 1},
            "sizes_source": "t", "builder_photos": ["photos/a.jpg"], "heldout_photos": ["photos/h.jpg"],
            "cameras": {}, "focus_points_mm": [[0, 0, 0]] * 3, "hashes": {}}), encoding="utf-8")
    freeze_exam(exam_v)
    runs, calib = tmp_path / "runs", tmp_path / "calibration"
    for attr, val in (("BUILTIN_PACKS", tmp_path / "exam"), ("USER_PACKS", tmp_path / "user-packs"),
                      ("HOME", tmp_path), ("RUNS_DIR", runs), ("CALIBRATION_DIR", calib),
                      ("PACKETS_ROOT", tmp_path / "bench-tmp" / "packets")):
        monkeypatch.setattr(paths, attr, val)
    # CLI tests start with no anchors and add their own
    real = graderfix.grader()
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {**real, "anchors": []})
    base = runs if base_attr == "RUNS_DIR" else calib
    run_dir = base / RUN_ID
    parts = {
        "caliper": {"status": "done", "contaminated": False, "resume": False, "grade": None},
        "wheel": {"status": "failed: cap", "contaminated": False, "resume": False, "grade": None},
        "hood": {"status": "paused", "contaminated": False, "resume": True, "grade": None},
        "seat": {"status": "done", "contaminated": True, "resume": False, "grade": None},
        "wing": {"status": "done", "contaminated": False, "resume": False, "grade": None},
    }
    for pid in ("caliper", "seat", "wing"):
        rd = run_dir / pid / "renders"
        rd.mkdir(parents=True)
        for v in VIEWS:
            Image.new("RGB", (8, 8), "gray").save(rd / f"{v}.png")
    data = {"run_id": RUN_ID, "contestant": "claude-fable-5-2", "model": "claude-fable-5-2", "mode": "cold",
            "exam_version": "v1", "grader_version": None, "calibration": base_attr != "RUNS_DIR", "parts": parts}
    (run_dir / "run.json").write_text(json.dumps(data), encoding="utf-8")
    scores = {"caliper": 7, "wing": 5}
    seen = []

    panels = []

    def fake_panel(packet, code, files, grader, defect_types, panel=None, call=None, product=None):
        assert pathlib.Path(packet).is_dir() and len(files) == 10
        seen.append(pathlib.Path(packet))
        panels.append(panel)
        kf = run_dir / "grading" / "key.json"
        key = json.loads(kf.read_text(encoding="utf-8")) if kf.exists() else {}
        if code not in key:                                       # an anchor
            return {"grades": [answer(overall=9)] * 4, "raw": [], "dropped": 0, "paused": False}
        o = scores[key[code]["part_id"]]
        raw = [{"member": "claude-grader", "model": "m", "call": 1, "try": 1, "text": "{}"}]
        return {"grades": [answer(overall=o - 1), answer(overall=o), answer(overall=o), answer(overall=o + 1)],
                "raw": raw, "dropped": 0, "paused": False}

    monkeypatch.setattr(grade, "run_panel", fake_panel)
    return {"run_dir": run_dir, "seen": seen, "tmp": tmp_path, "panels": panels}


def test_cli_grades_unblinds_and_prints_the_result(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["caliper"]["grade"]["overall"] == 7
    assert data["parts"]["wing"]["grade"]["overall"] == 5
    assert data["grader_version"] == grade.grader_version(grade.load_grader())
    assert data["overall"] == pytest.approx((7 + 0 + 5) / 3)          # failed part counts 0
    assert data["excluded"] == {"hood": "paused", "seat": "contaminated"}
    assert data["parts"]["seat"]["grade"] is None and data["grader_drift"] is False
    g = json.loads((env["run_dir"] / "grading" / "caliper.json").read_text(encoding="utf-8"))
    assert g["part_id"] == "caliper" and g["result"]["overall"] == 7 and len(g["calls"]) == 4
    assert list((env["run_dir"] / "grading" / "raw").iterdir())
    out = capsys.readouterr().out
    assert "grading unfinished" not in out
    [result] = _result_lines(out)
    assert "4.0" in result and "hood (paused)" in result and "seat (contaminated)" in result
    assert "wheel 0 (failed: cap)" in result and data["grader_version"] in result
    assert env["seen"] and not any(p.exists() for p in env["seen"])     # packets deleted


def test_cli_drift_flag_when_anchor_moves(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    anchor_dir = tmp_path / "anchor-run"
    (anchor_dir / "caliper" / "renders").mkdir(parents=True)
    for v in VIEWS:
        Image.new("RGB", (8, 8)).save(anchor_dir / "caliper" / "renders" / f"{v}.png")
    (anchor_dir / "run.json").write_text(json.dumps({"exam_version": "v1"}), encoding="utf-8")
    real = graderfix.grader()
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {     # a relative anchor run is under paths.HOME
        **real, "drift_delta": 1, "anchors": [{"run": "anchor-run", "part": "caliper", "overall": 6,
                                 "grader_version": grade.grader_version(real)}]})
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["grader_drift"] is True                                # stored 6, now 9, delta 1
    assert data["anchors"][0]["now"] == 9 and data["anchors"][0]["stored"] == 6
    [result] = _result_lines(capsys.readouterr().out)
    assert "GRADER DRIFT" in result


def test_cli_no_drift_inside_delta(tmp_path, monkeypatch):
    env = _cli_env(tmp_path, monkeypatch)
    anchor_dir = tmp_path / "anchor-run"
    (anchor_dir / "caliper" / "renders").mkdir(parents=True)
    for v in VIEWS:
        Image.new("RGB", (8, 8)).save(anchor_dir / "caliper" / "renders" / f"{v}.png")
    (anchor_dir / "run.json").write_text(json.dumps({"exam_version": "v1"}), encoding="utf-8")
    real = graderfix.grader()
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {
        **real, "drift_delta": 1, "anchors": [{"run": str(anchor_dir), "part": "caliper", "overall": 8.5,
                                 "grader_version": grade.grader_version(real)}]})
    assert grade.main([RUN_ID]) == 0
    assert json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))["grader_drift"] is False


def test_cli_calibration_leaves_runs_alone(tmp_path, monkeypatch):
    env = _cli_env(tmp_path, monkeypatch, base_attr="CALIBRATION_DIR")
    assert grade.main([RUN_ID, "--calibration"]) == 0
    assert not paths.RUNS_DIR.exists()
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["caliper"]["grade"]["overall"] == 7


def test_cli_regrade_keeps_graded_parts_and_resumes_paused(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    real_panel = grade.run_panel
    calls = []

    def pausing(packet, code, files, *a, **k):
        calls.append(code)
        if len(calls) == 2:
            return {"grades": [], "raw": [], "dropped": 0, "paused": True}
        return real_panel(packet, code, files, *a, **k)
    monkeypatch.setattr(grade, "run_panel", pausing)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["wing"]["grade"]["status"] == "paused" and data["excluded"]["wing"] == "paused"
    out = capsys.readouterr().out                                       # unfinished while paused
    assert "grading unfinished" in out and _result_lines(out) == []
    monkeypatch.setattr(grade, "run_panel", real_panel)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["wing"]["grade"]["overall"] == 5 and "wing" not in data["excluded"]
    out = capsys.readouterr().out
    assert "grading unfinished" not in out and len(_result_lines(out)) == 1


def test_cli_refuses_changed_rubric(tmp_path, monkeypatch):
    _cli_env(tmp_path, monkeypatch)

    def changed(*a, **k):
        raise grade.GraderChanged("x")
    monkeypatch.setattr(grade, "load_grader", changed)
    assert grade.main([RUN_ID]) == 2


def _anchor_run(tmp_path, model=None):
    anchor_dir = tmp_path / "anchor-run"
    (anchor_dir / "caliper" / "renders").mkdir(parents=True)
    for v in VIEWS:
        Image.new("RGB", (8, 8)).save(anchor_dir / "caliper" / "renders" / f"{v}.png")
    (anchor_dir / "run.json").write_text(json.dumps({"exam_version": "v1", "model": model}), encoding="utf-8")
    return anchor_dir


def test_cli_anchor_graded_by_its_own_effective_panel(tmp_path, monkeypatch):
    env = _cli_env(tmp_path, monkeypatch)
    anchor_dir = _anchor_run(tmp_path, model="claude-opus-5-5")        # an Opus-built anchor: Opus may not judge it
    real = graderfix.grader()
    opus_panel, _ = grade.panel_for(real, "claude-opus-5-5")
    v_anchor = grade.grader_version(real, panel=opus_panel)
    assert v_anchor != grade.grader_version(real)
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {
        **real, "drift_delta": 1,
        "anchors": [{"run": str(anchor_dir), "part": "caliper", "overall": 6, "grader_version": v_anchor}]})
    assert grade.main([RUN_ID]) == 0
    assert env["panels"][0] == opus_panel and "claude-opus-5-5" not in [m["model"] for m in env["panels"][0]]
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["anchors"][0]["grader_version"] == v_anchor and data["grader_drift"] is True


def test_cli_anchor_stored_under_other_version_is_not_compared(tmp_path, monkeypatch):
    env = _cli_env(tmp_path, monkeypatch)
    anchor_dir = _anchor_run(tmp_path)
    real = graderfix.grader()
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {
        **real, "drift_delta": 1,
        "anchors": [{"run": str(anchor_dir), "part": "caliper", "overall": 2, "grader_version": "v0-deadbeef"}]})
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    row = data["anchors"][0]
    assert data["grader_drift"] is False and row["comparable"] is False and "moved" not in row
    assert row["now"] == 9


def test_cli_stops_grading_parts_after_a_pause(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    calls = []

    def pausing(packet, code, files, *a, **k):
        calls.append(code)
        return {"grades": [], "raw": [], "dropped": 0, "paused": True}
    monkeypatch.setattr(grade, "run_panel", pausing)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert len(calls) == 1                                               # caliper paused: wing never started
    assert data["parts"]["caliper"]["grade"]["status"] == "paused" and data["parts"]["wing"]["grade"] is None
    out = capsys.readouterr().out
    assert "grading unfinished" in out and _result_lines(out) == []


def test_cli_unreachable_judge_stops_the_run_says_so_and_can_be_graded_again(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    real_panel = grade.run_panel
    calls = []

    def no_sign_in(packet, code, files, *a, **k):
        calls.append(code)
        raw = [{"member": "claude-grader", "model": "m", "call": 1, "try": 1, "text": SIGN_IN_403,
                "error": "judge unreachable"}]
        return {"grades": [], "raw": raw, "dropped": 0, "paused": False,
                "unreachable": f"claude-grader: {SIGN_IN_403}"}
    monkeypatch.setattr(grade, "run_panel", no_sign_in)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    g = data["parts"]["caliper"]["grade"]
    assert len(calls) == 1 and data["parts"]["wing"]["grade"] is None       # every later part would fail the same
    assert g["status"] == "judge unreachable" and g["overall"] is None and "403" in g["error"]
    assert data["excluded"]["caliper"] == "judge unreachable" and "caliper" not in data["overall_counted"]
    out = capsys.readouterr().out
    assert "grading unfinished" in out and _result_lines(out) == []
    assert "could not sign in or connect" in out and "403" in out and "usage limit" not in out
    assert "doctor" not in out              # review finding: doctor read "signed in" all through the live failure
    monkeypatch.setattr(grade, "run_panel", real_panel)                     # sign-in works again: same command
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["caliper"]["grade"]["overall"] == 7 and data["parts"]["wing"]["grade"]["overall"] == 5
    assert len(_result_lines(capsys.readouterr().out)) == 1


def test_the_message_names_what_stopped_this_session_not_an_older_one(tmp_path, monkeypatch, capsys):
    """Review finding: a part held "judge unreachable" by an earlier session made a later session, stopped by a
    usage limit, print the old sign-in words and no word about the limit."""
    env = _cli_env(tmp_path, monkeypatch)
    seen = []

    def first(packet, code, files, *a, **k):
        seen.append(code)
        if len(seen) == 1:
            return {"grades": [answer()] * 4, "raw": [], "dropped": 0, "paused": False, "unreachable": None}
        return {"grades": [], "raw": [], "dropped": 0, "paused": False, "unreachable": f"claude-grader: {SIGN_IN_403}"}
    monkeypatch.setattr(grade, "run_panel", first)
    assert grade.main([RUN_ID]) == 0 and "could not sign in or connect" in capsys.readouterr().out
    # the next session stops at its anchor (a usage limit), so the part held by the first one is not tried again
    anchor_dir = _anchor_run(tmp_path)
    real = graderfix.grader()
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {
        **real, "anchors": [{"run": str(anchor_dir), "part": "caliper", "overall": 6, "grader_version": "v0"}]})
    monkeypatch.setattr(grade, "run_panel", lambda *a, **k: {"grades": [], "raw": [], "dropped": 0, "paused": True,
                                                             "unreachable": None})
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["wing"]["grade"]["status"] == "judge unreachable"      # still held, from the first session
    assert data["anchors"][0]["status"] == "paused"
    out = capsys.readouterr().out
    assert "grading unfinished" in out and "usage limit" in out and "could not sign in" not in out


def test_an_ungraded_part_keeps_the_last_thing_that_went_wrong(tmp_path, monkeypatch):
    """ "Too few usable answers" alone sends the user in circles when every call failed for one plain reason (the
    tool does not know an option, say). The last error's own words are kept with the result."""
    env = _cli_env(tmp_path, monkeypatch)

    def dropping(packet, code, files, *a, **k):
        raw = [{"member": "claude-grader", "model": "m", "call": c, "try": t, "text": "",
                "error": "NoAnswer: no result line; the tool said: error: unknown option '--restricted'"}
               for c in (1, 2) for t in (1, 2, 3)]
        return {"grades": [], "raw": raw, "dropped": 2, "paused": False, "unreachable": None}
    monkeypatch.setattr(grade, "run_panel", dropping)
    assert grade.main([RUN_ID]) == 0
    g = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))["parts"]["caliper"]["grade"]
    assert g["status"] == "ungraded"
    assert g["error"] == "no result line; the tool said: error: unknown option '--restricted'"


def test_result_line_with_no_part_counted_has_no_empty_sentence():
    """Seen in a calibration whose judges could not sign in: "...median of 4 calls). . Excluded: ..."."""
    line = grade.result_line({"overall": None, "overall_counted": [], "parts": {}, "grader_version": "v2-x",
                              "grader_panel": [{"calls": 4}], "excluded": {"cube": "judge unreachable"}})
    assert line == ("overall none over 0 parts (failed parts count 0; blind panel, median of 4 calls). "
                    "Excluded: cube (judge unreachable). Grader v2-x.")


def test_an_anchor_no_judge_could_reach_stops_the_run_too(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    anchor_dir = _anchor_run(tmp_path)
    real = graderfix.grader()
    monkeypatch.setattr(grade, "load_grader", lambda *a, **k: {
        **real, "drift_delta": 1,
        "anchors": [{"run": str(anchor_dir), "part": "caliper", "overall": 6, "grader_version": "v0"}] * 2})
    calls = []

    def no_sign_in(packet, code, files, *a, **k):
        calls.append(code)
        return {"grades": [], "raw": [], "dropped": 0, "paused": False, "unreachable": f"claude-grader: {SIGN_IN_403}"}
    monkeypatch.setattr(grade, "run_panel", no_sign_in)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert len(calls) == 1                                                  # second anchor and every part: not tried
    assert [a["status"] for a in data["anchors"]] == ["judge unreachable"]
    assert all(p["grade"] is None for p in data["parts"].values())
    out = capsys.readouterr().out
    assert "grading unfinished" in out and "could not sign in or connect" in out


def test_cli_missing_exam_photo_recorded_and_unfinished(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    real_load = grade.exam_mod.load_exam

    def gone_photo(d):                     # a photo the exam lists but that is not on disk at packet time
        exams = real_load(d)
        for e in exams:
            if e["part_id"] == "wing":
                e["heldout_photos"] = e["heldout_photos"] + ["photos/gone.jpg"]
        return exams
    monkeypatch.setattr(grade.exam_mod, "load_exam", gone_photo)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    g = data["parts"]["wing"]["grade"]
    assert g["status"] == "exam photos missing" and "gone.jpg" in g["error"]
    assert data["excluded"]["wing"] == "exam photos missing"
    out = capsys.readouterr().out                                       # not the builder's fault: regrade later
    assert "grading unfinished" in out and _result_lines(out) == []


def test_cli_ungraded_from_dropped_calls_is_unfinished(tmp_path, monkeypatch, capsys):
    env = _cli_env(tmp_path, monkeypatch)
    real_panel = grade.run_panel

    def dropping(packet, code, files, *a, **k):
        key = json.loads((env["run_dir"] / "grading" / "key.json").read_text(encoding="utf-8"))
        if key[code]["part_id"] == "wing":
            return {"grades": [answer(), answer()], "raw": [], "dropped": 2, "paused": False}
        return real_panel(packet, code, files, *a, **k)
    monkeypatch.setattr(grade, "run_panel", dropping)
    assert grade.main([RUN_ID]) == 0
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    assert data["parts"]["wing"]["grade"]["status"] == "ungraded"
    out = capsys.readouterr().out
    assert "grading unfinished" in out and _result_lines(out) == []


def test_cli_calibration_stand_ins_use_exam_part(tmp_path, monkeypatch):
    """Task 18: a calibration run grades stand-ins (cube, control) against one exam part named by exam_part."""
    env = _cli_env(tmp_path, monkeypatch, base_attr="CALIBRATION_DIR")
    data = json.loads((env["run_dir"] / "run.json").read_text(encoding="utf-8"))
    data["parts"] = {"cube": {"status": "done", "exam_part": "caliper", "contaminated": False, "resume": False,
                              "grade": None}}
    (env["run_dir"] / "caliper").rename(env["run_dir"] / "cube")
    (env["run_dir"] / "run.json").write_text(json.dumps(data), encoding="utf-8")
    seen = []
    monkeypatch.setattr(grade, "grade_part", lambda run_dir, pid, exam, *a, **k: (
        seen.append((pid, exam["part_id"])) or ({"status": "graded", "overall": 1, "spread": 0},
                                                 {"code": "c", "calls": [], "raw": []})))
    assert grade.main([RUN_ID, "--calibration"]) == 0
    assert seen == [("cube", "caliper")]


# ------------------------------------------------------------------ the direct entry (py grade.py RUN)

def test_direct_entry_refuses_a_per_use_key(monkeypatch, capsys):
    """py grade.py RUN (a developer's direct entry) has the same refusal cli.py has."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(grade, "grade_run", lambda *a, **k: pytest.fail("must not grade"))
    assert grade.main(["r1"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_direct_entry_holds_the_heavy_job_lock(tmp_path, monkeypatch, capsys):
    import joblimit
    from test_joblimit import held_elsewhere
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(paths, "HEAVY_LOCK", lock)
    seen = []
    monkeypatch.setattr(grade, "grade_run", lambda run_id, calibration=False: seen.append(joblimit.holder(lock)) or 0)
    assert grade.main(["r-9"]) == 0
    assert seen[0]["label"] == "grade r-9" and joblimit.holder(lock) == {}
    with held_elsewhere(lock):
        assert grade.main(["r-9"]) == 2
    assert "another heavy job" in capsys.readouterr().err and len(seen) == 1


def test_the_one_command_can_call_in_while_it_holds_the_lock(tmp_path, monkeypatch):
    import joblimit
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(paths, "HEAVY_LOCK", lock)
    monkeypatch.setattr(grade, "grade_run", lambda run_id, calibration=False: 0)
    with joblimit.heavy_job(lock, "grade r-9"):
        assert grade.main(["r-9"]) == 0
