"""
COMPOSE REVIEW
Build one compare sheet from a reference image and a review render, and measure the
silhouette match numerically so iteration is driven by numbers, not impressions.

python scripts/compose_review.py --ref ref/front.png --render review/02_blockout/clay_ref.png \
  --out review/02_blockout/compare_ref.png --overlay 0.5 --gameplay-px 128 --measure

Needs Pillow (pip install pillow). Renders from review_render.py have transparent backgrounds,
which gives an exact render mask. The reference mask uses its alpha channel when present,
otherwise the corner colour is treated as background (works for plain-background concepts,
approximate for photos: crop or matte those first).

--measure prints and saves JSON: silhouette aspect ratios, width profile at 10 height bands,
IoU after aligning both silhouettes by their bounding boxes. Use it as the gate metric:
blockout IoU above ~0.85 and band widths within ~5 percent are the working targets.

--internal (round parts, face-on, same framing) grades the NEGATIVE SPACE instead of the outer
silhouette: window IoU, spoke IoU and per-spoke polar station errors. See internal_main().

python scripts/silhouette_measure.py --internal --ref ref-matte.png --render mask.png \
  [--center x,y] [--lip-radius R] [--lip-frac 0.86] [--stations 0.35,0.45,0.55,0.65,0.75] \
  [--json out.json] [--debug-png out.png]
"""
import argparse, json, os, sys
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

GREY = (110, 110, 110, 255)


# MASKS

def load(path):
    return Image.open(path).convert("RGBA")


def render_mask(img, thresh=16):
    return img.getchannel("A").point(lambda v: 255 if v > thresh else 0)


def ref_mask(img, tol=40):
    a = img.getchannel("A")
    lo, hi = a.getextrema()
    if lo < 250:
        return a.point(lambda v: 255 if v > 16 else 0)
    rgb = img.convert("RGB")
    w, h = rgb.size
    pads = [rgb.crop(b) for b in ((0, 0, 8, 8), (w - 8, 0, w, 8), (0, h - 8, 8, h), (w - 8, h - 8, w, h))]
    px = [p.getpixel((x, y)) for p in pads for x in range(p.width) for y in range(p.height)]
    bg = tuple(sum(c[i] for c in px) // len(px) for i in range(3))
    diff = ImageChops.difference(rgb, Image.new("RGB", (w, h), bg)).convert("L")
    return diff.point(lambda v: 255 if v > tol else 0)


def bbox_of(mask):
    return mask.getbbox()


def crop_pad(img, mask, pad_frac=0.03):
    b = bbox_of(mask)
    if not b:
        return img, mask
    w, h = b[2] - b[0], b[3] - b[1]
    p = int(max(w, h) * pad_frac)
    box = (max(0, b[0] - p), max(0, b[1] - p), min(img.width, b[2] + p), min(img.height, b[3] + p))
    return img.crop(box), mask.crop(box)


def fit_height(img, height):
    s = height / img.height
    return img.resize((max(1, int(img.width * s)), height), Image.LANCZOS)


def over_grey(img):
    bg = Image.new("RGBA", img.size, GREY)
    return Image.alpha_composite(bg, img)


# MEASURE

def profile(mask, bands=10, height=256):
    """Widths (as a fraction of silhouette height) at band centres from top to bottom, plus aspect."""
    b = bbox_of(mask)
    if not b:
        return None
    m = mask.crop(b)
    s = height / m.height
    m = m.resize((max(1, int(m.width * s)), height), Image.NEAREST)
    px = m.load()
    widths = []
    for i in range(bands):
        y = int((i + 0.5) * height / bands)
        xs = [x for x in range(m.width) if px[x, y] > 127]
        widths.append(round((max(xs) - min(xs) + 1) / height, 4) if xs else 0.0)
    return {"aspect_w_over_h": round(m.width / height, 4), "band_widths": widths, "_img": m}


def iou(m1, m2):
    w = max(m1.width, m2.width)
    h = max(m1.height, m2.height)

    def centre(m):
        c = Image.new("L", (w, h), 0)
        c.paste(m, ((w - m.width) // 2, (h - m.height) // 2))
        return c
    a, b = centre(m1).load(), centre(m2).load()
    inter = union = 0
    for y in range(h):
        for x in range(w):
            p, q = a[x, y] > 127, b[x, y] > 127
            inter += p and q
            union += p or q
    return round(inter / union, 4) if union else 0.0


# INTERNAL (negative space of round parts)

def _outer_points(m):
    """Outer boundary points of a bool mask: per-row and per-column extremes."""
    import numpy as np
    pts = []
    ys, xs = np.nonzero(m)
    for y in np.unique(ys):
        row = xs[ys == y]
        pts += [(row.min(), y), (row.max(), y)]
    for x in np.unique(xs):
        col = ys[xs == x]
        pts += [(x, col.min()), (x, col.max())]
    return np.array(pts, dtype=float)


def fit_circle(m):
    """Least-squares (Kasa) circle on the outer boundary. Returns (cx, cy, R)."""
    import numpy as np
    P = _outer_points(m)
    A = np.c_[P[:, 0], P[:, 1], np.ones(len(P))]
    b = -(P[:, 0] ** 2 + P[:, 1] ** 2)
    k = np.linalg.lstsq(A, b, rcond=None)[0]
    cx, cy = -k[0] / 2, -k[1] / 2
    return float(cx), float(cy), float(np.sqrt(max(cx * cx + cy * cy - k[2], 1e-9)))


def ring_samples(m, cx, cy, r, n=3600):
    import numpy as np
    th = np.arange(n) * (2 * np.pi / n)  # increasing = clockwise on screen (y down)
    x = np.clip(np.rint(cx + r * np.cos(th)).astype(int), 0, m.shape[1] - 1)
    y = np.clip(np.rint(cy + r * np.sin(th)).astype(int), 0, m.shape[0] - 1)
    return m[y, x]


def material_runs(ring):
    """Runs of True on a circular bool array -> list of (start_idx, end_idx_inclusive) in sample units
    (end may exceed n for runs that wrap). [] when the ring is all material or all open."""
    import numpy as np
    if ring.all() or not ring.any():
        return []
    off = int(np.argmin(ring))  # first False
    r = np.roll(ring, -off)
    d = np.diff(np.r_[0, r.astype(int), 0])
    starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1
    return [(int(s) + off, int(e) + off) for s, e in zip(starts, ends)]


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def station_report(ref, ours, cr, co, frac, n=3600):
    """cr/co = (cx, cy, R) of each mask. Radii are r/R so scale offsets cancel."""
    import math
    deg = 360.0 / n

    def spokes(m, c):
        out = []
        for s, e in material_runs(ring_samples(m, c[0], c[1], frac * c[2], n)):
            out.append({"centre": ((s + e) / 2.0 * deg) % 360.0, "width": (e - s + 1) * deg,
                        "ccw": (s - 0.5) * deg, "cw": (e + 0.5) * deg})
        return out
    sr, so = spokes(ref, cr), spokes(ours, co)
    pct = lambda d_deg: round(math.radians(d_deg) * frac / 2.0 * 100.0, 3)  # arc length as % of D
    used, matches = set(), []
    for a in sorted(sr, key=lambda s: s["centre"]):
        best, bd = None, 1e9
        for j, b in enumerate(so):
            if j in used:
                continue
            d = abs(_wrap(b["centre"] - a["centre"]))
            if d < bd:
                best, bd = j, d
        if best is None:
            break
        used.add(best)
        b = so[best]
        dc, dw = _wrap(b["centre"] - a["centre"]), b["width"] - a["width"]
        dcw, dccw = _wrap(b["cw"] - a["cw"]), _wrap(b["ccw"] - a["ccw"])
        matches.append({"ref_centre_deg": round(a["centre"], 2), "centre_err_deg": round(dc, 2),
                        "width_ref_deg": round(a["width"], 2), "width_ours_deg": round(b["width"], 2),
                        "width_err_deg": round(dw, 2), "width_err_pctD": pct(dw),
                        "width_ratio": round(b["width"] / a["width"], 3) if a["width"] else None,
                        "cw_edge_err_deg": round(dcw, 2), "cw_edge_err_pctD": pct(dcw),
                        "ccw_edge_err_deg": round(dccw, 2), "ccw_edge_err_pctD": pct(dccw)})
    summ = {}
    if matches:
        mean = lambda k: round(sum(m_[k] for m_ in matches) / len(matches), 3)
        summ = {"mean_centre_err_deg": mean("centre_err_deg"),
                "mean_abs_centre_err_deg": round(sum(abs(m_["centre_err_deg"]) for m_ in matches) / len(matches), 3),
                "mean_width_err_pctD": mean("width_err_pctD"), "mean_width_ratio": mean("width_ratio")}
    return {"r_over_R": frac, "ref_spokes": len(sr), "ours_spokes": len(so),
            "count_mismatch": len(sr) != len(so), "matches": matches, "summary": summ}


def _resample_to(m, c_from, c_to):
    """Shift+scale mask m so circle c_from lands on circle c_to (nearest neighbour)."""
    import numpy as np
    h, w = m.shape
    yy, xx = np.mgrid[0:h, 0:w]
    s = c_from[2] / c_to[2]
    sx = np.rint(c_from[0] + (xx - c_to[0]) * s).astype(int)
    sy = np.rint(c_from[1] + (yy - c_to[1]) * s).astype(int)
    ok = (sx >= 0) & (sx < w) & (sy >= 0) & (sy < h)
    out = np.zeros_like(m)
    out[ok] = m[sy[ok], sx[ok]]
    return out


def internal_main(a):
    import numpy as np
    ref_img, ren_img = load(a.ref), load(a.render)
    if ref_img.size != ren_img.size:
        print("WARNING: image sizes differ %s vs %s; resizing render to ref (inputs should be pre-aligned)"
              % (ref_img.size, ren_img.size))
        ren_img = ren_img.resize(ref_img.size, Image.NEAREST)
    rm = np.array(ref_mask(ref_img, a.ref_tol)) > 127
    nm = np.array(render_mask(ren_img)) > 127
    if not rm.any() or not nm.any():
        print("INTERNAL skipped: empty mask")
        return
    if a.center and a.lip_radius:
        cx, cy = (float(v) for v in a.center.split(","))
        cr = co = (cx, cy, a.lip_radius / a.lip_frac)
        lip = a.lip_radius
        fit = "given"
    else:
        cr, co = fit_circle(rm), fit_circle(nm)
        if a.center:
            cx, cy = (float(v) for v in a.center.split(","))
            cr, co = (cx, cy, cr[2]), (cx, cy, co[2])
        lip = a.lip_radius if a.lip_radius else a.lip_frac * cr[2]
        if a.lip_radius:
            cr, co = (cr[0], cr[1], lip / a.lip_frac), (co[0], co[1], lip / a.lip_frac)
        fit = "fitted"
    # bring ours onto the ref circle (identity when already aligned)
    nm_al = _resample_to(nm, co, cr)
    h, w = rm.shape
    yy, xx = np.mgrid[0:h, 0:w]
    disc = (xx - cr[0]) ** 2 + (yy - cr[1]) ** 2 < lip ** 2
    ro, no = disc & ~rm, disc & ~nm_al          # openings
    rs, ns = disc & rm, disc & nm_al            # material
    f = lambda i, u: round(float(i.sum()) / float(u.sum()), 4) if u.sum() else None
    res = {"circle_fit": fit, "ref_circle": [round(v, 2) for v in cr], "ours_circle": [round(v, 2) for v in co],
           "lip_radius_px": round(float(lip), 2), "lip_frac": a.lip_frac,
           "window_iou": f(ro & no, ro | no), "spoke_iou": f(rs & ns, rs | ns),
           "ref_open_frac": round(float(ro.sum()) / float(disc.sum()), 4),
           "ours_open_frac": round(float(no.sum()) / float(disc.sum()), 4),
           "stations": [station_report(rm, nm, cr, co, float(s)) for s in a.stations.split(",")]}
    print("INTERNAL (%s circle)  ref c=(%.1f,%.1f) R=%.1f | ours c=(%.1f,%.1f) R=%.1f | lip=%.1f px"
          % (fit, cr[0], cr[1], cr[2], co[0], co[1], co[2], lip))
    print("window IoU %s   spoke IoU %s   open fraction ref %.3f ours %.3f"
          % (res["window_iou"], res["spoke_iou"], res["ref_open_frac"], res["ours_open_frac"]))
    print("%-5s %-6s %-7s %-8s %-8s %-7s %-8s %-8s %s" %
          ("r/R", "spokes", "ref@deg", "centre", "width%D", "ratio", "CWedge", "CCWedge", "CW/CCW %D"))
    for st in res["stations"]:
        if st["count_mismatch"]:
            print("!!! COUNT MISMATCH at r/R=%.2f: ref %d spokes, ours %d (%d unmatched)"
                  % (st["r_over_R"], st["ref_spokes"], st["ours_spokes"], abs(st["ref_spokes"] - st["ours_spokes"])))
        if not st["matches"]:
            print("%-5.2f no spokes matched" % st["r_over_R"])
            continue
        for m_ in st["matches"]:
            print("%-5.2f %-6s %-7.1f %+7.2f  %+7.2f  %-7s %+7.2f  %+7.2f  %+.2f/%+.2f" %
                  (st["r_over_R"], "%d/%d" % (st["ref_spokes"], st["ours_spokes"]), m_["ref_centre_deg"],
                   m_["centre_err_deg"], m_["width_err_pctD"], m_["width_ratio"], m_["cw_edge_err_deg"],
                   m_["ccw_edge_err_deg"], m_["cw_edge_err_pctD"], m_["ccw_edge_err_pctD"]))
        s_ = st["summary"]
        print("      mean: centre %+.2f deg (abs %.2f), width %+.2f %%D, ratio %.3f"
              % (s_["mean_centre_err_deg"], s_["mean_abs_centre_err_deg"], s_["mean_width_err_pctD"], s_["mean_width_ratio"]))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(res, fh, indent=2)
        print("json", a.json)
    if a.debug_png:
        img = np.zeros((h, w, 3), np.uint8) + 25
        img[ro & ~no] = (230, 40, 40)
        img[no & ~ro] = (40, 220, 230)
        img[ro & no] = (255, 255, 255)
        im = Image.fromarray(img)
        d = ImageDraw.Draw(im)
        for s in a.stations.split(","):
            r = float(s) * cr[2]
            d.ellipse((cr[0] - r, cr[1] - r, cr[0] + r, cr[1] + r), outline=(240, 220, 60))
        d.ellipse((cr[0] - lip, cr[1] - lip, cr[0] + lip, cr[1] + lip), outline=(120, 120, 120))
        os.makedirs(os.path.dirname(os.path.abspath(a.debug_png)), exist_ok=True)
        im.save(a.debug_png)
        print("debug", a.debug_png)


# MAIN

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ref", required=True)
    p.add_argument("--render", required=True)
    p.add_argument("--out", help="compare sheet path (required unless --internal)")
    p.add_argument("--height", type=int, default=768)
    p.add_argument("--overlay", type=float, default=0.5, help="reference opacity in the overlay panel, 0 disables")
    p.add_argument("--gameplay-px", type=int, default=0)
    p.add_argument("--grey", action="store_true")
    p.add_argument("--measure", action="store_true")
    p.add_argument("--ref-tol", type=int, default=40)
    p.add_argument("--no-crop", action="store_true", help="keep full frames instead of cropping to the silhouettes")
    p.add_argument("--internal", action="store_true", help="grade windows/spokes of a round part (see internal_main)")
    p.add_argument("--center", help="x,y in px (internal); default: fit circle to the outer silhouette")
    p.add_argument("--lip-radius", type=float, help="px (internal); default lip-frac * fitted outer radius")
    p.add_argument("--lip-frac", type=float, default=0.86)
    p.add_argument("--stations", default="0.35,0.45,0.55,0.65,0.75", help="r/R list (internal)")
    p.add_argument("--json", help="internal: write JSON here")
    p.add_argument("--debug-png", help="internal: overlay png (ref openings red, ours cyan, overlap white)")
    a = p.parse_args()
    if a.internal:
        internal_main(a)
        return
    if not a.out:
        p.error("--out is required unless --internal")

    ref, ren = load(a.ref), load(a.render)
    rm, nm = ref_mask(ref, a.ref_tol), render_mask(ren)
    if not a.no_crop:
        ref, rm = crop_pad(ref, rm)
        ren, nm = crop_pad(ren, nm)
    if a.grey:
        ref = ImageOps.grayscale(ref).convert("RGBA")
        ren_rgb = ImageOps.grayscale(ren).convert("RGBA")
        ren_rgb.putalpha(ren.getchannel("A"))
        ren = ren_rgb

    H = a.height
    panels = [("REF", fit_height(ref, H)), ("RENDER", fit_height(over_grey(ren), H))]
    if a.overlay > 0:
        rr = fit_height(ref, H).convert("RGBA")
        rn = fit_height(over_grey(ren), H)
        w = max(rr.width, rn.width)
        base = Image.new("RGBA", (w, H), GREY)
        base.paste(rn, ((w - rn.width) // 2, 0), rn)
        top = Image.new("RGBA", (w, H), (0, 0, 0, 0))
        top.paste(rr, ((w - rr.width) // 2, 0))
        top.putalpha(top.getchannel("A").point(lambda v: int(v * a.overlay)))
        panels.append(("OVERLAY %.0f%%" % (a.overlay * 100), Image.alpha_composite(base, top)))
    if a.gameplay_px:
        gp = a.gameplay_px
        strip = Image.new("RGBA", (fit_height(ref, gp).width + fit_height(ren, gp).width + 12, H), GREY)
        strip.paste(fit_height(ref, gp), (0, 0))
        strip.paste(fit_height(over_grey(ren), gp), (fit_height(ref, gp).width + 12, 0))
        panels.append(("GAMEPLAY %dpx" % gp, strip))

    gap, label_h = 16, 28
    W = sum(im.width for _, im in panels) + gap * (len(panels) + 1)
    sheet = Image.new("RGBA", (W, H + label_h + gap * 2), (40, 40, 40, 255))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:
        font = ImageFont.load_default()
    x = gap
    for name, im in panels:
        draw.text((x, gap // 2), name, fill=(230, 230, 230, 255), font=font)
        sheet.paste(im, (x, label_h + gap), im if im.mode == "RGBA" else None)
        x += im.width + gap
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    sheet.convert("RGB").save(a.out)
    print("sheet", a.out)

    if a.measure:
        pr, pn = profile(rm), profile(nm)
        if not pr or not pn:
            print("MEASURE skipped: empty mask")
            return
        res = {
            "ref": {k: v for k, v in pr.items() if k != "_img"},
            "render": {k: v for k, v in pn.items() if k != "_img"},
            "iou": iou(pr["_img"], pn["_img"]),
            "band_width_diff": [round(n - r, 4) for r, n in zip(pr["band_widths"], pn["band_widths"])],
            "aspect_diff": round(pn["aspect_w_over_h"] - pr["aspect_w_over_h"], 4),
        }
        jpath = os.path.splitext(a.out)[0] + ".json"
        with open(jpath, "w") as f:
            json.dump(res, f, indent=2)
        print("IoU %.3f  aspect diff %+.3f" % (res["iou"], res["aspect_diff"]))
        print("band width diff (render minus ref, top to bottom):", res["band_width_diff"])
        print("measure", jpath)


if __name__ == "__main__":
    main()
