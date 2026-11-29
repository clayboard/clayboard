"""Run one builder CLI on one job folder with turn and time caps. Subscription by default (the person may choose their own key: settings.own_key), never --bare.

Isolation (Step 0 probe, 2026-11-12, Claude Code 2.1.321): `--setting-sources project --strict-mcp-config
--disable-slash-commands` alone still loaded the user's ~/.claude/CLAUDE.md; adding `--safe-mode` (CLAUDE.md,
skills, plugins, hooks, memory off; OAuth login still works) removed it. Builders moved to `--restricted` on
2026-11-12 (safe mode also disables the kill-guard hook); judges keep both. Codex (0.156.0): `--ignore-user-config`
skips ~/.codex/config.toml (auth kept), but ~/.codex/AGENTS.md and the skills catalog still reach the model.
Codex `--json` events seen: thread.started, turn.started, item.completed (item.type agent_message),
turn.completed (usage). Tool items use the documented names in TOOL_EVENT_TYPES (not yet seen live: shell was
blocked by policy in the probe).
"""
import hashlib
import json
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

import killguard
import settings
import paths
from paths import SKILL_SCRIPTS, TOOL_DIR

LIMIT_WORDS = ("usage limit", "rate limit", "limit reached")
ALLOWED = "Bash PowerShell Read Write Edit Glob Grep"   # Windows models reach for PowerShell (slow test 2026-11-12)
TOOL_EVENT_TYPES = {"command_execution", "file_change", "mcp_tool_call", "web_search"}


def build_prompt_sha() -> str:
    """Version of what the builder is told: sha256 over prompts/build.md then prompts/method.md (CRLF folded to LF,
    as grade.py does), first 8 hex. run.json stores it; a run without one used prompt p1."""
    h = hashlib.sha256()
    for name in ("build.md", "method.md"):
        h.update((TOOL_DIR / "prompts" / name).read_bytes().replace(b"\r\n", b"\n"))
        h.update(b"\0")
    return h.hexdigest()[:8]


def fill_prompt(exam: dict, max_turns: int, max_minutes: int) -> str:
    """The builder's brief."""
    return _fill_build(exam, max_turns, max_minutes)


def _fill_build(exam: dict, max_turns: int, max_minutes: int) -> str:
    t = (TOOL_DIR / "prompts" / "build.md").read_text(encoding="utf-8")
    s = exam["sizes_mm"]
    return t.format(product=exam["product"], part_type=exam["part_type"],
                    sizes=f'{s["x"]} x {s["y"]} x {s["z"]}', sizes_csv=f'{s["x"]},{s["y"]},{s["z"]}',
                    focus_arg=";".join(",".join(str(v) for v in f) for f in exam["focus_points_mm"]),
                    sizes_source=exam["sizes_source"], method_md=TOOL_DIR / "prompts" / "method.md",
                    scripts=SKILL_SCRIPTS,
                    blender=paths.BLENDER, look=TOOL_DIR / "look.py", python=sys.executable, max_turns=max_turns,
                    max_minutes=max_minutes)


def build_command(contestant: dict, job: pathlib.Path, max_turns: int, read_only=False, images=(),
                  config=(), exe=None) -> list[str]:
    """images (codex only): attached with -i, right after `exec` and before any flag, because -i takes several
    values and only a following flag ends the list. config (codex only): extra `-c key=value` overrides.
    read_only (the blind judges): Claude gets the Read tool only, confined to the working folder (--restricted)
    and with every other permission denied, never asked (dontAsk). exe: the CLI path to put first (default: PATH)."""
    if contestant["harness"] == "claude-cli":
        if images or config:
            raise ValueError("images / config are codex-only (Claude opens files with its Read tool)")
        tools = "Read" if read_only else ALLOWED
        if read_only:
            mode = ["--permission-mode", "dontAsk", "--restricted", "--safe-mode"]
            guard = killguard.settings()
        else:
            # NOT --safe-mode: it switches hooks off, so the kill guard never ran (live probe 2026-11-12, a builder
            # ran Stop-Process -Name unblocked). --restricted keeps ~/.claude/CLAUDE.md out (probed: plain mode
            # leaked it, restricted did not), ignores user/project/local settings but applies --settings, and
            # confines the file tools to the job + these --add-dir folders, which the guard makes read-only.
            ro = [str(TOOL_DIR), str(SKILL_SCRIPTS)]
            mode = ["--permission-mode", "acceptEdits", "--restricted", "--add-dir", *ro]
            guard = killguard.settings(read_only_dirs=ro)
        return [exe or shutil.which("claude") or "claude", "-p", "--model", contestant["model"],
                "--max-turns", str(max_turns), "--output-format", "stream-json", "--verbose",
                *mode, "--tools", tools.replace(" ", ","), "--allowedTools", tools,
                "--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands",
                "--settings", json.dumps(guard)]             # kill guard: killguard.py hook + deny rules
    if contestant["harness"] == "codex-cli":
        exe = exe or shutil.which("codex")
        if not exe:
            raise FileNotFoundError("codex CLI not on PATH")
        attach = [a for img in images for a in ("-i", str(img))]
        if not read_only and sys.platform == "win32" and not any(c.startswith("windows.sandbox") for c in config):
            # --ignore-user-config drops the user's own `[windows] sandbox = "elevated"`; without it Codex rejects
            # every shell command ("blocked by policy", probe 2026-11-16), so the builder could not run Blender or py.
            config = (*config, 'windows.sandbox="elevated"')
        if contestant.get("effort") and not any(c.startswith("model_reasoning_effort") for c in config):
            config = (*config, f'model_reasoning_effort="{contestant["effort"]}"')   # the contestant's own effort
        overrides = [a for c in config for a in ("-c", c)]
        return [exe, "exec", *attach, "-m", contestant["model"], *overrides, "--ignore-user-config", "--ephemeral",
                "--skip-git-repo-check", "-s", "read-only" if read_only else "workspace-write",
                "-C", str(job), "--json", "-o", str(pathlib.Path(job) / "last.txt"), "-"]
    raise ValueError(f"no harness {contestant['harness']}")


def _limited(text: str) -> bool:
    return any(w in text.lower() for w in LIMIT_WORDS)


# A CLI that could not sign in or reach its service: it gave no answer at all, and asking again fails the same way.
# Seen live 2026-11-13: every judge call of a calibration came back is_error with "Failed to authenticate. API
# Error: 403 Attention Required! | Cloudflare" while `claude auth status` read signed in. The other wordings are the
# CLIs' usual ones for the same thing, not yet seen live. Matched only in error results, error events and stderr,
# never in a model's own answer. Deliberately not here: a busy service (5xx, 529), where asking again can help; a
# bare 403 (it is also "this plan may not use that model"); and loose words such as "connection error" or
# "network error", which also stand in reconnect notices and in warnings about other things (an MCP server).
UNREACHABLE = "could not sign in or connect"
UNREACHABLE_RE = re.compile(
    r"failed to authenticate|authentication[_ ]error|invalid api key|not logged in|please run /login|"
    r"oauth token (?:has )?expired|token could not be refreshed|api error: 401\b|\b401 unauthorized\b|"
    r"api error: connection error|error sending request for url|econnrefused|econnreset|enotfound|etimedout|"
    r"eai_again|getaddrinfo|fetch failed|unable to connect", re.IGNORECASE)


def unreachable(text) -> bool:
    return bool(UNREACHABLE_RE.search(text if isinstance(text, str) else ""))


def _held(said) -> dict:
    """What a builder's record carries when its CLI could not sign in or connect: held like a usage-limit pause
    (run --resume builds the part again), never the model's failure (a failed build counts 0)."""
    return {"status": "paused", "error": f"{UNREACHABLE}: {' '.join(str(said).split())[:200]}"}


# agy (Antigravity CLI 1.5.7) quota wording, from its binary's strings: "You have exhausted your quota on this
# model.", "model %s is out of quota", QUOTA_EXHAUSTED, RESOURCE_EXHAUSTED (gRPC), HTTP 429. Not yet seen live.
# Matched only in agy's error events and stderr, never in the model's own answer.
AGY_LIMIT_RE = re.compile(r"quota|rate.?limit|resource.?exhausted|usage limit|limit reached|out of credits|"
                          r"too many requests|\b429\b", re.IGNORECASE)


def agy_limited(text: str) -> bool:
    return bool(AGY_LIMIT_RE.search(text or ""))


def _events(lines):
    for line in lines:
        line = line.strip()
        if line.startswith("{"):
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(e, dict):
                yield e


def parse_claude(stdout: str) -> dict:
    results = [e for e in _events(stdout.splitlines()) if e.get("type") == "result"]
    if not results:
        raise ValueError("no result line")
    # One session can write several result lines: when a background task of the builder reports back, the tool
    # starts one more short turn by itself and ends it with its own result line (seen 2026-11-13, Claude Code
    # 2.1.323: the build's line said 35 turns, the line after it 2). So turns and usage are added up over all of
    # them, the turn cap counts on whichever line carries it, and a line that is an error decides before a later
    # line that is not.
    turns = sum(int(r.get("num_turns") or 0) for r in results)
    usage = _add_usage([r.get("usage") for r in results])
    if any(r.get("subtype") == "error_max_turns" for r in results):
        return {"status": "failed: cap", "turns": turns, "usage": usage}
    errors = [r for r in results if r.get("is_error")]
    if errors:
        said = str(errors[-1].get("result", ""))
        if not _limited(said) and unreachable(said):
            return {**_held(said), "turns": turns, "usage": usage}
        return {"status": "paused" if _limited(said) else "failed: crash", "turns": turns, "usage": usage}
    if any(_limited(str(r.get("result", ""))) for r in results):   # older CLIs: limit text with is_error false
        return {"status": "paused", "turns": turns, "usage": usage}
    return {"status": "done", "turns": turns, "usage": usage}


def _add_usage(usages):
    """One usage record is handed on as it is. Several: their whole-number fields added up (tokens); the rest
    (tiers, nested breakdowns) describe one turn each and are left out."""
    usages = [u for u in usages if isinstance(u, dict)]
    if len(usages) <= 1:
        return usages[0] if usages else None
    total = {}
    for u in usages:
        for k, v in u.items():
            if isinstance(v, int) and not isinstance(v, bool):
                total[k] = total.get(k, 0) + v
    return total


def count_tool_calls(lines) -> int:
    return sum(1 for e in _events(lines)
               if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") in TOOL_EVENT_TYPES)


def parse_codex(stdout: str, stderr: str = "") -> dict:
    """Limit text counts only in turn.failed / error events and stderr, never in the model's own messages."""
    lines = stdout.splitlines()
    turns = count_tool_calls(lines)
    events = list(_events(lines))
    usage = next((e.get("usage") for e in reversed(events) if e.get("type") == "turn.completed"), None)
    errors = [e for e in events if e.get("type") in ("turn.failed", "error")]
    if _limited(stderr) or any(_limited(json.dumps(e)) for e in errors):
        return {"status": "paused", "turns": turns, "usage": usage}
    # Only while no turn finished: a reconnect notice is an error event too, and a finished build's stderr can carry
    # an unrelated network warning. Holding a finished part would throw its model away and spend a second build.
    finished = any(e.get("type") == "turn.completed" for e in events)
    said = None if finished else next((s for s in [json.dumps(e) for e in errors] + [stderr] if unreachable(s)), None)
    if said:
        return {**_held(said), "turns": turns, "usage": usage}
    failed = bool(errors)
    return {"status": "failed: crash" if failed else "done", "turns": turns, "usage": usage}


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)


def py_shim_env(shim_dir: pathlib.Path, base: dict | None = None) -> dict:
    """Environment for a Codex builder: `py` on PATH as a .cmd shim to this Python. Inside Codex's Windows sandbox
    the WindowsApps `py` alias is not found and the real launcher is access-denied (probe 2026-11-16); the brief
    is the same for every builder, so the shim makes `py` work there too. base: the environment to extend."""
    shim_dir = pathlib.Path(shim_dir)
    shim_dir.mkdir(parents=True, exist_ok=True)
    (shim_dir / "py.cmd").write_text(f'@"{sys.executable}" %*\n', encoding="utf-8")
    env = dict(os.environ if base is None else base)
    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    env[path_key] = str(shim_dir) + os.pathsep + env.get(path_key, "")
    return env


def builder_env(job: pathlib.Path, is_codex: bool) -> dict:
    """The builder's environment: the subscription-only environment (no per-use key), plus
    PYTHONDONTWRITEBYTECODE=1 (no __pycache__ in the job folder) and, for Codex on Windows, the `py` shim in
    <jobs root>/<run>/_py-shim: beside the job folders, never inside one."""
    env = settings.subscription_env()
    if is_codex and sys.platform == "win32":
        env = py_shim_env(pathlib.Path(job).parent / "_py-shim", env)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def step_cap(contestant: dict, max_turns: int) -> int:
    """The step cap a builder really gets. Claude's --max-turns counts model turns (several tool calls may share
    one); the Codex cap counts every tool call, so 60 stopped Codex at 17-25 of 45 minutes (2026-11-16, 2 of 2
    exam parts). A Codex contestant's `tool_calls_per_turn` scales its cap so the wall clock binds, as for Claude."""
    if contestant.get("harness") != "codex-cli":
        return max_turns
    return int(max_turns * contestant.get("tool_calls_per_turn", 1))


def run_cli(cmd, prompt, cwd, max_minutes, codex_cap=None, env=None):
    """Start the CLI, feed the prompt on stdin, enforce wall clock (and the codex tool-call cap) by killing the
    tree. Returns (stdout, stderr, killed_by or None). env: the child's environment (default: this one without any
    per-use key, whoever started us)."""
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace",
                         env=settings.subscription_env() if env is None else env)
    out, err, killed = [], [], {"why": None}

    def _feed():
        try:
            p.stdin.write(prompt)
            p.stdin.close()
        except OSError:
            pass                                # child exited before reading; its output says why

    threading.Thread(target=_feed, daemon=True).start()
    t_err = threading.Thread(target=lambda: err.extend(p.stderr), daemon=True)
    t_err.start()

    # stdout is read on its own thread into a queue. A grandchild whose parent already exited (taskkill /T cannot
    # reach it) can hold the pipe open forever, and on Windows closing a pipe another thread is blocked reading
    # does not unblock it; the main loop below polls the queue, so the caps always end the run.
    lines: queue.Queue = queue.Queue()

    def _read():
        try:
            for line in p.stdout:
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put(None)

    threading.Thread(target=_read, daemon=True).start()

    def _time_up():
        killed["why"] = "time"
        _kill_tree(p.pid)
        try:
            sweep_orphans(cwd)
        except Exception:                                   # noqa: BLE001 - the queue poll still ends the run
            pass

    timer = threading.Timer(max_minutes * 60, _time_up)
    timer.start()
    calls = 0
    try:
        while True:
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                if killed["why"]:
                    break
                continue
            if line is None:
                break
            out.append(line)
            if codex_cap is not None:
                calls += count_tool_calls([line])
                if calls > codex_cap:
                    killed["why"] = "cap"
                    _kill_tree(p.pid)
                    break
        try:
            p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            _kill_tree(p.pid)
            p.wait(timeout=30)
    finally:
        timer.cancel()
    t_err.join(timeout=2 if killed["why"] else 10)
    return "".join(out), "".join(list(err)), killed["why"]


def _norm(path) -> str:
    return str(path).replace("\\", "/").lower().rstrip("/")


def _list_procs(name="blender.exe"):
    """[{pid, ppid, cmd}] for every running process with this image name (PowerShell CIM; cmd may be None)."""
    ps = (f"Get-CimInstance Win32_Process -Filter \"Name='{name}'\" | "
          "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                       errors="replace", timeout=60)
    text = r.stdout.strip()
    if not text:
        return []
    rows = json.loads(text)
    rows = rows if isinstance(rows, list) else [rows]
    return [{"pid": int(x["ProcessId"]), "ppid": int(x.get("ParentProcessId") or 0), "cmd": x.get("CommandLine")}
            for x in rows]


def sweep_orphans(job, lister=None, killer=None) -> int:
    """Kill every blender.exe whose command line names the job folder. taskkill /T cannot reach a child whose
    parent already exited. Matches the last 3 path parts (<home>/jobs/<run>/<part> -> jobs/<run>/<part>), because
    under the Claude desktop app the builder may see the job folder through its MSIX redirect
    (...\\Packages\\Claude_...\\LocalCache\\...). Limitation: a Blender started with only
    relative paths is not matched."""
    lister = lister or _list_procs
    killer = killer or _kill_tree
    needle = "/" + "/".join(_norm(job).split("/")[-3:])
    n = 0
    for proc in lister():
        if proc.get("cmd") and re.search(re.escape(needle) + r"(?=[/\"'\s]|$)", _norm(proc["cmd"])):
            killer(proc["pid"])
            n += 1
    return n


def run_builder(contestant, exam, job, max_turns, max_minutes) -> dict:
    job = pathlib.Path(job)
    prompt = fill_prompt(exam, max_turns, max_minutes)
    cmd = build_command(contestant, job, max_turns)
    is_codex = contestant["harness"] == "codex-cli"
    t0 = time.time()
    orphans, sweep_error = 0, None
    try:
        stdout, stderr, killed = run_cli(cmd, prompt, job, max_minutes,
                                         codex_cap=step_cap(contestant, max_turns) if is_codex else None,
                                         env=builder_env(job, is_codex))
    finally:
        try:
            orphans = sweep_orphans(job)
        except Exception as e:                              # noqa: BLE001 - a sweep failure never fails the build
            sweep_error = f"{type(e).__name__}: {e}"
    if killed:
        r = {"status": "failed: cap", "turns": None, "killed_by": killed}
    else:
        try:
            r = parse_codex(stdout, stderr) if is_codex else parse_claude(stdout)
        except (json.JSONDecodeError, ValueError):
            if not _limited(stderr) and unreachable(stderr):
                r = {**_held(stderr), "turns": None}
            else:
                r = {"status": "paused" if _limited(stderr) else "failed: crash", "turns": None}
    r["minutes"] = round((time.time() - t0) / 60, 1)
    if orphans:
        r["orphans_killed"] = orphans
    if sweep_error:
        r["sweep_error"] = sweep_error
    # The FULL log: run.py's contamination scan reads it, and a forbidden read can sit at the very start.
    (job / "builder-log.txt").write_text(stdout + "\n--- stderr ---\n" + stderr, encoding="utf-8")
    if r["status"] == "done" and not (job / "out" / "part.glb").exists():
        r["status"] = "failed: no glb"
    return r
