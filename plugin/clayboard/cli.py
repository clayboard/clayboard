"""clayboard: the one command. Standard library only until a command needs more, so `setup` and `doctor` work on a PC
where nothing is installed yet.

  setup                                   make the runner's own Python environment and install its parts
  doctor [--quick] [--builder astra]      check this PC; every problem comes with its fix
  calibrate [--pack P] [--resume RUN]     prove the judges (about 8 judge calls)
  run [--check] [--builder astra|claude] [--pack P] [--parts all|a,b]   build exam parts   |   run --resume RUN
  grade RUN                               blind-grade a finished run
  status                                  what is running now, and the runs on this PC
  panel [NAME]                            which judges this PC uses; `panel one-vendor` = Claude alone
  board [--open]                          write the scoreboard page and say where it is (--open: show it too)
  export RUN [--with-logs]                a zip of one run with this PC's identity removed (nothing is uploaded)
  packs [list | fetch P]
  kit [TOOL ...]                          the measuring tools /clayboard:make uses (kit alone lists them)
  lesson [list | add FILE [--share] | share NAME]   lessons kept on this PC; sharing opens a filled-in public form
  trial new FOLDER --lesson FILE --objects a,b,c,d,e,f   |   trial verdict FOLDER      does one lesson really help?

calibrate, run and grade take --detach: the checks run first, then the job continues in the background and this
command returns at once. A build can take 45 minutes per part; shells and tool calls give up long before that.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clock  # noqa: E402
import envsetup  # noqa: E402
import joblimit  # noqa: E402
import paths  # noqa: E402
import settings  # noqa: E402

MIN_RAM_GB = 4
DEFAULT_CONTESTANT = "claude-fable-5-2"
DEFAULT_PACK = "starter-v1"
JOBS = ("calibrate", "run", "grade")        # commands that call an AI or Blender
CHILD_LOCK_WAIT_S = 2                       # the background copy's grace for a lock someone is just letting go of


class Refused(RuntimeError):
    pass


def refuse_paid() -> None:
    """Nothing that could bill. Every job process checks this, the background copy included."""
    try:
        joblimit.refuse_paid(settings.blocking_paid())
    except joblimit.PaidKey as e:
        raise Refused(str(e)) from e


def preflight() -> None:
    """Refusals shared by every job a person types: nothing that could bill, a Claude Code that knows the options
    the bench passes (every single call would fail otherwise), enough memory, no other job running."""
    refuse_paid()
    import cliprobe
    old_cli = cliprobe.refusal("claude-cli")
    if old_cli:
        raise Refused(old_cli)
    try:
        joblimit.require_ram(MIN_RAM_GB, measure=joblimit.free_ram_gb)
    except joblimit.LowMemory as e:
        raise Refused(str(e)) from e
    job = joblimit.probe(paths.HEAVY_LOCK)          # read-only: a background copy may be starting this instant
    if job:
        raise Refused(joblimit.busy_text(job))


# Probed 2026-11: outlives the Bash tool's shell; no window.
def spawn_detached(argv: list[str], log_path: pathlib.Path, popen=subprocess.Popen) -> int:
    """Start `python cli.py <argv> --foreground` as a process that outlives this one; its output goes to log_path."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = 0
    if os.name == "nt":       # its own hidden console (its children inherit it, so no window pops up) and group
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    paths.HOME.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log:
        p = popen([sys.executable, str(HERE / "cli.py"), *argv, "--foreground"], stdin=subprocess.DEVNULL,
                  stdout=log, stderr=subprocess.STDOUT, cwd=str(paths.HOME), creationflags=flags,
                  env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}, close_fds=True)
    return p.pid


def _job(a, label: str, child_argv: list[str], work) -> int:
    """Do `work()` under the heavy-job lock: here, or in a background copy of this command with --detach.
    (main() has already run preflight() for the command a person typed.)"""
    if a.detach and not a.foreground:
        log = paths.LOGS_DIR / (label.replace(" ", "-") + ".log")
        pid = spawn_detached(child_argv, log)
        print(f"Started in the background: {label} (process {pid}).\nCheck on it with: status\nLog: {log}")
        return 0
    try:
        with joblimit.heavy_job(paths.HEAVY_LOCK, label, wait_s=CHILD_LOCK_WAIT_S if a.foreground else 0):
            return work()
    except joblimit.Busy as e:
        raise Refused(str(e)) from e


def _without(argv: list[str], *flags) -> list[str]:
    return [x for x in argv if x not in flags]


def usage_note(n_parts: int, budget: dict, codex_judge: bool = False, contestant: dict | None = None) -> str:
    split = " (half of them on your Codex sign-in)" if codex_judge else ""
    contestant = contestant or {}
    if contestant.get("harness") == "codex-cli":
        import harness
        whose = (f"with {contestant.get('label') or contestant['model']} ({contestant['model']}) on your own Codex "
                 "sign-in (your ChatGPT account): the build counts against that sign-in's limits")
        steps = f"{harness.step_cap(contestant, budget['part_max_turns'])} tool calls"
    else:
        whose = ("billed per use to your own Claude API key (you chose this: own-key on)" if settings.billed_per_use()
                 else "on your own Claude subscription")
        steps = f"{budget['part_max_turns']} turns"
    return (f"This run builds {n_parts} part{'' if n_parts == 1 else 's'} {whose}: up to "
            f"{steps} and {budget['part_max_minutes']} minutes per part. Grading it later "
            f"takes 4 judge calls per part plus 4 for the control check{split}. Cap: {budget['runs_per_week']} "
            "runs a week.")


def codex_would_judge() -> bool:
    """Would a grading on this PC spend calls on Codex? Reads only. A judge problem is not a run's to report (a
    build needs no judge): doctor and grade name it."""
    try:
        import panel
        return panel.uses_codex(panel.plan_grader()[0])
    except Exception:                                # noqa: BLE001
        return False


def cmd_setup(a) -> int:
    envsetup.setup()
    print("Done. Next: doctor")
    return 0


def cmd_doctor(a) -> int:
    import doctor
    try:
        settings.check()
        broken = None
    except settings.SettingsBroken as e:            # doctor still runs: it is where a person looks for what is wrong
        broken = e
    builder = None
    if a.builder:
        import run as run_mod
        try:
            cid = run_mod.resolve_builder(a.builder)
        except run_mod.RunRefused as e:
            raise Refused(str(e)) from e
        builder = json.loads((paths.TOOL_DIR / "contestants" / f"{cid}.json").read_text(encoding="utf-8"))
    checks = doctor.run_all(quick=a.quick, **({"builder": builder} if builder else {}))
    if broken:
        checks.insert(0, {"name": "Settings file", "ok": False, "required": True, "detail": str(broken),
                          "fix": f"correct {settings.home() / 'settings.json'}, or delete it"})
    print(doctor.render_text(checks))
    return 0 if doctor.all_required_ok(checks) else 1


def cmd_run(a) -> int:
    import run as run_mod
    try:
        if a.builder:                                         # plain words ("astra") win over --contestant
            a.contestant = run_mod.resolve_builder(a.builder)
        if a.check and a.resume:
            raise Refused("--check tells you about a new run; --resume continues an old one")
        if a.resume:
            if not (paths.RUNS_DIR / a.resume / "run.json").exists():
                raise Refused(f"no run {a.resume}")
            return _job(a, f"run {a.resume}", _without(a.argv, "--detach"), lambda: run_mod.resume_run(a.resume))
        if a.foreground:                                      # the background copy: the parent already checked
            return _job(a, f"run {a.run_id}", a.argv,
                        lambda: run_mod.start_run(a.contestant, "cold", a.parts, a.pack, a.run_id))
        contestant, budget, exam = run_mod.preflight(a.contestant, "cold", a.parts, a.pack)
        run_id = a.run_id or run_mod._new_run_id(contestant["id"], "cold")
        print(usage_note(len(exam), budget, codex_would_judge(), contestant))
        if a.check:
            print("Nothing was started. To start it: run --detach")
            return 0
        child =_without(a.argv, "--detach") + ([] if a.run_id else ["--run-id", run_id])
        return _job(a, f"run {run_id}", child,
                    lambda: run_mod.start_run(a.contestant, "cold", a.parts, a.pack, run_id))
    except run_mod.RunRefused as e:
        raise Refused(str(e)) from e


def _grader(panel):
    """(the grader a job would use, the judge file as it is) for a job that needs judges; refuses when there is no
    judge or the panel cannot run now. Reads only, so a refusal never changes the judge file (it holds the record
    of a calibration left unfinished). calibrate.judge is the one place that writes it."""
    try:
        grader, old = panel.plan_grader()
    except panel.NoPanel as e:
        raise Refused(str(e)) from e
    problems = panel.not_ready(grader)
    if problems:
        raise Refused(panel.problem_text(grader, problems))
    if panel.uses_codex(grader):                     # the second judge's tool must know its options too
        import cliprobe
        old_cli = cliprobe.refusal("codex-cli")
        if old_cli:
            raise Refused(old_cli)
    return grader, old


def cmd_grade(a) -> int:
    if not (paths.RUNS_DIR / a.run_id / "run.json").exists():
        raise Refused(f"no run {a.run_id}")
    import grade
    import panel
    st = panel.standing(*_grader(panel))
    if st["state"] == "unfinished":                  # never "run calibrate" alone: that starts over
        why = ("the judge setup changed since the last calibration, which was left unfinished" if st["changed"]
               else f"a calibration was left unfinished ({st['why']})")
        raise Refused(f"the judges are not calibrated on this PC: {why}. {st['fix']}")
    if st["state"] != "calibrated":
        raise Refused("the judges are not calibrated on this PC"
                      + (" (the judge setup changed)" if st["state"] == "changed" else "") + ": run calibrate first")
    return _job(a, f"grade {a.run_id}", _without(a.argv, "--detach"), lambda: grade.main([a.run_id]))


def calibration_unfinished(rec: dict, pack: str) -> str:
    """What stopped a calibration, part by part, and the one fix that finishes it (panel.unfinished_plan: doctor
    and `panel` say the same about a calibration left that way)."""
    import panel
    plan = panel.unfinished_plan(rec, pack)
    return f"Calibration unfinished ({plan['why']}).\n{plan['fix']}"


def cmd_calibrate(a) -> int:
    import calibrate
    import packs

    def work() -> int:
        rec = calibrate.calibrate(a.pack, resume=a.resume)
        box, real = rec["cube"].get("overall"), rec["control"].get("overall")
        if rec.get("unfinished"):
            print(calibration_unfinished(rec, a.pack))
            return 1
        if not rec["passed"]:
            print(f"Calibration FAILED: the judges gave a plain box {box} and the real model {real}; they must be "
                  f"at least {calibrate.MIN_GAP:g} apart. Scores from this PC are not trusted yet.")
            return 1
        print(f"Judges calibrated: plain box {box}, real model {real} (gap {rec['gap']:g}).")
        return 0
    try:
        if not a.resume and not packs.control(a.pack):
            raise Refused(f"pack {a.pack} has no control model")
        if not a.foreground:
            import panel
            grader, _ = _grader(panel)                       # before any judge call: can this PC's panel run at all
            if a.resume:                                     # what is left of them; a part already graded is kept
                print(f"Calibration, continued: up to 2 blind gradings (at most {panel.usage_text(grader)}).")
            else:
                print(f"Calibration: 2 blind gradings ({panel.usage_text(grader)}), a few minutes.")
        return _job(a, f"calibrate {a.resume or a.pack}", _without(a.argv, "--detach"), work)
    except (packs.PackMissing, packs.PackBroken, calibrate.CalibrationRefused) as e:
        raise Refused(str(e)) from e


def running():
    """What holds the heavy-job lock right now ({"label", "pid", "at"}), or None. Never takes the lock."""
    return joblimit.probe(paths.HEAVY_LOCK)


def cmd_status(a) -> int:
    job = running()
    if job:
        print(f"Running now: {job.get('label')} (since {clock.local(job.get('at')) or '?'})")
        log = paths.LOGS_DIR / (str(job.get("label", "")).replace(" ", "-") + ".log")
        if log.exists():
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:]:
                print("  " + line)
    else:
        print("Nothing is running.")
    runs = sorted(paths.RUNS_DIR.glob("*/run.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]
    print(f"\nRuns on this PC ({paths.RUNS_DIR}):" if runs else "\nNo runs yet.")
    for f in runs:
        j = json.loads(f.read_text(encoding="utf-8"))
        bits = []
        for pid, p in (j.get("parts") or {}).items():
            score = (p.get("grade") or {}).get("overall")
            bits.append(f"{pid} {p.get('status') or 'not built yet'}" + ("" if score is None else f" {score:g}"))
        overall = "" if j.get("overall") is None else f"  overall {j['overall']:.1f}/10"
        print(f"  {f.parent.name}: " + "; ".join(bits) + overall)
    return 0


def cmd_panel(a) -> int:
    """Say which judges a job would use and whose sign-in their calls count against. With a name: choose that
    panel (one line in settings.json, every other setting kept). Reads grader.json, never writes it: the judge
    file changes when the next calibration starts."""
    import panel
    panels = panel.load_panels()["panels"]
    try:
        if a.name:                                   # every refusal comes before the one write
            if a.name not in panels:
                raise Refused(f"no judge panel {a.name!r}: choose one of {', '.join(panels)}")
            problems = panel.not_ready({"panel": panels[a.name]["panel"]})
            if problems:
                raise Refused(f"the {a.name} panel cannot judge on this PC right now: " + "; ".join(problems))
            panel.read_grader()                      # a damaged judge file is named, and nothing is changed
            f = settings.save({"panel": a.name})
            print(f'Judges set to the {a.name} panel (in {f}; remove the "panel" line there to let this PC choose).')
        g, old = panel.plan_grader()
    except panel.NoPanel as e:
        raise Refused(str(e)) from e
    who = ", ".join(f"{panel.NAMES.get(m.get('harness'), m.get('harness'))} {m.get('model')} x{m.get('calls', 1)}"
                    for m in g["panel"])
    print(f"Judges: {g['label']} panel ({who}).")
    problems = panel.not_ready(g)
    if problems:
        text = panel.problem_text(g, problems)
        print(text[0].upper() + text[1:] + ".")
    st = panel.standing(g, old)                      # the same answer doctor's Judges line gives
    state = st["state"]
    if state == "calibrated":
        print(f"Calibrated {g['calibration'].get('date')}.")
    elif state == "running":
        print(f"A calibration is running now (started {st['since']}). Check on it with: status")
        return 0                                     # not the moment to offer another choice of judges
    elif state == "unfinished":                      # never "calibrate" alone: that starts over
        why = ("The judge setup changed since the last calibration, which was left unfinished" if st["changed"]
               else f"Calibration unfinished ({st['why']})")
        print(f"{why}. {panel.finish_text(g, st)}.")
    else:
        why = "The judge setup changed since the last calibration" if state == "changed" else "Not calibrated yet"
        print(f"{why}: calibrate ({panel.usage_text(g)}).")
    if panel.uses_codex(g):
        again = " (the judges are then calibrated again)" if state == "calibrated" else ""
        print(panel.CLAUDE_ALONE[0].upper() + panel.CLAUDE_ALONE[1:] + again + ".")
    return 0


def open_page(page) -> bool:
    """Hand a page on this PC to the default browser. True when it was handed over; never raises. On Windows this is
    the same as a double click: `explorer.exe <page>` would report an error code even when the page opens."""
    try:
        if hasattr(os, "startfile"):
            os.startfile(str(page))
            return True
        if sys.platform != "darwin" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return False                             # no desktop: the opener would start a text browser and never return
        import webbrowser
        return bool(webbrowser.open(pathlib.Path(page).resolve().as_uri()))
    except Exception:                                # no browser, no desktop: the path is printed either way
        return False


def cmd_board(a) -> int:
    import scoreboard
    paths.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    scoreboard.write()
    page = paths.SCOREBOARD_DIR / "scoreboard.html"
    print(f"Scoreboard: {page}")
    if getattr(a, "open", False):
        print("Opened it in your browser." if open_page(page)
              else "It could not be opened from here: open that file yourself in a browser.")
    return 0


def cmd_own_key(a) -> int:
    """Show or set the one choice about the person's own API key. Off (the default): a key in the shell stops a
    job, so nothing bills by surprise. On: Claude Code is handed the key and bills per use."""
    if a.state:
        f = settings.save({settings.OWN_KEY: a.state == "on"})
        print(f"Saved in {f}.")
    settings.check()                                 # after the write: anything else damaged is still named
    if settings.own_key():
        print("Your own API key: on. When a Claude API key is set in the shell, Claude Code uses it and every "
              "builder and judge call is billed per use to that key. Without a key it uses your subscription. "
              "Switch back with: own-key off")
    else:
        print("Your own API key: off (the default). Jobs use your Claude subscription and stop when a Claude API "
              "key is set in the shell, so nothing is billed by surprise. To use your key on purpose: own-key on")
    return 0


def cmd_export(a) -> int:
    import export
    out = paths.EXPORTS_DIR / f"{a.run_id}.zip"
    try:
        manifest = export.export_run(paths.RUNS_DIR / a.run_id, paths.JOBS_ROOT / a.run_id, out, with_logs=a.with_logs,
                                     stamp=export.stamp(paths.RUNS_DIR / a.run_id))
    except export.ExportRefused as e:
        raise Refused(str(e)) from e
    print(f"Wrote {out} ({len(manifest['files'])} files; your user name, home folder and PC name removed; no photos, "
          "no judges' comments). Nothing was uploaded: send the zip yourself if you want to share it.")
    return 0


def cmd_packs(a) -> int:
    import packs
    try:
        if a.action == "fetch":
            if not a.pack_id:
                raise Refused("packs fetch needs a pack name")
            print(f"{a.pack_id}: {packs.fetch(a.pack_id)} photos downloaded and checked")
            return 0
        for p in packs.list_packs():
            parts = len(list(p["dir"].glob("*/exam.json")))
            wait = len(packs.missing_photos(p["id"]))
            print(f"{p['id']}: {p['title']} ({p['kind']}, {p['licence']}, {parts} part(s)"
                  + (f", {wait} photos to fetch" if wait else "") + ")")
        return 0
    except (packs.PackMissing, packs.PackBroken) as e:
        raise Refused(str(e)) from e


KIT_BLENDER = ("render", "assemble")        # these run inside Blender, without a window
KIT_IMPORT = ("surf", "cdt")                # imported by a build script, not run


def cmd_kit(a) -> int:
    """Run one measuring tool in the person's own folder. No AI is called."""
    tools = {p.stem: p for p in sorted(paths.PHOTO_KIT.glob("*.py"))}
    if a.tool in (None, "list"):
        for name, p in tools.items():
            doc = p.read_text(encoding="utf-8").split('"""', 2)[1].strip().splitlines()[0]
            print(f"{name:10s} {'(import it) ' if name in KIT_IMPORT else ''}{doc}")
        return 0
    if a.tool == "where":
        print(paths.PHOTO_KIT)
        return 0
    if a.tool not in tools:
        raise Refused(f"no tool named {a.tool}; there are: {', '.join(tools)}")
    if a.tool in KIT_IMPORT:
        raise Refused(f"{a.tool} is imported by a build script, from the folder that `kit where` prints")
    if a.tool not in KIT_BLENDER:
        import numpy  # noqa: F401  (missing: main() says to run setup)
        return subprocess.call([sys.executable, str(tools[a.tool]), *a.args])
    if not paths.BLENDER:
        raise Refused("Blender was not found; /clayboard:doctor says how to fix it")
    return subprocess.call([str(paths.BLENDER), "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                            str(tools[a.tool]), "--", *a.args])


def cmd_lesson(a) -> int:
    import lessons
    if a.action == "list":
        files = lessons.saved(paths.LESSONS_DIR)
        for f in files:
            print(f.read_text(encoding="utf-8"))
        print(f"{len(files)} lesson(s) of your own, in {paths.LESSONS_DIR}")
        return 0
    if not a.file:
        raise Refused(f"lesson {a.action} needs a {'file' if a.action == 'add' else 'name'}")
    try:
        if a.action == "add":
            out, words = lessons.add(a.file, paths.LESSONS_DIR)
            print(f"{words}\nSaved on this PC: {out}")
        else:
            words = lessons.find(a.file, paths.LESSONS_DIR).read_text(encoding="utf-8")
            print(words)
        if a.action == "add" and not a.share:
            print("Nothing was sent.")
            return 0
        link, filled = lessons.form_link(words)
    except lessons.LessonRefused as e:
        raise Refused(str(e)) from e
    print("The form opens with this text filled in." if filled else "The text is too long for a filled-in form: paste it there.")
    print("It becomes public only when you press the submit button there.")
    print(f"If no page opened, use this address: {link}" if open_link(link) else f"Open this address: {link}")
    return 0


def open_link(link) -> bool:
    import webbrowser
    try:
        return bool(webbrowser.open(link))
    except (OSError, webbrowser.Error):
        return False


def cmd_trial(a) -> int:
    import trial
    try:
        if a.action == "new":
            print(trial.new(a.folder, a.lesson, [o.strip() for o in (a.objects or "").split(",") if o.strip()]))
        else:
            print(trial.verdict(a.folder))
    except trial.TrialRefused as e:
        raise Refused(str(e)) from e
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="clayboard", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)

    def add(name, job=False):
        p = sub.add_parser(name)
        p.set_defaults(fn=f"cmd_{name.replace(chr(45), chr(95))}")      # the function's NAME, looked up at call time: a test can replace it
        if job:
            p.add_argument("--detach", action="store_true", help="continue in the background and return at once")
            p.add_argument("--foreground", action="store_true", help=argparse.SUPPRESS)
        return p

    add("setup")
    p = add("doctor")
    p.add_argument("--quick", action="store_true", help="skip the test picture")
    p.add_argument("--builder", help="also check what this builder needs (astra: Codex, signed in, new enough)")
    p = add("calibrate", job=True)
    p.add_argument("--pack", default=DEFAULT_PACK)
    p.add_argument("--resume", metavar="RUN_ID")
    p = add("run", job=True)
    p.add_argument("--contestant", default=DEFAULT_CONTESTANT)
    p.add_argument("--builder", help="who builds, in plain words: astra (OpenAI, on your Codex sign-in) or claude")
    p.add_argument("--pack", default=DEFAULT_PACK)
    p.add_argument("--parts", default="all")
    p.add_argument("--run-id", help=argparse.SUPPRESS)
    p.add_argument("--resume", metavar="RUN_ID")
    p.add_argument("--check", action="store_true", help="say what this run would use, start nothing")
    add("grade", job=True).add_argument("run_id")
    add("status")
    add("panel").add_argument("name", nargs="?", help="choose this judge panel, for example one-vendor")
    add("own-key").add_argument("state", nargs="?", choices=("on", "off"),
                                help="on: let Claude Code use your own API key (billed per use); off: the default")
    add("board").add_argument("--open", action="store_true", help="also open the page in the browser")
    p = add("export")
    p.add_argument("run_id")
    p.add_argument("--with-logs", action="store_true", help="include the builder's log (identity removed)")
    p = add("packs")
    p.add_argument("action", nargs="?", default="list", choices=("list", "fetch"))
    p.add_argument("pack_id", nargs="?")
    p = add("kit")
    p.add_argument("tool", nargs="?")
    p.add_argument("args", nargs=argparse.REMAINDER)
    p = add("lesson")
    p.add_argument("action", nargs="?", default="list", choices=("list", "add", "share"))
    p.add_argument("file", nargs="?", help="add: the lesson's JSON file; share: the name of a saved lesson")
    p.add_argument("--share", action="store_true", help="with add: also open the filled-in public form")
    p = add("trial")
    p.add_argument("action", choices=("new", "verdict"))
    p.add_argument("folder")
    p.add_argument("--lesson", help="a saved lesson (.md) or its JSON file")
    p.add_argument("--objects", help="six short names, separated by commas")
    return ap


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    again = envsetup.reexec_argv(argv)
    if again:
        try:
            return subprocess.call(again, env=envsetup.reexec_env())
        except OSError:
            print("The runner's own Python environment is broken (its python does not start), so this runs on the "
                  "Python you started it with. To repair it: setup", file=sys.stderr)
    a = parser().parse_args(argv)
    a.argv = argv
    try:
        if a.command not in ("doctor", "setup") and not (a.command == "own-key" and a.state):
            settings.check()                         # a damaged settings.json: a refusal that names the file, not a
                                                     # traceback later. `own-key on|off` is the repair of its own line
        if a.command in JOBS:                                 # first, before anything else can refuse
            # the background copy re-checks only what could bill: its parent just did the rest, and it takes the
            # real lock itself
            refuse_paid() if a.foreground else preflight()
        return globals()[a.fn](a)
    except (Refused, settings.SettingsBroken) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except ModuleNotFoundError as e:
        print(f"the Python parts are not installed yet ({e}): run setup", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
