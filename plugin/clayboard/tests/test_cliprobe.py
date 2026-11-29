"""Does the installed CLI accept the command lines the bench builds? (cliprobe.py: parse only, no AI call.)"""
import subprocess
import types

import cliprobe


def _which(*names):
    return lambda exe: f"C:/tools/{exe}.exe" if exe in names else None


def _runner(reply):
    seen = []

    def run(cmd, **kw):
        seen.append((cmd, kw))
        code, out, err = reply(cmd)
        return types.SimpleNamespace(returncode=code, stdout=out, stderr=err)
    return run, seen


def test_claude_is_asked_with_the_very_command_lines_the_bench_builds(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    run, seen = _runner(lambda cmd: (0, '{"loggedIn": true}', ""))
    assert cliprobe.check("claude-cli", _which("claude"), run) == {"ok": True}
    assert len(seen) == 2                                       # the judge's command line, then the builder's
    judge, builder = seen[0][0], seen[1][0]
    assert judge[0] == "C:/tools/claude.exe" and judge[-2:] == ["auth", "status"] and "-p" not in judge
    assert "--safe-mode" in judge and "--add-dir" in builder and "--safe-mode" not in builder
    for role, read_only, asked in (("judge", True, judge), ("builder", False, builder)):
        real = cliprobe.harness.build_command({"harness": "claude-cli", "model": "m"}, cliprobe.paths.HOME, 2,
                                              read_only=read_only, exe="x")
        assert {a for a in real if a.startswith("--")} <= set(asked), role      # derived from it, never a copy
    assert "ANTHROPIC_API_KEY" not in seen[0][1]["env"]         # asked the way a judge call is made
    assert seen[0][1]["stdin"] == subprocess.DEVNULL and seen[0][1]["timeout"]


def test_an_option_claude_does_not_know_is_named_with_the_way_out():
    """First test on a second PC, 2026-11-13: Claude Code 2.1.144 did not know --restricted. Every judge call ended
    with "error: unknown option '--restricted'", the bench said "no result line" 24 times, doctor said Ready."""
    run, seen = _runner(lambda cmd: (1, "", "error: unknown option '--restricted'\n") if "--restricted" in cmd
                        else (0, "{}", ""))
    r = cliprobe.check("claude-cli", _which("claude"), run)
    assert r == {"ok": False, "kind": "unknown", "option": "--restricted", "role": "judge",
                 "said": "error: unknown option '--restricted'"}
    assert len(seen) == 1                                       # one refusal is enough
    said = cliprobe.refusal("claude-cli", _which("claude"), run)
    assert "--restricted" in said and "claude update" in said and "judges" in said
    assert "the bench itself needs an update" in said           # an up-to-date CLI that dropped an option


def test_an_option_only_the_builder_passes_is_named_for_the_builder():
    run, _ = _runner(lambda cmd: (1, "", "error: unknown option '--add-dir'") if "--add-dir" in cmd else (0, "{}", ""))
    r = cliprobe.check("claude-cli", _which("claude"), run)
    assert r["ok"] is False and r["option"] == "--add-dir" and r["role"] == "builder"
    assert "builder" in cliprobe.refusal("claude-cli", _which("claude"), run)


def test_any_other_failure_is_not_this_checks_business():
    run, _ = _runner(lambda cmd: (1, '{"loggedIn": false}', "Not logged in"))      # the sign-in line's to report
    assert cliprobe.check("claude-cli", _which("claude"), run) == {"ok": True}
    assert cliprobe.refusal("claude-cli", _which("claude"), run) is None


def test_a_cli_that_is_not_there_or_cannot_be_asked_is_no_refusal():
    run, seen = _runner(lambda cmd: (0, "", ""))
    assert cliprobe.check("claude-cli", _which(), run)["ok"] is None and seen == []

    def gone(cmd, **kw):
        raise OSError("no such program")

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 60)
    for bad in (gone, slow):
        assert cliprobe.check("claude-cli", _which("claude"), bad)["ok"] is None
        assert cliprobe.refusal("claude-cli", _which("claude"), bad) is None
    assert cliprobe.check("agy-cli", _which("agy"), run)["ok"] is None             # no parse-only form known


def test_codex_is_asked_with_help_at_the_end_and_names_the_argument():
    """Probed on Codex 0.156.0: `codex exec <options> --help` prints help, or refuses an option it does not know with
    "error: unexpected argument '--x' found" (exit 2). Nothing runs either way."""
    run, seen = _runner(lambda cmd: (2, "", "error: unexpected argument '--ephemeral' found\n\n  tip: a similar ..."))
    r = cliprobe.check("codex-cli", _which("codex"), run)
    assert r["ok"] is False and r["option"] == "--ephemeral" and r["role"] == "judge"
    cmd = seen[0][0]
    assert cmd[:2] == ["C:/tools/codex.exe", "exec"] and cmd[-1] == "--help" and "-" not in cmd
    assert "--disable" in cmd and "-i" in cmd                   # the judge's own extras (grade.grade_command)
    said = cliprobe.refusal("codex-cli", _which("codex"), run)
    assert "--ephemeral" in said and "Codex" in said and "panel one-vendor" in said
    ok, seen = _runner(lambda cmd: (0, "Run Codex non-interactively ...", ""))
    assert cliprobe.check("codex-cli", _which("codex"), ok) == {"ok": True}
    assert [c[0][-1] for c in seen] == ["--help", "list", "--help"]      # judge, its switched-off features, builder


CLAUDE_BAD_VALUE = ("error: option '--permission-mode <mode>' argument 'dontAsk' is invalid. Allowed choices are "
                    "acceptEdits, bypassPermissions, default, plan.")
CLAUDE_BAD_SOURCE = "Error processing --setting-sources: Invalid setting source: project. Valid options are: user"
CODEX_BAD_VALUE = ("error: invalid value 'read-only' for '--sandbox <SANDBOX_MODE>'\n"
                   "  [possible values: workspace-write, danger-full-access]\n\nFor more information, try '--help'.")


def test_a_value_the_cli_does_not_accept_is_a_refusal_too():
    """Review finding 2026-11-13: an option the CLI knows with a value it does not (an older Claude Code without
    the permission mode dontAsk) fails every judge call the same way, in other words. Measured on Claude Code
    2.1.321 and Codex 0.156.0 with made-up values; these are their words."""
    for words, option in ((CLAUDE_BAD_VALUE, "--permission-mode"), (CLAUDE_BAD_SOURCE, "--setting-sources")):
        run, seen = _runner(lambda cmd, words=words: (1, "", words))
        r = cliprobe.check("claude-cli", _which("claude"), run)
        assert r["ok"] is False and r["kind"] == "value" and r["option"] == option and r["role"] == "judge"
        assert r["said"] == words[:200] and len(seen) == 1
        said = cliprobe.refusal("claude-cli", _which("claude"), run)
        assert option in said and "does not accept" in said and "claude update" in said and "judges" in said
    run, _ = _runner(lambda cmd: (2, "", CODEX_BAD_VALUE))
    r = cliprobe.check("codex-cli", _which("codex"), run)
    assert r["ok"] is False and r["kind"] == "value" and r["option"] == "--sandbox"
    assert r["said"] == "error: invalid value 'read-only' for '--sandbox <SANDBOX_MODE>'"


def test_a_feature_name_codex_does_not_know_is_a_refusal():
    """Review finding 2026-11-13: `codex exec <options> --help` stops before the names after --disable are looked
    at, so a Codex that lacks one passed. Measured on 0.156.0: `codex exec --disable bogus_xyz -` and
    `codex --disable bogus_xyz features list` both end with "Error: Unknown feature flag: bogus_xyz" (exit 1)."""
    import grade
    run, seen = _runner(lambda cmd: (1, "", "Error: Unknown feature flag: code_mode_host\n")
                        if cmd[-2:] == ["features", "list"] else (0, "Run Codex non-interactively ...", ""))
    r = cliprobe.check("codex-cli", _which("codex"), run)
    assert r == {"ok": False, "kind": "feature", "option": "code_mode_host", "role": "judge",
                 "said": "Error: Unknown feature flag: code_mode_host"}
    asked = seen[1][0]
    assert asked == ["C:/tools/codex.exe", *[a for f in grade.CODEX_JUDGE_DISABLE for a in ("--disable", f)],
                     "features", "list"]                        # the judge's own list, nothing made up here
    said = cliprobe.refusal("codex-cli", _which("codex"), run)
    assert "code_mode_host" in said and "feature" in said and "panel one-vendor" in said
    assert cliprobe.feature_args("claude-cli", ["claude", "--disable", "x"]) is None       # Codex only
    assert cliprobe.feature_args("codex-cli", ["codex", "exec", "-m", "m", "-"]) is None   # a builder: none


def test_only_an_error_line_of_a_start_that_failed_counts():
    """A healthy CLI must never be refused: that would block every job. Words on stderr of a start that worked
    (Claude Code prints a warning there about a sign-in that ends soon), a failed start for another reason, and a
    line that only mentions an option are all somebody else's business."""
    quiet = (
        (0, "{}", "warning: unknown option in config.toml: foo"),
        (0, "{}", "error: unknown option '--restricted'"),                      # it started: its own affair
        (1, "", "Warning: this sign-in ends between 2026-11-18 and 2026-11-21.\n"
                "Error: Input must be provided either through stdin or as a prompt argument when using --print"),
        (1, "", "note: unknown option '--x' was ignored"),
        (1, "", "Error: the saved sign-in is invalid, run claude auth login"),   # invalid, but names no option
        (1, '{"loggedIn": false}', ""),
    )
    for code, out, err in quiet:
        run, _ = _runner(lambda cmd, r=(code, out, err): r)
        assert cliprobe.check("claude-cli", _which("claude"), run) == {"ok": True}, err
        assert cliprobe.check("codex-cli", _which("codex"), run) == {"ok": True}, err


def test_a_judge_command_that_cannot_be_built_never_breaks_the_check(monkeypatch):
    """doctor runs before the Python parts are there (grade.py needs them) and must not end in a traceback
    whatever the import does: the judge's options are then asked without the Codex extras."""
    import grade

    def broken(*a, **k):
        raise RuntimeError("half an install")
    monkeypatch.setattr(grade, "grade_command", broken)
    cmd = cliprobe.command("claude-cli", "judge", "claude")
    assert "--safe-mode" in cmd and "--restricted" in cmd


def test_the_default_runner_is_never_a_real_cli_in_tests():
    """conftest.py replaces cliprobe.RUN: jobs call the probe from their pre-check, and no test may start a CLI."""
    assert cliprobe.RUN is not subprocess.run
    assert cliprobe.check("claude-cli", _which("claude")) == {"ok": True}
