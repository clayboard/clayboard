# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Reflection test: the part as a black mirror in a black room full of evenly spaced white dots.

    python dots.py part.glb shots/dots.png [--view front-left top 1,.6,.8] [--mesh lid] [--spacing 8] [--size 900] [--wave 25]

Left picture: the reflection. On a good surface the rows of dots run on in calm curves and change size slowly. Dots that
pinch, smear, zigzag or jump show a dent, a ripple or a bad crease that a clay picture hides. At a real crease the rows
may break once, cleanly, along one line; the dots on both sides must be calm right up to it.
Right picture: the same, measured. Blue = steady, red = the reflection wobbles by 2 degrees or more. White = a crease,
an edge, or too narrow to judge. A soft bend made on purpose is also warm: compare it with the photo.
Prints the wobble per view and the worst places [x, y, z] in metres. Compare the numbers with the last version of the part.

--view   directions you look from: named (front rear left right top front-left ...) or x,y,z
--wave   mm; waves up to about this long count as wobble (default 25, right for a car panel; 10 for something
         the size of a helmet, or tight curves made on purpose turn red as well)
Uses the normals stored in the file, so it judges what a viewer will show. No graphics card needed.
"""
import argparse
import os
import re
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from camlib import fill, nearest_face
from glb2npz import load

NAMED = {'front': (0, .15, 1), 'rear': (0, .15, -1), 'left': (1, .15, 0), 'right': (-1, .15, 0), 'top': (0, 1, .15),
         'bottom': (0, -1, .15), 'front-left': (1, .6, 1), 'front-right': (-1, .6, 1), 'rear-left': (1, .6, -1),
         'rear-right': (-1, .6, -1)}
CREASE = 6.0          # degrees between neighbouring pixels: a crease, not a wave


def unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-15)


def read(path, only=None):
    """All corners: triangles (n,3,3), their stored normals (n,3,3), mesh number (n)"""
    T, N, label = [], [], []
    for i, (name, m) in enumerate(load(path).items()):
        if only and only not in name:
            continue
        P = m['v'][m['f']]
        flat = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        n = m['n'][m['f']] if m['n'] is not None else np.repeat(flat[:, None], 3, 1)
        T.append(P); N.append(unit(n)); label.append(np.full(len(P), i))
    if not T:
        raise SystemExit(f'{path}: no mesh to look at')
    return np.concatenate(T), np.concatenate(N), np.concatenate(label)


def look(T, N, label, toward, size):
    """Picture without perspective: per pixel the normal, the point and the mesh number (-1 = nothing)"""
    d = unit(np.asarray(toward, float))
    right = unit(np.cross([0, 1, 0] if abs(d[1]) < .95 else [0, 0, -1], d))
    up = np.cross(d, right)
    P = T @ np.array([right, -up, -d]).T
    low, wide = P.reshape(-1, 3).min(0), np.ptp(P.reshape(-1, 3), axis=0)
    pixel = wide[:2].max() / (size - 20)
    W, H = (wide[:2] / pixel).astype(int) + 20
    Q = (P[..., :2] - low[:2]) / pixel + 10
    face, _ = nearest_face(Q, P[..., 2], W, H)
    n, at, mesh = np.zeros((H, W, 3)), np.zeros((H, W, 3)), np.full((H, W), -1)
    for t, x, y, w in fill(Q, W, H):
        k = face[y, x] == t
        t, x, y, w = t[k], x[k], y[k], w[k]
        n[y, x] = (N[t] * w[..., None]).sum(1)
        at[y, x] = (T[t] * w[..., None]).sum(1)
        mesh[y, x] = label[t]
    n = unit(n)
    n[(n @ d) < 0] *= -1                                        # an inside seen through an opening
    return d, n, at, mesh, pixel


def mirrored(d, n):
    """Direction each pixel sees in the mirror"""
    return 2 * (n @ d)[..., None] * n - d


def dots(r, spacing, radius=.32):
    """1 where direction r meets a dot.  The room is a cube with rows at equal angles, so dots are nearly even all round."""
    ax = abs(r).argmax(-1)
    main = np.take_along_axis(r, ax[..., None], -1)[..., 0]
    a = np.take_along_axis(r, ((ax + 1) % 3)[..., None], -1)[..., 0] / np.where(main == 0, 1, main)
    b = np.take_along_axis(r, ((ax + 2) % 3)[..., None], -1)[..., 0] / np.where(main == 0, 1, main)
    count = max(2, round(90 / spacing))
    u, v = ((np.degrees(np.arctan(q)) + 45) / 90 * count for q in (a, b))
    return np.hypot(u % 1 - .5, v % 1 - .5) < radius


def wobble(r, mesh, pixel, wave):
    """Degrees the reflection strays from its own smoothed course; nan at creases, edges and narrow places"""
    solid = mesh >= 0
    for k in (0, 1):
        turn = np.degrees(np.arccos(np.clip((r * np.roll(r, 1, k)).sum(-1), -1, 1)))
        cut = (turn > CREASE) | (mesh != np.roll(mesh, 1, k))
        solid &= ~cut & ~np.roll(cut, -1, k)
    s = max(1.5, wave / 1000 / pixel / 2.5)
    weight = ndimage.gaussian_filter(solid.astype(float), s, truncate=2.5)
    calm = np.stack([ndimage.gaussian_filter(np.where(solid, r[..., k], 0), s, truncate=2.5) for k in range(3)], -1)
    calm = unit(calm / np.maximum(weight, 1e-9)[..., None])
    off = np.degrees(np.arccos(np.clip((r * calm).sum(-1), -1, 1)))
    return np.where(solid & (weight > .985), off, np.nan)


def worst(off, at, pixel, count=3, apart=.04):
    out, left = [], np.nan_to_num(off, nan=-1).copy()
    left = ndimage.uniform_filter(left, 5)                       # one odd pixel is not a dent
    for _ in range(count):
        y, x = np.unravel_index(left.argmax(), left.shape)
        if left[y, x] <= 0:
            break
        out.append((float(left[y, x]), at[y, x].round(3).tolist()))
        k = int(apart / pixel) + 1
        left[max(0, y - k):y + k, max(0, x - k):x + k] = -1
    return out


def picture(r, mesh, off, spacing):
    lit = dots(r, spacing) & (mesh >= 0)
    a = np.where(lit, 255, np.where(mesh >= 0, 14, 45))[..., None].repeat(3, -1)
    t = np.clip(np.nan_to_num(off) / 2, 0, 1)[..., None]
    b = np.array([40, 80, 190]) * (1 - t) + np.array([225, 40, 30]) * t
    b = np.where(np.isnan(off)[..., None], 235, b)
    b[mesh < 0] = 45
    return np.concatenate([a, np.full((len(a), 10, 3), 90), b], 1).astype(np.uint8)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('file')
    ap.add_argument('png')
    ap.add_argument('--view', nargs='+', default=['front-left', 'left', 'top'])
    ap.add_argument('--mesh', help='only meshes with this text in the name')
    ap.add_argument('--spacing', type=float, default=8, help='degrees between dots')
    ap.add_argument('--size', type=int, default=900)
    ap.add_argument('--wave', type=float, default=25)
    # a direction may start with a minus sign; without the space it would be taken for an option
    a = ap.parse_args([' ' + q if re.match(r'-[\d.]', q) else q for q in sys.argv[1:]])
    parts, rows = read(a.file, a.mesh), []
    for name in a.view:
        d, n, at, mesh, pixel = look(*parts, NAMED[name] if name in NAMED else [float(q) for q in name.split(',')], a.size)
        r = mirrored(d, n)
        off = wobble(r, mesh, pixel, a.wave)
        im = Image.fromarray(picture(r, mesh, off, a.spacing))
        ImageDraw.Draw(im).text((8, 4), name, fill='white')
        rows.append(im)
        seen = np.isfinite(off)
        if not seen.any():
            print(f'{name:12s} nothing wide enough to judge; try a smaller --wave or --mesh')
            continue
        print(f'{name:12s} wobble {np.sqrt(np.nanmean(off ** 2)):.2f} deg, worst 1 % over {np.nanpercentile(off, 99):.2f},'
              f' judged {seen.sum() / (mesh >= 0).sum() * 100:.0f} % of what is seen; worst places: '
              + '; '.join(f'{w:.1f} at {p}' for w, p in worst(off, at, pixel)))
    sheet = Image.new('RGB', (max(i.width for i in rows), sum(i.height + 10 for i in rows)), (90, 90, 90))
    y = 0
    for i in rows:
        sheet.paste(i, (0, y))
        y += i.height + 10
    os.makedirs(os.path.dirname(os.path.abspath(a.png)), exist_ok=True)
    sheet.save(a.png)
    print(a.png)
