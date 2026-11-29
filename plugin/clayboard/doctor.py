"""Every check a PC must pass before a run, each with a plain way to fix it. Calls no AI and installs nothing.
Standard library only at import: it must run on a PC where the Python parts are not installed yet."""
import importlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import joblimit
import paths
import settings

BLENDER_WANTED = (5, 0)       # one Blender version per release: versions draw slightly different pictures
PARTS = (("numpy", "numpy"), ("scipy", "scipy"), ("trimesh", "trimesh"), ("PIL", "pillow"),
         ("cv2", "opencv-python"), ("shapely", "shapely"))
MIN_RAM_GB, MIN_DISK_GB = 4, 5
HOW = {"claude": "install Claude Code (https://claude.com/claude-code), then run `claude` once and sign in",
       "codex": "optional: install the Codex command-line tool and run `codex login`; Claude alone can judge"}
CODEX_BUILDER_FIX = ("install the Codex command-line tool (https://developers.openai.com/codex/cli), then run "
                     "`codex login` and sign in with your ChatGPT account; or build with Claude instead")
BLENDER_FIX = (f"install Blender {BLENDER_WANTED[0]}.{BLENDER_WANTED[1]} from https://www.blender.org/download/ "
               "(or set CLAYBOARD_BLENDER to its program file)")


def _c(name, ok, detail, fix="", required=True) -> dict:
    return {"name": name, "ok": bool(ok), "required": required, "detail": detail, "fix": "" if ok else fix}


def _out(cmd, run=subprocess.run, timeout=60, env=None):
    """(exit code, output) of a short command; (None, reason) when it cannot start. env None = this shell's."""
    try:
        p = run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"{type(e).__name__}: {e}"


def _first_line(text: str, limit=80) -> str:
    return (text.strip().splitlines() or ["?"])[0][:limit]


def check_python(v=None) -> dict:
    v = v or sys.version_info
    return _c("Python", tuple(v[:2]) >= (3, 11), f"{v[0]}.{v[1]}.{v[2]}", "install Python 3.11 or newer from python.org")


def check_parts(importer=importlib.import_module) -> dict:
    missing = []
    for module, pip_name in PARTS:
        try:
            importer(module)
        except Exception:                                    # noqa: BLE001 - a broken install counts as missing
            missing.append(pip_name)
    return _c("Python parts", not missing, "all installed" if not missing else "missing: " + ", ".join(missing),
              "run: setup")


def check_blender(blender="default", run=subprocess.run) -> dict:
    exe = paths.BLENDER if blender == "default" else blender
    if exe is None or not pathlib.Path(exe).exists():
        return _c("Blender", False, "not found" if exe is None else f"not found at {exe}", BLENDER_FIX)
    code, text = _out([str(exe), "--version"], run)
    m = re.search(r"Blender (\d+)\.(\d+)", text or "")
    if code != 0 or not m:
        return _c("Blender", False, f"{exe} did not report its version", BLENDER_FIX)
    got = (int(m.group(1)), int(m.group(2)))
    return _c("Blender", got == BLENDER_WANTED, f"{got[0]}.{got[1]} at {exe}",
              "this version of the runner needs exactly that one (the judges score pictures, and Blender versions "
              "draw them slightly differently): " + BLENDER_FIX)


def check_render(render_views=None) -> dict:
    """One real picture of the shipped test cube: proves Blender can draw on this PC, graphics driver included."""
    name = "Test picture"
    try:
        if render_views is None:
            import render
            render_views = render.render_views
        with tempfile.TemporaryDirectory(prefix="b3-doctor-") as tmp:
            report, pngs = render_views(paths.TOOL_DIR / "tests" / "fixtures" / "blender_cube.glb", tmp,
                                        {"x": 2000, "y": 2000, "z": 2000}, [[0, 0, 0]] * 3, only="front",
                                        timeout_s=180)
            ok = bool(report.get("ok")) and bool(pngs) and pathlib.Path(pngs[0]).stat().st_size > 1000
        return _c(name, ok, "Blender drew a test picture" if ok else f"no picture ({report.get('reason')})",
                  "update the graphics driver, then run doctor again")
    except Exception as e:                                   # noqa: BLE001
        return _c(name, False, f"{type(e).__name__}: {str(e)[:200]}", "fix Blender first, then run doctor again")


def check_tool(name, exe, required, which=shutil.which, run=subprocess.run) -> dict:
    path = which(exe)
    if not path:
        return _c(name, False, "not installed", HOW[exe], required)
    code, text = _out([path, "--version"], run)
    return _c(name, code == 0, _first_line(text, 60), HOW[exe], required)


def check_cli_options(harness_name="claude-cli", which=shutil.which, run=None, builder=False):
    """Does the installed CLI know every option the bench passes to it (cliprobe.py: asked with the bench's own
    command lines, nothing runs)? None when the tool is not installed: its own line says so. Claude Code is a must
    (every judge call would fail); Codex is the optional second judge."""
    import cliprobe
    claude = harness_name == "claude-cli"
    name = "Claude Code options" if claude else ("Codex options (builder)" if builder
                                                 else "Codex options (optional second judge)")
    r = cliprobe.check(harness_name, which, run)
    if r["ok"] is None:
        if r["why"] == "not installed":
            return None
        return _c(name, False, f"could not check ({r['why']})", "run doctor again", required=False)
    if r["ok"]:
        return _c(name, True, "it knows every option the bench passes")
    return _c(name, False, cliprobe.problem(r, harness_name),
              cliprobe.fix(harness_name)[0].lower() + cliprobe.fix(harness_name)[1:] + ", then run doctor again",
              required=claude or builder)


def _passed(stamp, now=None):
    """The moment in a sign-in status's loginExpiresAt when it lies in the past, else None (also for no date)."""
    import datetime as dt
    try:
        when = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when if when < (now or dt.datetime.now(dt.timezone.utc)) else None


def check_claude_signin(which=shutil.which, run=subprocess.run, now=None, own=None) -> dict:
    """Signed in with a subscription, not an API key (which would bill per use). Never shows who is signed in.
    A sign-in whose date has passed still reads "signed in" (first test on a second PC, 2026-11-13: one that had
    run out months before). The date is the one thing that says so. On a PC in use it lies about a week ahead."""
    name = "Claude sign-in"
    path = which("claude")
    if not path:
        return _c(name, False, "Claude Code is not installed", HOW["claude"])
    _code, text = _out([path, "auth", "status"], run, env=settings.subscription_env())   # what a judge call sees
    try:
        j = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        return _c(name, False, "could not check", "run `claude` once yourself and sign in with your subscription",
                  required=False)
    if not j.get("loggedIn"):
        return _c(name, False, "not signed in", "run `claude` and sign in with your Claude subscription")
    if j.get("authMethod") != "claude.ai":
        if settings.own_key_or_off() if own is None else own:      # the person's own choice (own-key on)
            return _c(name, True, f"{j.get('authMethod')}, billed per use (you chose this: own-key on)")
        return _c(name, False, f"signed in with {j.get('authMethod')}, not a subscription",
                  "runs would be billed per use: sign in with your Claude subscription instead (`claude`, then "
                  "/login). To use that sign-in on purpose and be billed per use, run: own-key on")
    gone = _passed(j.get("loginExpiresAt"), now)
    if gone:                                # not a must-fix: what the date means is the tool's business, not ours
        return _c(name, False, f"its sign-in date passed on {gone.astimezone():%Y-%m-%d} (Claude Code still reports "
                  "it as signed in); judge calls may be refused",
                  "start `claude` once and check that it answers; if it asks, type /login; then run doctor again",
                  required=False)
    return _c(name, True, f"subscription ({j.get('subscriptionType') or 'plan not shown'})")


def check_codex_signin(which=shutil.which, run=subprocess.run, name="Codex sign-in (optional second judge)",
                       required=False, fix=HOW["codex"]):
    """None when Codex is not installed (nothing to say). A judge's sign-in is optional; a builder's is not."""
    path = which("codex")
    if not path:
        return None
    code, text = _out([path, "login", "status"], run, env=settings.subscription_env())   # what a judge call sees
    low = text.lower()
    if "api key" in low and "not logged in" not in low:  # never shown: the line can carry part of the key
        return _c(name, False, "signed in with an API key, which bills per use",
                  "run `codex logout`, then `codex login` and sign in with your ChatGPT account", required=required)
    ok = code == 0 and "logged in" in low and "not logged in" not in low
    return _c(name, ok, "signed in" if ok else _first_line(text), fix, required=required)


def _version(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def check_codex_builder(contestant: dict, which=shutil.which, run=None) -> list[dict]:
    """Only when the person chose a builder that runs on Codex (Astra): Codex installed and new enough for that
    model, signed in with a ChatGPT account (never an API key, the same rule as the judge), and knowing every option
    the bench passes. All must-fix: without them every build would fail or bill per use."""
    label = contestant.get("label") or contestant.get("model")
    ask = run or subprocess.run                   # the options check asks through cliprobe.RUN unless given one
    path = which("codex")
    if not path:
        return [_c(f"Codex for the {label} builder", False, "not installed", CODEX_BUILDER_FIX)]
    want = contestant.get("min_cli_version")
    code, text = _out([path, "--version"], ask)
    have = _version(text) if code == 0 else None
    new_enough = bool(have) and (not want or have >= _version(want))
    detail = _first_line(text, 60) + ("" if new_enough or not want else f" (needs {want} or newer for {label})")
    out = [_c(f"Codex for the {label} builder", new_enough, detail,
              "update the Codex command-line tool (for example `npm install -g @openai/codex`), then run doctor "
              "again; or build with Claude instead")]
    out.append(check_codex_signin(which, ask, name=f"Codex sign-in ({label} builder)", required=True,
                                  fix="run `codex login` and sign in with your ChatGPT account (the build counts "
                                      "against that sign-in); or build with Claude instead"))
    opts = check_cli_options("codex-cli", which, run, builder=True)
    if opts:
        out.append(opts)
    return out


def check_no_paid_keys(env=None, own=None) -> dict:
    """own: the person's choice to use their own key (None = read it from settings.json)."""
    paid = settings.paid_env(env)
    if settings.own_key_or_off() if own is None else own:
        return _c("Nothing that bills", True,
                  f"{', '.join(paid)} is set and will be used: runs are billed per use (you chose this: own-key on)"
                  if paid else "no API key in this shell (own-key is on: a key set later would be used and billed)")
    return _c("Nothing that bills", not paid, "no API key in this shell" if not paid else "set: " + ", ".join(paid),
              "remove it from this shell: with it, the AI tool bills per use instead of using your subscription. "
              "To use your own key on purpose and be billed per use, run: own-key on")


def check_memory(free=None) -> dict:
    try:
        gb = (free or joblimit.free_ram_gb)()
    except OSError as e:
        return _c("Free memory", False, f"could not read it ({type(e).__name__})",
                  f"make sure {MIN_RAM_GB} GB is free (close other programs), then run doctor again")
    return _c("Free memory", gb >= MIN_RAM_GB, f"{gb:.1f} GB free", f"close other programs ({MIN_RAM_GB} GB needed)")


def check_home() -> dict:
    try:
        paths.HOME.mkdir(parents=True, exist_ok=True)
        probe = paths.HOME / ".write-test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return _c("Data folder", True, str(paths.HOME))
    except OSError as e:
        return _c("Data folder", False, f"{paths.HOME}: {e}", "set CLAYBOARD_HOME to a folder you can write to")


def check_disk(usage=shutil.disk_usage) -> dict:
    try:
        gb = usage(paths.HOME).free / 1024 ** 3
    except OSError as e:
        return _c("Free disk space", False, str(e), "fix the data folder first")
    return _c("Free disk space", gb >= MIN_DISK_GB, f"{gb:.0f} GB free", f"free up space ({MIN_DISK_GB} GB needed)")


def check_pack(pack_id="starter-v1") -> dict:
    try:
        import exam
        import packs
        parts = exam.load_exam(packs.pack_dir(pack_id))
        missing = packs.missing_photos(pack_id)
        packs.control(pack_id)
        return _c("Exam pack", not missing,
                  f"{pack_id}: {len(parts)} part(s), fingerprints hold" if not missing
                  else f"{pack_id}: {len(missing)} photos not downloaded", f"run: packs fetch {pack_id}")
    except Exception as e:                                   # noqa: BLE001
        return _c("Exam pack", False, f"{type(e).__name__}: {str(e)[:200]}",
                  "reinstall the plugin (a pack file is missing or changed)")


def check_judges() -> dict:
    """Which panel a job would use and whether it is calibrated (panel.standing). Reads grader.json, never writes
    it. A calibration that is running now is named as running; one that stopped part way (a usage limit, a PC
    switched off) is named with the command that finishes it."""
    name = "Judges"
    calibrate_fix = ("run: calibrate (about 8 judge calls, billed per use to your API key)"
                     if settings.billed_per_use() else "run: calibrate (about 8 judge calls on your subscription)")
    try:
        import panel
        g, old = panel.plan_grader()
        calls = sum(m.get("calls", 1) for m in g["panel"])
        calibrate_fix = f"run: calibrate ({panel.usage_text(g)})"
        if panel.uses_codex(g):
            calibrate_fix += f"; {panel.CLAUDE_ALONE}"
        problems = panel.not_ready(g)
        if problems:
            text = panel.problem_text(g, problems)
            detail, _, fix = text.partition(". Fix that, or ")
            return _c(name, False, detail, ("fix that, or " + fix) if fix else "fix that, then run doctor again",
                      required=False)
        what = f"{g['label']} panel ({calls} calls per part)"
        st = panel.standing(g, old)                          # the same answer `panel` and a refused `grade` give
        state = st["state"]
        if state == "calibrated":
            return _c(name, True, f"{what}, calibrated {g['calibration'].get('date')}")
        if state == "running":                               # this command is how a person checks on it
            return _c(name, False, f"{what}: a calibration is running now (started {st['since']})",
                      "nothing to do until it ends: `status` shows its last lines, then run doctor again",
                      required=False)
        if state == "unfinished":                            # never "run: calibrate" alone: that starts over
            fix = calibrate_fix
            if st["resume"]:
                fix = panel.finish_text(g, st)
                fix = fix[0].lower() + fix[1:] + (f"; {panel.CLAUDE_ALONE}" if panel.uses_codex(g) else "")
            detail = (f"{what}: the judge setup changed since the last calibration, which was left unfinished"
                      if st["changed"] else f"{what}, calibration unfinished ({st['why']})")
            return _c(name, False, detail, fix, required=False)
        if state == "changed":
            return _c(name, False, f"{what}: the judge setup changed since the last calibration", calibrate_fix,
                      required=False)
        return _c(name, False, f"{what}, not calibrated yet", calibrate_fix, required=False)
    except ModuleNotFoundError:
        return _c(name, False, "cannot check until the Python parts are installed", "run: setup", required=False)
    except Exception as e:                                   # noqa: BLE001 - panel.NoPanel carries its own fix
        return _c(name, False, (getattr(e, "problem", "") or str(e))[:200], getattr(e, "fix", "") or HOW["claude"])


def run_all(quick=False, builder=None) -> list[dict]:
    """builder: the chosen builder's contestant record; one that runs on Codex adds its must-fix lines."""
    checks = [check_python(), check_parts(), check_home(), check_disk(), check_memory(), check_no_paid_keys(),
              check_blender()]
    if not quick and checks[-1]["ok"]:
        checks.append(check_render())
    checks += [check_tool("Claude Code", "claude", True), check_cli_options("claude-cli"), check_claude_signin(),
               check_tool("Codex (optional second judge)", "codex", False), check_cli_options("codex-cli"),
               check_codex_signin()]
    if builder and builder.get("harness") == "codex-cli":
        checks += check_codex_builder(builder)
    return [c for c in checks if c] + [check_pack(), check_judges()]


def all_required_ok(checks) -> bool:
    return all(c["ok"] for c in checks if c["required"])


def render_text(checks) -> str:
    lines = []
    for c in checks:
        mark = "[ok]" if c["ok"] else ("[!!]" if c["required"] else "[--]")
        lines.append(f"{mark} {c['name']}: {c['detail']}")
        if c["fix"]:
            lines.append(f"       fix: {c['fix']}")
    bad = sum(1 for c in checks if c["required"] and not c["ok"])
    lines += ["", "Ready." if not bad else f"{bad} thing(s) to fix before a run."]
    return "\n".join(lines)
