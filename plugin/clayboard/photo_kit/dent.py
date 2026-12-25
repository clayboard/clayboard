# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Curvature map of a panel seen from one side: a dent, ripple or kink shows red / blue, a calm surface stays white.

    python dent.py out/hood.glb shots/dent.png [--from y|-y|x|-x|z|-z] [--mesh shell] [--box=x0,x1,z0,z1] [--step 2] [--limit 20]

Values that start with a minus need the = sign: --box=-0.8,0.8,1,2 --from=-z.
--from = the side you look from (y = above, z = nose, -z = tail). --box = the two other axes in metres. --step in mm.
--limit = colour range in 1/m (20 = a 50 mm radius is full colour). A wave of 0.1 mm over 40 mm reaches about 2.5.
"""
import argparse
import os

import numpy as np
from PIL import Image, ImageDraw

from glb2npz import read_meshes

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('file'); ap.add_argument('png')
ap.add_argument('--from', dest='side', default='y'); ap.add_argument('--mesh'); ap.add_argument('--box')
ap.add_argument('--step', type=float, default=2); ap.add_argument('--limit', type=float, default=20)
a = ap.parse_args()
ax, sign = 'xyz'.index(a.side[-1]), -1 if a.side[0] == '-' else 1
i, j = [k for k in range(3) if k != ax]
M = {n: m for n, m in read_meshes(a.file).items() if not a.mesh or a.mesh in n}
V = np.concatenate([v for v, _ in M.values()]); F, n = [], 0
for v, f in M.values():
    F.append(f + n); n += len(v)
F = np.concatenate(F)
lo, hi = V.min(0), V.max(0)
box = [float(q) for q in a.box.split(',')] if a.box else [lo[i], hi[i], lo[j], hi[j]]
s = a.step / 1000
X, Y = np.arange(box[0], box[1] + s, s), np.arange(box[2], box[3] + s, s)
H = np.full((len(Y), len(X)), -np.inf)                       # highest surface per pixel
T = V[F]
N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
T = T[abs(N[:, ax]) > .08 * np.linalg.norm(N, axis=1)]       # walls seen edge-on have no height
for t in T:
    p, h = t[:, [i, j]], t[:, ax] * sign
    x0, y0 = np.ceil((p.min(0) - [box[0], box[2]]) / s).astype(int).clip(0); x1, y1 = np.floor((p.max(0) - [box[0], box[2]]) / s).astype(int)
    if x1 < x0 or y1 < y0 or x0 >= len(X) or y0 >= len(Y):
        continue
    gx, gy = np.meshgrid(X[x0:x1 + 1], Y[y0:y1 + 1])
    e1, e2 = p[1] - p[0], p[2] - p[0]; det = e1[0] * e2[1] - e1[1] * e2[0]
    if abs(det) < 1e-14:
        continue
    u = ((gx - p[0, 0]) * e2[1] - (gy - p[0, 1]) * e2[0]) / det; w = ((gy - p[0, 1]) * e1[0] - (gx - p[0, 0]) * e1[1]) / det
    ok = (u >= -1e-6) & (w >= -1e-6) & (u + w <= 1 + 1e-6)
    view = H[y0:y1 + 1, x0:x1 + 1]
    view[ok] = np.maximum(view[ok], (h[0] + u * (h[1] - h[0]) + w * (h[2] - h[0]))[ok])
H[~np.isfinite(H)] = np.nan
K = [np.gradient(np.gradient(H, s, axis=k), s, axis=k) for k in (1, 0)]
views = []
for k, name in zip(K, 'xyz'[i] + 'xyz'[j]):
    t = np.clip(np.nan_to_num(k) / a.limit, -1, 1)[::-1]
    rgb = np.stack([1 - np.clip(-t, 0, 1), 1 - abs(t), 1 - np.clip(t, 0, 1)], -1)
    rgb[~np.isfinite(k)[::-1]] = .75                         # grey = no surface, or its very edge
    size = max(1, round(1000 / max(k.shape)))
    im = Image.fromarray((rgb * 255).astype(np.uint8)).resize((k.shape[1] * size, k.shape[0] * size), 0)
    page = Image.new('RGB', (im.width, im.height + 24), 'white')
    page.paste(im, (0, 24))
    ImageDraw.Draw(page).text((6, 6), f'bend along {name}, full colour = {a.limit:g} 1/m', fill='black')
    views.append(page)
sheet = Image.new('RGB', (sum(v.width for v in views) + 12, max(v.height for v in views)), 'white')
sheet.paste(views[0], (0, 0))
sheet.paste(views[1], (views[0].width + 12, 0))
os.makedirs(os.path.dirname(os.path.abspath(a.png)), exist_ok=True)
sheet.save(a.png)
print(a.png, H.shape, 'largest bend', [round(float(np.nanpercentile(abs(k), 99)), 2) for k in K], '1/m')
