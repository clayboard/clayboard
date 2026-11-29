"""One exam run for one contestant: clean job folder per part -> builder -> contamination scan -> hygiene ->
fixed renders -> held-out IoU. No grading (grade.py does that).

Started by cli.py (which holds the heavy-job lock and can detach), or directly (then it refuses a per-use key and
takes the same lock itself):
run.py --contestant claude-fable-5-2 [--pack starter-v1] [--parts all|<id>[,<id>]] [--run-id <id>]
run.py --resume <run_id>        (re-runs paused parts and finishes unfinished ones; no new weekly slot)
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import exam as exam_mod  # noqa: E402
import harness  # noqa: E402
import hygiene as hygiene_mod  # noqa: E402
import iou as iou_mod  # noqa: E402
import jobdir  # noqa: E402
import joblimit  # noqa: E402
import packs  # noqa: E402
import paths  # noqa: E402
import render  # noqa: E402
import settings  # noqa: E402
import usage  # noqa: E402

CONTEXTS = ("scratch",)          # this runner builds from photos only


def needles(part_dir=None) -> list[str]:
    """Path fragments a builder must never touch: the runner's own data folders, each as its full path and as
    '/<parent>/<name>' (which still matches when the start of the path is spelled or redirected differently),
    then the pack's own forbidden words."""
    out = []
    for p in (paths.RUNS_DIR, paths.CALIBRATION_DIR, paths.JOBS_ROOT, paths.USER_PACKS, paths.BUILTIN_PACKS,
              paths.PACKETS_ROOT):
        full = _norm(p).rstrip("/")
        for n in (full, "/" + "/".join(full.split("/")[-2:])):
            if n not in out:
                out.append(n)
    if part_dir:
        out += [w for w in packs.contamination_words(part_dir) if w not in out]
    return out


class RunRefused(RuntimeError):
    pass


def _norm(text) -> str:
    """Lower case, every backslash run (raw, or JSON-escaped in stream-json logs) to one '/'."""
    s = str(text).lower()
    while "\\\\" in s:
        s = s.replace("\\\\", "\\")
    s = s.replace("\\", "/")
    return re.sub(r"(?<![\w:/])/([a-z])/", r"\1:/", s)       # Git Bash /c/users -> c:/users


INPUT_FIELDS = {"file_path", "path", "command", "pattern", "glob", "notebook_path"}
_END = r"(?=/|$|[\s\"'`;,)])"                                  # a path ends here (so caliper != caliper-r2)
_ESCAPE = re.compile(r"<(?:allowed|job)>/\.\.(?:/|$|[\s\"'`;,)])|(?:^|[\s\"'`=;&|(])\.\.(?:/|$)")


def tool_inputs(log_text: str) -> list[str]:
    """The path / command / pattern strings of every tool CALL in a builder log (Claude stream-json tool_use
    inputs; Codex tool items). Tool RESULTS are never read: an honest builder reading the method file gets its
    text echoed back, and that is not a forbidden read."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in INPUT_FIELDS and isinstance(v, str):
                    found.append(v)
                elif isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    for e in harness._events(log_text.splitlines()):
        if e.get("type") == "assistant":
            for c in (e.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    walk(c.get("input"))
        elif e.get("type") in ("item.started", "item.completed"):
            item = e.get("item") or {}
            if item.get("type") in harness.TOOL_EVENT_TYPES:
                walk({k: v for k, v in item.items() if k != "aggregated_output"})
    return found


def contamination(log_text: str, allowed=(), needle_list=None, job=None) -> list[str]:
    """Needles in a builder's tool calls. First the builder's own job folder (full path, and its last 3 parts for
    the MSIX-redirected form) and the allowed tool paths (look.py's folder (with the method scripts inside it), the
    running Python and Blender) are masked; then any '..' out of them is an escape."""
    allow = sorted({_norm(a).rstrip("/") for a in allowed if a}, key=len, reverse=True)
    own = []
    if job:
        j = _norm(job).rstrip("/")
        own = [j, "/" + "/".join(j.split("/")[-3:])]
    wanted = needles() if needle_list is None else list(needle_list)
    hits = set()
    for raw in tool_inputs(log_text):
        t = _norm(raw)
        for p in own:
            t = re.sub(re.escape(p) + _END, "<job>", t)
        for a in allow:
            t = re.sub(re.escape(a) + _END, "<allowed>", t)
        hits.update(n for n in wanted if n in t)
        if _ESCAPE.search(t):
            hits.add("escape: /..")
    return [n for n in wanted + ["escape: /.."] if n in hits]


def _allowed_paths():
    return [paths.TOOL_DIR, pathlib.Path(sys.executable).parent,
            *([pathlib.Path(paths.BLENDER).parent] if paths.BLENDER else [])]


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _load_json(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def write_run_json(run_dir: pathlib.Path, data: dict) -> None:
    tmp = run_dir / "run.json.tmp"
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    tmp.replace(run_dir / "run.json")


def _new_run_id(contestant_id: str, mode: str) -> str:
    base = f"{dt.date.today():%Y-%m-%d}-{contestant_id}-{mode}"
    run_id, n = base, 1
    while (paths.RUNS_DIR / run_id).exists() or (paths.JOBS_ROOT / run_id).exists():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _empty_part():
    return {"status": "", "turns": 0, "minutes": 0, "contaminated": False, "hygiene": {}, "alignment": {},
            "iou": {}, "renders": [], "resume": False, "grade": None}


TOOL_VERSION = re.compile(r'"claude_code_version"[ ]*:[ ]*"([0-9][0-9A-Za-z.+-]{0,30})"')


def resolve_builder(word: str) -> str:
    """The contestant id a person means by a plain word ("astra", "claude") or by its id. RunRefused when no
    shipped contestant answers to it."""
    w = (word or "").strip().lower()
    have = {}
    for f in sorted((paths.TOOL_DIR / "contestants").glob("*.json")):
        c = _load_json(f)
        have[c["id"]] = c.get("label") or c["id"]
        if w == c["id"].lower() or w in [n.lower() for n in c.get("names") or []]:
            return c["id"]
    raise RunRefused(f"no builder called {word!r} (have: {', '.join(sorted(set(have.values())))})")


def builder_record(contestant: dict) -> dict:
    """Who built a run, for run.json and the export: never anything about the person or the PC."""
    return {k: contestant.get(k) for k in ("id", "label", "vendor", "model", "effort", "harness")}


def builder_problems(contestant: dict) -> list[str]:
    """Must-fix reasons a builder cannot start on this PC (doctor's lines for it); [] for a Claude builder, whose
    checks every job already makes."""
    if contestant.get("harness") != "codex-cli":
        return []
    import doctor
    return [f"{c['name']}: {c['detail']} (fix: {c['fix']})" for c in doctor.check_codex_builder(contestant)
            if c and c["required"] and not c["ok"]]


def codex_version() -> str | None:
    """`codex --version` now (its JSON events do not name the tool's version), e.g. "0.170.0"; None if unknown."""
    exe = shutil.which("codex")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "--version"], capture_output=True, text=True, errors="replace", timeout=60,
                           stdin=subprocess.DEVNULL, env=settings.subscription_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]*", p.stdout or "")
    return m.group(0) if m else None


def tool_version(log_text: str):
    """The version the builder's tool gave for itself on the first line of its log that names one, or None. Read
    from the log of the very process that built the part, so it is the version at build time."""
    m = TOOL_VERSION.search(log_text)
    return m.group(1) if m else None


def run_part(contestant: dict, exam: dict, run_dir: pathlib.Path, jobs_root: pathlib.Path, budget: dict,
             job_name: str | None = None) -> dict:
    """Build and measure one part. Never raises: any failure (job folder, builder, scan, render) is a status, so
    one bad part never ends a run that already used its weekly slot."""
    try:
        return _run_part(contestant, exam, run_dir, jobs_root, budget, job_name)
    except Exception as e:                                   # noqa: BLE001
        rec = _empty_part()
        rec.update(status="failed: crash", turns=None, context="scratch",
                   error=f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}")
        return rec


def _run_part(contestant, exam, run_dir, jobs_root, budget, job_name):
    pid = exam["part_id"]
    rec = _empty_part()
    rec["build_prompt_sha"] = harness.build_prompt_sha()   # per part: a resumed run can mix prompt versions
    rec["context"] = "scratch"
    max_turns, max_minutes = budget["part_max_turns"], budget["part_max_minutes"]
    rec["caps"] = {"turns": max_turns, "minutes": max_minutes}
    if contestant.get("harness") == "codex-cli":
        rec["caps"]["tool_calls"] = harness.step_cap(contestant, max_turns)
    job = jobdir.make_job_dir(jobs_root, {**exam, "part_id": job_name or pid},
                              harness.fill_prompt(exam, max_turns, max_minutes))
    rec["job"] = str(job)
    try:
        r = harness.run_builder(contestant, exam, job, max_turns, max_minutes)
    except Exception as e:                                   # noqa: BLE001 - one bad part never ends the run
        r = {"status": "failed: crash", "turns": None, "error": f"{type(e).__name__}: {e}"}
    rec.update({k: v for k, v in r.items() if k in ("status", "turns", "minutes", "usage", "error", "killed_by",
                                                    "orphans_killed", "sweep_error")})
    log = job / "builder-log.txt"
    said = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    rec["builder_tool_version"] = tool_version(said) or (codex_version() if contestant.get("harness") == "codex-cli"
                                                         else None)
    hits = contamination(said, _allowed_paths(), needles(exam["dir"]), job=job) if log.exists() else []
    rec["contaminated"], rec["contamination"] = bool(hits), hits
    if rec["status"] == "paused":
        rec["resume"] = True
        return rec
    glb = job / "out" / "part.glb"
    if rec["status"] != "done":
        return rec
    part_dir = run_dir / pid
    part_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(glb, part_dir / "part.glb")
    try:
        rec["hygiene"] = hygiene_mod.hygiene(glb)
        report, pngs = render.render_views(glb, part_dir / "renders", exam["sizes_mm"], exam["focus_points_mm"])
        rec["alignment"] = report
        if not report.get("ok"):
            rec["status"] = "failed: alignment"
            return rec
        rec["renders"] = [p.relative_to(run_dir).as_posix() for p in map(pathlib.Path, pngs)]
        rec["iou"] = iou_mod.heldout_iou(glb, exam, part_dir / "iou")
    except Exception as e:                                   # noqa: BLE001
        rec["status"] = "failed: measure"
        rec["error"] = f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
    return rec


def _refuse_without_blender() -> None:
    if paths.BLENDER is None or not pathlib.Path(paths.BLENDER).exists():
        raise RunRefused("Blender not found: run doctor, or set CLAYBOARD_BLENDER to the blender program")


def preflight(contestant_id: str, mode: str, parts_arg: str, pack_id: str) -> tuple[dict, dict, list[dict]]:
    """Every reason to refuse a new run, checked before it uses a weekly slot or writes a file.
    Returns (contestant, budget, the exam parts to build)."""
    if mode != "cold":
        raise RunRefused(f"{mode} mode is not in this version; runs are cold only")
    _refuse_without_blender()
    cfile = paths.TOOL_DIR / "contestants" / f"{contestant_id}.json"
    if not cfile.exists():
        have = sorted(p.stem for p in cfile.parent.glob("*.json"))
        raise RunRefused(f"no contestant {contestant_id!r} (have {have})")
    contestant = _load_json(cfile)
    problems = builder_problems(contestant)               # Astra: Codex installed, new enough, ChatGPT sign-in
    if problems:
        raise RunRefused(f"the {contestant.get('label') or contestant['id']} builder cannot start on this PC: "
                         + "; ".join(problems))
    budget = settings.budget()
    try:
        pdir = packs.pack_dir(pack_id)
    except packs.PackMissing as e:
        raise RunRefused(str(e)) from e
    not_here = packs.missing_photos(pack_id)
    if not_here:
        raise RunRefused(f"pack {pack_id}: {len(not_here)} photos are not downloaded yet (packs fetch {pack_id})")
    on_disk = {p.parent.name for p in pdir.glob("*/exam.json")}
    want = sorted(on_disk) if parts_arg == "all" else parts_arg.split(",")
    unknown = sorted(set(want) - on_disk)                   # a typo never burns a weekly slot
    if unknown:
        raise RunRefused(f"no exam part {unknown} in {pack_id} (have {sorted(on_disk)})")
    try:
        exam = [e for e in exam_mod.load_exam(pdir) if e["part_id"] in want]    # nor does a broken pack
    except exam_mod.ExamTampered as e:
        raise RunRefused(f"pack {pack_id} failed its fingerprint check: {e}") from e
    ok, why = usage.can_start_run(budget, paths.USAGE_LOG, _now())
    if not ok:
        raise RunRefused(f"weekly cap reached: {why}")
    return contestant, budget, exam


def start_run(contestant_id: str, mode: str, parts_arg: str, pack_id: str, run_id: str | None = None) -> int:
    contestant, budget, exam = preflight(contestant_id, mode, parts_arg, pack_id)
    run_id = run_id or _new_run_id(contestant["id"], mode)
    run_dir = paths.RUNS_DIR / run_id
    if run_dir.exists() or (paths.JOBS_ROOT / run_id).exists():
        raise RunRefused(f"run {run_id} already exists")
    run_dir.mkdir(parents=True)
    usage.record_run(paths.USAGE_LOG, run_id, _now())       # at START: a crashed run still uses its slot
    started = _now().isoformat(timespec="seconds")
    data = {"run_id": run_id, "contestant": contestant["id"], "model": contestant["model"],
            "builder": builder_record(contestant), "mode": mode,
            "exam_version": pack_id, "context": "scratch", "build_prompt_sha": harness.build_prompt_sha(),
            "grader_version": None, "started": started, "finished": "", "calibration": False,
            "parts": {e["part_id"]: _empty_part() for e in exam}}
    write_run_json(run_dir, data)
    for e in exam:
        print(f"[{run_id}] {e['part_id']}: building", flush=True)
        data["parts"][e["part_id"]] = run_part(contestant, e, run_dir, paths.JOBS_ROOT / run_id, budget)
        print(f"[{run_id}] {e['part_id']}: {data['parts'][e['part_id']]['status']}", flush=True)
        write_run_json(run_dir, data)
    data["finished"] = _now().isoformat(timespec="seconds")
    write_run_json(run_dir, data)
    return 0


def resume_run(run_id: str) -> int:
    _refuse_without_blender()
    run_dir = paths.RUNS_DIR / run_id
    data = _load_json(run_dir / "run.json")
    contestant = _load_json(paths.TOOL_DIR / "contestants" / f"{data['contestant']}.json")
    problems = builder_problems(contestant)
    if problems:
        raise RunRefused(f"the {contestant.get('label') or contestant['id']} builder cannot start on this PC: "
                         + "; ".join(problems))
    data.setdefault("builder", builder_record(contestant))
    budget = settings.budget()
    exam = {e["part_id"]: e for e in exam_mod.load_exam(packs.pack_dir(data["exam_version"]))}
    # paused parts, and parts a dead run never finished (status "" = never built or killed mid-build)
    todo = [pid for pid, p in data["parts"].items() if p.get("resume") or not p.get("status")]
    if not todo:
        print(f"{run_id}: no paused or unfinished parts")
        return 0
    for p in data["parts"].values():                   # parts built before per-part versions were recorded
        p.setdefault("build_prompt_sha", data.get("build_prompt_sha"))
    jobs_root = paths.JOBS_ROOT / run_id
    for pid in todo:
        if data["parts"][pid].get("resume"):
            n = 2
            while (jobs_root / f"{pid}-r{n}").exists():
                n += 1
            name = f"{pid}-r{n}"
        else:                                          # unfinished: its partial folder goes aside, rebuilt clean
            name = pid
            if (jobs_root / pid).exists():
                aside, n = jobs_root / f"{pid}.aborted", 2
                while aside.exists():
                    aside, n = jobs_root / f"{pid}.aborted-{n}", n + 1
                (jobs_root / pid).rename(aside)
        print(f"[{run_id}] {pid}: building ({name})", flush=True)
        data["parts"][pid] = run_part(contestant, exam[pid], run_dir, jobs_root, budget, job_name=name)
        print(f"[{run_id}] {pid}: {data['parts'][pid]['status']}", flush=True)
        write_run_json(run_dir, data)
    data["finished"] = _now().isoformat(timespec="seconds")
    write_run_json(run_dir, data)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--contestant")
    ap.add_argument("--mode", default="cold")
    ap.add_argument("--parts", default="all")
    ap.add_argument("--pack", default="starter-v1")
    ap.add_argument("--run-id", help="use this run id (cli.py passes it to a detached run)")
    ap.add_argument("--resume", metavar="RUN_ID")
    a = ap.parse_args(argv)
    if not a.resume and not a.contestant:
        ap.error("--contestant is required")
    try:
        # the same refusal and the same one-job lock as cli.py (cli.py calls start_run / resume_run, never this)
        with joblimit.direct_job(paths.HEAVY_LOCK, f"run {a.resume or a.run_id or a.contestant}"):
            if a.resume:
                return resume_run(a.resume)
            return start_run(a.contestant, a.mode, a.parts, a.pack, a.run_id)
    except (RunRefused, joblimit.JobRefused, settings.SettingsBroken) as e:
        print(f"run refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
