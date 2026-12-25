# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Clearance and overlap of a part against its neighbours, per mesh, and shut-line gaps.

    python gap.py out/hood.glb fit/neighbours.glb --remove removes.txt
    python gap.py parts.npz work/neighbours.npz --remove hood hood-accent --edges edges.json --edge rear:cowl side:fender

--remove: neighbour meshes the part replaces, as names or a text file with "name: reason" lines.
overlap = how far one surface pokes through the other (the shorter side), in mm, and the deepest point.
Up to 10 mm; more is shown as ">10".
A piece lying completely behind a panel without touching it is NOT an overlap; look at the smallest distance.
--edges: json {"name": [[x, y, z], ...]}.  --edge name:text,text measures that line to the neighbour meshes whose name
contains one of the texts; name alone = the nearest of all.
Metres, glTF Y-up, front +Z, left +X.
"""
import argparse
import json
import os

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from glb2npz import read_meshes, sample

NEAR, COARSE, FINE, REACH = .012, .004, .001, .010   # metres: look within, sample spacing, follow a poke this far


def closest_on(P, T):
    """Closest point to P[i] on triangle T[i]"""
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    n = np.cross(b - a, c - a)
    size = np.maximum((n * n).sum(1), 1e-30)
    q = P - n * (((P - a) * n).sum(1) / size)[:, None]
    inside = np.ones(len(P), bool)
    best, dist = q.copy(), np.full(len(P), np.inf)
    for s, e in ((a, b), (b, c), (c, a)):
        inside &= (np.cross(e - s, q - s) * n).sum(1) >= 0
        t = np.clip(((P - s) * (e - s)).sum(1) / np.maximum(((e - s) ** 2).sum(1), 1e-30), 0, 1)
        r = s + t[:, None] * (e - s)
        d = ((P - r) ** 2).sum(1)
        best[d < dist], dist = r[d < dist], np.minimum(d, dist)
    best[inside] = q[inside]
    return best


class Surface:
    """Triangles with a fast "nearest point" and which side of the surface a point is on"""

    def __init__(self, T, spacing):
        self.T, self.spacing = T, spacing
        self.points, self.tri = sample(T, spacing)
        self.tree = cKDTree(self.points)
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        self.n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-30)

    def distance(self, P, k=6):
        """(distance, + in front / - behind) for every point"""
        _, i = self.tree.query(P, k=min(k, len(self.points)), workers=4)
        i = i.reshape(len(P), -1)
        t = self.tri[i]
        flat = np.repeat(P, i.shape[1], 0)
        away = (flat - closest_on(flat, self.T[t.ravel()])).reshape(len(P), -1, 3)
        d = np.linalg.norm(away, axis=2)
        best = d.min(1)
        tie = d < best[:, None] + 1e-6              # on an edge or corner: average the faces that meet there
        side = ((away * self.n[t]).sum(2) * tie).sum(1)
        return best, np.where(side >= 0, 1, -1)


def crossings(A, B, pairs):
    """Points where an edge of one triangle goes through the other"""
    out = []
    for X, Y, x, y in ((A, B, pairs[:, 0], pairs[:, 1]), (B, A, pairs[:, 1], pairs[:, 0])):
        a, e1, e2 = Y[y, 0], Y[y, 1] - Y[y, 0], Y[y, 2] - Y[y, 0]
        for k in range(3):
            o = X[x, k]
            d = X[x, (k + 1) % 3] - o
            p = np.cross(d, e2)
            det = (e1 * p).sum(1)
            det = np.where(abs(det) < 1e-18, np.nan, det)
            s = o - a
            u = (s * p).sum(1) / det
            q = np.cross(s, e1)
            v, t = (d * q).sum(1) / det, (e2 * q).sum(1) / det
            hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= 0) & (t <= 1)
            out.append(o[hit] + d[hit] * t[hit, None])
    return np.concatenate(out)


def meeting_points(A, B):
    """Every point where the triangles A cut through the triangles B"""
    if not len(A) or not len(B):
        return np.zeros((0, 3))
    low, high = B.min(1), B.max(1)
    pairs, tree = [], cKDTree((low + high) / 2)
    size = np.linalg.norm(high - low, axis=1) / 2
    big = np.quantile(size, .98)                    # the few large ones are tested against everything
    large = np.where(size > big)[0]
    reach = np.linalg.norm(np.ptp(A, axis=1), axis=1) / 2 + big
    for i, near in enumerate(tree.query_ball_point((A.min(1) + A.max(1)) / 2, reach)):
        k = np.unique(np.r_[near, large]).astype(int)
        k = k[(low[k] <= A[i].max(0)).all(1) & (high[k] >= A[i].min(0)).all(1)]
        pairs.append(np.stack([np.full(len(k), i), k], 1))
    return crossings(A, B, np.concatenate(pairs))


def poke(mine, other, X):
    """For each crossing X: how far the piece of `mine` on either side of `other` gets from it, and that point"""
    P = mine.points
    d, side = other.distance(P)
    P, d, side = P[d < REACH], d[d < REACH], side[d < REACH]
    far, tip = np.zeros((2, len(X))), np.repeat(X[None], 2, 0)
    for row, s in enumerate((1, -1)):
        Q, dq = P[side == s], d[side == s]
        if not len(Q):
            continue
        pairs = cKDTree(Q).query_pairs(1.6 * mine.spacing, output_type='ndarray')
        _, group = connected_components(coo_matrix((np.ones(len(pairs)), pairs.T), (len(Q), len(Q))), directed=False)
        order = np.argsort(dq, kind='stable')
        deepest = np.zeros(group.max() + 1, int)
        deepest[group[order]] = order                      # the last write wins: the furthest point of each piece
        near, i = cKDTree(Q).query(X)
        ok = near < 2.5 * mine.spacing
        i = deepest[group[i[ok]]]
        far[row, ok], tip[row, ok] = dq[i], Q[i]
    return far, tip


def area(T):
    return np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum() / 2


def close_faces(T, tree, reach):
    """Triangles of T that come within reach of the points in tree"""
    P, t = sample(T, .006)
    keep = np.zeros(len(T), bool)
    keep[t[tree.query(P, distance_upper_bound=reach + .006, workers=4)[0] < reach + .006]] = True
    return T[keep]


def removed(words):
    if len(words) == 1 and os.path.isfile(words[0]):
        return [line.split(':')[0].strip() for line in open(words[0]) if line.strip()]
    return words


def main(a):
    part = {k: v[f] for k, (v, f) in read_meshes(a.part).items()}
    whole = np.concatenate(list(part.values()))
    label = np.repeat(list(part), [len(t) for t in part.values()])
    skip = removed(a.remove)
    car = {k: v[f] for k, (v, f) in read_meshes(a.car).items()}
    lost = [s for s in skip if s not in car]
    if lost:
        print('WARNING no such mesh:', lost)
    car = {k: T for k, T in car.items() if k not in skip}
    low, high = whole.reshape(-1, 3).min(0) - NEAR, whole.reshape(-1, 3).max(0) + NEAR
    points, owner = sample(whole, .004)
    coarse = cKDTree(points)
    rows = []
    for name, T in car.items():
        T = T[(T.max(1) > low).all(1) & (T.min(1) < high).all(1)]
        if not len(T):
            continue
        T = close_faces(T, coarse, NEAR)
        if not len(T):
            continue
        mine = close_faces(whole, cKDTree(sample(T, .004)[0]), NEAR)
        if not len(mine):
            continue
        A, B = Surface(mine, COARSE), Surface(T, COARSE)
        d, _ = B.distance(A.points)
        e, _ = A.distance(B.points)
        i, j = d.argmin(), e.argmin()
        gap, at = (d[i], A.points[i]) if d[i] < e[j] else (e[j], B.points[j])
        X = meeting_points(mine[np.unique(A.tri[d < COARSE])], T[np.unique(B.tri[e < COARSE])])
        if len(X):
            pair = close_faces(mine, B.tree, REACH), close_faces(T, A.tree, REACH)
            step = max(FINE, (max(map(area, pair)) / 2.5e5) ** .5)
            A, B = (Surface(t, step) for t in pair)
            far, tip = map(np.concatenate, zip(poke(A, B, X), poke(B, A, X)))
            depth, k = far.min(0), far.min(0).argmax()
            rows.append((depth[k], 0, name, tip[far[:, k].argmin(), k], X[depth > .0002]))
            continue
        if gap < NEAR:
            rows.append((0, gap, name, at, None))
    rows.sort(key=lambda r: (-r[0], r[1]))
    print(f'{"neighbour mesh":32s} {"overlap":>8s} {"smallest":>9s}   where [x, y, z] m            part piece')
    for deep, gap, name, at, X in rows:
        piece = label[owner[coarse.query(at)[1]]]
        text = '-' if X is None else '>10 mm' if deep > REACH * .93 else f'{deep * 1000:.2f} mm'
        extra = ''
        if X is not None and len(X):
            extra = f'  crossing spans {(np.ptp(X, axis=0) * 1000).round().astype(int).tolist()} mm'
        print(f'{name:32s} {text:>8s} {gap * 1000:6.2f} mm   {str(at.round(3).tolist()):28s} {piece}{extra}')
    print(f'{len(car)} neighbour meshes checked; {sum(r[4] is not None for r in rows)} cross the part')
    if a.edges:
        lines = json.load(open(a.edges))
        print('shut lines, mm:            min  median     max   tightest at / widest at')
        for spec in a.edge or lines:
            name, _, texts = spec.partition(':')
            P = np.array(lines[name], float)
            T = [t for k, t in car.items() if not texts or any(x in k for x in texts.split(','))]
            if not T:
                print(f'  {spec}: no such neighbour mesh')
                continue
            T = np.concatenate(T)
            T = T[(T.max(1) > P.min(0) - .05).all(1) & (T.min(1) < P.max(0) + .05).all(1)]
            if not len(T):
                print(f'  {spec}: nothing within 50 mm')
                continue
            d = Surface(T, .003).distance(P, 12)[0] * 1000
            print(f'  {spec:22s} {d.min():6.2f} {np.median(d):7.2f} {d.max():7.2f}  ',
                  P[d.argmin()].round(3).tolist(), '/', P[d.argmax()].round(3).tolist())


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('part', help='glb or npz')
    ap.add_argument('car', help='glb or npz')
    ap.add_argument('--remove', nargs='+', default=[])
    ap.add_argument('--edges')
    ap.add_argument('--edge', nargs='+')
    main(ap.parse_args())
