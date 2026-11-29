"""Does the installed CLI accept the command lines the bench builds? Parse only: no AI call, no usage.

Why: on the first test on a second PC (2026-11-13) Claude Code was 2.1.144 and did not know `--restricted`. Every
judge call ended at once with "error: unknown option '--restricted'", the bench reported "no result line" 24 times,
and doctor said "[ok] Claude Code: 2.1.144" and "Ready". A version number would be a guess; asking the tool itself
is exact, and it is asked with the very command lines harness.py and grade.py build, so the check cannot drift.

Probed 2026-11-13:
- Claude Code 2.1.321: `claude <options> auth status` refuses an option it does not know ("error: unknown option
  '--x'", exit 1) and otherwise prints the sign-in status (which this module never reads or shows). `--help` and
  `--version` do NOT check options (exit 0 either way), and `--help` does not list every valid one (`--max-turns`).
- Codex 0.156.0: `codex exec <options> --help` refuses one ("error: unexpected argument '--x' found", exit 2) and
  otherwise prints help. Nothing runs either way.
- agy: no parse-only form is known, so it is not asked.

Standard library only at import (doctor runs before the Python parts are installed).
"""
import pathlib
import re
import shutil
import subprocess

import harness
import paths
import settings

RUN = subprocess.run                 # the test setup replaces this: no test starts a real CLI
ROLES = ("judge", "builder")
EXE = {"claude-cli": "claude", "codex-cli": "codex"}
NAME = {"claude-cli": "Claude Code", "codex-cli": "the Codex command-line tool"}
UPDATE = {"claude-cli": "Update Claude Code (run: claude update)",
          "codex-cli": "Update the Codex command-line tool, or judge with Claude alone (panel one-vendor)"}
WHO = {"judge": "its judges", "builder": "the builder"}
# What counts as "the CLI refused the command line" (second reader, 2026-11-13; every wording below was measured on
# Claude Code 2.1.321 / Codex 0.156.0 with made-up options, values and names). Only a line that BEGINS with "error",
# and only when the start failed (non-zero exit): a healthy CLI that is wrongly refused would block every job, and
# Claude Code prints warnings on stderr of a start that worked.
#   unknown   error: unknown option '--x'                        error: unexpected argument '--x' found
#   value     error: option '--permission-mode <mode>' argument 'x' is invalid. Allowed choices are ...
#             Error processing --setting-sources: Invalid setting source: x
#             error: invalid value 'x' for '--sandbox <SANDBOX_MODE>'
#   feature   Error: Unknown feature flag: x
ERROR_LINE_RE = re.compile(r"^\s*error\b", re.IGNORECASE)
UNKNOWN_RE = re.compile(r"unknown option ['\"]?([^'\"\s]+)|unexpected argument ['\"]([^'\"]+)['\"]", re.IGNORECASE)
FEATURE_RE = re.compile(r"unknown feature flag:?\s*['\"]?([\w.-]+)", re.IGNORECASE)
INVALID_RE = re.compile(r"\binvalid\b", re.IGNORECASE)
OPTION_RE = re.compile(r"(?<![\w-])--[A-Za-z][\w-]*")


def _member(harness_name: str) -> dict:
    extra = {"effort": "high"} if harness_name == "codex-cli" else {}
    return {"id": "probe", "harness": harness_name, "model": "probe", **extra}


def command(harness_name: str, role: str, exe: str) -> list[str]:
    """The command line the bench would start for this role, built by the code that builds the real one."""
    job = pathlib.Path(paths.HOME)
    if role == "builder":
        return harness.build_command(_member(harness_name), job, 2, exe=exe)
    try:
        import grade                 # the judge's own extras (a Codex judge's --disable list)
        return grade.grade_command(_member(harness_name), job, ["renders/probe/front.png"], 2, exe=exe)
    except Exception:                # noqa: BLE001 - the Python parts are not installed yet (or half installed):
        # the judge's options without the extras. doctor must end in lines, never in a traceback.
        return harness.build_command(_member(harness_name), job, 2, read_only=True, exe=exe)


def probe_args(harness_name: str, cmd: list[str]) -> list[str] | None:
    """The same options, ended so that the CLI checks them and runs nothing. None: no such form is known."""
    if harness_name == "claude-cli":
        return [a for a in cmd[1:] if a != "-p"] + ["auth", "status"]
    if harness_name == "codex-cli":
        return (cmd[1:-1] if cmd[-1:] == ["-"] else cmd[1:]) + ["--help"]
    return None


def feature_args(harness_name: str, cmd: list[str]) -> list[str] | None:
    """Codex only: a second question for the names after --disable. `exec <options> --help` stops before it looks at
    them (probed 0.156.0: a made-up name passes there), while a real `codex exec --disable <name> -` and
    `codex --disable <name> features list` both end with "Error: Unknown feature flag: <name>" (exit 1). The list
    is read from the command line itself; None when it switches nothing off."""
    if harness_name != "codex-cli":
        return None
    off = [a for i, flag in enumerate(cmd[:-1]) if flag == "--disable" for a in (flag, cmd[i + 1])]
    return off + ["features", "list"] if off else None


def _named(line: str) -> tuple[str, str] | None:
    """(kind, what) when an error line says the CLI refused part of the command line, else None."""
    m = UNKNOWN_RE.search(line)
    if m:
        return "unknown", m.group(1) or m.group(2)
    m = FEATURE_RE.search(line)
    if m:
        return "feature", m.group(1)
    m = OPTION_RE.search(line) if INVALID_RE.search(line) else None     # "invalid" alone is not about an option
    return ("value", m.group(0)) if m else None


def _refused(p) -> dict | None:
    """{"kind", "option", "said"} when this start failed on the command line itself (see the list at the top)."""
    if not p.returncode:
        return None
    for line in ((p.stderr or "") + "\n" + (p.stdout or "")).splitlines():
        found = _named(line) if ERROR_LINE_RE.match(line) else None
        if found:
            return {"kind": found[0], "option": found[1], "said": line.strip()[:200]}
    return None


def check(harness_name: str, which=None, run=None) -> dict:
    """{"ok": True}: the CLI accepts both command lines.
    {"ok": False, "kind", "option", "role", "said"}: the first thing it refused (kind "unknown": an option it does
    not know; "value": an option it knows with a value it does not accept; "feature": a Codex feature name it does
    not know), for whom, and its own words.
    {"ok": None, "why"}: not installed, or it could not be asked. Never a refusal: other checks report those."""
    exe_name = EXE.get(harness_name)
    exe = (which or shutil.which)(exe_name) if exe_name else None
    if not exe:
        return {"ok": None, "why": "not installed" if exe_name else "no way to ask this tool"}
    run = run or RUN
    for role in ROLES:
        cmd = command(harness_name, role, exe)
        for args in (probe_args(harness_name, cmd), feature_args(harness_name, cmd)):
            if args is None:
                continue
            try:
                p = run([exe, *args], capture_output=True, text=True, errors="replace", timeout=60,
                        stdin=subprocess.DEVNULL, env=settings.subscription_env())
            except (OSError, subprocess.TimeoutExpired) as e:
                return {"ok": None, "why": type(e).__name__}
            refused = _refused(p)
            if refused:
                return {"ok": False, **refused, "role": role}
    return {"ok": True}


def problem(result: dict, harness_name: str) -> str:
    name, option, who = NAME[harness_name], result["option"], WHO[result["role"]]
    kind = result.get("kind", "unknown")
    if kind == "value":
        return f"{name} on this PC does not accept what the bench passes with the option {option} to {who}"
    if kind == "feature":
        return f"{name} on this PC does not know the feature {option}, which the bench switches off for {who}"
    return f"{name} on this PC does not know the option {option}, which the bench passes to {who}"


def fix(harness_name: str) -> str:
    return (f"{UPDATE[harness_name]}. If it is already up to date, the bench itself needs an update")


def refusal(harness_name: str = "claude-cli", which=None, run=None) -> str | None:
    """Why a job must not start, or None. A job started anyway would fail on every single call."""
    r = check(harness_name, which, run)
    if r["ok"] is not False:
        return None
    return f"{problem(r, harness_name)} ({r['said']}). {fix(harness_name)}."
