"""The open folder stands alone: no private material from the bench it was lifted from, no personal paths, and its fast tests pass when the
folder is copied to a place with no other repo around it."""
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

import paths

OPEN_ROOT = paths.ROOT.parent                      # tools/clayboard, the marketplace root
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
EXEMPT = {"test_open_folder.py"}        # this file lists the words
FORBIDDEN = ("mv-bench", "heavylock", "data/3d-bench", "docs/3d/bench", "trials.md", "models/mod-parts",
             "models/car-models", "assets.modvision3d.com", "bbs-lm276", "astra-adro", "hood-alpha-n", "oncar",
             "mv_blender", "mv_bench_tmp", "mv_grade_tmp", "mv_agy_exe", "bench-budget.json", "paths.repo")


def _files():
    for p in sorted(OPEN_ROOT.rglob("*")):
        if p.is_file() and not (set(p.relative_to(OPEN_ROOT).parts) & SKIP_DIRS):
            yield p


def test_no_private_words_anywhere():
    bad = []
    for p in _files():
        if p.name in EXEMPT:
            continue
        low = p.read_bytes().lower()
        bad += [f"{p.relative_to(OPEN_ROOT).as_posix()}: {w}" for w in FORBIDDEN if w.encode() in low]
    assert bad == []


def test_nothing_that_ships_names_the_site_it_grew_out_of():
    """Owner, 2026-11-13: Clayboard is its own thing, not named or branded after the site it started in. Only the
    two tests that list forbidden words may spell the name."""
    lists = {"test_open_folder.py", "test_harness.py"}
    bad = [p.relative_to(OPEN_ROOT).as_posix() for p in _files()
           if p.name not in lists and b"modvision" in p.read_bytes().lower()]
    assert bad == []


def test_no_personal_paths_anywhere():
    """No file names this PC's user folder, in any spelling (text, JSON-escaped, or UTF-16 inside a binary)."""
    user = pathlib.Path.home().name.lower()
    words = [f"users/{user}", f"users\\{user}", f"users\\\\{user}", f"home/{user}"]
    bad = []
    for p in _files():
        low = p.read_bytes().lower()
        bad += [f"{p.relative_to(OPEN_ROOT).as_posix()}: {w}" for w in words
                if w.encode() in low or w.encode("utf-16-le") in low]
    assert bad == []


def test_everything_the_runner_ships_is_inside_the_plugin_folder():
    assert paths.TOOL_DIR.parent == paths.ROOT and paths.BUILTIN_PACKS == paths.ROOT / "packs"
    for inside in (paths.DEFAULTS, paths.SKILL_SCRIPTS, paths.QA_SCRIPTS):
        assert paths.TOOL_DIR in inside.parents
    for outside in (paths.RUNS_DIR, paths.JOBS_ROOT, paths.CALIBRATION_DIR, paths.GRADER_JSON, paths.USER_PACKS):
        assert OPEN_ROOT not in outside.parents


@pytest.mark.slow
def test_fast_tests_pass_in_a_bare_copy(tmp_path):
    dst = tmp_path / "clayboard"
    shutil.copytree(OPEN_ROOT, dst, ignore=shutil.ignore_patterns(*SKIP_DIRS))
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAYBOARD_")}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                       cwd=dst / "plugin" / "clayboard", env=env, capture_output=True, text=True, timeout=1200)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


def test_no_file_here_is_hidden_from_git():
    """The repo around this folder ignores some file types (3D models among them). An ignored fixture or pack file
    is silently left out of every commit, so it never reaches the zip a tester gets (seen 2026-11-13: one test
    fixture). Skipped where the folder is not inside a git checkout (the bare copy, a tester's unzipped folder)."""
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    r = subprocess.run(["git", "status", "--ignored", "--short", "--", "."], cwd=OPEN_ROOT, capture_output=True,
                       text=True)
    if r.returncode != 0:
        pytest.skip("not inside a git checkout")
    hidden = [ln[3:] for ln in r.stdout.splitlines()
              if ln.startswith("!! ") and not any(d in ln for d in SKIP_DIRS)]
    assert hidden == [], "ignored by git, so missing from every commit: add a rule to this folder's .gitignore"
