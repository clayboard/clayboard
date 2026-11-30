"""Blind grading of one exam run: blind packet per part -> judge panel -> median -> unblind -> run.json.

Started by cli.py, or directly (then it refuses a per-use key and takes the heavy-job lock itself):
grade.py <run_id> [--calibration]
"""
import argparse
import functools
import hashlib
import json
import os
import pathlib
import random
import re
import secrets
import shutil
import statistics
import sys
import threading

from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import exam as exam_mod  # noqa: E402
import harness  # noqa: E402
import joblimit  # noqa: E402
import packs  # noqa: E402
import paths  # noqa: E402
from render import VIEWS  # noqa: E402

ITEMS = ("proportions", "real_parts", "depth", "surface", "features", "completeness")
MIN_VALID = 3          # fewer valid calls than this -> the part is ungraded
TRIES = 3              # one call + two retries on a malformed answer
JUDGE_CODEX_CAP = 0    # tool calls a codex judge may make: none (the images are attached with -i); one more kills it
# Codex features switched off for a judge: it needs no shell, no file viewer, no browser, apps or plugins, so it
# cannot read anything on disk beyond the attached images (the builder logs name the builder's model).
CODEX_JUDGE_DISABLE = ("shell_tool", "unified_exec", "view_image", "browser_use", "browser_use_external",
                       "computer_use", "in_app_browser", "apps", "plugins", "image_generation", "code_mode_host")
HOW_TO_OPEN = {
    "codex-cli": ("The images are attached to this message in the order listed above. Look at every one before "
                  "scoring. Do not run commands."),
    "claude-cli": "Open every file with your Read tool before scoring (open several at once to save turns).",
    "agy-cli": ("The files are in your current folder. Open every listed image with your view_file tool before "
                "scoring (open several at once to save turns); an answer that skipped an image is thrown away. Open "
                "nothing outside this folder. Do not run commands, browse, search or write files."),
}
# agy (Google Antigravity CLI, Gemini) judge. Probed on 1.5.7 (2026-11-12): images reach the model only through its
# view_file tool (reported as read_file in stream-json steps). Valid permission actions are command, read_file,
# write_file, mcp, read_url, execute_url; read_file is auto-allowed EVERYWHERE in the default mode, allow rules do not
# confine it (toolPermission "strict" ignores them headless, so nothing can be read), and allowNonWorkspaceAccess=false
# had no effect. So the settings deny every other action, and blindness is enforced after the fact: agy_answer
# throws away any answer whose tool calls left the packet or used a tool outside AGY_JUDGE_TOOLS, or that did not
# open every listed file.
AGY_JUDGE_SETTINGS = {"permissions": {"deny": ["command(*)", "write_file(*)", "mcp(*)", "read_url(*)",
                                               "execute_url(*)"]}}
AGY_READ_TOOLS = ("read_file", "view_file", "list_dir", "find_by_name", "grep_search")   # path params must be inside
AGY_JUDGE_TOOLS = AGY_READ_TOOLS + ("finish",)
# What the maker was asked to build (the exam's "product" line), so a judge never marks a part down for the rest
# of a set the photos show. One line, cut to MAX_ASKED: a pack's text, not an instruction channel.
ASKED = ("\nWhat the maker was asked to build: {product}\n"
         "Judge the model against that request. If the photos show more pieces than were asked for (a set, a pair,\n"
         "the whole car), judge only the piece that was asked for and do not count the others as missing.\n")
MAX_ASKED = 400
EXAM_PHOTOS_MISSING = "exam photos missing"
JUDGE_UNREACHABLE = "judge unreachable"
# Statuses that end a grading session: every later call would end the same way (a usage limit, no sign-in).
STOPS = ("paused", JUDGE_UNREACHABLE)


class GraderChanged(RuntimeError):
    """prompts/grade.md or defect-types.json no longer match grader.json: bump the version instead."""


class LimitHit(RuntimeError):
    """A judge CLI hit its usage limit: the part is paused, grade again later."""


class JudgeUnreachable(RuntimeError):
    """A judge CLI could not sign in or reach its service (harness.unreachable). No answer was given and asking
    again fails the same way: never a bad answer, never retried. The part is held; grade again once it works."""


class NoAnswer(ValueError):
    """The judge CLI ended without any answer (no result line, no message). Retried like a bad answer; call_judge
    adds what the tool itself said on stderr, the one clue to a cause such as an option it does not know."""


class ExamPhotosMissing(RuntimeError):
    """An exam photo is missing: the exam's fault, not the builder's (unlike missing renders). Grade again later."""


class NoGrader(RuntimeError):
    """This PC has no judge setup yet (grader.json): calibrate first."""


# ---------------------------------------------------------------- blind packet + label key

def _clean_copy(src, dst, photo: bool) -> None:
    """Re-save pixels only: a fresh image has no info dict, so no EXIF, XMP, ICC, PNG text chunk or comment
    survives (Blender stamps, file names, model names)."""
    with Image.open(src) as im:
        im.load()
        if photo:
            im = im.convert("RGB")
        elif im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGBA")
        clean = Image.frombytes(im.mode, im.size, im.tobytes())
    if photo:
        clean.save(dst, format="JPEG", quality=95)
    else:
        clean.save(dst, format="PNG")


def _write_key(key_path: pathlib.Path, code: str, entry: dict) -> None:
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = json.loads(key_path.read_text(encoding="utf-8")) if key_path.exists() else {}
    if code in key:
        raise RuntimeError(f"code {code} already in {key_path}")
    key[code] = entry
    tmp = key_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(key, indent=2), encoding="utf-8")
    tmp.replace(key_path)


def make_packet(run_dir, part_id: str, exam: dict, key_path=None) -> tuple[pathlib.Path, str]:
    """Blind packet for one part under PACKETS_ROOT: renders/<code>/<view>.png + photos/p1..pN.jpg (builder and
    held-out photos shuffled together). The key {code: {run_id, part_id}} goes to <run_dir>/grading/key.json."""
    run_dir = pathlib.Path(run_dir)
    renders = [run_dir / part_id / "renders" / f"{v}.png" for v in VIEWS]
    missing = [p.name for p in renders if not p.exists()]
    if missing:
        raise FileNotFoundError(f"{run_dir.name}/{part_id}: renders missing {missing}")
    photos = [pathlib.Path(exam["dir"]) / rel for rel in exam["builder_photos"] + exam["heldout_photos"]]
    absent = [str(p) for p in photos if not p.exists()]
    if absent:
        raise ExamPhotosMissing(f"{part_id}: exam photos missing {absent}")
    key_path = pathlib.Path(key_path) if key_path else run_dir / "grading" / "key.json"
    used = set(json.loads(key_path.read_text(encoding="utf-8"))) if key_path.exists() else set()
    code = secrets.token_hex(3)
    while code in used:
        code = secrets.token_hex(3)
    paths.PACKETS_ROOT.mkdir(parents=True, exist_ok=True)
    packet = paths.PACKETS_ROOT / secrets.token_hex(8)
    packet.mkdir()
    try:
        (packet / "renders" / code).mkdir(parents=True)
        (packet / "photos").mkdir()
        for src in renders:
            _clean_copy(src, packet / "renders" / code / src.name, photo=False)
        random.SystemRandom().shuffle(photos)
        for i, src in enumerate(photos, 1):
            _clean_copy(src, packet / "photos" / f"p{i}.jpg", photo=True)
        _write_key(key_path, code, {"run_id": run_dir.name, "part_id": part_id})
    except BaseException:
        shutil.rmtree(packet, ignore_errors=True)
        raise
    return packet, code


def packet_files(packet: pathlib.Path, code: str) -> list[str]:
    """Relative, forward-slash paths of every image in the packet: renders in VIEWS order, then photos."""
    photos = sorted((packet / "photos").iterdir(), key=lambda p: int(p.stem[1:]))
    return [f"renders/{code}/{v}.png" for v in VIEWS] + [f"photos/{p.name}" for p in photos]


# ---------------------------------------------------------------- grader config, version, prompt

def _rubric_path():
    return paths.TOOL_DIR / "prompts" / "grade.md"


def _defects_path():
    return paths.DEFAULTS / "defect-types.json"


def _grader_path():
    return paths.GRADER_JSON


def text_sha(path) -> str:
    """sha256 of a text file with CRLF folded to LF (core.autocrlf would otherwise change it per checkout)."""
    return hashlib.sha256(pathlib.Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_grader(grader_path=None, rubric_path=None, defects_path=None) -> dict:
    grader_path = pathlib.Path(grader_path or _grader_path())
    if not grader_path.exists():
        raise NoGrader(f"no judge setup on this PC yet ({grader_path}): run calibrate first")
    g = json.loads(grader_path.read_text(encoding="utf-8"))
    rubric = text_sha(rubric_path or _rubric_path())
    defects = text_sha(defects_path or _defects_path())
    if g.get("rubric_sha") != rubric or g.get("defects_sha") != defects:
        raise GraderChanged(f"{grader_path}: grade.md or defect-types.json changed since version {g.get('version')}"
                            " (run calibrate again)")
    return g


def grader_version(grader: dict, rubric_path=None, defects_path=None, panel=None) -> str:
    """v<version>-<8 hex> of the EFFECTIVE panel (after panel_for's swap; default: the configured panel). Changes
    with the defect list, each member's id / harness / model / effort / calls, its prompt template (how_to_open
    filled, placeholders not), its CLI command (flags, tool limits), the caps and MIN_VALID / TRIES."""
    panel = grader["panel"] if panel is None else panel
    max_turns = grader.get("max_turns", 15)
    h = hashlib.sha256()
    h.update(text_sha(defects_path or _defects_path()).encode())
    h.update(json.dumps({"MIN_VALID": MIN_VALID, "TRIES": TRIES, "JUDGE_CODEX_CAP": JUDGE_CODEX_CAP,
                         "max_turns": max_turns, "call_max_minutes": grader.get("call_max_minutes", 15)},
                        sort_keys=True).encode())
    for m in panel:
        h.update(json.dumps({k: m.get(k) for k in ("id", "harness", "model", "effort", "calls")},
                            sort_keys=True).encode())
        h.update(prompt_template(m, rubric_path).replace("\r\n", "\n").encode())
        h.update(json.dumps({"asked": ASKED, "max_asked": MAX_ASKED}).encode())
        h.update(json.dumps(grade_command(m, "<packet>", ["<file>"], max_turns, exe="<cli>")).encode())
        if m["harness"] == "agy-cli":       # its answer rules live in code, not in the command: hash them too
            h.update(json.dumps({"tools": AGY_JUDGE_TOOLS, "read": AGY_READ_TOOLS, "every_file": True}).encode())
    return f"v{grader['version']}-{h.hexdigest()[:8]}"


def load_defect_types(defects_path=None) -> list[str]:
    return json.loads(pathlib.Path(defects_path or _defects_path()).read_text(encoding="utf-8"))


def panel_for(grader: dict, builder_model: str | None) -> tuple[list[dict], dict]:
    """The panel for one run. A judge is never the builder's own model (self-preference): it is swapped by
    grader['swap'], and a missing swap refuses the run. Returns (panel copy, {member id: swapped model})."""
    panel, swaps = [], {}
    for m in grader["panel"]:
        m = dict(m)
        if builder_model and m["model"] == builder_model:
            alt = (grader.get("swap") or {}).get(builder_model)
            if not alt:
                raise ValueError(f"judge {m['id']} is the builder's model {builder_model} and no swap is set")
            m["model"] = swaps[m["id"]] = alt
        panel.append(m)
    return panel, swaps


def prompt_template(member: dict, rubric_path=None) -> str:
    """The member's prompt with how_to_open filled and the per-packet placeholders left in (what the version hashes)."""
    t = pathlib.Path(rubric_path or _rubric_path()).read_text(encoding="utf-8")
    return t.replace("{how_to_open}", HOW_TO_OPEN[member["harness"]])


def asked_text(product) -> str:
    one = " ".join(str(product).split())[:MAX_ASKED] if product else ""
    return ASKED.replace("{product}", one) if one else ""


def fill_grade_prompt(member: dict, code: str, files: list[str], defect_types: list[str], product=None) -> str:
    t = prompt_template(member)
    return (t.replace("{files}", "\n".join(f"- {f}" for f in files))
             .replace("{defect_types}", ", ".join(defect_types)).replace("{code}", code)
             .replace("{asked}", asked_text(product)))


def agy_exe() -> str:
    """CLAYBOARD_AGY_EXE, then agy on PATH, then the WinGet install path."""
    return os.environ.get("CLAYBOARD_AGY_EXE") or shutil.which("agy") or str(paths.AGY_EXE_DEFAULT)


def grade_command(member: dict, packet, files: list[str], max_turns: int, exe=None) -> list[str]:
    """Judges are read-only and blind: Claude reads only inside the packet (harness read_only: Read tool,
    --restricted, dontAsk); codex gets the images attached and no tools at all (CODEX_JUDGE_DISABLE, cap 0); agy
    gets every action but reading denied (AGY_JUDGE_SETTINGS) and its tool calls audited by agy_answer. agy takes
    the prompt as an argument, not on stdin: call_judge appends --print=<prompt> (the version hashes this part)."""
    if member["harness"] == "agy-cli":
        effort = ["--effort", member["effort"]] if member.get("effort") else []
        return [exe or agy_exe(), "--model", member["model"], *effort, "--output-format", "stream-json",
                "--disable-slash-commands", "--settings", json.dumps(AGY_JUDGE_SETTINGS, sort_keys=True)]
    if member["harness"] == "codex-cli":
        config = [f'model_reasoning_effort="{member["effort"]}"'] if member.get("effort") else []
        cmd = harness.build_command(member, packet, max_turns, read_only=True, images=files, config=config, exe=exe)
        if "-o" in cmd:                         # nothing may be written into the packet
            i = cmd.index("-o")
            cmd = cmd[:i] + cmd[i + 2:]
        off = [a for f in CODEX_JUDGE_DISABLE for a in ("--disable", f)]
        return cmd[:-1] + off + cmd[-1:] if cmd[-1:] == ["-"] else cmd + off
    return harness.build_command(member, packet, max_turns, read_only=True, exe=exe)


# ---------------------------------------------------------------- answers

def _resolve_in(value: str, packet: pathlib.Path) -> pathlib.Path:
    v = value.strip()
    if v.lower().startswith("file:///"):
        v = v[8:]
    p = pathlib.Path(v)
    return (p if p.is_absolute() else packet / p).resolve()


def _inside(path: pathlib.Path, packet: pathlib.Path) -> bool:
    return path == packet or packet in path.parents


def _agy_steps(events) -> dict:
    """stream-json tool steps, {step_index: {"name", "state", "params"}}, the latest event of each step winning."""
    steps = {}
    for e in events:
        u = e.get("step_update") if e.get("event") == "step_update" else None
        if not isinstance(u, dict) or u.get("step_type") != "tool":
            continue
        s = steps.setdefault(u.get("step_index"), {"name": None, "state": None, "params": {}})
        info = u.get("tool_info") or {}
        s["name"] = u.get("tool_name") or info.get("name") or s["name"]
        s["state"] = u.get("state") or s["state"]
        if isinstance(info.get("parameters"), dict):
            s["params"] = info["parameters"]
    return steps


def agy_opened(stdout: str, packet) -> set:
    """Packet-relative forward-slash paths of every file a finished read_file / view_file step opened."""
    packet = pathlib.Path(packet).resolve()
    out = set()
    for s in _agy_steps(harness._events(stdout.splitlines())).values():
        if s["state"] == "DONE" and s["name"] in ("read_file", "view_file"):
            for k, v in s["params"].items():
                if isinstance(v, str) and "path" in k.lower():
                    p = _resolve_in(v, packet)
                    if _inside(p, packet):
                        out.add(p.relative_to(packet).as_posix())
    return out


def agy_answer(stdout: str, stderr: str = "", packet=None, files=None) -> str:
    """The agy judge's answer from --output-format stream-json. Raises LimitHit on a quota / rate limit (in an
    error event, a failed result or stderr, never in the model's answer), ValueError when there is no answer or
    the call broke blindness: a finished tool call outside AGY_JUDGE_TOOLS, a path outside the packet, or (with
    files) a listed file it never opened."""
    events = list(harness._events(stdout.splitlines()))
    results = [e.get("result") or {} for e in events if e.get("event") == "result"]
    errors = [e for e in events if e.get("event") == "error" or (e.get("event") == "step_update" and
              (e.get("step_update") or {}).get("state") == "ERROR" and
              (e.get("step_update") or {}).get("step_type") != "tool")]
    failed = [r for r in results if r.get("status") != "SUCCESS"]
    if harness.agy_limited(stderr) or any(harness.agy_limited(json.dumps(x)) for x in errors + failed):
        raise LimitHit((stderr.strip() or json.dumps((errors + failed)[-1]))[-300:])
    # agy's own wording for a refused sign-in is not known yet: the shared patterns, in the same places as a limit
    # (stderr only when there is no result at all)
    said = next((s for s in [json.dumps(x) for x in errors + failed] + ([] if results else [stderr])
                 if harness.unreachable(s)), None)
    if said:
        raise JudgeUnreachable(_one_line(said))
    if not results:
        raise ValueError(f"no result event {stderr.strip()[-200:]}")
    r = results[-1]
    if r.get("status") != "SUCCESS":
        raise ValueError(f"judge error: {json.dumps(r)[:300]}")
    if packet is not None:
        packet = pathlib.Path(packet).resolve()
        for s in _agy_steps(events).values():
            if s["state"] != "DONE":
                continue                                    # denied / failed: nothing reached the model
            if s["name"] not in AGY_JUDGE_TOOLS:
                raise ValueError(f"judge used tool {s['name']}")
            for k, v in s["params"].items():
                if isinstance(v, str) and any(w in k.lower() for w in ("path", "dir", "file", "uri")):
                    if not _inside(_resolve_in(v, packet), packet):
                        raise ValueError(f"judge read outside the packet: {s['name']} {k}")
        if files is not None:
            missing = [f for f in files if f not in agy_opened(stdout, packet)]
            if missing:
                raise ValueError(f"judge did not open {len(missing)} of {len(files)} files: {missing[:3]}")
    text = str(r.get("response") or "")
    if not text.strip():
        raise ValueError(f"empty answer (denied: {r.get('denied_actions')}) {stderr.strip()[-200:]}")
    return text


def answer_text(member: dict, stdout: str, stderr: str = "", packet=None, files=None) -> str:
    """The judge's final text. Raises LimitHit on a usage limit, ValueError when there is no answer. agy only:
    stderr, packet and files feed agy_answer's limit and blindness checks."""
    if member["harness"] == "agy-cli":
        return agy_answer(stdout, stderr, packet, files)
    events = list(harness._events(stdout.splitlines()))
    if member["harness"] == "claude-cli":
        results = [e for e in events if e.get("type") == "result"]
        if not results:
            if harness._limited(stdout):
                raise LimitHit(stdout[-300:])
            if not events and harness.unreachable(stdout):      # plain text instead of events: the CLI's own error
                raise JudgeUnreachable(_one_line(stdout[-300:]))
            raise NoAnswer("no result line")
        r = results[-1]
        if r.get("is_error"):
            if harness._limited(str(r.get("result", ""))):
                raise LimitHit(str(r.get("result")))
            if harness.unreachable(str(r.get("result", ""))):
                raise JudgeUnreachable(_one_line(r.get("result")))
            raise ValueError(f"judge error: {r.get('subtype')} {str(r.get('result', ''))[:200]}")
        text = str(r.get("result") or "")
        if "{" not in text and harness._limited(text):      # some CLI versions report the limit as a success
            raise LimitHit(text)
        return text
    texts = [e["item"].get("text", "") for e in events
             if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message"]
    if not texts:
        if harness._limited(stdout):
            raise LimitHit(stdout[-300:])
        errors = [json.dumps(e) for e in events if e.get("type") in ("turn.failed", "error")]
        said = next((s for s in errors if harness.unreachable(s)), None)
        if said:
            raise JudgeUnreachable(_one_line(said))
        raise NoAnswer("no agent_message")
    return "\n".join(texts)


def _one_line(text, limit: int = 200) -> str:
    return " ".join(str(text or "").split())[:limit]


def _score(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 10


def parse_grade(text: str, defect_types) -> dict:
    """The last JSON object in the text that looks like a grade, validated. Raises ValueError."""
    dec = json.JSONDecoder()
    found, i = None, text.find("{")
    while i >= 0:
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict) and "scores" in obj:
            found = obj
        i = text.find("{", end)
    if found is None:
        raise ValueError("no grade JSON in the answer")
    g = found
    scores = g.get("scores")
    if not isinstance(scores, dict) or set(scores) != set(ITEMS):
        raise ValueError(f"scores must have exactly {ITEMS}")
    for k in ITEMS:
        if not isinstance(scores[k], dict) or not _score(scores[k].get("score")):
            raise ValueError(f"score {k} not 0-10")
    if not _score(g.get("overall")):
        raise ValueError("overall not 0-10")
    defects = g.get("defects")
    if not isinstance(defects, list) or not all(isinstance(d, dict) for d in defects):
        raise ValueError("defects must be a list of objects")
    bad = [d.get("type") for d in defects if d.get("type") not in defect_types]
    if bad:
        raise ValueError(f"unknown defect types {bad}")
    for k in ("pass_2m", "pass_05m"):
        if not isinstance(g.get(k), bool):
            raise ValueError(f"{k} must be true or false")
    return g


def combine(grades: list[dict]) -> dict:
    """Median per item and overall, spread = max - min overall, defect type -> number of calls naming it,
    pass flags only with a strict majority."""
    n = len(grades)
    if n < MIN_VALID:
        return {"status": "ungraded", "valid_calls": n, "overall": None}
    overalls = [g["overall"] for g in grades]
    defects = {}
    for g in grades:
        for t in sorted({d["type"] for d in g["defects"]}):
            defects[t] = defects.get(t, 0) + 1
    return {"status": "graded", "valid_calls": n,
            "scores": {k: statistics.median(g["scores"][k]["score"] for g in grades) for k in ITEMS},
            "overall": statistics.median(overalls), "spread": max(overalls) - min(overalls),
            "defects": dict(sorted(defects.items(), key=lambda kv: (-kv[1], kv[0]))),
            "pass_2m": sum(g["pass_2m"] for g in grades) * 2 > n,
            "pass_05m": sum(g["pass_05m"] for g in grades) * 2 > n}


def flag_unstable(spread, grader: dict) -> bool:
    limit = grader.get("unstable_spread")
    return limit is not None and spread is not None and spread > limit


# ---------------------------------------------------------------- panel calls

def call_judge(member, packet, code, files, defect_types, max_turns, max_minutes, product=None) -> str:
    """One real CLI call. Returns the judge's answer text; LimitHit on a usage limit, JudgeUnreachable when the
    CLI could not sign in or connect, ValueError on no answer."""
    prompt = fill_grade_prompt(member, code, files, defect_types, product)
    cmd = grade_command(member, packet, files, max_turns)
    cap = JUDGE_CODEX_CAP if member["harness"] == "codex-cli" else None
    agy = member["harness"] == "agy-cli"
    if agy:                                     # agy reads no prompt from stdin; "=" keeps the prompt the value
        cmd, prompt = cmd + [f"--print={prompt}"], ""
    stdout, stderr, killed = harness.run_cli(cmd, prompt, packet, max_minutes, codex_cap=cap)
    if (harness.agy_limited(stderr) if agy else harness._limited(stderr)) and not stdout.strip():
        raise LimitHit(stderr[-300:])
    if not stdout.strip() and harness.unreachable(stderr):      # nothing on stdout: the CLI never got as far as a result
        raise JudgeUnreachable(_one_line(stderr[-300:]))
    if killed:
        raise RuntimeError(f"judge killed by {killed}")
    if agy:
        return answer_text(member, stdout, stderr, packet=packet, files=files)
    try:
        return answer_text(member, stdout)
    except NoAnswer as e:                       # the tool ended without an answer: stderr is its own voice
        if harness.unreachable(stderr):
            raise JudgeUnreachable(_one_line(stderr[-300:])) from e
        said = _one_line(stderr)
        if not said:
            raise
        raise NoAnswer(f"{e}; the tool said: {said}") from e


def run_panel(packet, code, files, grader, defect_types, panel=None, call=None, product=None) -> dict:
    """Every member's calls (members in parallel, a member's calls in turn). A malformed answer is retried twice,
    then the call is dropped. A usage limit, or a judge that could not sign in or connect, ends the panel at once:
    no retry, no further call. Returns {"grades", "raw", "dropped", "paused", "unreachable"}; unreachable is None or
    "<member id>: <what its CLI said>"."""
    call = call or functools.partial(call_judge, product=product)
    panel = panel or grader["panel"]
    max_turns = max(grader.get("max_turns", 15), len(files) + 4)   # one Read per image if the judge goes serially
    max_minutes = grader.get("call_max_minutes", 15)
    out = {"grades": [], "raw": [], "dropped": 0, "paused": False, "unreachable": None}
    lock = threading.Lock()

    def member_calls(m):
        for c in range(1, m.get("calls", 1) + 1):
            for t in range(1, TRIES + 1):
                with lock:
                    if out["paused"] or out["unreachable"]:
                        return
                rec = {"member": m["id"], "model": m["model"], "call": c, "try": t, "text": ""}
                try:
                    rec["text"] = call(m, packet, code, files, defect_types, max_turns, max_minutes)
                    g = parse_grade(rec["text"], defect_types)
                except LimitHit as e:
                    rec["text"] = rec["text"] or str(e)
                    rec["error"] = "usage limit"
                    with lock:
                        out["raw"].append(rec)
                        out["paused"] = True
                    return
                except JudgeUnreachable as e:
                    rec["text"] = rec["text"] or str(e)
                    rec["error"] = JUDGE_UNREACHABLE
                    with lock:
                        out["raw"].append(rec)
                        out["unreachable"] = out["unreachable"] or f"{m['id']}: {e}"[:300]
                    return
                except Exception as e:                         # noqa: BLE001 - malformed or crashed: retry
                    rec["error"] = f"{type(e).__name__}: {e}"[:500]
                    with lock:
                        out["raw"].append(rec)
                    continue
                g["_member"] = m["id"]
                with lock:
                    out["raw"].append(rec)
                    out["grades"].append(g)
                break
            else:
                with lock:
                    out["dropped"] += 1

    threads = [threading.Thread(target=member_calls, args=(m,)) for m in panel]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return out


# ---------------------------------------------------------------- one part, anchors, the run, the CLI

def _write_json(path: pathlib.Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def grade_part(run_dir, part_id, exam, grader, defect_types, panel, key_path=None, keep=None) -> tuple[dict, dict]:
    """Packet -> panel -> combine -> unblind. Returns (result, {"code", "calls", "raw"}). The packet is deleted."""
    run_dir = pathlib.Path(run_dir)
    key_path = pathlib.Path(key_path) if key_path else run_dir / "grading" / "key.json"
    packet, code = make_packet(run_dir, part_id, exam, key_path=key_path)
    try:
        files = packet_files(packet, code)
        r = run_panel(packet, code, files, grader, defect_types, panel=panel, product=exam.get("product"))
    finally:
        shutil.rmtree(packet, ignore_errors=True)
    key = json.loads(key_path.read_text(encoding="utf-8"))
    if key[code]["part_id"] != part_id or key[code]["run_id"] != run_dir.name:     # unblind through the key
        raise RuntimeError(f"key mismatch for code {code}: {key[code]}")
    if r["paused"]:
        result = {"status": "paused", "valid_calls": len(r["grades"]), "overall": None}
    elif r.get("unreachable"):
        result = {"status": JUDGE_UNREACHABLE, "valid_calls": len(r["grades"]), "overall": None,
                  "error": r["unreachable"]}
    else:
        result = combine(r["grades"])
        if result["status"] == "graded":
            result["unstable"] = flag_unstable(result["spread"], grader)
        else:                                   # too few usable answers: keep the last thing that went wrong
            last = next((x["error"] for x in reversed(r["raw"]) if x.get("error")), None)
            if last:
                result["error"] = re.sub(r"^\w+: ", "", _one_line(last, 300), count=1)   # without "ValueError: "
    result["dropped_calls"] = r.get("dropped", 0)
    return result, {"code": code, "calls": r["grades"], "raw": r["raw"]}


def _save_part(run_dir: pathlib.Path, part_id: str, result: dict, detail: dict) -> None:
    g = run_dir / "grading"
    for i, rec in enumerate(detail["raw"], 1):
        name = f"{part_id}-{rec.get('member', 'judge')}-c{rec.get('call', 0)}-t{rec.get('try', i)}.txt"
        (g / "raw").mkdir(parents=True, exist_ok=True)
        head = f"model: {rec.get('model', '')}\nerror: {rec.get('error', '')}\n---\n"
        (g / "raw" / name).write_text(head + str(rec.get("text", "")), encoding="utf-8")
    _write_json(g / f"{part_id}.json", {"part_id": part_id, "code": detail["code"], "result": result,
                                         "calls": detail["calls"]})


def grade_anchors(run_dir, grader, defect_types) -> tuple[list[dict], bool]:
    """Grade every anchor in this session, each by ITS OWN effective panel (panel_for its builder's model). Drift =
    an anchor overall moved more than drift_delta; only a stored value from the same effective grader version
    (anchor field grader_version) is compared. Stops at the first anchor whose grading stopped (STOPS: a usage
    limit, or a judge that could not sign in or connect)."""
    rows, drift = [], False
    delta = grader.get("drift_delta")
    for a in grader.get("anchors") or []:
        adir = pathlib.Path(a["run"])
        adir = adir if adir.is_absolute() else paths.HOME / adir
        arun = json.loads((adir / "run.json").read_text(encoding="utf-8"))
        exam_part = ((arun.get("parts") or {}).get(a["part"]) or {}).get("exam_part", a["part"])
        exam = {e["part_id"]: e for e in exam_mod.load_exam(packs.pack_dir(arun["exam_version"]))}[exam_part]
        apanel, _ = panel_for(grader, arun.get("model"))
        aversion = grader_version(grader, panel=apanel)
        result, _ = grade_part(adir, a["part"], exam, grader, defect_types, apanel,
                               key_path=pathlib.Path(run_dir) / "grading" / "anchor-key.json")
        row = {"run": a["run"], "part": a["part"], "stored": a["overall"], "now": result.get("overall"),
               "status": result["status"], "grader_version": aversion, "stored_version": a.get("grader_version"),
               "comparable": a.get("grader_version") == aversion}
        if result.get("error"):
            row["error"] = result["error"]
        if row["now"] is not None and row["comparable"]:
            row["moved"] = abs(row["now"] - a["overall"])
            if delta is not None and row["moved"] > delta:
                drift = True
        rows.append(row)
        if result["status"] in STOPS:
            break
    return rows, drift


def _fmt(x) -> str:
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)


def run_overall(parts: dict) -> tuple[float | None, list[str], dict]:
    """Mean of part overalls; failed parts count 0; ungraded / contaminated / paused parts are excluded."""
    counted, values, excluded = [], [], {}
    for pid, p in parts.items():
        g = p.get("grade") or {}
        status = p.get("status", "")
        if p.get("contaminated"):
            excluded[pid] = "contaminated"
        elif status.startswith("failed"):
            counted.append(pid)
            values.append(0)
        elif p.get("resume") or status == "paused":
            excluded[pid] = "paused"
        elif g.get("status") == "graded":
            counted.append(pid)
            values.append(g["overall"])
        elif g.get("status") in ("ungraded", "paused", "no renders", EXAM_PHOTOS_MISSING, JUDGE_UNREACHABLE):
            excluded[pid] = g["status"]
        else:
            excluded[pid] = "not graded"
    return (sum(values) / len(values) if values else None), counted, excluded


def result_line(data: dict) -> str:
    bits = []
    for pid in data["overall_counted"]:
        p = data["parts"][pid]
        if p["status"].startswith("failed"):
            bits.append(f"{pid} 0 ({p['status']})")
        else:
            g = p["grade"]
            extra = ", UNSTABLE" if g.get("unstable") else ""
            bits.append(f"{pid} {_fmt(g['overall'])} (spread {_fmt(g['spread'])}{extra})")
    overall = "none" if data["overall"] is None else f"{data['overall']:.1f}/10"
    s = (f"overall {overall} over {len(data['overall_counted'])} parts (failed parts count 0; blind panel, "
         f"median of {sum(m.get('calls', 1) for m in data['grader_panel'])} calls).")
    if bits:                                    # no part counted (all held or excluded): no empty ". ." sentence
        s += " " + "; ".join(bits) + "."
    if data["excluded"]:
        s += " Excluded: " + ", ".join(f"{k} ({v})" for k, v in data["excluded"].items()) + "."
    s += f" Grader {data['grader_version']}"
    if data.get("grader_swaps"):
        s += " (swapped: " + ", ".join(f"{k} -> {v}" for k, v in data["grader_swaps"].items()) + ")"
    if data.get("grader_drift"):
        s += "; GRADER DRIFT: an anchor moved more than drift_delta, off the line"
    return s + "."


def held_open(data: dict) -> dict:
    """Parts (and anchors) whose grading is unfinished for a reason that is not the builder's: a usage-limit pause,
    a judge that could not sign in or connect, a missing exam photo, or ungraded because calls were dropped. While
    any is left the run is not finished."""
    held = {}
    for pid, p in data["parts"].items():
        g = p.get("grade") or {}
        if g.get("status") in (*STOPS, EXAM_PHOTOS_MISSING):
            held[pid] = g["status"]
        elif g.get("status") == "ungraded" and g.get("dropped_calls"):
            held[pid] = f"ungraded, {g['dropped_calls']} calls dropped"
    for a in data.get("anchors") or []:
        if a.get("status") in STOPS:
            held[f"anchor {a['run']}/{a['part']}"] = a["status"]
    return held


def grade_run(run_id: str, calibration: bool = False) -> int:
    base = paths.CALIBRATION_DIR if calibration else paths.RUNS_DIR
    run_dir = base / run_id
    data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    grader = load_grader()
    defect_types = load_defect_types()
    panel, swaps = panel_for(grader, data.get("model"))
    version = grader_version(grader, panel=panel)
    exam = {e["part_id"]: e for e in exam_mod.load_exam(packs.pack_dir(data["exam_version"]))}
    anchors, drift = grade_anchors(run_dir, grader, defect_types)
    data.update({"grader_version": version, "grader_panel": panel, "grader_swaps": swaps, "anchors": anchors,
                 "grader_drift": drift})
    # What stopped THIS session, if anything (an anchor row or a part's grade). A part held by an earlier session
    # says nothing about today: it is graded again below unless something stops this session first.
    stopper = next((a for a in anchors if a.get("status") in STOPS), None)
    for pid, p in data["parts"].items():
        if stopper:                                 # a usage limit, no sign-in: every later call would end the same
            break
        done_grade = (p.get("grade") or {}).get("status") == "graded"
        if p.get("status") != "done" or p.get("contaminated") or p.get("resume") or done_grade:
            continue
        print(f"[{run_id}] {pid}: grading", flush=True)
        try:
            # a calibration run grades several stand-ins (cube, control) against one exam part: exam_part names it
            result, detail = grade_part(run_dir, pid, exam[p.get("exam_part", pid)], grader, defect_types, panel)
        except ExamPhotosMissing as e:
            p["grade"] = {"status": EXAM_PHOTOS_MISSING, "overall": None, "error": str(e)}
        except FileNotFoundError as e:
            p["grade"] = {"status": "no renders", "overall": None, "error": str(e)}
        else:
            _save_part(run_dir, pid, result, detail)
            p["grade"] = result
        stopper = p["grade"] if p["grade"]["status"] in STOPS else None
        print(f"[{run_id}] {pid}: {p['grade']['status']} {p['grade'].get('overall')}", flush=True)
        _write_json(run_dir / "run.json", data)
    data["overall"], data["overall_counted"], data["excluded"] = run_overall(data["parts"])
    _write_json(run_dir / "run.json", data)
    held = held_open(data)
    if calibration:
        print(f"calibration {run_id}: {result_line(data)}")
        return 0
    if held:
        names = ", ".join(f"{k} ({v})" for k, v in held.items())
        if stopper and stopper.get("status") == JUDGE_UNREACHABLE:
            # doctor is no help here: its sign-in line read fine all through the live failure (2026-11-13)
            print(f"grading unfinished: {names}. A judge could not sign in or connect "
                  f"({stopper.get('error') or 'its tool gave no reason'}). No answer was given, so nothing was "
                  f"graded wrong. Check the judges' sign-in and your internet connection, then grade {run_id} again")
        else:
            print(f"grading unfinished: {names}. Grade {run_id} again later (after a usage limit resets, or when "
                  "the exam photos are back)")
        return 0
    print(result_line(data))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_id")
    ap.add_argument("--calibration", action="store_true",
                    help="grade a run under the calibration folder (never the runs folder)")
    a = ap.parse_args(argv)
    try:
        # the same refusal and the same one-job lock as cli.py (which already holds the lock when it calls in)
        with joblimit.direct_job(paths.HEAVY_LOCK, f"grade {a.run_id}"):
            return grade_run(a.run_id, calibration=a.calibration)
    except (GraderChanged, NoGrader, ValueError, packs.PackMissing, joblimit.JobRefused) as e:
        print(f"grading refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
