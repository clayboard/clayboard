"""Silhouette IoU of the built part against held-out photos with solved cameras. Logged only, never the grade.

Camera rule (exam.json "cameras"): {"fov_deg": horizontal field of view, "matrix_world": 4x4 rows, Blender camera
convention (looks down local -Z, local +Y up), translation in the part frame, mm, from the part's bounding-box
centre}. The mask render converts it exactly as the part is converted: translation / 1000, rotation unchanged.
"""
import pathlib
import sys

from PIL import Image, ImageOps

from paths import QA_SCRIPTS
from render import render_masks

sys.path.append(str(QA_SCRIPTS))
from silhouette_measure import iou as mask_iou, load, ref_mask, render_mask  # noqa: E402

MASK_W = 1600


def heldout_iou(glb, exam: dict, out_dir) -> dict:
    """{photo: IoU} for each held-out photo; "skipped" when it has no solved camera, "fit failed" when the
    part fails the fit check (nothing rendered)."""
    part_dir = pathlib.Path(exam["dir"])
    cams = exam.get("cameras") or {}
    result, jobs = {}, []
    for i, photo in enumerate(exam["heldout_photos"]):
        cam = cams.get(photo)
        if not cam:
            result[photo] = "skipped"
            continue
        with Image.open(part_dir / photo) as im:
            w, h = ImageOps.exif_transpose(im).size              # the photo as shown, not as stored
        jobs.append((photo, {"name": f"mask-{i}", "fov_deg": cam["fov_deg"], "matrix_world": cam["matrix_world"],
                             "width": MASK_W, "height": max(1, round(MASK_W * h / w))}))
    if not jobs:
        return result
    report, pngs = render_masks(glb, out_dir, exam["sizes_mm"], [c for _, c in jobs])
    for photo, cam in jobs:
        if not report["ok"]:
            result[photo] = "fit failed"
            continue
        ours = render_mask(load(pngs[cam["name"]]))
        with Image.open(part_dir / photo) as im:
            upright = ImageOps.exif_transpose(im).convert("RGBA")
        ref = ref_mask(upright.resize((cam["width"], cam["height"])))
        result[photo] = mask_iou(ours, ref)
    return {p: result[p] for p in exam["heldout_photos"]}
