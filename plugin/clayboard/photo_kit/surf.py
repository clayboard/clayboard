# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Body-panel surfaces from a few measured lines, rolled edges, UVs, mesh inserts, round bits.  Import it.

    sys.path.insert(0, KIT); from surf import *

    resample(P, h)  smooth(P, tol, h)      polylines at an even spacing, or a smooth curve through picks
    join(a, b)                             curves one after the other with a corner between, e.g. where a crease ends
    Panel(edges, flat, out, ...)           one smooth surface inside a closed loop of named edges
        guides=[(points, reach)]           lines or points the surface passes near; reach .006 tight .. .03 loose
        creases={'name': line}             lines the surface may BREAK across: both sides share the line, free angle
        radius={'edge': .003}              room left for a rolled edge
        centre=('edge',)                   edge on the plane x = 0; the surface meets its mirror image smoothly
    panel.add_to(M) .roll(M, edge, depth) .fold(M, edge, drop, back, depth) .lip(M, edge) .crease_angle(name)
    Mesh(): add  loft  fan  get(both=True)      save_parts(path, {name: (mesh, material, smooth angle)})
    hexmesh(M, outline, surface)  lathe(M, centre, axis, profile)

Metres, glTF Y-up, front +Z, left +X.  Build the left half and use get(both=True) or get(mirror=True).
A side with no guide between its edges comes out as a soap film: give each side of a crease at least one guide.
"""
import warnings

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sl
import shapely
from scipy.interpolate import splev, splprep
from scipy.spatial import cKDTree

from cdt import triangulate

MIRROR = np.array([-1.0, 1, 1])


# ---------------------------------------------------------------- curves

def unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-15)


def length(P):
    """Arc length at every point of a polyline"""
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]


def resample(P, h=None, n=None):
    """Polyline with even spacing h, or n points"""
    P = np.asarray(P, float)
    s = length(P)
    n = n or max(2, int(round(s[-1] / h)) + 1)
    return np.stack([np.interp(np.linspace(0, s[-1], n), s, c) for c in P.T], 1)


def smooth(P, tol=.001, h=.007, n=None):
    """Smooth curve through picks, off them by about tol.  Ends stay; an end at x = 0 crosses the centre square."""
    P = np.asarray(P, float)
    left, right = abs(P[0, 0]) < 1e-6, abs(P[-1, 0]) < 1e-6
    Q = np.concatenate([P[:0:-1] * MIRROR if left else P[:0], P, P[-2::-1] * MIRROR if right else P[:0]])
    first = len(P) - 1 if left else 0
    w = np.ones(len(Q))
    w[[first, first + len(P) - 1]] = 50
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')          # "s too small" on picks that are already smooth
        knots, u = splprep(Q.T, s=len(Q) * tol ** 2, k=min(3, len(Q) - 1), w=w)
    out = np.array(splev(np.linspace(u[first], u[first + len(P) - 1], 800), knots)).T
    out[0], out[-1] = P[0], P[-1]
    return resample(out, h, n)


def join(*curves):
    """One polyline from curves that follow each other; the joints stay as corners"""
    return np.concatenate([np.asarray(c, float)[:-1] for c in curves[:-1]] + [np.asarray(curves[-1], float)])


# ---------------------------------------------------------------- surface maths

def face_normals(V, F):
    return np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])


def vertex_normals(V, F):
    N, f = np.zeros_like(V), face_normals(V, F)
    for a in range(3):
        np.add.at(N, F[:, a], f)
    return unit(N)


def corner_cots(P):
    """Half cotangent at corner 2 of every (n,3,dim) triangle, for the three rotations of its corners"""
    out = []
    for a in range(3):
        u, v = P[:, a] - P[:, (a + 2) % 3], P[:, (a + 1) % 3] - P[:, (a + 2) % 3]
        dot = (u * v).sum(1)
        area2 = np.sqrt(np.maximum((u * u).sum(1) * (v * v).sum(1) - dot ** 2, 0)) + 1e-14
        out.append(np.clip(dot / area2, -3, 8) / 2)
    return out


def laplacian(V, F):
    n, W = len(V), corner_cots(V[F])
    I = np.concatenate([F[:, a] for a in range(3)] + [F[:, (a + 1) % 3] for a in range(3)])
    J = np.concatenate([F[:, (a + 1) % 3] for a in range(3)] + [F[:, a] for a in range(3)])
    S = sp.csr_matrix((np.concatenate(W + W), (I, J)), (n, n))
    area = np.zeros(n)
    for a in range(3):
        np.add.at(area, F[:, a], np.linalg.norm(face_normals(V, F), axis=1) / 6)
    return S - sp.diags(np.asarray(S.sum(1)).ravel()), np.maximum(area, 1e-9)


def crown(V, F, stiff, centre, h):
    """The panel's own curvature, carried on evenly up to its edges and creases.

    Plain least bending goes flat along every edge; aiming at this curvature keeps the crown there.
    """
    C, area = laplacian(V, F)
    loose = stiff > 0
    far = cKDTree(V[~loose]).query(V)[0] > 2.5 * h
    W = sp.diags(loose * 1.0) @ (C - sp.diags(C.diagonal())) @ sp.diags(loose * 1.0)
    spread = sp.diags(np.asarray(W.sum(1)).ravel()) - W
    trust = area * (loose & far)
    K = (sp.diags(trust + 1e-6 * area) + (2 * h) ** 2 * spread).tocsc()
    L = C @ V / area[:, None]
    L[centre, 0] = 0
    return sl.splu(K).solve(trust[:, None] * L) * loose[:, None]


def bend_least(V, F, fixed, stiff, pull, centre, rounds, curve=0):
    """Least-bending surface.  stiff = 0 at a vertex lets the surface break there; pull = (matrix, targets, weights);
    curve = curvature to aim at, from crown()."""
    free, (B, target, weight) = ~fixed, pull
    aim = np.zeros_like(V) + curve
    for _ in range(rounds):
        C, area = laplacian(V, F)
        N = V.copy()

        def solve(move, stiffness, axes):
            Q = C.T @ sp.diags(stiffness / area) @ C + B.T @ sp.diags(weight) @ B
            rhs = B.T @ (weight[:, None] * target) + C.T @ (stiffness[:, None] * aim)
            rhs = rhs[move][:, axes] - Q[move][:, ~move] @ V[~move][:, axes]
            K = Q[move][:, move].tocsc()
            K = K + sp.eye(K.shape[0]) * 1e-9 * abs(K.diagonal()).mean()
            N[np.ix_(move, axes)] = sl.splu(K).solve(rhs)

        if centre.any():
            solve(free, stiff, [1, 2])
            solve(free & ~centre, np.where(centre, 0, stiff), [0])
            N[centre, 0] = 0
        else:
            solve(free, stiff, [0, 1, 2])
        V = N
    return V


def edge_pairs(F):
    """Edges shared by exactly two faces: (vertices a b as walked in face 1, face 1, face 2, corner across in each)"""
    walk = np.concatenate([F[:, [k, (k + 1) % 3]] for k in range(3)])
    across, face = np.concatenate([F[:, (k + 2) % 3] for k in range(3)]), np.tile(np.arange(len(F)), 3)
    lo, hi = walk.min(1).astype(np.int64), walk.max(1).astype(np.int64)
    key = lo * (F.max() + 1) + hi
    order = np.argsort(key, kind='stable')
    first = np.r_[True, np.diff(key[order]) > 0]
    start = np.where(first)[0]
    two = start[np.diff(np.r_[start, len(key)]) == 2]
    i, j = order[two], order[two + 1]
    return walk[i], face[i], face[j], across[i], across[j]


def flip_edges(V, F, U, locked):
    """Swap diagonals until triangles are well shaped in 3D; `locked` edges stay."""
    F = F.copy()
    size = len(V)
    locked = np.sort(locked, 1) @ [size, 1]

    def angle(a, b, c):
        u, v = V[a] - V[c], V[b] - V[c]
        return np.arctan2(np.linalg.norm(np.cross(u, v), axis=1), (u * v).sum(1))

    def turn(a, b, c):
        p, q = U[b] - U[a], U[c] - U[a]
        return p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]

    for _ in range(8):
        walk, t0, t1, c, d = edge_pairs(F)
        a, b = walk.T
        bad = (angle(a, b, c) + angle(a, b, d) > np.pi + 1e-3) & (turn(a, d, c) > 1e-10) & (turn(d, b, c) > 1e-10)
        bad &= ~np.isin(np.sort(walk, 1) @ [size, 1], locked)
        used = set()
        for i in np.where(bad)[0].tolist():
            if t0[i] not in used and t1[i] not in used:
                F[t0[i]], F[t1[i]] = (a[i], d[i], c[i]), (d[i], b[i], c[i])
                used |= {t0[i], t1[i]}
        if not used:
            break
    return F


def unwrap(V, F, U, rounds=40):
    """UVs in metres with as little stretch as possible, starting from the flat layout U"""
    n, W = len(V), corner_cots(V[F])
    C, _ = laplacian(V, F)
    lu = sl.splu((-C + sp.eye(n) * 1e-9).tocsc())
    e1, e2 = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    x = unit(e1)
    y = np.cross(unit(np.cross(e1, e2)), x)
    q = np.zeros((len(F), 3, 2))
    q[:, 1, 0], q[:, 2, 0], q[:, 2, 1] = (e1 * x).sum(1), (e2 * x).sum(1), (e2 * y).sum(1)
    for _ in range(rounds):
        S, b = np.zeros((len(F), 2, 2)), np.zeros((n, 2))
        for a in range(3):
            j = (a + 1) % 3
            S += W[a][:, None, None] * (U[F[:, a]] - U[F[:, j]])[:, :, None] * (q[:, a] - q[:, j])[:, None, :]
        u, _, vt = np.linalg.svd(S)
        u[np.linalg.det(u @ vt) < 0, :, 1] *= -1
        R = u @ vt
        for a in range(3):
            j = (a + 1) % 3
            g = W[a][:, None] * np.einsum('nij,nj->ni', R, q[:, a] - q[:, j])
            np.add.at(b, F[:, a], g)
            np.add.at(b, F[:, j], -g)
        U = lu.solve(b)
    return U


def locate(U, F, points):
    """Sparse matrix: weights of the three corners of the triangle each 2D point falls in"""
    T = U[F]
    _, near = cKDTree(T.mean(1)).query(points, k=min(24, len(F)))
    rows, cols, vals = [], [], []
    for i, p in enumerate(points):
        a, b, c = T[near[i], 0], T[near[i], 1], T[near[i], 2]
        d = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        v = ((p[0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (p[1] - a[:, 1]) * (c[:, 0] - a[:, 0])) / d
        w = ((b[:, 0] - a[:, 0]) * (p[1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (p[0] - a[:, 0])) / d
        bary = np.stack([1 - v - w, v, w], 1)
        best = np.argmax(bary.min(1))
        if bary[best].min() < -.5:
            raise ValueError(f'guide point {i} lies outside the panel')
        rows += [i] * 3
        cols += F[near[i, best]].tolist()
        vals += bary[best].tolist()
    return sp.csr_matrix((vals, (rows, cols)), (len(points), len(U)))


# ---------------------------------------------------------------- panel

class Panel:
    """One smooth surface inside a closed loop of named edges.

    edges    [(name, polyline), ...] in order round the panel, each starting where the last one ended
    flat     function (n,3) -> (n,2) laying the panel out without folds, e.g. lambda P: P[:, [0, 1]]
    out      rough outward direction, sets which way the faces look
    h        triangle size;  the other arguments are explained at the top of this file
    creases  value may be a polyline or (polyline, (fade at start, fade at end)): the break dies out over
             that many metres.  An end on an edge or on another crease joins it; a loose end fades over 3 h.
    """

    def __init__(self, edges, flat, out, h=.010, guides=(), creases={}, radius={}, centre=()):
        self.h = h
        edges = [(k, np.asarray(P, float)) for k, P in edges]
        for (a, P), (b, Q) in zip(edges, edges[1:] + edges[:1]):
            if np.linalg.norm(P[-1] - Q[0]) > 2e-4:
                raise ValueError(f'edge "{a}" ends {np.linalg.norm(P[-1] - Q[0]) * 1000:.1f} mm from the start of "{b}"')
        loop, span = [], {}
        for name, P in edges:
            span[name] = (len(loop), len(loop) + len(P))
            loop += P[:-1].tolist()
        loop = np.array(loop)
        nb = self.nb = len(loop)
        D = flat(loop)
        area = (D[:, 0] * np.roll(D[:, 1], -1) - np.roll(D[:, 0], -1) * D[:, 1]).sum() / 2
        # face direction the layout would give, then mirror the layout if it looks inward
        lift = np.cross(loop, np.roll(loop, -1, 0)).sum(0) * np.sign(area)
        side = np.array([1.0 if lift @ np.asarray(out, float) > 0 else -1.0, 1.0])
        self.backwards = area * side[0] < 0
        order = np.arange(nb)[::-1] if self.backwards else np.arange(nb)
        self.span = span
        loop, layout = loop[order], lambda P: flat(np.atleast_2d(P)) * side
        corners = {int(self._slot(a)) for a, _ in span.values()}

        room = np.zeros(nb)
        for name, r in radius.items():
            i = self.edge(name)
            room[i] = np.maximum(room[i], r)
        self.room = room

        # creases: chains of vertices, ends tied to the loop or to an earlier crease
        points, chains, fade, self.creases, self.tied = [loop], [], {}, {}, {}
        for name, value in creases.items():
            line, fades = value if isinstance(value, tuple) else (value, None)
            line = np.asarray(line, float)
            known, ends = np.concatenate(points), [None, None]
            for e, end in enumerate((line[0], line[-1])):
                d = np.linalg.norm(known - end, axis=1)
                j = int(d.argmin())
                if d[j] < .75 * h:
                    ends[e] = j
            for j, end in zip(ends, (line[0], line[-1])):
                if j is not None and j < nb:
                    off = cKDTree(resample(np.r_[loop, loop[:1]], .0005)).query(end)[0]
                    if off > .0008:
                        raise ValueError(f'crease "{name}" ends {off * 1000:.1f} mm off the panel edge.  The edge needs a '
                                         'corner there: join(smooth(up to the crease), smooth(from the crease on))')
            keep = line
            for e, j in enumerate(ends):
                path = keep if e == 0 else keep[::-1]
                if j is not None and j < nb:
                    s = length(path)
                    if j not in corners:
                        loop[j] = path[0]
                    self.tied[j] = np.array([np.interp(room[j], s, c) for c in path.T]) if room[j] else loop[j].copy()
                cut = (room[j] if j is not None and j < nb else 0) + (.6 * h if j is not None else 0)
                s = length(path)
                path = np.r_[[[np.interp(cut, s, c) for c in path.T]], path[s > cut + 1e-9]]
                keep = path if e == 0 else path[::-1]
            keep = resample(keep, h)
            first = sum(map(len, points))
            points.append(keep)
            chain = list(range(first, first + len(keep)))
            chain = ([ends[0]] if ends[0] is not None else []) + chain + ([ends[1]] if ends[1] is not None else [])
            chains.append(chain)
            self.creases[name] = np.array(chain)
            fade[name] = fades or tuple(0 if j is not None else 3 * h for j in ends)
        locked = np.array([[i, (i + 1) % nb] for i in range(nb)]
                          + [[a, b] for c in chains for a, b in zip(c, c[1:])])

        guides = [(np.atleast_2d(np.asarray(P, float)), reach) for P, reach in guides]
        self._warn_if_close(guides, loop, self.creases, np.concatenate(points))
        guide_points = np.concatenate([P for P, _ in guides]) if guides else np.zeros((0, 3))
        weight = np.concatenate([np.full(len(P), h * h / reach ** 4) for P, reach in guides]) if guides else np.zeros(0)

        known = np.concatenate(points)
        flat_known, flat_guides = layout(known), layout(guide_points) if guides else np.zeros((0, 2))
        for final in (False, True):          # the second time the triangles are laid out in the unwrapped panel
            outline = shapely.Polygon(flat_known[:nb])
            if not outline.is_valid:
                if final:
                    break
                raise ValueError('the flat layout folds over itself: ' + shapely.is_valid_reason(outline))
            V, F, U = self._triangulate(flat_known, known, locked, h)
            n = len(V)
            B = locate(U, F, flat_guides) if guides else sp.csr_matrix((0, n))
            fixed, stiff, mid = np.zeros(n, bool), np.ones(n), np.zeros(n, bool)
            fixed[:len(known)] = True
            stiff[:nb] = 0
            for name in centre:
                i = self.edge(name)
                mid[i] = True
                fixed[i[1:-1]], stiff[i[1:-1]] = False, 1
            for name, chain in self.creases.items():
                stiff[chain] = 0
                s = length(V[chain])
                for s, f in ((s, fade[name][0]), (s[-1] - s, fade[name][1])):
                    if f:
                        t = np.clip(1 - s / f, 0, 1)
                        stiff[chain] = np.maximum(stiff[chain], t * t * (3 - 2 * t))
                stiff[chain[chain < nb]] = 0
            pull = (B, guide_points, weight)
            V = bend_least(V, F, fixed, stiff, pull, mid, 3)
            for turn in range(11 if final and guides else 3):
                if turn == 3:
                    plain = V.copy(), F.copy()
                F = flip_edges(V, F, U, locked)
                c, _ = self._outward(V, F, mid)
                inset = loop - c * room[:, None]
                for j, P in self.tied.items():
                    inset[j] = P
                move = fixed[:nb]
                V[:nb][move] = inset[move]
                V = bend_least(V, F, fixed, stiff, pull, mid, 2, crown(V, F, stiff, mid, h) if turn > 2 else 0)
            if final and guides:
                off = np.linalg.norm(V - plain[0], axis=1).max()
                if off > .1 * np.linalg.norm(np.ptp(loop, axis=0)):
                    print(f'WARNING the crown ran away ({off * 1000:.0f} mm); kept the plain surface.  Add guides.')
                    V, F = plain
            self.V, self.F, self.stiff = V, F, stiff
            self.UV = unwrap(V, F, U)
            if not final:
                flat_known, flat_guides = self.UV[:len(known)], B @ self.UV
        self.c, self.N = self._outward(self.V, self.F, mid)

    def _slot(self, i):
        i = np.asarray(i) % self.nb
        return self.nb - 1 - i if self.backwards else i

    @staticmethod
    def _warn_if_close(guides, loop, creases, points):
        lines = [('edge', loop)] + [(f'crease {k}', points[c]) for k, c in creases.items()]
        for i, (P, _) in enumerate(guides):
            for name, Q in lines:
                d = cKDTree(resample(Q, .003)).query(P)[0]
                if (d < .024).mean() > .4:
                    print(f'WARNING guide {i} runs {np.median(d) * 1000:.0f} mm from {name}: under 25 mm makes a ridge')
            lines.append((f'guide {i}', P if len(P) > 1 else np.repeat(P, 2, 0)))

    @staticmethod
    def _triangulate(flat, known, locked, h):
        """Triangles in the flat layout, and a soap-film start in 3D"""
        U, F = triangulate(flat, locked, h)
        a, b = U[F[:, 1]] - U[F[:, 0]], U[F[:, 2]] - U[F[:, 0]]
        F = np.where((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] < 0)[:, None], F[:, ::-1], F)
        C, _ = laplacian(np.c_[U, np.zeros(len(U))], F)
        V, new = np.zeros((len(U), 3)), np.arange(len(U)) >= len(known)
        V[:len(known)] = known
        V[new] = sl.spsolve(C[new][:, new].tocsc(), -(C[new][:, ~new] @ V[~new]))
        return V, F, U

    def _outward(self, V, F, mid):
        """At every loop vertex: direction out of the panel within the surface, and the surface normal"""
        nb, P = self.nb, V[:self.nb]
        N, t = vertex_normals(V, F)[:nb], unit(np.roll(P, -1, 0) - P)
        c = unit(unit(np.cross(t, N)) + unit(np.cross(np.roll(t, 1, 0), N)))
        for j in np.where(mid[:nb])[0]:
            for o in ((j - 1) % nb, (j + 1) % nb):
                if not mid[o]:                       # end of a centre edge: leave along the centre plane
                    N[j] = unit(N[j] * [0, 1, 1])
                    q = np.cross(P[o] - P[j], N[j]) * [0, 1, 1]
                    c[j] = unit(q) * np.sign(q @ c[j])
        return c, N

    def edge(self, name):
        """Vertex numbers of a named edge, anticlockwise seen from outside"""
        a, b = self.span[name]
        i = self._slot(np.arange(a, b))
        return i[::-1] if self.backwards else i

    def crease_edges(self):
        """Vertex pairs along every crease, where it is still sharp"""
        pairs = [np.stack([c[:-1], c[1:]], 1) for c in self.creases.values()]
        pairs = [p[self.stiff[p].sum(1) < 1] for p in pairs]
        return np.concatenate(pairs) if pairs else np.zeros((0, 2), int)

    def crease_angle(self, name):
        """Degrees the surface turns across a crease, one value per edge of the line"""
        return line_angle(self.V, self.F, self.creases[name])

    def add_to(self, M):
        M.add(self.V, self.F, self.UV, self.crease_edges())

    def _loft(self, M, i, rows):
        M.loft(rows, sharp_columns=[k for k, j in enumerate(i) if j in self.tied])
        return rows

    def roll(self, M, name, depth, radius=None, direction=None, steps=4):
        """Rounded edge that turns in and runs `depth` deep; direction None = straight into the panel."""
        i = self.edge(name)
        r = self.room[i] if radius is None else radius
        inward = -self.N[i] if direction is None else direction
        return self._loft(M, i, rolled(self.V[i], self.c[i], inward, r, depth, steps))

    def fold(self, M, name, drop, back, depth, direction=None, radius2=.0025, steps=4):
        """Rounded edge, a face `drop` high, then a second bend running `depth` in direction `back` (a blade lip)."""
        i = self.edge(name)
        c, r = self.c[i], self.room[i][:, None]
        down = unit(np.broadcast_to(-self.N[i] if direction is None else np.asarray(direction, float), c.shape))
        back = unit(np.broadcast_to(np.asarray(back, float), c.shape))
        rows = rolled(self.V[i], c, down, self.room[i], self.room[i], steps)[:-1]
        turn = self.V[i] + c * r + down * drop
        rows += bend(turn - down * radius2, turn, turn + back * radius2, steps) + [turn + back * depth]
        return self._loft(M, i, rows)

    def lip(self, M, name, width=.0075, step=.005):
        """Small step down behind an edge, for the neighbouring piece to sit on"""
        i = self.edge(name)
        P, c, N, r = self.V[i], self.c[i], self.N[i], self.room[i][:, None]
        low = P + c * r - N * step
        rows = [P, P + c * r * .7 - N * r * .3, P + c * r - N * r, low, P + c * width - N * step,
                P + c * width - N * (step + .0016)]
        return self._loft(M, i, rows)


def line_angle(V, F, chain):
    """Degrees between the faces on the two sides of each edge of a vertex chain"""
    walk, t0, t1, _, _ = edge_pairs(F)
    row = {tuple(e): i for i, e in enumerate(np.sort(walk, 1).tolist())}
    i = [row[tuple(sorted(e))] for e in zip(chain[:-1].tolist(), chain[1:].tolist())]
    N = unit(face_normals(V, F))
    return np.degrees(np.arccos(np.clip((N[t0[i]] * N[t1[i]]).sum(1), -1, 1)))


def bend(A, B, C, steps):
    """Rows of a round bend from A to C with its corner at B"""
    return [(1 - t) ** 2 * A + 2 * t * (1 - t) * B + t * t * C for t in np.linspace(0, 1, steps + 1)]


def rolled(P, c, d, r, depth, steps=4):
    """Rows of a rounded edge: from P outward along c, turning to direction d, radius r, total depth"""
    P = np.asarray(P, float)
    d = unit(np.broadcast_to(np.asarray(d, float), P.shape))
    r = np.broadcast_to(np.asarray(r, float), (len(P),))[:, None]
    depth = np.broadcast_to(np.asarray(depth, float), (len(P),))[:, None]
    corner = P + c * r
    return bend(P, corner, corner + d * r, steps) + [corner + d * np.maximum(depth, r + .0005)]


# ---------------------------------------------------------------- mesh

class Mesh:
    """Pieces with UVs in metres, packed side by side and welded on get()"""

    def __init__(self):
        self.v, self.f, self.uv, self.sharp, self.n = [], [], [], [], 0

    def add(self, V, F, UV, sharp=()):
        F = np.asarray(F)
        self.v.append(np.asarray(V, float))
        self.f.append(F + self.n)
        self.uv.append(np.asarray(UV)[F])
        self.sharp.append(np.asarray(sharp, int).reshape(-1, 2) + self.n)
        self.n += len(V)

    def loft(self, rows, flip=False, closed=False, sharp_columns=()):
        """Skin over rows of equal length.  Faces look out when rows run anticlockwise and step away."""
        R = np.array(rows, float)
        if closed:
            R = np.concatenate([R, R[:, :1]], 1)
        m, n = R.shape[:2]
        u = np.r_[0, np.cumsum(np.linalg.norm(np.diff(R, axis=1), axis=2).mean(0))]
        v = np.r_[0, np.cumsum(np.linalg.norm(np.diff(R, axis=0), axis=2).mean(1))]
        a = (np.arange(n - 1) + np.arange(m - 1)[:, None] * n).ravel()
        F = np.concatenate([np.stack([a + 1, a, a + n], 1), np.stack([a + 1, a + n, a + n + 1], 1)])
        columns = [[k + i * n, k + i * n + n] for k in sharp_columns for i in range(m - 1)]
        self.add(R.reshape(-1, 3), F[:, ::-1] if flip else F, np.stack(np.meshgrid(u, v), -1).reshape(-1, 2), columns)

    def fan(self, loop, out):
        """Flat cap over a closed loop, looking towards `out`"""
        L = np.asarray(loop, float)
        axes = np.linalg.svd(L - L.mean(0))[2][:2]
        U = (L - L.mean(0)) @ axes.T
        k = np.arange(len(U))
        F = triangulate(U, np.stack([k, np.roll(k, -1)], 1))[1]
        self.add(L, F[:, ::-1] if face_normals(L, F).sum(0) @ np.asarray(out, float) < 0 else F, U)

    def packed_uv(self, width=1.5, gap=.008):
        out, x, y, high = [], gap, gap, 0
        for uv in self.uv:
            u = uv.copy()
            a, b = u[:, 1] - u[:, 0], u[:, 2] - u[:, 0]
            if (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() < 0:
                u[..., 0] *= -1
            low, size = u.reshape(-1, 2).min(0), np.ptp(u.reshape(-1, 2), axis=0)
            if x + size[0] > width and x > gap:
                x, y, high = gap, y + high + gap, 0
            out.append(u - low + [x, y])
            x, high = x + size[0] + gap, max(high, size[1])
        return np.concatenate(out)

    def get(self, mirror=False, both=False):
        """dict(v, f, u = UV per face corner, s = sharp edges); mirror = right side only, both = the two together"""
        V, F, U, S = np.concatenate(self.v), np.concatenate(self.f), self.packed_uv(), np.concatenate(self.sharp)
        if mirror or both:
            V2, F2, U2 = V * MIRROR, F[:, ::-1], U[:, ::-1] * [-1, 1]
            if mirror:
                V, F, U = V2, F2, U2
            else:
                F, S = np.concatenate([F, F2 + len(V)]), np.concatenate([S, S + len(V)])
                V, U = np.concatenate([V, V2]), np.concatenate([U, U2])
        _, first, back = np.unique(np.round(V / 2e-5).astype(np.int64), axis=0, return_index=True, return_inverse=True)
        back = back.ravel()
        V, F, S = V[first], back[F], back[S]
        ok = np.linalg.norm(face_normals(V, F), axis=1) / 2 > 2e-9
        return dict(v=V, f=F[ok], u=U[ok], s=np.unique(np.sort(S[S[:, 0] != S[:, 1]], 1), axis=0))


def save_parts(path, parts):
    """npz for render.py, overlay.py, gap.py and assemble.py.  parts = {name: (Mesh or get() dict, material, angle)}

    angle (optional, default 40): edges bending more than this many degrees are drawn sharp.  Creases always are.
    """
    out, total = {}, 0
    for name, (m, material, *angle) in parts.items():
        m = m.get() if isinstance(m, Mesh) else m
        out.update({f'{name}|v': m['v'].astype(np.float32), f'{name}|f': m['f'].astype(np.int32),
                    f'{name}|u': m['u'].astype(np.float32), f'{name}|s': m['s'].astype(np.int32),
                    f'{name}|m': material, f'{name}|a': angle[0] if angle else 40})
        total += len(m['f'])
        print(f'{name:28s} {len(m["f"]):7d} tris', m['v'].min(0).round(3), m['v'].max(0).round(3))
    np.savez(path, **out)
    print('total', total, 'triangles ->', path)


# ---------------------------------------------------------------- inserts and round bits

def hexmesh(M, outline, surface, pitch=(.049, .0166), flats=(.023, .010), wire=.0021, depth=.005, origin=(0, 0),
            frame=.0035, hole=None):
    """Hexagon grille inside a shapely polygon.  surface(points2d, depth) -> 3D; wire = bar width.

    pitch = repeat (across, up); flats = length of the flat sides in alternate columns.  Returns the hole count.
    """
    lean, up = (pitch[0] - sum(flats)) / 2, pitch[1]
    x0, y0, x1, y1 = outline.bounds
    inner = outline.buffer(-frame)
    if hole is not None:
        inner = inner.difference(hole.buffer(frame))
    holes = []
    for i in range(int((x0 - origin[0]) / pitch[0]) - 1, int((x1 - origin[0]) / pitch[0]) + 2):
        for odd in (0, 1):
            w, cx = flats[odd] / 2, origin[0] + (i + odd / 2) * pitch[0]
            for j in range(int((y0 - origin[1]) / up) - 2, int((y1 - origin[1]) / up) + 2):
                cy = origin[1] + (j + odd / 2) * up
                cell = shapely.Polygon([(cx - w, cy - up / 2), (cx + w, cy - up / 2), (cx + w + lean, cy),
                                        (cx + w, cy + up / 2), (cx - w, cy + up / 2), (cx - w - lean, cy)])
                cell = cell.buffer(-wire / 2, join_style='mitre').intersection(inner)
                for q in getattr(cell, 'geoms', [cell]):
                    if q.geom_type == 'Polygon' and q.area > 1.2e-5 and q.buffer(-.0008).area > 0:
                        holes.append(shapely.orient_polygons(q.simplify(.0004)))
    ring = np.array(shapely.orient_polygons(outline.simplify(.0003)).exterior.coords)
    loops = [resample(ring, .02)[:-1] if len(ring) < 13 else ring[:-1]]
    loops += [np.array(q.exterior.coords)[:-1] for q in holes]
    if hole is not None:
        loops.append(resample(np.array(shapely.orient_polygons(hole).exterior.coords), .005)[:-1])
    segments, start = [], 0
    for loop in loops:
        k = np.arange(len(loop))
        segments.append(np.stack([start + k, start + (k + 1) % len(loop)], 1))
        start += len(loop)
    inside = [list(q.representative_point().coords[0]) for q in holes + ([hole] if hole is not None else [])]
    v, f = triangulate(np.concatenate(loops), np.concatenate(segments), holes=inside)
    a, b = v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]
    M.add(surface(v, 0), np.where((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] < 0)[:, None], f[:, ::-1], f), v)
    for loop in loops[1:]:
        closed = np.r_[loop, loop[:1]]
        M.loft([surface(closed, 0), surface(closed, depth)], flip=True)      # the wall looks into the hole
    return len(holes)


def lathe(M, centre, axis, profile, segments=24):
    """Round part.  profile = [(radius, height along axis)...] from the back outside edge to the front middle.

    Walk it with the solid on your left hand side of the drawing: up the outside, then inwards over the front.
    The front is closed with a flat cap; the back stays open (it sits on something).
    """
    centre, axis = np.asarray(centre, float), unit(axis)
    side = unit(np.cross(axis, [0, 1, 0] if abs(axis[1]) < .9 else [1, 0, 0]))
    t = np.linspace(0, 2 * np.pi, segments + 1)
    ring = np.cos(t)[:, None] * side + np.sin(t)[:, None] * np.cross(axis, side)
    rows = [centre + ring * r + axis * z for r, z in profile]
    M.loft(rows, flip=True)
    M.fan(rows[-1][:-1], axis)
