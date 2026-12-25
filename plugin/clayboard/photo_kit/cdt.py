# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Triangles inside an outline that keep given lines as edges (constrained Delaunay), with even points in between.

    triangulate(points, segments, spacing=None, holes=())  ->  all points, triangles (anticlockwise)

points come back first and in the same order; new inner points follow when spacing is given.  Numpy and scipy only.
"""
from collections import defaultdict

import numpy as np
from scipy.spatial import Delaunay, cKDTree


def _side(p, q, r):
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _inner_points(P, S, h):
    """Points of a triangle grid, spacing h, inside the closed lines S and clear of every line"""
    lo, hi = P.min(0), P.max(0)
    rows = np.arange(lo[1], hi[1] + h, h * np.sqrt(3) / 2)
    G = np.concatenate([np.c_[np.arange(lo[0] + (k % 2) * h / 2, hi[0] + h, h), np.full(len(np.arange(
        lo[0] + (k % 2) * h / 2, hi[0] + h, h)), y)] for k, y in enumerate(rows)])
    dense = np.concatenate([P[a] + np.linspace(0, 1, max(2, int(np.linalg.norm(P[b] - P[a]) / h * 6) + 1))[:, None]
                            * (P[b] - P[a]) for a, b in S])
    return G[cKDTree(dense).query(G)[0] > .62 * h]


def _recover(P, F, S):
    """Flip edges until every line in S is an edge of the triangles"""
    T = {i: tuple(int(v) for v in f) for i, f in enumerate(F)}
    at = defaultdict(set)
    for i, f in T.items():
        for v in f:
            at[v].add(i)

    def shared(a, b):
        return at[a] & at[b]

    for a, b in S:
        a, b = int(a), int(b)
        if shared(a, b):
            continue
        cross = []
        for f in T.values():
            for u, v in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                if u < v and not {u, v} & {a, b} and _side(P[a], P[b], P[u]) * _side(P[a], P[b], P[v]) < 0 \
                        and _side(P[u], P[v], P[a]) * _side(P[u], P[v], P[b]) < 0:
                    cross.append((u, v))
        todo, turns = list(dict.fromkeys(cross)), 0
        while todo:
            turns += 1
            if turns > 200 + 50 * len(P):
                raise ValueError(f'line {a}-{b} cannot be kept: does it cross another line?')
            u, v = todo.pop(0)
            i, j = shared(u, v)
            p, q = (set(T[i]) - {u, v}).pop(), (set(T[j]) - {u, v}).pop()
            if _side(P[p], P[q], P[u]) * _side(P[p], P[q], P[v]) >= 0:      # not convex yet: try again later
                todo.append((u, v))
                continue
            for k in (i, j):
                for w in T[k]:
                    at[w].discard(k)
            T[i], T[j] = (p, q, u), (q, p, v)
            for k in (i, j):
                for w in T[k]:
                    at[w].add(k)
            if not {p, q} & {a, b} and _side(P[a], P[b], P[p]) * _side(P[a], P[b], P[q]) < 0:
                todo.append((min(p, q), max(p, q)))
    return np.array(list(T.values()))


def _keep(P, F, S, holes):
    """Without the triangles outside the closed lines and those in a hole (reached without crossing a line)"""
    wall, sides = {tuple(sorted((int(a), int(b)))) for a, b in S}, defaultdict(list)
    for i, f in enumerate(F):
        for u, v in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            sides[tuple(sorted((int(u), int(v))))].append(i)
    start = [t[0] for e, t in sides.items() if len(t) == 1 and e not in wall]
    for h in holes:
        s = np.array([[_side(P[f[k]], P[f[(k + 1) % 3]], h) for k in range(3)] for f in F])
        start += list(np.where((s >= 0).all(1) | (s <= 0).all(1))[0])
    near = defaultdict(list)
    for e, t in sides.items():
        if e not in wall and len(t) == 2:
            near[t[0]].append(t[1])
            near[t[1]].append(t[0])
    gone = set(start)
    while start:
        for k in near[start.pop()]:
            if k not in gone:
                gone.add(k)
                start.append(k)
    return F[[i for i in range(len(F)) if i not in gone]]


def triangulate(points, segments, spacing=None, holes=()):
    P, S = np.asarray(points, float), np.asarray(segments, int)
    if spacing:
        extra = _inner_points(P, S, spacing)
        P = np.concatenate([P, extra])
    middle = P.mean(0)
    F = _recover(P, Delaunay(P - middle).simplices, S)
    F = _keep(P, F, S, holes)
    turned = np.array([_side(P[a], P[b], P[c]) < 0 for a, b, c in F], bool)
    F[turned] = F[turned][:, ::-1]
    if spacing:                                                  # grid points outside the outline belong to no triangle
        used = np.zeros(len(P), bool)
        used[:len(points)] = True
        used[F] = True
        new = np.cumsum(used) - 1
        P, F = P[used], new[F]
    return P, F
