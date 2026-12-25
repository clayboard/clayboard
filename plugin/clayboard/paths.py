"""Every path the runner uses. All of them come from settings.py: nothing is fixed to one machine."""
import os
import pathlib
import tempfile

import settings

TOOL_DIR = pathlib.Path(__file__).resolve().parent
ROOT = TOOL_DIR.parent                              # the plugin folder: clayboard/, packs/, commands/, skills/
DEFAULTS = TOOL_DIR / "defaults"                    # shipped: defect-types.json, panels.json, budget.json
BUILTIN_PACKS = ROOT / "packs"
HOME = settings.home()                              # the user's data: everything below is made by running
USER_PACKS = HOME / "packs"                         # link packs after download-and-check
RUNS_DIR = HOME / "runs"
SCOREBOARD_DIR = HOME
CALIBRATION_DIR = HOME / "calibration"              # never under RUNS_DIR
JOBS_ROOT = HOME / "jobs"                           # builder job folders
USAGE_LOG = HOME / "usage-log.json"
GRADER_JSON = HOME / "grader.json"                  # this PC's panel + calibration result (calibrate.py writes it)
HEAVY_LOCK = HOME / "heavy.lock"
LOGS_DIR = HOME / "logs"
EXPORTS_DIR = HOME / "exports"
LESSONS_DIR = HOME / "lessons"                      # the person's own lessons, read by /clayboard:make
PHOTO_KIT = TOOL_DIR / "photo_kit"                  # measuring tools for /clayboard:make
try:
    BLENDER = settings.find_blender()               # None when not found: doctor says how to fix it
except settings.SettingsBroken:
    BLENDER = None                                  # a damaged settings.json: cli.py refuses with the fix (never here,
                                                    # at import, where it could only be a traceback)
SKILL_SCRIPTS = TOOL_DIR / "method_scripts"         # the method's helper scripts (read-only for builders)
QA_SCRIPTS = TOOL_DIR / "qa_scripts"                # silhouette_measure.py (held-out IoU)
# Blind grading packets: away from HOME, so no packet sits beside jobs/<run>/builder-log.txt (its first line names
# the builder's model). Each packet is a random mkdtemp folder.
PACKETS_ROOT = pathlib.Path(os.environ.get("CLAYBOARD_GRADE_TMP", tempfile.gettempdir())).resolve() / "b3g"
# Google Antigravity CLI (agy): arrives with grade.py, used by no shipped panel (its provider's rules are unchecked).
AGY_EXE_DEFAULT = pathlib.Path.home() / (
    "AppData/Local/Microsoft/WinGet/Packages/Google.AntigravityCLI_Microsoft.Winget.Source_8wekyb3d8bbwe/agy.exe")
