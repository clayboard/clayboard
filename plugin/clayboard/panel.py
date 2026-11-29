"""Which judges this PC can run, and the grader file (grader.json) that records the choice.

Two panels ship (defaults/panels.json): "reference" = Claude and Codex, two calls each; "one-vendor" = Claude only,
four calls. A PC with no grader file takes the first panel whose command-line tools are installed (a second judge
must also be signed in: an installed, logged-out Codex is never picked). After that the panel stays until the user
picks another one (settings.json "panel") or the rubric or defect list changed. A tool that is gone or a sign-in that
lapses later does not change the panel (that would throw away a calibration): the jobs refuse and name it until it
is fixed. A change writes a new grader file with no calibration and no anchors: scores from two different judge
setups are not comparable, so the PC calibrates again. A damaged grader file is refused, never overwritten.
"""
import json
import pathlib
import shutil

import clock
import grade
import joblimit
import paths
import settings

TOOLS = {"claude-cli": "claude", "codex-cli": "codex"}
NAMES = {"claude-cli": "Claude Code", "codex-cli": "Codex"}
SETUP_KEYS = ("label", "panel", "swap", "max_turns", "call_max_minutes", "rubric_sha", "defects_sha")
SIGN_IN = {"claude-cli": "Claude subscription", "codex-cli": "Codex sign-in"}      # whose allowance a judge call uses
CALIBRATION_GRADINGS = 2                         # a calibration grades the plain box and the pack's known-good model
CLAUDE_ALONE = "to judge with Claude alone, first run: panel one-vendor"


class NoPanel(RuntimeError):
    """No judge panel can be used. str() is the whole refusal; .problem and .fix are its two halves."""

    def __init__(self, problem: str, fix: str = ""):
        super().__init__(f"{problem}: {fix}" if fix else problem)
        self.problem, self.fix = problem, fix


class GraderBroken(NoPanel):
    """grader.json cannot be read as a judge setup."""


def available(which=shutil.which) -> dict:
    """{"claude-cli": bool, "codex-cli": bool}: is each judge's command-line tool installed."""
    return {harness: bool(which(exe)) for harness, exe in TOOLS.items()}


def codex_signed_in(which=shutil.which) -> bool:
    """Does Codex's own status command say it is signed in? Not installed, an error or a broken setup: no."""
    import doctor                                        # standard library only; asks `codex login status`
    c = doctor.check_codex_signin(which=which)
    return bool(c and c["ok"])


def ready(which=shutil.which) -> dict:
    """available(), but the second judge only counts when it is also signed in."""
    have = available(which)
    if have.get("codex-cli") and not codex_signed_in(which):
        have["codex-cli"] = False
    return have


def not_ready(grader: dict, which=shutil.which) -> list[str]:
    """Why this grader's panel cannot judge right now, in plain words ([] = it can)."""
    needs = {m.get("harness") for m in grader.get("panel") or []}
    out = []
    for harness in sorted(needs & set(TOOLS)):
        if not which(TOOLS[harness]):
            out.append(f"{NAMES[harness]} is not installed")
        elif harness == "codex-cli" and not codex_signed_in(which):
            out.append("Codex is not signed in (run `codex login`)")
    return out


def uses_codex(grader: dict) -> bool:
    return any(m.get("harness") == "codex-cli" for m in grader.get("panel") or [])


def usage_text(grader: dict) -> str:
    """What one calibration uses, and of which sign-in. A panel with Codex spends half its calls there: the user
    is told before, never after."""
    per = {}
    for m in grader.get("panel") or []:
        per[m.get("harness")] = per.get(m.get("harness"), 0) + m.get("calls", 1) * CALIBRATION_GRADINGS
    total = sum(per.values())
    if len(per) == 1:
        (harness,) = per
        return f"about {total} judge calls {_whose(harness)}"
    return f"about {total} judge calls: " + ", ".join(f"{n} {_whose(h)}" for h, n in per.items())


def _whose(harness: str) -> str:
    import settings
    if harness == "claude-cli" and settings.billed_per_use():      # the person chose their own key (own-key on)
        return "billed per use to your Claude API key"
    return f"on your {SIGN_IN.get(harness, harness)}"


def problem_text(grader: dict, problems: list[str]) -> str:
    """One sentence for a refusal or a doctor line."""
    text = f"the {grader.get('label')} judge panel cannot run: " + "; ".join(problems)
    if grader.get("label") != "one-vendor":
        text += ". Fix that, or run: panel one-vendor to judge with Claude alone (the judges are then calibrated again)"
    return text


def load_panels(path=None) -> dict:
    return json.loads(pathlib.Path(path or paths.DEFAULTS / "panels.json").read_text(encoding="utf-8"))


def _has_tools(label: str, have: dict, panels: dict) -> bool:
    return all(have.get(h) for h in panels["panels"][label]["needs"])


def choose(have: dict, panels: dict, want: str | None = None) -> tuple[str, list[dict]]:
    """(label, panel members). want = a panel named by the user or kept from before; refused if its tools are missing."""
    if want:
        if want not in panels["panels"]:
            raise NoPanel(f"no panel {want!r} (have {list(panels['panels'])})",
                          f'correct "panel" in settings.json to one of: {", ".join(panels["panels"])}')
        if not _has_tools(want, have, panels):
            fix = "install the missing tool (doctor says how)"
            if want != "one-vendor":
                fix += ", or run: panel one-vendor to judge with Claude alone"
            raise NoPanel(f"panel {want!r} needs {panels['panels'][want]['needs']}, which are not all installed", fix)
        return want, [dict(m) for m in panels["panels"][want]["panel"]]
    for label in panels["order"]:
        if _has_tools(label, have, panels):
            return label, [dict(m) for m in panels["panels"][label]["panel"]]
    raise NoPanel("no judge can run on this PC: the claude command-line tool is not installed")


def fresh_grader(label: str, members: list[dict], panels: dict) -> dict:
    return {"version": 1, "label": label, "panel": members, "swap": dict(panels.get("swap") or {}),
            "max_turns": panels.get("max_turns", 15), "call_max_minutes": panels.get("call_max_minutes", 15),
            "rubric_sha": grade.text_sha(paths.TOOL_DIR / "prompts" / "grade.md"),
            "defects_sha": grade.text_sha(paths.DEFAULTS / "defect-types.json"),
            "unstable_spread": panels.get("unstable_spread"), "drift_delta": panels.get("drift_delta"),
            "calibration": None, "anchors": []}


def save_grader(grader: dict, grader_path=None) -> None:
    grader_path = pathlib.Path(grader_path or paths.GRADER_JSON)
    grader_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = grader_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(grader, indent=2) + "\n", encoding="utf-8")
    tmp.replace(grader_path)


def read_grader(grader_path=None) -> dict | None:
    """grader.json, or None when there is none. Raises GraderBroken when it cannot be a judge setup."""
    grader_path = pathlib.Path(grader_path or paths.GRADER_JSON)
    if not grader_path.exists():
        return None
    try:
        g = json.loads(grader_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        why = "it is not readable JSON"
    else:
        missing = [k for k in ("version", *SETUP_KEYS) if k not in g] if isinstance(g, dict) else None
        if missing is None:
            why = "it is not a JSON object"
        elif missing:
            why = "missing " + ", ".join(missing)
        elif (not isinstance(g["version"], int) or not isinstance(g["panel"], list)
              or not all(isinstance(m, dict) for m in g["panel"])):
            why = "its version or panel list is not valid"
        else:
            return g
    raise GraderBroken(f"the judge setup file {grader_path} is damaged ({why})",
                       "delete it and run calibrate again (the judges are calibrated again)")


def plan_grader(which=shutil.which, grader_path=None) -> tuple[dict, dict | None]:
    """(the grader a job would use, the grader file as it is or None). Writes nothing: the first `is` the second
    when nothing changed. Raises NoPanel when the kept panel's tools are gone (see the module text)."""
    panels = load_panels()
    have = available(which)
    old = read_grader(grader_path)
    want = settings.load().get("panel")
    if not want and old and old["label"] in panels["panels"]:
        gone = [NAMES[h] for h in panels["panels"][old["label"]]["needs"] if not have.get(h)]
        if gone:
            fix = "install it again (doctor says how)"
            if old["label"] != "one-vendor":
                fix += ", or run: panel one-vendor to judge with Claude alone (the judges are then calibrated again)"
            raise NoPanel(f"the {old['label']} judge panel this PC uses cannot run: "
                          + "; ".join(f"{n} is not installed" for n in gone), fix)
        want = old["label"]                              # stay with the panel this PC calibrated
    label, members = choose(have if want else ready(which), panels, want)   # a first pick needs a signed-in tool
    new = fresh_grader(label, members, panels)
    if old and all(old.get(k) == new[k] for k in SETUP_KEYS):
        return old, old
    if old:
        new["version"] = old["version"] + 1
    return new, old


def ensure_grader(which=shutil.which, grader_path=None) -> tuple[dict, bool]:
    """(grader, changed). Writes grader.json when there is none or the setup changed (see the module text)."""
    grader, old = plan_grader(which, grader_path)
    if grader is old:
        return old, False
    save_grader(grader, grader_path)
    return grader, True


# Why a calibration part was not graded (grade.py's statuses), and whether --resume can finish it.
_UNREACHABLE = "judge unreachable"                  # grade.JUDGE_UNREACHABLE
_UNGRADED = {"paused": ("paused by a usage limit", True),
             _UNREACHABLE: ("the judges could not sign in or connect", True),
             "exam photos missing": ("its exam photos are missing", True),
             "ungraded": ("the judges gave too few usable answers", True),
             "no renders": ("its pictures are missing", False)}
_STOPS = ("paused", _UNREACHABLE)                   # grade.STOPS: the next stand-in was never tried


def unfinished(grader: dict | None) -> dict | None:
    """The record of a calibration that stopped before both stand-ins were graded, when its folder is still here
    (so `calibrate --resume` has something to finish). Otherwise None. grader.json can be edited by hand: a record
    that is not shaped like one is no record."""
    cal = (grader or {}).get("calibration")
    if not isinstance(cal, dict) or not cal.get("unfinished") or not isinstance(cal.get("run"), str) or not cal["run"]:
        return None
    try:
        here = (pathlib.Path(paths.HOME) / cal["run"] / "run.json").exists()
    except (OSError, ValueError):
        here = False
    return cal if here else None


def _part_status(rec: dict, part: str):
    p = rec.get(part)
    status = p.get("status") if isinstance(p, dict) else None
    return status if isinstance(status, str) else None


def _part_said(rec: dict, part: str) -> str:
    """What went wrong in the judge's own words, as one short quoted line ("" when the record has none): what its
    CLI said when it could not sign in or connect, or the last error behind "too few usable answers". doctor can
    read "signed in" while every call is refused, so these words are the one clue."""
    p = rec.get(part)
    said = p.get("error") if isinstance(p, dict) else None
    said = " ".join(said.split())[:160] if isinstance(said, str) else ""
    return f' ("{said}")' if said else ""


def unfinished_plan(rec: dict, pack: str = "", setup_changed: bool = False) -> dict:
    """What stopped a calibration, part by part, and the one step that finishes it:
    {"why": text, "fix": text, "resume": the run id to pass to --resume, or None when only a new one will do}.
    setup_changed: the judges are not the ones that were stopped. They grade both stand-ins again on the kept
    pictures, so a usage limit of the old judges is nothing to wait for.
    rec["interrupted"]: the record calibrate.judge writes before the first judge call. Read later it means the
    process ended while the judges were at work; what is left can still be judged."""
    run = pathlib.PurePosixPath(str(rec["run"]).replace("\\", "/")).name
    cut_short = bool(rec.get("interrupted"))
    why, statuses, resumable = [], set(), True
    parts = (("cube", "plain box"), ("control", "real model"))
    paused = any(_part_status(rec, part) in _STOPS for part, _ in parts)
    for part, name in parts:
        status = _part_status(rec, part)
        if status == "graded":
            continue
        if cut_short and status != "no renders":
            text, ok = "not judged yet", True
        elif status is None and paused:             # grading stops at a usage limit or a failed sign-in: the next
            text, ok = "not reached yet", True      # part was never tried
        else:
            text, ok = _UNGRADED.get(status, ("it was not graded", False))
            if status in (_UNREACHABLE, "ungraded"):    # the tool's own words, or the last error of a dropped call
                text += _part_said(rec, part)
        why.append(f"{name}: {text}")
        statuses.add(status)
        resumable = resumable and ok
    if not resumable:
        fix = "Start a new calibration: calibrate"
    elif "exam photos missing" in statuses and not cut_short:
        fix = f"Fetch the photos (packs fetch {rec.get('pack') or pack}), then: calibrate --resume {run}"
    elif setup_changed:
        fix = f"Finish it with the judges set now: calibrate --resume {run}"
    elif cut_short:
        fix = f"It was cut short; finish it: calibrate --resume {run}"
    elif _UNREACHABLE in statuses:
        fix = f"Check the judges' sign-in and your internet connection, then: calibrate --resume {run}"
    elif "paused" in statuses:
        fix = f"When the usage limit resets: calibrate --resume {run}"
    else:
        fix = f"Ask the judges again: calibrate --resume {run}"
    return {"why": "; ".join(why) or "its result was not written down", "fix": fix,
            "resume": run if resumable else None}


def finish_text(grader: dict, plan: dict) -> str:
    """A stopped calibration's fix plus what it uses, and of whose sign-in. Resuming uses "at most" that much: a
    stand-in the same judges already graded is kept."""
    return f"{plan['fix']} ({'at most ' if plan['resume'] else ''}{usage_text(grader)})"


def calibrating_now() -> dict | None:
    """The heavy job running right now when it is a calibration ({"label", "pid", "at"}), else None. Reads only."""
    job = joblimit.probe(paths.HEAVY_LOCK)
    return job if job and str(job.get("label") or "").startswith("calibrate") else None


def standing(g: dict, old: dict | None) -> dict:
    """Where this PC's judges stand, from plan_grader()'s pair: the one answer behind doctor's Judges line, `panel`
    and a refused `grade`, so the three never name different next steps.
    {"state": "calibrated"}
    {"state": "running", "since": local time}     a calibration is at work now: nothing to start or resume
    {"state": "unfinished", "changed": bool, "why", "fix", "resume"}     see unfinished_plan
    {"state": "changed"}                          calibrated once, then the judge setup changed
    {"state": "new"}                              never calibrated"""
    if g is old and calibrated(g):
        return {"state": "calibrated"}
    job = calibrating_now()
    if job:
        return {"state": "running", "since": clock.local(job.get("at")) or "just now"}
    changed = g is not old and old is not None
    left = unfinished(old)
    if left:
        return {"state": "unfinished", "changed": changed, **unfinished_plan(left, setup_changed=changed)}
    return {"state": "changed" if changed else "new"}


def calibrated(grader: dict) -> bool:
    """A passed calibration made by THIS grader: its version is the one grade_run stamps on a calibration run (no
    builder model), so a stale or hand-edited record never reads as calibrated."""
    cal = grader.get("calibration") or {}
    if not cal.get("passed"):
        return False
    try:
        members, _ = grade.panel_for(grader, None)
        return cal.get("grader_version") == grade.grader_version(grader, panel=members)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
