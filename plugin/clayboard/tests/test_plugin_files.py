"""The files Claude Code reads to install the plugin: both parse, they agree with each other, and every slash
command runs a real cli.py command."""
import argparse
import json
import re

import cli
import paths

PLUGIN = paths.ROOT
OPEN = PLUGIN.parent
ROOT_VAR = "${CLAUDE_PLUGIN_ROOT}/clayboard/cli.py"
COMMANDS = {"doctor": "doctor", "run": "run", "grade": "grade", "board": "board",
            "make": "kit", "lesson": "lesson"}


def _json(p):
    return json.loads(p.read_text(encoding="utf-8"))


def _subcommands():
    return set(next(a for a in cli.parser()._actions if isinstance(a, argparse._SubParsersAction)).choices)


def _front(p):
    text = p.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{p.name}: no frontmatter"
    head, body = text[4:].split("\n---\n", 1)
    return dict(line.split(":", 1) for line in head.splitlines() if ":" in line), body


def _cli_calls(body):
    return re.findall(re.escape(ROOT_VAR) + r'"\s+([a-z][a-z-]*)', body)


def test_marketplace_and_plugin_agree():
    market = _json(OPEN / ".claude-plugin" / "marketplace.json")
    plugin = _json(PLUGIN / ".claude-plugin" / "plugin.json")
    assert market["name"] == "clayboard" and market["owner"]["name"]
    [entry] = market["plugins"]
    assert entry["name"] == plugin["name"] == "clayboard"
    assert entry["source"].startswith("./") and (OPEN / entry["source"]).resolve() == PLUGIN.resolve()
    assert re.fullmatch(r"\d+\.\d+\.\d+", plugin["version"]) and plugin["license"] == "Apache-2.0"
    assert entry["description"] and plugin["description"]


def test_every_slash_command_runs_a_real_cli_command():
    files = sorted(p.stem for p in (PLUGIN / "commands").glob("*.md"))
    assert files == sorted(COMMANDS)
    for stem, main_cmd in COMMANDS.items():
        front, body = _front(PLUGIN / "commands" / f"{stem}.md")
        assert front.get("description", "").strip(), stem
        calls = _cli_calls(body)
        assert main_cmd in calls and set(calls) <= _subcommands(), (stem, calls)
        assert 'py "' + ROOT_VAR + '"' in body, stem


def test_the_board_command_lets_the_program_open_the_page():
    """`explorer.exe <page>` reports an error code even when the page opens, which read as a failure."""
    _, body = _front(PLUGIN / "commands" / "board.md")
    assert "board --open" in body and "explorer" not in body


def test_jobs_start_in_the_background_and_ask_first():
    run_front, run_body = _front(PLUGIN / "commands" / "run.md")
    assert "run --check" in run_body and "run --detach" in run_body
    assert run_body.index("run --check") < run_body.index("run --detach")
    assert "Continue it?" in run_body                                   # a resumed run asks too
    grade_front, grade_body = _front(PLUGIN / "commands" / "grade.md")
    assert "--detach" in grade_body and grade_body.index("Wait for a yes") < grade_body.index("--detach")
    for front in (run_front, grade_front):             # only the user starts a job; plain requests go through the skill
        assert front.get("disable-model-invocation", "").strip() == "true"
    _f, doctor_body = _front(PLUGIN / "commands" / "doctor.md")
    assert "calibrate --detach" in doctor_body and "8 judge calls" in doctor_body and "setup" in doctor_body


def test_the_skill_names_every_cli_command():
    front, body = _front(PLUGIN / "skills" / "clayboard" / "SKILL.md")
    assert front["name"].strip() == "clayboard" and len(front["description"].strip()) > 40
    assert set(_cli_calls(body)) == _subcommands()


def test_readme_and_licence():
    readme = (OPEN / "README.md").read_text(encoding="utf-8")
    for needed in ("claude plugin marketplace add", "claude plugin install clayboard@clayboard",
                   "/clayboard:doctor", "Windows", "has no telemetry", "Apache"):
        assert needed in readme, needed
    licence = (OPEN / "LICENSE").read_text(encoding="utf-8")
    for needed in ("Apache License", "Version 2.0, January 2004",
                   "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION", "END OF TERMS AND CONDITIONS"):
        assert needed in licence, needed


def test_blender_side_scripts_carry_the_dual_licence_line():
    line = "# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later"
    scripts = [p for d in ("blender", "method_scripts") for p in sorted((paths.TOOL_DIR / d).rglob("*.py"))
               if "import bpy" in p.read_text(encoding="utf-8")]
    assert len(scripts) >= 4
    assert [p.name for p in scripts if p.read_text(encoding="utf-8").splitlines()[0] != line] == []


def test_the_doctor_command_asks_before_codex_is_used_as_a_judge():
    """Half of a two-judge calibration runs on the user's Codex sign-in: the user is told and can pick Claude alone."""
    _, body = _front(PLUGIN / "commands" / "doctor.md")
    assert "Codex" in body and "panel one-vendor" in body
    readme = (OPEN / "README.md").read_text(encoding="utf-8")
    assert "panel one-vendor" in readme and "Codex sign-in" in readme


def test_the_doctor_command_finishes_a_paused_calibration_instead_of_starting_a_new_one():
    _, body = _front(PLUGIN / "commands" / "doctor.md")
    assert "calibrate --resume" in body and "unfinished" in body


def test_the_guides_say_what_to_do_about_a_claude_code_that_is_too_old():
    _, body = _front(PLUGIN / "commands" / "doctor.md")
    assert "Claude Code options" in body and "claude update" in body
    readme = (OPEN / "README.md").read_text(encoding="utf-8")
    assert "claude update" in readme


def test_the_doctor_command_knows_a_judge_that_could_not_sign_in():
    """doctor's own sign-in line can read fine while every judge call is refused (seen live: a Cloudflare 403). The
    command text must have Claude read out the quoted words and check the tool before resuming, not just retry."""
    _, body = _front(PLUGIN / "commands" / "doctor.md")
    assert "could not sign in or connect" in body and "quoted" in body
    testers = (OPEN / "TESTERS.md").read_text(encoding="utf-8")
    assert "could not sign in or connect" in testers
    # first laptop test, 2026-11-13: the tester's Claude changed the bench to get past a failed step
    assert "change the bench's own files" in testers and "do not count" in testers
    _, skill = _front(PLUGIN / "skills" / "clayboard" / "SKILL.md")
    assert "**Do not change the bench.**" in skill and "grader.json" in skill
    assert "could not sign in or connect" in skill
