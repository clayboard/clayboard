"""PreToolUse guard for bench builders: no killing processes by name, by listing, or broadly.

Why: 2026-11-12, run 2026-11-12-claude-fable-5-2-cold-2, the builder ran `taskkill //F //IM python.exe` and killed
run.py, a heavy-job lock and another terminal's research batch. A builder may stop only processes it started, by PID.

Layers (harness.build_command passes 1 and 2 with --settings; the builder runs --restricted, NOT --safe-mode,
because safe mode switches hooks off - live probe 2026-11-12: under --safe-mode the hook never ran):
1. this hook (Bash and PowerShell tools): reads the whole command text, multi-line, case-insensitive;
2. permissions.deny globs for the same commands (settings()["permissions"]["deny"]);
3. prompts/build.md tells the builder the rule.
Limit: a script FILE the builder writes and then runs (python os.kill on a looked-up pid) is not read here; the
command text that runs it is. Exit 2 + stderr = deny (Claude Code shows the reason to the model).

Hook use: <python> killguard.py   (Claude Code pipes the PreToolUse JSON on stdin)
"""
import json
import pathlib
import re
import sys

REASON = ("Blocked by the bench guard: kill only processes you started, by PID (Stop-Process -Id <pid>, "
          "taskkill /PID <pid>, kill <pid>), never by name, by a process listing, or broadly. "
          "If a fit runs long, lower its resolution or iterations instead of killing anything.")

_LISTER = re.compile(r"get-process|\bgps\b|\bps\b|tasklist|pgrep|pidof|getprocessesbyname|getprocesses\b"
                     r"|process_iter|win32_process|get-ciminstance|get-wmiobject")
_KILLER = re.compile(r"\bkill\b|\.kill\(|stop-process|\bspps\b|terminate|taskkill")
_PIPE_KILL = re.compile(r"\|\s*(stop-process|spps|kill)\b")
_BROAD = [re.compile(p) for p in (
    r"\b(pkill|killall|tskill)\b",
    r"(^|[\s;&|(\"'`])shutdown(\.exe)?(\s|$)",
    r"\b(restart-computer|stop-computer)\b",
    r"\bwmic\b.*\b(delete|terminate)\b",
    r"win32_process.*(terminate|remove-ciminstance|remove-wmiobject)",
)]
# A Stop-Process / spps (anywhere) or a kill in command position, with its arguments up to the statement end.
_PS_STOP = re.compile(r"\b(stop-process|spps)\b([^;&|\n)]*)")
_KILL_CMD = re.compile(r"(?:^|[;&|({`\"'])\s*kill\b([^;&|\n)]*)", re.M)
_TARGET = re.compile(r"^(\d+|\$!|\$[\w.:{}]+|%\d+)$")
_NAME_PARAM = re.compile(r"^-(n\w*|in\w*|pr\w*)$")      # -Name, -InputObject, -ProcessName (and prefixes)


def _bad_args(args: str) -> bool:
    toks = [t.strip("\"'") for t in args.split()]
    targets = [t for t in toks if not t.startswith("-")]
    if any(_NAME_PARAM.match(t) for t in toks):
        return True
    if toks and re.fullmatch(r"-\d+", toks[-1]):      # kill -9 -1: a negative pid is a process group / everything
        return True
    if not targets or not all(_TARGET.match(t) for t in targets):
        return True
    return any(t in ("0", "1") for t in targets)


def blocked(command: str):
    """Reason string when the command kills by name / listing / broadly, else None."""
    s = str(command).lower().replace("//", "/")
    if re.search(r"\btaskkill\b", s):
        if re.search(r"[/-](im|fi)\b", s) or not re.search(r"[/-]pid\b", s):
            return REASON
    if any(p.search(s) for p in _BROAD):
        return REASON
    if _PIPE_KILL.search(s) or (_LISTER.search(s) and _KILLER.search(s)):
        return REASON
    for m in _PS_STOP.finditer(s):
        if _bad_args(m.group(2)):
            return REASON
    for m in _KILL_CMD.finditer(s):
        if _bad_args(m.group(1)):
            return REASON
    return None


def main(stdin=None, stdout=None, stderr=None) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        call = json.loads(stdin.read())
        cmd = (call.get("tool_input") or {}).get("command")
    except (ValueError, AttributeError):
        stderr.write("Blocked by the bench guard: could not read the tool call.\n")
        return 2                                      # fail closed
    if isinstance(cmd, str) and blocked(cmd):
        stderr.write(REASON + "\n")
        return 2
    return 0


_DENY_GLOBS = ("*taskkill*/IM*", "*taskkill*/FI*", "*Stop-Process*-Name*", "*spps*-Name*", "*Get-Process*Stop-Process*",
               "*Get-Process*.Kill(*", "*pkill *", "*killall*", "*tskill*", "*wmic*delete*", "*wmic*terminate*",
               "*shutdown *", "*Restart-Computer*", "*Stop-Computer*")


def settings(read_only_dirs=()) -> dict:
    """--settings JSON for a builder: the hook above + deny globs (each in as-written, lower and upper case), plus
    Edit/Write denied under read_only_dirs (the --add-dir folders the builder may read but never change). Both path
    forms, C:/x/** and //C/x/**, were proven to deny live (2026-11-12); //C:/x/** was not and is not used."""
    py = pathlib.Path(sys.executable).as_posix()
    me = pathlib.Path(__file__).resolve().as_posix()
    deny = []
    for tool in ("Bash", "PowerShell"):
        for g in _DENY_GLOBS:
            for v in dict.fromkeys((g, g.lower(), g.upper())):
                deny.append(f"{tool}({v})")
    for d in read_only_dirs:
        posix = pathlib.Path(d).as_posix()
        for tool in ("Edit", "Write"):
            deny += [f"{tool}({posix}/**)", f"{tool}(//{posix.replace(':', '', 1)}/**)"]
    return {"hooks": {"PreToolUse": [{"matcher": "Bash|PowerShell",
                                      "hooks": [{"type": "command", "command": f'"{py}" "{me}"', "timeout": 30}]}]},
            "permissions": {"deny": deny}}


if __name__ == "__main__":
    sys.exit(main())
