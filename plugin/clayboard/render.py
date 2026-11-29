"""Fit check + fixed 8-view clay render through headless Blender."""
import json
import pathlib
import subprocess

import paths
from paths import TOOL_DIR

VIEWS = ("front", "rear", "side", "q-fl", "q-rr", "close-1", "close-2", "close-3")
SCRIPT = TOOL_DIR / "blender" / "render_views.py"


def _blender(args, out_dir, timeout_s):
    """Run render_views.py in Blender; return the fit report it wrote (never a stale one)."""
    if paths.BLENDER is None:                               # read now: a test or a later fix can change it
        raise RuntimeError("Blender not found: run doctor, or set CLAYBOARD_BLENDER to the blender program")
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in ("fit.json", "cameras.json"):
        (out_dir / stale).unlink(missing_ok=True)
    cmd = [str(paths.BLENDER), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(SCRIPT), "--", *args]
    p = subprocess.run(cmd, timeout=timeout_s, capture_output=True, text=True, errors="replace")
    if p.returncode != 0 or not (out_dir / "fit.json").exists():
        tail = (p.stdout + p.stderr)[-2000:]
        raise RuntimeError(f"Blender render failed (exit {p.returncode}):\n{tail}")
    return json.loads((out_dir / "fit.json").read_text())


def render_views(glb, out_dir, sizes_mm, focus_points_mm, only=None, timeout_s=900):
    """Return (fit report, PNG paths). A failed fit returns (report, [])."""
    if only and only not in VIEWS:
        raise ValueError(f"unknown view {only!r}; one of {VIEWS}")
    if len(focus_points_mm) < 3:
        raise ValueError(f"need 3 focus points (x,y,z mm from the bbox centre), got {len(focus_points_mm)}")
    out_dir = pathlib.Path(out_dir)
    for v in VIEWS:                                          # never return a stale PNG
        (out_dir / f"{v}.png").unlink(missing_ok=True)
    report = _blender([str(glb), str(out_dir), json.dumps(sizes_mm), json.dumps(focus_points_mm)]
                      + ([only] if only else []), out_dir, timeout_s)
    if not report["ok"]:
        return report, []
    pngs = [out_dir / f"{v}.png" for v in ([only] if only else VIEWS)]
    missing = [p.name for p in pngs if not p.exists()]
    if missing:
        raise RuntimeError(f"render missing {missing}")
    return report, pngs


def render_masks(glb, out_dir, sizes_mm, cameras, timeout_s=900):
    """Silhouette masks of the normalised part through solved cameras (see render_views.py, mask mode).
    cameras: [{"name", "fov_deg", "matrix_world", "width", "height"}]. Returns (fit report, {name: PNG path})."""
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for c in cameras:
        (out_dir / f"{c['name']}.png").unlink(missing_ok=True)
    cams_file = out_dir / "mask-cameras.json"
    cams_file.write_text(json.dumps(cameras))
    report = _blender([str(glb), str(out_dir), json.dumps(sizes_mm), "[]", "--mask", str(cams_file)],
                      out_dir, timeout_s)
    if not report["ok"]:
        return report, {}
    pngs = {c["name"]: out_dir / f"{c['name']}.png" for c in cameras}
    missing = [p.name for p in pngs.values() if not p.exists()]
    if missing:
        raise RuntimeError(f"mask render missing {missing}")
    return report, pngs
