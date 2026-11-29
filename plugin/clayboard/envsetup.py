"""The runner's own Python environment (<home>/venv), so nothing is installed into the user's system Python.
Standard library only: this file runs before the Python parts exist."""
import os
import pathlib
import subprocess
import sys

import settings

REQUIREMENTS = pathlib.Path(__file__).resolve().parent.parent / "requirements.txt"
REEXEC_FLAG = "CLAYBOARD_REEXEC"      # set in the re-run copy's environment: it never re-runs itself again


def venv_dir(home=None) -> pathlib.Path:
    return pathlib.Path(home or settings.home()) / "venv"


def venv_python(home=None) -> pathlib.Path:
    return venv_dir(home) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def inside(home=None) -> bool:
    """True when this process already runs on the runner's own Python."""
    return pathlib.Path(sys.prefix).resolve() == venv_dir(home).resolve()


def _works(vp, run) -> bool:
    try:
        return run([str(vp), "-c", "import sys"]).returncode == 0
    except OSError:
        return False


def setup(home=None, run=subprocess.run, log=print) -> pathlib.Path:
    """Make the environment if it is missing (or remake it when its python does not run), then install
    requirements.txt into it. Returns its python."""
    vp = venv_python(home)
    make = None
    if not vp.exists():
        log(f"making the runner's own Python environment: {venv_dir(home)}")
        make = [sys.executable, "-m", "venv", str(venv_dir(home))]
    elif not _works(vp, run):
        log(f"the runner's own Python environment is broken; making it again: {venv_dir(home)}")
        make = [sys.executable, "-m", "venv", "--clear", str(venv_dir(home))]
    if make:
        r = run(make)
        if r.returncode != 0 or not vp.exists():
            raise RuntimeError("could not make the Python environment (python -m venv failed)")
    log("installing the Python parts (numpy, scipy, trimesh, Pillow, OpenCV, shapely, pytest): a few minutes")
    r = run([str(vp), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(REQUIREMENTS)])
    if r.returncode != 0:
        raise RuntimeError("pip could not install the Python parts (its own lines above say why)")
    return vp


def reexec_argv(argv, home=None):
    """The command that runs cli.py again on the runner's own Python; None when that is not needed (already inside
    it, not set up yet, CLAYBOARD_NO_VENV is set for a developer's own Python, this is already the re-run copy) or
    not wanted (setup: the repair must not be sent into the environment it repairs)."""
    vp = venv_python(home)
    if (not vp.exists() or inside(home) or os.environ.get("CLAYBOARD_NO_VENV") or os.environ.get(REEXEC_FLAG)
            or list(argv[:1]) == ["setup"]):
        return None
    return [str(vp), str(pathlib.Path(__file__).resolve().parent / "cli.py"), *argv]


def reexec_env(env=None) -> dict:
    """The re-run copy's environment: this one, marked so the copy never re-runs itself (if inside() misjudges a
    junction, a short path name or letter case, that would loop forever)."""
    return {**(os.environ if env is None else env), REEXEC_FLAG: "1"}
