# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job.
# WHEEL-SPECIFIC: photo_mask thresholds (dark V<150 or saturated red = object, on a white backdrop), the initial
# scale guess divides by 330 mm (the wheel OD), the --init default angles.
# REUSABLE: fill_small_holes, photo_mask, load_model, project, model_mask, iou and the 3-round Nelder-Mead.
# Same code as functions: ../camera_fit.py. Pitfall: '--load <fit json>' on a second GLB hung > 10 min once
# (cause not found); untested workaround: --init with the solved angles.
"""Fit a pinhole camera to a product photo by silhouette IoU (windows count as holes), for depth-hypothesis tests.

py src/fit_cam.py --glb out/wheel.glb --photo refs/rl-00.png --name rl00-wheel [--init az,el,roll,D,tx,ty] [--load out/fit-x.json]
Model frame = glTF frame x 1000 (mm): +x right, +y up, +z toward the driver.
Camera: looks at target (tx, ty, 0) from distance D along d(az, el); az > 0 = camera toward +x, el > 0 = above.
Scale s = focal_px / D is a free parameter, so D only controls perspective strength.
Outputs out/fit-<name>.json and out/fit-<name>.png (photo | model mask | difference).
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import trimesh
from scipy.optimize import minimize

J = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument('--glb', required=True)
ap.add_argument('--photo', required=True)
ap.add_argument('--name', required=True)
ap.add_argument('--init', default='-33,-12,6,1100,0,0')
ap.add_argument('--load', default='')
ap.add_argument('--res', type=int, default=640)
ap.add_argument('--skip', default='', help='comma list of object-name prefixes left out of the model mask')
ap.add_argument('--no-fit', action='store_true')
A = ap.parse_args()
R = A.res


# ------------------------------------------------------------------ photo mask (object = not the white backdrop)
def fill_small_holes(m, max_area):
    inv = (m == 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    out = m.copy()
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < max_area:
            out[lab == i] = 1
    return out


def photo_mask(path, res):
    im = cv2.imread(str(J / path))
    im = cv2.resize(im, (res, res), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    dark = hsv[..., 2] < 150
    red = (hsv[..., 1] > 120) & (hsv[..., 2] > 60)
    m = (dark | red).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return im, m


def load_model(path, skip):
    sc = trimesh.load(str(J / path), force='scene')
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
    uv, z = project(P, V, res)
    if z.min() <= 1.0:
        return None
    pts = np.round(uv[F] * 16).astype(np.int32)
    m = np.zeros((res, res), np.uint8)
    cv2.fillPoly(m, list(pts), 1, shift=4)
    return m


def iou(a, b):
    return float((a & b).sum()) / float((a | b).sum() + 1e-9)


im, pm_raw = photo_mask(A.photo, R)
HOLE = int(0.0012 * R * R)             # cap highlights and small glints, in both masks
pm = fill_small_holes(pm_raw, HOLE)
V, F, names = load_model(A.glb, A.skip.split(','))
print('model verts', len(V), 'tris', len(F), 'photo fill', round(float(pm.mean()), 4))


def loss(P):
    if not (300 < P[3] < 6000) or P[4] <= 0:
        return 1.0
    m = model_mask(P, V, F, R, HOLE)
    if m is None:
        return 1.0
    return 1.0 - iou(fill_small_holes(m, HOLE), pm)


if A.load:
    P0 = np.array(json.loads((J / A.load).read_text())['P'], float)
else:
    az, el, roll, D, tx, ty = [float(x) for x in A.init.split(',')]
    ys, xs = np.nonzero(pm)
    s0 = (xs.max() - xs.min()) / R / 330.0 / np.cos(np.radians(az))
    P0 = np.array([az, el, roll, D, s0, tx, ty])
best = (loss(P0), P0)
print('start', round(1 - best[0], 4), np.round(P0, 4).tolist())
if not A.no_fit:
    steps = np.array([6, 6, 4, 250, 0.08 * P0[4], 12, 12])
    for rnd in range(3):
        x0 = best[1]
        simplex = np.vstack([x0] + [x0 + np.eye(7)[i] * steps[i] * (0.5 ** rnd) * (1 if (i + rnd) % 2 == 0 else -1) for i in range(7)])
        r = minimize(loss, x0, method='Nelder-Mead',
                     options={'initial_simplex': simplex, 'xatol': 0.02, 'fatol': 2e-5, 'maxiter': 900, 'maxfev': 1400})
        if r.fun < best[0]:
            best = (float(r.fun), r.x)
        print('round', rnd, 'IoU', round(1 - best[0], 4), np.round(best[1], 4).tolist())
P = best[1]
m = fill_small_holes(model_mask(P, V, F, R, HOLE), HOLE)
res = {'name': A.name, 'iou': round(1 - best[0], 4), 'P': [float(x) for x in P],
       'keys': ['az_deg', 'el_deg', 'roll_deg', 'D_mm', 'scale', 'tx_mm', 'ty_mm'], 'res': R,
       'photo_only_px': int((pm & ~m & 1).sum()), 'model_only_px': int((m & ~pm & 1).sum())}
(J / 'out' / f'fit-{A.name}.json').write_text(json.dumps(res, indent=1))
# overlay at 1000 px: photo, then photo with model outline, then difference (red = photo only, blue = model only)
big = 1000
imb = cv2.resize(cv2.imread(str(J / A.photo)), (big, big), interpolation=cv2.INTER_AREA)
mb = fill_small_holes(model_mask(P, V, F, big, 0), int(0.0012 * big * big))
pb = fill_small_holes(photo_mask(A.photo, big)[1], int(0.0012 * big * big))
edge = cv2.morphologyEx(mb, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
ov = imb.copy()
ov[edge > 0] = (0, 255, 0)
diff = np.full((big, big, 3), 255, np.uint8)
diff[(pb & mb) > 0] = (150, 150, 150)
diff[(pb == 1) & (mb == 0)] = (0, 0, 255)
diff[(pb == 0) & (mb == 1)] = (255, 80, 0)
cv2.putText(diff, f"IoU {res['iou']}  az {P[0]:.1f} el {P[1]:.1f} roll {P[2]:.1f} D {P[3]:.0f}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
cv2.imwrite(str(J / 'out' / f'fit-{A.name}.png'), np.hstack([ov, diff]))
print(json.dumps(res))
