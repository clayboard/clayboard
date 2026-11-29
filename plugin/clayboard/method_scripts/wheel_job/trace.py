# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job.
# WHEEL-SPECIFIC: the three photo sections (rl-08 body, rl-09 paddles, rl-01 whole wheel), brass_holes (colour of
# this hub's thread inserts), the cap pairing rules, the rim polar trace thresholds (run of 14 light px).
# REUSABLE: largest_component, object_mask, smooth_closed, outer_contour, to_mm, blobs, ring_radius,
# cap_candidates, register, grid_crop. Same code, importable: ../photo_trace.py.
# The rim polar trace (outer + inner edge as r(theta) about the hub axis) is inline and photo-tuned, so it stays
# here only; copy it as a pattern for any round part. Needs refs/ photos (not shipped with the skill).
"""Trace measurable outlines from the face-on product photos.

rl-08 : control hub body alone, face-on      -> body outline, button / knob centres (scale: 6x70 mm PCD inserts)
rl-09 : body + paddles, face-on              -> paddle outlines (registered on the 8 button caps)
rl-01 : whole wheel (Sparco L360), face-on   -> rim outer + inner edge (scale: 330 mm OD), hub registration

Writes out/trace.json (mm, origin = wheel axis, +x right, +y up as the driver sees it) and debug overlays
out/trace-*.png, plus mm-grid crops out/grid-*.png used to read the remaining outlines by hand.
"""
import itertools
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import binary_fill_holes, gaussian_filter1d
from shapely import affinity
from shapely.geometry import Polygon
from shapely.ops import unary_union

J = Path(__file__).resolve().parents[1]
R = J / 'refs'
O = J / 'out'
O.mkdir(exist_ok=True)


def load(name):
    img = cv2.imread(str(R / name), cv2.IMREAD_COLOR)
    assert img is not None, name
    return img


def largest_component(mask):
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if n <= 1:
        return mask.astype(bool)
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return lab == k


def object_mask(img, thr):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    m = g < thr
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    m = largest_component(m)
    return binary_fill_holes(m)


def smooth_closed(pts, sigma):
    return np.stack([gaussian_filter1d(pts[:, 0], sigma, mode='wrap'),
                     gaussian_filter1d(pts[:, 1], sigma, mode='wrap')], 1)


def outer_contour(mask, sigma=2.0, eps=0.4):
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)[:, 0, :].astype(np.float64)
    c = smooth_closed(c, sigma)
    return cv2.approxPolyDP(c.astype(np.float32).reshape(-1, 1, 2), eps, True)[:, 0, :].astype(np.float64)


def to_mm(pts, cx, cy, s):
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    return np.stack([(p[:, 0] - cx) * s, -(p[:, 1] - cy) * s], 1)


def blobs(mask, min_area, max_area=10 ** 9):
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    return [(cent[k][0], cent[k][1], int(stats[k, cv2.CC_STAT_AREA]), stats[k]) for k in range(1, n)
            if min_area <= stats[k, cv2.CC_STAT_AREA] <= max_area]


def brass_holes(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = (h >= 5) & (h <= 35) & (s > 45) & (v > 35) & (v < 235)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
    return blobs(m, 40)


def ring_radius(gray, cx, cy, r0, r1, rising):
    rs = np.arange(r0, r1, 0.5)
    th = np.linspace(0, 2 * np.pi, 180, endpoint=False)
    prof = []
    for r in rs:
        xs = (cx + r * np.cos(th)).astype(np.float32).reshape(1, -1)
        ys = (cy + r * np.sin(th)).astype(np.float32).reshape(1, -1)
        prof.append(np.median(cv2.remap(gray, xs, ys, cv2.INTER_LINEAR)))
    d = np.gradient(gaussian_filter1d(np.array(prof, dtype=np.float64), 2))
    return float(rs[int(np.argmax(d) if rising else np.argmin(d))])


def cap_candidates(img, dark, min_area, max_area):
    """Bright unsaturated blobs fully surrounded by the dark object (translucent button caps + noise)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    near_dark = cv2.dilate(dark.astype(np.uint8), np.ones((31, 31), np.uint8)) > 0
    bright = (hsv[..., 2] > 150) & (hsv[..., 1] < 60) & near_dark
    bright = cv2.morphologyEx(bright.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)) > 0
    H, W = gray.shape
    out = []
    for (bx, by, a, st) in blobs(bright, min_area, max_area):
        x0, y0 = int(max(bx - 90, 0)), int(max(by - 90, 0))
        sub = gray[y0:int(by + 90), x0:int(bx + 90)]
        yy, xx = np.mgrid[0:sub.shape[0], 0:sub.shape[1]]
        r_cap = ring_radius(gray, bx, by, 8, 70, rising=False)
        sel = ((xx + x0 - bx) ** 2 + (yy + y0 - by) ** 2 < (1.15 * r_cap) ** 2) & (sub > 110)
        if sel.sum() > 50:
            bx, by = float((xx[sel] + x0).mean()), float((yy[sel] + y0).mean())
        r_cap = ring_radius(gray, bx, by, 8, 70, rising=False)
        r_bore = ring_radius(gray, bx, by, r_cap + 2, r_cap + 45, rising=True)
        out.append((float(bx), float(by), float(r_cap), float(r_bore)))
    return out


def register(cands_px, model_mm, tol=1.6):
    """Scale + translation (no rotation, y flipped) px -> mm, by exhaustive 2-point hypotheses."""
    c = np.array([[p[0], -p[1]] for p in cands_px], float)
    m = np.asarray(model_mm, float)
    best = (0, None)
    for (i, j) in itertools.permutations(range(len(c)), 2):
        for (a, b) in itertools.combinations(range(len(m)), 2):
            dc, dm = c[j] - c[i], m[b] - m[a]
            n = np.hypot(*dc)
            if n < 50:
                continue
            k = np.hypot(*dm) / n
            if np.dot(dc, dm) / (n * np.hypot(*dm)) < 0.995:
                continue
            t = m[a] - k * c[i]
            pred = c * k + t
            d = np.sqrt(((pred[:, None, :] - m[None, :, :]) ** 2).sum(2))
            inl = (d.min(0) < tol).sum()
            if inl > best[0]:
                best = (inl, (k, t, d))
    inl, (k, t, d) = best
    # refine on inliers
    pairs = [(int(np.argmin(d[:, q])), q) for q in range(len(m)) if d[:, q].min() < tol]
    sp = np.array([c[p] for p, q in pairs]); dp = np.array([m[q] for p, q in pairs])
    ms, md = sp.mean(0), dp.mean(0)
    k = float(((sp - ms) * (dp - md)).sum() / ((sp - ms) ** 2).sum())
    t = md - k * ms
    res = np.sqrt((((sp * k + t) - dp) ** 2).sum(1))
    return k, (-t[0] / k, t[1] / k), res, len(pairs)


def grid_crop(img, cx, cy, s, box_mm, step, out, px_per_mm=8.0):
    """Crop [x0,x1]x[y0,y1] mm, resample to px_per_mm and draw a labelled mm grid for hand digitising."""
    x0, x1, y0, y1 = box_mm
    w, h = int((x1 - x0) * px_per_mm), int((y1 - y0) * px_per_mm)
    M = np.float32([[1 / (s * px_per_mm), 0, cx + x0 / s], [0, 1 / (s * px_per_mm), cy - y1 / s]])
    crop = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderValue=(255, 255, 255))
    # lift shadows so black-on-black edges can be read
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    crop = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    for gx in np.arange(np.ceil(x0 / step) * step, x1 + 1e-6, step):
        px = int(round((gx - x0) * px_per_mm))
        major = abs(gx / (step * 2) - round(gx / (step * 2))) < 1e-6
        cv2.line(crop, (px, 0), (px, h - 1), (0, 255, 255) if major else (0, 160, 255), 1)
        if major:
            cv2.putText(crop, '%g' % gx, (px + 2, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
    for gy in np.arange(np.ceil(y0 / step) * step, y1 + 1e-6, step):
        py = int(round((y1 - gy) * px_per_mm))
        major = abs(gy / (step * 2) - round(gy / (step * 2))) < 1e-6
        cv2.line(crop, (0, py), (w - 1, py), (0, 255, 255) if major else (0, 160, 255), 1)
        if major:
            cv2.putText(crop, '%g' % gy, (2, py - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
    cv2.imwrite(str(out), crop)


result = {}

# ================================================================ body alone (rl-08)
img = load('rl-08.png')
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
bm = object_mask(img, 205)
ys, xs = np.nonzero(bm)
sx = 0.5 * (xs.min() + xs.max())
bh = [b for b in brass_holes(img) if abs(b[0] - sx) < 25]
bh.sort(key=lambda b: b[1])
top, bot = bh[0], bh[-1]
cx8, cy8 = 0.5 * (top[0] + bot[0]), 0.5 * (top[1] + bot[1])
s8 = 70.0 / float(np.hypot(top[0] - bot[0], top[1] - bot[1]))
print(f'rl-08 axis=({cx8:.1f},{cy8:.1f}) silhouette-mid-x={sx:.1f} scale={s8:.5f} mm/px')

c8 = outer_contour(bm)
body_mm = to_mm(c8, cx8, cy8, s8)
poly = Polygon(body_mm).buffer(0)
mir = affinity.scale(poly, xfact=-1, yfact=1, origin=(0, 0))
print(f'rl-08 body bbox mm: {[round(v, 1) for v in poly.bounds]}  mirror mismatch area fraction={poly.symmetric_difference(mir).area / poly.area:.3f}')
half = poly.intersection(Polygon([(0, -400), (400, -400), (400, 400), (0, 400)]))
sym = unary_union([half, affinity.scale(half, xfact=-1, yfact=1, origin=(0, 0))]).buffer(0.05).buffer(-0.05)
if sym.geom_type != 'Polygon':
    sym = max(sym.geoms, key=lambda g: g.area)
result['body_outline'] = [[float(a), float(b)] for a, b in np.asarray(sym.exterior.coords)[:-1]]
result['body_outline_raw'] = [[float(a), float(b)] for a, b in body_mm]

dark8 = (gray < 120) & bm
cands = cap_candidates(img, dark8, 600, 30000)
mm = [(*to_mm([[c[0], c[1]]], cx8, cy8, s8)[0], c[2] * s8, c[3] * s8) for c in cands]
caps = []
for (x, y, rc, rb) in mm:
    partner = [q for q in mm if abs(q[0] + x) < 2.5 and abs(q[1] - y) < 2.5 and abs(q[2] - rc) < 0.8]
    if rc > 4.5 and rb - rc > 1.0 and partner and x > 0:
        p = partner[0]
        caps.append({'x': 0.5 * (x - p[0]), 'y': 0.5 * (y + p[1]), 'r_cap': 0.5 * (rc + p[2]), 'r_bore': 0.5 * (rb + p[3])})
caps.sort(key=lambda c: -c['y'])
print('rl-08 caps (right side; left = mirror):')
for c in caps:
    print('   x=%6.2f y=%7.2f  cap dia=%5.2f  bore dia=%5.2f' % (c['x'], c['y'], 2 * c['r_cap'], 2 * c['r_bore']))
result['caps_right'] = caps
model = [[c['x'], c['y']] for c in caps] + [[-c['x'], c['y']] for c in caps]

hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
red = (((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 120) & (hsv[..., 2] > 70))
red = cv2.morphologyEx(red.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)) > 0
b = max(blobs(red, 800), key=lambda q: q[2])
kmm = to_mm([[b[0], b[1]]], cx8, cy8, s8)[0]
result['knob'] = {'x': float(kmm[0]), 'y': float(kmm[1]),
                  'r': float(0.25 * (b[3][cv2.CC_STAT_WIDTH] + b[3][cv2.CC_STAT_HEIGHT]) * s8)}
print('rl-08 red knob', {k: round(v, 2) for k, v in result['knob'].items()})
result['rl08'] = {'cx': cx8, 'cy': cy8, 'mm_per_px': s8}

dbg = img.copy()
cv2.polylines(dbg, [np.round(c8).astype(np.int32)], True, (0, 255, 0), 2)
cv2.circle(dbg, (int(round(cx8)), int(round(cy8))), int(round(35 / s8)), (255, 0, 255), 2)
for c in caps:
    for sgn in (1, -1):
        p = (int(round(cx8 + sgn * c['x'] / s8)), int(round(cy8 - c['y'] / s8)))
        cv2.circle(dbg, p, int(round(c['r_cap'] / s8)), (0, 0, 255), 2)
        cv2.circle(dbg, p, int(round(c['r_bore'] / s8)), (255, 128, 0), 2)
cv2.imwrite(str(O / 'trace-rl08.png'), dbg)
grid_crop(img, cx8, cy8, s8, (-100, 100, -90, 90), 5, O / 'grid-rl08-full.png', px_per_mm=7.5)

# ================================================================ body + paddles (rl-09)
img9 = load('rl-09.png')
g9 = cv2.cvtColor(img9, cv2.COLOR_BGR2GRAY)
m9 = object_mask(img9, 205)
k9, (cx9, cy9), res9, n9 = register(cap_candidates(img9, (g9 < 120) & m9, 600, 30000), model)
print(f'rl-09 registered on {n9}/8 caps: scale={k9:.5f} mm/px axis=({cx9:.1f},{cy9:.1f}) residual mm max={res9.max():.2f}')
c9 = outer_contour(m9)
full_mm = to_mm(c9, cx9, cy9, k9)
result['body_paddles_outline'] = [[float(a), float(b)] for a, b in full_mm]
result['rl09'] = {'cx': cx9, 'cy': cy9, 'mm_per_px': k9}
fp = Polygon(full_mm).buffer(0)
print('rl-09 bbox mm:', [round(v, 1) for v in fp.bounds])
pad = fp.difference(poly.buffer(1.2)).buffer(-0.8).buffer(0.8)
parts = sorted([g for g in getattr(pad, 'geoms', [pad]) if g.area > 150], key=lambda g: g.centroid.x)
for g in parts:
    print('   paddle region area=%.0f mm2 bbox=%s' % (g.area, [round(v, 1) for v in g.bounds]))
result['paddle_regions'] = [[[float(a), float(b)] for a, b in np.asarray(g.exterior.coords)[:-1]] for g in parts]
dbg = img9.copy()
cv2.polylines(dbg, [np.round(c9).astype(np.int32)], True, (0, 255, 0), 2)
cv2.imwrite(str(O / 'trace-rl09.png'), dbg)
grid_crop(img9, cx9, cy9, k9, (-140, -40, -70, 70), 5, O / 'grid-rl09-left-paddle.png', px_per_mm=9)
grid_crop(img9, cx9, cy9, k9, (40, 140, -70, 70), 5, O / 'grid-rl09-right-paddle.png', px_per_mm=9)

# ================================================================ whole wheel (rl-01)
img1 = load('rl-01.png')
H1, W1 = img1.shape[:2]
g1 = cv2.cvtColor(img1, cv2.COLOR_BGR2GRAY)
dm = cv2.morphologyEx((g1 < 120).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
dm = largest_component(dm)
filled = binary_fill_holes(dm)
ys, xs = np.nonzero(filled)
od_px = float(xs.max() - xs.min())
s1 = 330.0 / od_px
print(f'rl-01 rim OD px={od_px:.0f}, height px={ys.max() - ys.min()} -> height mm={(ys.max() - ys.min()) * s1:.1f}; scale={s1:.5f} mm/px')
k1, (cxh, cyh), res1, n1 = register(cap_candidates(img1, dm, 900, 8000), model)
print(f'rl-01 hub registered on {n1}/8 caps: scale={k1:.5f} mm/px (rim-OD scale {s1:.5f}, ratio {k1 / s1:.4f}) '
      f'axis px=({cxh:.1f},{cyh:.1f}); silhouette mid-x={0.5 * (xs.max() + xs.min()):.1f}; residual mm max={res1.max():.2f}')
result['rl01'] = {'mm_per_px_rim': s1, 'mm_per_px_hub': k1, 'cx': cxh, 'cy': cyh, 'od_px': od_px}

# rim edges as polar functions about the hub axis
cx, cy = 0.5 * (xs.max() + xs.min()), cyh
thetas = np.deg2rad(np.arange(0, 360, 0.5))
rmax = int(1.05 * od_px / 2 + 40)
r_out = np.zeros(len(thetas)); r_in = np.full(len(thetas), np.nan)
for i, t in enumerate(thetas):
    rs = np.arange(rmax, 0, -1.0)
    px = (cx + rs * np.cos(t)).astype(np.float32).reshape(1, -1)
    py = (cy - rs * np.sin(t)).astype(np.float32).reshape(1, -1)
    v = cv2.remap(dm.astype(np.float32), px, py, cv2.INTER_LINEAR, borderValue=0)[0] > 0.5
    idx = np.nonzero(v)[0]
    if len(idx) == 0:
        continue
    a = idx[0]
    r_out[i] = rs[a]
    # first run of >= 14 light px after the rim starts
    light = ~v[a:]
    run = 0
    for j, L in enumerate(light):
        run = run + 1 if L else 0
        if run >= 14:
            r_in[i] = rs[a + j - 13]
            break
band = r_out - r_in
med = np.nanmedian(band)
bad = ~np.isfinite(band) | (band > 1.45 * med)
print(f'rl-01 rim band: median={med * s1:.1f} mm, valid rays {int((~bad).sum())}/{len(bad)}')
good = np.nonzero(~bad)[0]
tt = np.concatenate([thetas[good] - 2 * np.pi, thetas[good], thetas[good] + 2 * np.pi])
rr = np.concatenate([r_in[good]] * 3)
r_in_f = PchipInterpolator(tt, rr)(thetas)
r_in_f = gaussian_filter1d(r_in_f, 3, mode='wrap')
r_out_f = gaussian_filter1d(r_out, 3, mode='wrap')
outer_mm = np.stack([r_out_f * np.cos(thetas), r_out_f * np.sin(thetas)], 1) * s1
inner_mm = np.stack([r_in_f * np.cos(thetas), r_in_f * np.sin(thetas)], 1) * s1
result['rim_outer'] = outer_mm.tolist()
result['rim_inner'] = inner_mm.tolist()
result['rim_inner_valid'] = (~bad).astype(int).tolist()
result['rim_axis_px'] = [cx, cy]
for deg in (90, 60, 30, 0, 330, 300, 285, 270, 255, 240, 210, 180, 150, 120):
    i = int(deg * 2)
    print('   theta=%3d  r_out=%6.1f  r_in=%6.1f  band=%5.1f mm %s' % (deg, r_out_f[i] * s1, r_in_f[i] * s1, (r_out_f[i] - r_in_f[i]) * s1, '' if not bad[i] else '(interp)'))

dbg = img1.copy()
po = np.stack([cx + r_out_f * np.cos(thetas), cy - r_out_f * np.sin(thetas)], 1)
pi_ = np.stack([cx + r_in_f * np.cos(thetas), cy - r_in_f * np.sin(thetas)], 1)
cv2.polylines(dbg, [np.round(po).astype(np.int32)], True, (0, 255, 0), 2)
cv2.polylines(dbg, [np.round(pi_).astype(np.int32)], True, (0, 200, 255), 2)
for i in np.nonzero(bad)[0]:
    cv2.circle(dbg, (int(pi_[i, 0]), int(pi_[i, 1])), 3, (0, 0, 255), -1)
cv2.circle(dbg, (int(round(cxh)), int(round(cyh))), int(round(35 / k1)), (255, 0, 255), 2)
cv2.imwrite(str(O / 'trace-rl01.png'), dbg)
# grids in HUB millimetres (hub scale + hub axis) for the centre plate / spokes / pods
grid_crop(img1, cxh, cyh, k1, (-110, 110, -105, 95), 5, O / 'grid-rl01-centre.png', px_per_mm=7)
# grid in RIM millimetres for the spokes and the whole wheel
grid_crop(img1, cx, cy, s1, (-175, 175, -175, 175), 10, O / 'grid-rl01-wheel.png', px_per_mm=4)

(O / 'trace.json').write_text(json.dumps(result))
print('wrote', O / 'trace.json')
