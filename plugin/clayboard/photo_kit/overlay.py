# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Outline and sharp edges of a model, or named 3D curves, drawn over a photo from its solved camera.

    python overlay.py refs/ref7.jpg out.png --cam cams.json:ref7 --mesh parts.npz --crop 500 850 1500 1500 --scale 2
    python overlay.py refs/ref7.jpg out.png --cam cams.json:ref7 --curves curves.json --names hood lamp --mirror

--mesh takes npz or GLB, several allowed; --only keeps named meshes.  Red = outer outline, cyan = sharp edges,
open edges and folds that are in sight (--lines outline leaves the cyan out).  --mirror also draws curves on the
right side.  --bright 2 opens up dark photos.  curves.json = {"name": [[x, y, z], ...]}
"""
import argparse
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

import camlib as cl
from glb2npz import read_meshes, weld
from grid import crop_photo
from surf import edge_pairs, face_normals, unit

COLOURS = ['red', 'lime', 'cyan', 'yellow', 'magenta', 'orange', '#66f', '#0f8', '#f8a']


def feature_edges(V, F, eye, angle):
    """Vertex pairs: open edges, bends over `angle` degrees, and folds between seen and unseen faces"""
    N = face_normals(V, F)
    front = ((eye - V[F].mean(1)) * N).sum(1) > 0
    N = unit(N)
    walk, a, b, _, _ = edge_pairs(F)
    keep = ((N[a] * N[b]).sum(1) < np.cos(np.radians(angle))) | (front[a] != front[b])
    every = np.sort(np.concatenate([F[:, [k, (k + 1) % 3]] for k in range(3)]), 1)
    pairs, count = np.unique(every, axis=0, return_counts=True)
    return np.concatenate([walk[keep], pairs[count == 1]])


def draw_mesh(im, C, box, scale, meshes, angle, lines):
    W, H = im.size
    corner = np.array(box[:2])
    pieces, start = [], 0
    for v, f in meshes.values():
        v, f = weld(v, f)
        pieces.append((v, f + start))
        start += len(v)
    V, F = np.concatenate([p[0] for p in pieces]), np.concatenate([p[1] for p in pieces])
    uv, depth = (cl.project(C, V) - corner) * scale, cl.camera_space(C, V)[:, 2]
    F = F[(depth[F] > 0).all(1)]
    face, z = cl.nearest_face(uv[F], depth[F], W, H)
    draw = ImageDraw.Draw(im)
    if lines == 'both':
        for a, b in feature_edges(V, F, np.array(C['pos']), angle):
            n = max(2, int(np.linalg.norm(uv[a] - uv[b]) / 2) + 1)
            t = np.linspace(0, 1, n)[:, None]
            p, d = uv[a] * (1 - t) + uv[b] * t, depth[a] * (1 - t[:, 0]) + depth[b] * t[:, 0]
            x, y = np.floor(p).astype(int).T
            seen = np.zeros(n, bool)
            for i, j in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2)):    # look just beside the edge as well
                xx, yy = x + i, y + j
                ok = (xx >= 0) & (yy >= 0) & (xx < W) & (yy < H)
                seen[ok] |= d[ok] < z[yy[ok], xx[ok]] + .002
            seen &= (x >= -2) & (y >= -2) & (x < W + 2) & (y < H + 2)
            for k in np.where(seen[:-1] & seen[1:])[0]:
                draw.line([*p[k], *p[k + 1]], fill='cyan')
    holes, _ = ndimage.label(face < 0)
    big = np.bincount(holes.ravel()) > .002 * (face >= 0).sum()       # grille holes are not outline
    big[0] = False
    mask = Image.fromarray((~big[holes] * 255).astype(np.uint8))
    rim = np.array(mask.filter(ImageFilter.MaxFilter(5))) != np.array(mask)
    im.paste((255, 0, 0), mask=Image.fromarray((rim * 255).astype(np.uint8)))
    print(f'{(face >= 0).sum()} px covered of {W * H}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('photo')
    ap.add_argument('out')
    ap.add_argument('--cam', required=True, help='cams.json:name')
    ap.add_argument('--mesh', nargs='+', default=[])
    ap.add_argument('--only', nargs='+')
    ap.add_argument('--curves')
    ap.add_argument('--names', nargs='+')
    ap.add_argument('--mirror', action='store_true')
    ap.add_argument('--lines', choices=['both', 'outline'], default='both')
    ap.add_argument('--angle', type=float, default=30, help='bend that counts as a sharp edge, degrees')
    ap.add_argument('--crop', type=int, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'))
    ap.add_argument('--scale', type=float, default=1)
    ap.add_argument('--bright', type=float, default=1)
    a = ap.parse_args()
    path, name = a.cam.rsplit(':', 1)
    C = json.load(open(path))[name]
    im, box = crop_photo(a.photo, a.crop, a.scale, a.bright)
    if a.mesh:
        meshes = {f'{i}/{k}': m for i, p in enumerate(a.mesh) for k, m in read_meshes(p, a.only).items()}
        draw_mesh(im, C, box, a.scale, meshes, a.angle, a.lines)
    draw = ImageDraw.Draw(im)
    curves = json.load(open(a.curves)) if a.curves else {}
    for i, n in enumerate(a.names or curves):
        for m in ([1, 1, 1], [-1, 1, 1])[:2 if a.mirror else 1]:
            q = (cl.project(C, np.array(curves[n]) * m) - box[:2]) * a.scale
            draw.line([tuple(p) for p in q], fill=COLOURS[i % 9], width=2)
            draw.text(tuple(q[len(q) // 2] + 3), n, fill=COLOURS[i % 9])
    im.save(a.out)
    print(a.out, im.size)
