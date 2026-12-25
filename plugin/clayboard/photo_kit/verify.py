# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Fresh check of an exported GLB: reads the file from scratch, prints a table and a list of problems.

    python verify.py out/part.glb

Per piece: triangles, material, open edges, zero-area faces, slivers (thinner than 0.02 mm), faces turned against
their neighbour, share of the outside view that shows a back face, UV faults (missing, zero-area, mirrored, share
overlapping, torn across a seam).  For the file: megabytes, triangles, size, position, left/right mismatch, floating pieces.
Open edges are normal on a skin; compare them with the last version.  "behind" is only judged with --outside: the direction
the visible side of a skin faces.
"""
import argparse
import os

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from camlib import fill, nearest_face
from glb2npz import load, one_number, sample, weld

MAX_TRIANGLES, MAX_MB = 80000, 3


def edge_faults(F):
    """(open edges, edges with 3+ faces, edges whose two faces look opposite ways)"""
    walk = np.concatenate([F[:, [k, (k + 1) % 3]] for k in range(3)])
    _, back, count = np.unique(one_number(np.sort(walk, 1)), return_inverse=True, return_counts=True)
    turn = np.zeros(len(count))
    np.add.at(turn, back.ravel(), np.where(walk[:, 0] < walk[:, 1], 1, -1))
    return int((count == 1).sum()), int((count > 2).sum()), int(((count == 2) & (turn != 0)).sum())


def uv_faults(uv, area, most=5e6):
    """(faces without UV area, mirrored faces, share of the used UV space that is covered twice, faces torn across a seam)"""
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    signed = (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2
    flat = (abs(signed) < 1e-6 * area) | (abs(signed) < 1e-13)
    low, size = uv.reshape(-1, 2).min(0), np.ptp(uv.reshape(-1, 2), axis=0).max()
    # torn: a small face that takes a piece of the picture 30 times longer than its neighbours do, usually where a wrap closes
    long = np.linalg.norm(uv - np.roll(uv, 1, 1), axis=2).max(1) / np.sqrt(np.maximum(area, 1e-14))
    torn = ~flat & (area > 1e-12) & (long > 30 * np.median(long)) & (np.ptp(uv, axis=1).max(1) > .2 * size)
    # torn faces cover the picture thousands of times over; a coarser count then keeps this at seconds
    boxes = np.ptp(uv[~flat], axis=1).prod(1).sum() / max(size, 1e-9) ** 2
    n = int(np.clip(np.sqrt(most / max(boxes, 1e-9)), 100, 2000))
    count = np.zeros(n * n, np.int64)
    for _, x, y, _ in fill((uv[~flat] - low) / max(size, 1e-9) * (n - 2) + 1, n, n):
        count += np.bincount(y * n + x, minlength=n * n)
    # GLB counts V downwards, so an unmirrored face has negative area here
    return int(flat.sum()), int((signed[~flat] > 0).sum()), (count > 1).sum() / max((count > 0).sum(), 1), int(torn.sum())


def seen_from_behind(T, label, outside, pixel=.003):
    """For each piece: share of its visible pixels, seen from the outside direction, that show a back face"""
    if outside is None:
        return np.zeros(label.max() + 1)
    away = np.asarray(outside, float) / np.linalg.norm(outside)
    N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    seen, behind = np.zeros(label.max() + 1), np.zeros(label.max() + 1)
    around = [(x, y, z) for x in (-1, 0, 1) for y in (0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]
    for d in np.array(around, float):
        d /= np.linalg.norm(d)
        if d @ away < .3:
            continue
        right = np.cross([0, 1, 0] if abs(d[1]) < .95 else [0, 0, 1], d)
        right /= np.linalg.norm(right)
        P = T @ np.array([right, np.cross(d, right), -d]).T
        low = P.reshape(-1, 3).min(0)
        W, H = (np.ptp(P.reshape(-1, 3), axis=0)[:2] / pixel).astype(int) + 2
        face, _ = nearest_face((P[..., :2] - low[:2]) / pixel, P[..., 2], W, H)
        hit = face[face >= 0]
        seen += np.bincount(label[hit], minlength=len(seen))
        behind += np.bincount(label[hit], N[hit] @ d < 0, minlength=len(seen))
    return behind / np.maximum(seen, 1)


def floating(V, F, names, owner):
    """Pieces further than 2 mm from everything they hang together with: [(names, gap mm, centre, triangles)]"""
    n = len(V)
    ends = F[:, [0, 1]].T.ravel(), F[:, [1, 2]].T.ravel()
    _, island = connected_components(coo_matrix((np.ones(2 * len(F)), ends), (n, n)), directed=False)
    P, t = sample(V[F], .003)
    k = island[F[t, 0]]
    _, thin = np.unique(one_number(np.c_[np.floor(P / .002).astype(int), k]), return_index=True)
    P, k, t = P[thin], k[thin], t[thin]
    pairs = cKDTree(P).query_pairs(.0035, output_type='ndarray')
    count = island.max() + 1
    _, group = connected_components(coo_matrix((np.ones(len(pairs)), k[pairs].T), (count, count)), directed=False)
    faces = np.bincount(group[island[F[:, 0]]])
    group = group[k]
    main = np.bincount(group).argmax()
    rest = cKDTree(P[group == main])
    out = []
    order = np.argsort(group, kind='stable')
    for here in np.split(order, np.flatnonzero(np.diff(group[order])) + 1):
        g = group[here[0]]
        if g == main:
            continue
        gap = rest.query(P[here])[0].min() * 1000
        out.append((sorted({names[i] for i in np.unique(owner[t[here]])}), gap, P[here].mean(0), int(faces[g])))
    return out


def main(path, outside=None):
    meshes, problems = load(path), []
    names = list(meshes)
    T = np.concatenate([m['v'][m['f']] for m in meshes.values()])
    owner = np.repeat(np.arange(len(names)), [len(m['f']) for m in meshes.values()])
    behind = seen_from_behind(T, owner, outside)
    print(f'{"piece":28s} {"tris":>6s} {"material":14s} {"open":>5s} {"3+":>4s} {"zero":>4s} {"sliver":>6s} {"turned":>6s}'
          f' {"behind":>6s} | {"uv zero":>7s} {"mirror":>6s} {"overlap":>7s}')
    for i, (name, m) in enumerate(meshes.items()):
        P = m['v'][m['f']]
        area = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / 2
        side = np.linalg.norm(np.roll(P, -1, 1) - P, axis=2).max(1)
        zero = area < 1e-12
        sliver = ~zero & (2 * area / np.maximum(side, 1e-9) < 2e-5)
        opened, many, turned = edge_faults(weld(m['v'], m['f'])[1][~zero])
        material = ','.join(str(x) for x in m['mats'])
        row = (f'{name:28s} {len(P):6d} {material:14s} {opened:5d} {many:4d} {zero.sum():4d} {sliver.sum():6d}'
               f' {turned:6d} {behind[i] * 100:5.1f}% |')
        if m['uv'] is None:
            print(row, 'none')
            problems.append(f'{name}: no UVs')
        else:
            flat, mirror, double, torn = uv_faults(m['uv'][m['f']], area)
            print(row, f'{flat:7d} {mirror:6d} {double * 100:6.1f}%')
            for bad, text in ((flat, f'{flat} faces without UV area'), (mirror, f'{mirror} faces with mirrored UVs'),
                              (torn, f'{torn} faces with the texture torn across a seam: they show as streaks'),
                              (double > .005, f'{double * 100:.1f}% of the UVs overlap')):
                if bad:
                    problems.append(f'{name}: {text}')
        if m['n'] is not None:
            face = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
            wrong = int(((m['n'][m['f']].sum(1) * face).sum(1) < 0).sum())
            if wrong:
                problems.append(f'{name}: {wrong} faces look the other way from their stored normals')
        for bad, text in ((None in m['mats'], 'no material'), (zero.any(), f'{zero.sum()} zero-area faces'),
                          (sliver.any(), f'{sliver.sum()} slivers'), (turned, f'{turned} edges where neighbours look opposite ways'),
                          (behind[i] > .25, f'{behind[i] * 100:.0f}% of what you see is its back: reversed faces?'),
                          (not np.isfinite(m['v']).all(), 'broken numbers in the vertices')):
            if bad:
                problems.append(f'{name}: {text}')
    V, F = weld(T.reshape(-1, 3), np.arange(len(T) * 3).reshape(-1, 3))
    loose = sorted(floating(V, F, names, owner), key=lambda q: -q[3])
    if len(loose) > 12:
        problems.append(f'{len(loose)} FLOATING pieces; the 12 largest follow')
    for who, gap, at, count in loose[:12]:
        problems.append(f'FLOATING {gap:.1f} mm from the rest: {", ".join(who)} ({count} tris) at {at.round(3).tolist()}')
    low, high = V.min(0), V.max(0)
    size = os.path.getsize(path) / 1e6
    roots = sorted({str(m['parent']) for m in meshes.values()})
    print(f'\nfile {size:.2f} MB, {len(T)} triangles, {len(names)} pieces, roots {roots}')
    print('size W/H/D mm', ((high - low) * 1000).round(1).tolist(), ' min', low.round(4).tolist(), ' max', high.round(4).tolist())
    print(f'left/right mismatch {abs(low[0] + high[0]) * 1000:.2f} mm')
    if len(T) > MAX_TRIANGLES:
        problems.append(f'{len(T)} triangles, limit {MAX_TRIANGLES}')
    if size > MAX_MB:
        problems.append(f'{size:.1f} MB, limit {MAX_MB}')
    print('\nPROBLEMS' if problems else '\nno problems found')
    for p in problems:
        print(' -', p)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('glb')
    ap.add_argument('--outside', type=lambda t: [float(q) for q in t.split(',')],
                    help='x,y,z direction the outer side faces, e.g. --outside=0,1,0 for a lid')
    a = ap.parse_args()
    main(a.glb, a.outside)
