# SKILL COPY (scripted-part-from-photos)
# Reusable camera-fit pieces extracted from the MadTrace wheel job (wheel_job/fit_cam.py). The functions are
# copied exactly except: photo_mask / load_model take full paths (the job joined them to the job dir), and
# model_mask's unused hole_area argument is kept. The script-level Nelder-Mead loop and the overlay writer are
# wrapped as fit() and write_overlay() with the same numbers. Normal Python: opencv-python, numpy, scipy, trimesh.
# photo_mask's thresholds are the wheel's (dark OR saturated red = object, white backdrop): adjust per part.
"""Solve a product photo's camera from the silhouette and compare the built GLB with it.

Seven free numbers P = [az_deg, el_deg, roll_deg, D_mm, scale, tx_mm, ty_mm]. Model frame = glTF x 1000 (mm):
+x right, +y up, +z toward the viewer. scale = fraction of the frame per mm at the target, so D only sets
perspective strength. Loss = 1 - IoU of photo mask vs model mask (windows stay holes; small glints filled in both).

Use:
    pm = fill_small_holes(photo_mask(photo, R)[1], hole)       # hole = int(0.0012 * R * R)
    V, F, names = load_model(glb, skip=[])
    loss = make_loss(V, F, pm, R, hole)
    P0 = np.array([az, el, roll, D, s0, 0, 0])               # s0 = silhouette width / R / known width / cos(az)
    iou_val, P = fit(loss, P0)
    write_overlay(photo, P, V, F, 'out/fit-x.png', iou_val)  # red = photo only, blue = model only
"""
import cv2
import numpy as np
import trimesh
from scipy.optimize import minimize


# ------------------------------------------------------------------ photo mask (object = not the white backdrop)
def fill_small_holes(m, max_area):
    """Fill 4-connected background holes smaller than max_area px (cap highlights, glints)."""
    inv = (m == 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    out = m.copy()
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < max_area:
            out[lab == i] = 1
    return out


def photo_mask(path, res):
    """(resized image, object mask) at res x res. Wheel thresholds: V < 150 or saturated red."""
    im = cv2.imread(str(path))
    im = cv2.resize(im, (res, res), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    dark = hsv[..., 2] < 150
    red = (hsv[..., 1] > 120) & (hsv[..., 2] > 60)
    m = (dark | red).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return im, m


def load_model(path, skip):
    """All GLB triangles in mm (glTF metres x 1000); objects whose node name starts with a skip prefix are left out."""
    sc = trimesh.load(str(path), force='scene')
    V, F, names, off = [], [], [], 0
    for node in sc.graph.nodes_geometry:
        T, gname = sc.graph[node]
        if any(node.startswith(s) for s in skip if s):
            continue
        g = sc.geometry[gname]
        v = trimesh.transformations.transform_points(g.vertices, T) * 1000.0
        V.append(v)
        F.append(g.faces + off)
        names.append((node, off, off + len(v)))
        off += len(v)
    return np.vstack(V), np.vstack(F), names


def project(P, V, res):
    """Pinhole projection of points V (mm) with camera P into a res x res frame: (uv px, depth)."""
    az, el, roll, D, s, tx, ty = P
    az, el, roll = np.radians([az, el, roll])
    d = np.array([np.sin(az) * np.cos(el), np.sin(el), np.cos(az) * np.cos(el)])
    T = np.array([tx, ty, 0.0])
    C = T + D * d
    fwd = -d
    right = np.cross(fwd, [0, 1, 0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    cr, sr = np.cos(roll), np.sin(roll)
    right, up = cr * right + sr * up, -sr * right + cr * up
    X = V - C
    z = X @ fwd
    f = s * D * res            # s = fraction of the frame per mm at the target distance
    u = res / 2 + f * (X @ right) / z
    v = res / 2 - f * (X @ up) / z
    return np.stack([u, v], 1), z


def model_mask(P, V, F, res, hole_area):
    """Every triangle projected and filled in one OpenCV call (sub-pixel shift 4). None if behind the camera."""
    uv, z = project(P, V, res)
    if z.min() <= 1.0:
        return None
    pts = np.round(uv[F] * 16).astype(np.int32)
    m = np.zeros((res, res), np.uint8)
    cv2.fillPoly(m, list(pts), 1, shift=4)
    return m


def iou(a, b):
    """Intersection over union of two 0/1 masks."""
    return float((a & b).sum()) / float((a | b).sum() + 1e-9)


def make_loss(V, F, pm, R, HOLE):
    """1 - IoU against the photo mask pm, with the wheel job's sanity bounds (300 < D < 6000 mm, scale > 0)."""
    def loss(P):
        if not (300 < P[3] < 6000) or P[4] <= 0:
            return 1.0
        m = model_mask(P, V, F, R, HOLE)
        if m is None:
            return 1.0
        return 1.0 - iou(fill_small_holes(m, HOLE), pm)
    return loss


def fit(loss, P0, steps=None, rounds=3):
    """Nelder-Mead in three rounds, each restarted from the best point with a simplex half as wide and the step
    signs alternated. Default steps = 6 deg, 6 deg, 4 deg roll, 250 mm, 8 % of scale, 12 mm, 12 mm.
    Returns (IoU, P)."""
    P0 = np.asarray(P0, float)
    best = (loss(P0), P0)
    print('start', round(1 - best[0], 4), np.round(P0, 4).tolist())
    steps = np.array([6, 6, 4, 250, 0.08 * P0[4], 12, 12]) if steps is None else np.asarray(steps, float)
    for rnd in range(rounds):
        x0 = best[1]
        simplex = np.vstack([x0] + [x0 + np.eye(7)[i] * steps[i] * (0.5 ** rnd) * (1 if (i + rnd) % 2 == 0 else -1) for i in range(7)])
        r = minimize(loss, x0, method='Nelder-Mead',
                     options={'initial_simplex': simplex, 'xatol': 0.02, 'fatol': 2e-5, 'maxiter': 900, 'maxfev': 1400})
        if r.fun < best[0]:
            best = (float(r.fun), r.x)
        print('round', rnd, 'IoU', round(1 - best[0], 4), np.round(best[1], 4).tolist())
    return 1 - best[0], best[1]


def write_overlay(photo, P, V, F, out, iou_val, big=1000):
    """Photo with the model outline in green | difference map (grey both, red photo only, blue model only)."""
    imb = cv2.resize(cv2.imread(str(photo)), (big, big), interpolation=cv2.INTER_AREA)
    mb = fill_small_holes(model_mask(P, V, F, big, 0), int(0.0012 * big * big))
    pb = fill_small_holes(photo_mask(photo, big)[1], int(0.0012 * big * big))
    edge = cv2.morphologyEx(mb, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    ov = imb.copy()
    ov[edge > 0] = (0, 255, 0)
    diff = np.full((big, big, 3), 255, np.uint8)
    diff[(pb & mb) > 0] = (150, 150, 150)
    diff[(pb == 1) & (mb == 0)] = (0, 0, 255)
    diff[(pb == 0) & (mb == 1)] = (255, 80, 0)
    cv2.putText(diff, f"IoU {round(iou_val, 4)}  az {P[0]:.1f} el {P[1]:.1f} roll {P[2]:.1f} D {P[3]:.0f}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    cv2.imwrite(str(out), np.hstack([ov, diff]))
