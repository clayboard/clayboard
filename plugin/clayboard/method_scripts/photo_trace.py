# SKILL COPY (scripted-part-from-photos)
# Reusable photo-measuring functions extracted from the MadTrace wheel job (wheel_job/trace.py). Code copied
# exactly; only `load` now takes a full path (the job version read <job>/refs/<name>). Normal Python with
# opencv-python, numpy, scipy. The wheel's photo-specific steps (brass inserts, cap pairing, rim polar trace)
# stay in wheel_job/trace.py as patterns.
"""Measure a product photo in true millimetres.

Pixel -> mm: to_mm(pts, cx, cy, s) with s = mm per pixel from a hard anchor INSIDE the same photo
(a bolt circle, a known OD, two thread inserts). Never reuse one photo's scale for another photo.

Typical use:
    img = load(path); m = object_mask(img, 205)          # dark object on a white backdrop
    c = outer_contour(m); body_mm = to_mm(c, cx, cy, s)  # clean silhouette -> mm
    grid_crop(img, cx, cy, s, (-100, 100, -90, 90), 5, 'out/grid-x.png')   # black-on-black edges: read by eye
    k, (cx2, cy2), res, n = register(cands_px, model_mm) # second photo into the first one's frame
"""
import itertools

import cv2
import numpy as np
from scipy.ndimage import binary_fill_holes, gaussian_filter1d


def load(path):
    """Read a colour image; assert it exists."""
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert img is not None, path
    return img


def largest_component(mask):
    """Largest 8-connected blob of a boolean mask."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if n <= 1:
        return mask.astype(bool)
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return lab == k


def object_mask(img, thr):
    """Object = grey < thr, closed, largest blob, holes filled (dark part on a light backdrop)."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    m = g < thr
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    m = largest_component(m)
    return binary_fill_holes(m)


def smooth_closed(pts, sigma):
    """Gaussian-smooth a closed polyline (wraps around)."""
    return np.stack([gaussian_filter1d(pts[:, 0], sigma, mode='wrap'),
                     gaussian_filter1d(pts[:, 1], sigma, mode='wrap')], 1)


def outer_contour(mask, sigma=2.0, eps=0.4):
    """Outer contour of the biggest region, smoothed and simplified (pixels)."""
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)[:, 0, :].astype(np.float64)
    c = smooth_closed(c, sigma)
    return cv2.approxPolyDP(c.astype(np.float32).reshape(-1, 1, 2), eps, True)[:, 0, :].astype(np.float64)


def to_mm(pts, cx, cy, s):
    """Pixels -> mm about the axis (cx, cy); s = mm per px; y flipped so +y is up."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    return np.stack([(p[:, 0] - cx) * s, -(p[:, 1] - cy) * s], 1)


def blobs(mask, min_area, max_area=10 ** 9):
    """Connected blobs in an area range: (cx, cy, area, stats row)."""
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    return [(cent[k][0], cent[k][1], int(stats[k, cv2.CC_STAT_AREA]), stats[k]) for k in range(1, n)
            if min_area <= stats[k, cv2.CC_STAT_AREA] <= max_area]


def ring_radius(gray, cx, cy, r0, r1, rising):
    """Radius (px) of the strongest rising (or falling) brightness edge on circles about (cx, cy)."""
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
    """Bright unsaturated blobs fully surrounded by the dark object (translucent button caps + noise).
    Returns (x, y, r_cap, r_bore) in px. Thresholds were tuned on the wheel's frosted caps."""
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
    """Scale + translation (no rotation, y flipped) px -> mm, by exhaustive 2-point hypotheses.

    Matches landmarks found in a photo (cands_px) to known landmark positions in mm (model_mm), then refines on
    the inliers. Returns (mm_per_px, (axis_x_px, axis_y_px), residuals_mm, n_inliers). Wheel: 8 caps, 0.29 mm."""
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
    """Crop [x0,x1]x[y0,y1] mm, resample to px_per_mm and draw a labelled mm grid for hand digitising.

    CLAHE lifts shadows so black-on-black edges can be read. Open the PNG and read points off the grid."""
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
