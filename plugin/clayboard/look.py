"""The builder's "see my work" tool: one fixed view of a GLB to a PNG, plus the fit report line.

py look.py <glb> <front|rear|side|q-fl|q-rr|close-1|close-2|close-3> <out.png> --sizes <x,y,z> --focus "<x,y,z;x,y,z;x,y,z>"

Same render as the grader sees (render.render_views with one view). Exit 0 = rendered, 2 = fit failed (no PNG).
"""
import argparse
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from render import VIEWS, render_views  # noqa: E402


def _floats(text, n):
    vals = [float(v) for v in text.split(",")]
    if len(vals) != n:
        raise argparse.ArgumentTypeError(f"expected {n} numbers, got {text!r}")
    return vals


def _sizes(text):
    x, y, z = _floats(text, 3)
    return {"x": x, "y": y, "z": z}


def _focus(text):
    pts = [_floats(p, 3) for p in text.split(";") if p.strip()]
    if len(pts) < 3:
        raise argparse.ArgumentTypeError(f"need 3 focus points \"x,y,z;x,y,z;x,y,z\", got {len(pts)}")
    return pts


def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("glb")
    ap.add_argument("view", choices=VIEWS)
    ap.add_argument("out")
    ap.add_argument("--sizes", type=_sizes, required=True, help="exam sizes in mm: x,y,z (length,width,height)")
    ap.add_argument("--focus", type=_focus, required=True, help="3 focus points in mm from the bbox centre")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = parse_args(argv)
    out = pathlib.Path(a.out)
    with tempfile.TemporaryDirectory(prefix="b3-look-") as tmp:
        rep, pngs = render_views(a.glb, tmp, a.sizes, a.focus, only=a.view)
        errs = ", ".join(f"{e:.1%}" for e in rep["axis_error"])
        if not rep["ok"]:
            print(f"fit FAILED: {rep['reason']} (axis error x,y,z: {errs}); no render")
            return 2
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pngs[0], out)
    print(f"fit ok: scale x{rep['scale']:.6g} to exam mm (axis error x,y,z: {errs}); wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
