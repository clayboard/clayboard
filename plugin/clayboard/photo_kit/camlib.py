# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Photo cameras: project, shoot rays, hit a known mesh, solve one camera from known points.

    python camlib.py solve job.json -o cams.json [--free-centre]
    python camlib.py cast cams.json ref7 work/neighbours.npz 697,1001 934,997      pixels -> 3D points

job.json (bundle.py reads the same file):
    {"points": {"lamp-out": [0.875, 0.688, 1.926], ...},              known points, metres
     "views":  {"ref7": {"photo": "refs/ref7.jpg",                    or "size": [2000, 2000]
                         "picks": {"lamp-out": [797, 1097],           pixel in the full photo
                                   "-lamp-out": [505, 68]}}}}         "-" = the mirrored point (x -> -x)
A view may carry "start": {"from": [x,y,z], "to": [x,y,z], "f": 4000}; without it 48 starts are tried.
Use 8+ points spread over depth, not all on one face.  Good = 2-5 mm.  --free-centre is for cropped photos.

Camera = {R, pos, f, cx, cy, W, H}: R rows are image right, image down, forward.
Metres, glTF Y-up, front +Z, left +X.
"""
import argparse
import json
import os

import numpy as np
from scipy.optimize import least_squares

from glb2npz import read_meshes

MIRROR = np.array([-1.0, 1, 1])


def triangles(meshes):
    """Triangle corners (n,3,3) and the mesh name of each triangle."""
    corners = np.concatenate([v[f] for v, f in meshes.values()])
    return corners, np.repeat(list(meshes), [len(f) for _, f in meshes.values()])


def camera_space(C, P):
    return (np.atleast_2d(P) - np.array(C['pos'])) @ np.array(C['R']).T


def project(C, P):
    """3D points -> pixels"""
    q = camera_space(C, P)
    return np.stack([C['f'] * q[:, 0] / q[:, 2] + C['cx'], C['f'] * q[:, 1] / q[:, 2] + C['cy']], 1)


def ray(C, uv):
    """pixel -> (origin, unit direction)"""
    d = np.array([(uv[0] - C['cx']) / C['f'], (uv[1] - C['cy']) / C['f'], 1.0]) @ np.array(C['R'])
    return np.array(C['pos']), d / np.linalg.norm(d)


def cast(T, origin, direction):
    """First hit on triangles T (n,3,3): (point, triangle index) or (None, -1)"""
    a, e1, e2 = T[:, 0], T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    p = np.cross(direction, e2)
    det = (e1 * p).sum(1)
    det = np.where(abs(det) < 1e-14, 1e-14, det)
    s = origin - a
    u = (s * p).sum(1) / det
    q = np.cross(s, e1)
    v = (q @ direction) / det
    t = (e2 * q).sum(1) / det
    hit = np.where((u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t > 1e-6))[0]
    if not len(hit):
        return None, -1
    i = hit[np.argmin(t[hit])]
    return origin + direction * t[i], int(i)


def meet(rays):
    """Point closest to several (origin, direction) rays, and its mean distance to them in metres."""
    A = [np.eye(3) - np.outer(d, d) for _, d in rays]
    P = np.linalg.solve(sum(A) + 1e-9 * np.eye(3), sum(a @ o for a, (o, _) in zip(A, rays)))
    return P, float(np.mean([np.linalg.norm(a @ (P - o)) for a, (o, _) in zip(A, rays)]))


def rotation(r):
    t = np.linalg.norm(r)
    if t < 1e-12:
        return np.eye(3)
    x, y, z = np.asarray(r) / t
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * K @ K


def look_at(pos, to, f, W, H, up=(0, 1, 0)):
    """Camera at `pos` looking at `to`"""
    fwd = np.array(to, float) - pos
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, up)
    right /= np.linalg.norm(right)
    return dict(R=np.array([right, np.cross(fwd, right), fwd]).tolist(), pos=list(map(float, pos)),
                f=float(f), cx=W / 2, cy=H / 2, W=W, H=H)


def fill(P, W, H, batch=4_000_000):
    """Pixels whose centre lies in each 2D triangle P (n,3,2): yields (triangle, x, y, corner weights) in batches"""
    low = np.clip(np.ceil(P.min(1) - .5), 0, [W, H]).astype(int)
    high = np.clip(np.floor(P.max(1) - .5) + 1, 0, [W, H]).astype(int)
    w, h = np.maximum(high - low, 0).T
    use = np.where(w * h > 0)[0]
    total = np.cumsum((w * h)[use])
    for part in np.split(use, np.searchsorted(total, np.arange(batch, total[-1] if len(total) else 0, batch))):
        if not len(part):
            continue
        size = (w * h)[part]
        t = np.repeat(part, size)
        k = np.arange(len(t)) - np.repeat(np.cumsum(size) - size, size)
        x, y = low[t, 0] + k % w[t], low[t, 1] + k // w[t]
        a, b, c = P[t, 0], P[t, 1], P[t, 2]
        d = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        d = np.where(d == 0, 1e-30, d)
        px, py = x + .5 - a[:, 0], y + .5 - a[:, 1]
        v = (px * (c[:, 1] - a[:, 1]) - py * (c[:, 0] - a[:, 0])) / d
        u = ((b[:, 0] - a[:, 0]) * py - (b[:, 1] - a[:, 1]) * px) / d
        ok = (v >= 0) & (u >= 0) & (u + v <= 1)
        yield t[ok], x[ok], y[ok], np.stack([1 - u - v, v, u], 1)[ok]


def nearest_face(P, depth, W, H):
    """z-buffer: (triangle seen in each pixel or -1, its depth) for 2D triangles P with corner depths"""
    best, face = np.full(W * H, np.inf), np.full(W * H, -1)
    for t, x, y, w in fill(P, W, H):
        z, at = (w * depth[t]).sum(1), y * W + x
        order = np.argsort(-z, kind='stable')
        t, z, at = t[order], z[order], at[order]
        last = np.full(W * H, -1)
        last[at] = np.arange(len(at))
        k = last[last >= 0]
        k = k[z[k] < best[at[k]]]
        best[at[k]], face[at[k]] = z[k], t[k]
    return face.reshape(H, W), best.reshape(H, W)


def view_size(view):
    if 'size' in view:
        return view['size']
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    return Image.open(view['photo']).size


def start_camera(view):
    """Camera from a view's "start" entry (look-at or full camera), or None."""
    s = view.get('start')
    if not s:
        return None
    W, H = view_size(view)
    return s if 'R' in s else look_at(s['from'], s['to'], s.get('f', 1.5 * max(W, H)), W, H, s.get('up', (0, 1, 0)))


def point(points, name):
    """Point by pick name; a leading "-" mirrors it."""
    return np.array(points[name[1:]]) * MIRROR if name[0] == '-' else np.array(points[name])


def moved(C, x, free_centre=False):
    """Camera C changed by x = (rotation 3, position 3, log f, centre 2)"""
    D = dict(C, R=(rotation(x[:3]) @ np.array(C['R'])).tolist(), pos=(np.array(C['pos']) + x[3:6]).tolist(),
             f=float(C['f'] * np.exp(x[6])))
    if free_centre:
        D.update(cx=float(C['cx'] + 100 * x[7]), cy=float(C['cy'] + 100 * x[8]))
    return D


def solve(C, P, uv, free_centre=False, tries=2000):
    """Best camera near C for 3D points P seen at pixels uv.  Returns (camera, pixel errors, cost)."""
    P, uv = np.array(P, float), np.array(uv, float)

    def error(x):
        D = moved(C, x, free_centre)
        depth = camera_space(D, P)[:, 2]
        if (depth < 0.05).any():
            return np.full(2 * len(P) + 2, 1e4)
        return np.append((project(D, P) - uv).ravel(), 2 * x[7:9] if free_centre else [0, 0])

    n = 9 if free_centre else 7
    s = least_squares(error, np.zeros(n), loss='soft_l1', f_scale=4, max_nfev=tries,
                      x_scale=[.01, .01, .01, .1, .1, .1, .05, .3, .3][:n])
    D = moved(C, s.x, free_centre)
    return D, project(D, P) - uv, s.cost


def solve_any(W, H, P, uv, free_centre=False):
    """Solve without a start: try directions all round, keep the best."""
    P, uv = np.array(P, float), np.array(uv, float)
    mid, best = P.mean(0), None
    spread = np.linalg.norm(P - mid, axis=1).mean() / max(np.linalg.norm(uv - uv.mean(0), axis=1).mean(), 1)
    for f in (1.2 * max(W, H), 2.5 * max(W, H)):
        for lift in (5, 30):
            for turn in range(0, 360, 30):
                a, b = np.radians(turn), np.radians(lift)
                away = np.array([np.sin(a) * np.cos(b), np.sin(b), np.cos(a) * np.cos(b)])
                got = solve(look_at(mid + away * f * spread, mid, f, W, H), P, uv, tries=40)
                if best is None or got[2] < best[2]:
                    best = got
    return solve(best[0], P, uv, free_centre)


def report(name, C, P, names, err):
    """Per-point error in pixels and in millimetres at that point's distance."""
    mm = np.linalg.norm(err, axis=1) * camera_space(C, P)[:, 2] / C['f'] * 1000
    print(f'== {name}: at {np.round(C["pos"], 3)}  f {C["f"]:.0f}  centre {C["cx"]:.0f} {C["cy"]:.0f}'
          f'  error median {np.median(mm):.1f} mm, worst {mm.max():.1f} mm, rms {np.sqrt((err**2).sum(1).mean()):.1f} px')
    for n, e, m in zip(names, err, mm):
        print(f'   {n:14s} {e[0]:7.1f} {e[1]:7.1f} px {m:6.1f} mm', '  <-- check this pick' if m > 10 else '')


def solve_view(name, view, points, free_centre=False):
    names = [n for n in view['picks'] if n.lstrip('-') in points]
    if len(names) < 4:
        raise SystemExit(f'{name}: only {len(names)} known points, need 4 (8+ is better)')
    P, uv = np.array([point(points, n) for n in names]), [view['picks'][n] for n in names]
    C = start_camera(view)
    C, err, _ = solve(C, P, uv, free_centre) if C else solve_any(*view_size(view), P, uv, free_centre)
    report(name, C, P, names, err)
    return C


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='what', required=True)
    s = sub.add_parser('solve')
    s.add_argument('job')
    s.add_argument('-o', '--out', default='cams.json', help='views already in this file are kept')
    s.add_argument('--free-centre', action='store_true')
    s = sub.add_parser('cast')
    s.add_argument('cams')
    s.add_argument('view')
    s.add_argument('mesh', help='npz from glb2npz.py')
    s.add_argument('pixel', nargs='+', help='x,y')
    a = ap.parse_args()
    if a.what == 'solve':
        job = json.load(open(a.job))
        cams = json.load(open(a.out)) if os.path.exists(a.out) else {}
        for name, view in job['views'].items():
            cams[name] = solve_view(name, view, job['points'], a.free_centre)
        json.dump(cams, open(a.out, 'w'), indent=1)
        print('wrote', a.out)
    else:
        C = json.load(open(a.cams))[a.view]
        T, label = triangles(read_meshes(a.mesh))
        for text in a.pixel:
            P, i = cast(T, *ray(C, [float(t) for t in text.split(',')]))
            print(text, 'missed' if P is None else f'{P.round(4).tolist()}  {label[i]}')
