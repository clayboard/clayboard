# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Several photos solved together: cameras AND unknown points at once, using left/right symmetry.

    python bundle.py job.json -o cams.json --points points.json

job.json = the camlib.py job plus:
    "unknown": {"tip": null, "ear": [0.56, 0.67, 2.28]}   points to find; null = work out a start from the rays
    "centre":  ["emblem"]                                 unknown points that lie on the centre plane
    "pins":    {"B": [0.647, null, null]}                 known single coordinates
    "same":    [["A", "B", "z"]]                          two points share a coordinate
    "distances": [["A", "-A", 1.29]]                      known lengths, metres
    view "start": look-at, a full camera, or "cams.json" to take the camera solved before by camlib.py
    view "flat": true, "scale": 2400                      drawing without perspective, pixels per metre
    view "centre": [x, y]                                 image centre, for cropped photos
    view "px": 4                                          how sure the picks are (default: size / 500)

ON a known object: "points" holds known points of the object, "unknown" the features of the part.
ON ITS OWN: leave "points" empty, give every view a "start" and every unknown a rough position, and fix the
size and place with pins / same / distances.  Symmetry (x -> -x, name "-A") does the rest.  In that case put
"same_lens": true if one lens took all the photos.  Mark the "up" of a start when it is not +Y.
"""
import argparse
import json

import numpy as np
from scipy.optimize import least_squares

import camlib as cl

FAR = 1000.0  # a drawing without perspective is a camera this far away


def starting_camera(name, view, points):
    W, H = cl.view_size(view)
    start = view.get('start')
    if view.get('flat'):
        if not start:
            raise SystemExit(f'{name}: a flat view needs "start" (from, to) and "scale"')
        C = cl.look_at(start['from'], start['to'], 1, W, H, start.get('up', (0, 1, 0)))
        known = [n for n in view['picks'] if n.lstrip('-') in points]
        q = np.array([cl.point(points, n) for n in known] or [start['to']]) @ np.array(C['R']).T
        uv = np.array([view['picks'][n] for n in known] or [[W / 2, H / 2]], float)
        return dict(C, flat=True, scale=float(view['scale']), shift=(uv - q[:, :2] * view['scale']).mean(0).tolist())
    if isinstance(start, str):
        C = json.load(open(start))[name]
    elif start:
        C = cl.start_camera(view)
    else:
        print('start from the known points:')
        C = cl.solve_view(name, view, points)
    if 'centre' in view:
        C = dict(C, cx=view['centre'][0], cy=view['centre'][1])
    return C


def moved(C, x):
    if not C.get('flat'):
        return cl.moved(C, x)
    return dict(C, R=(cl.rotation(x[:3]) @ np.array(C['R'])).tolist(), scale=C['scale'] * np.exp(x[6]),
                shift=(np.array(C['shift']) + 1000 * x[3:5]).tolist())


def project(C, P):
    if C.get('flat'):
        return (P @ np.array(C['R']).T)[:, :2] * C['scale'] + C['shift']
    return cl.project(C, P)


def as_camera(C):
    """A flat view written as a very distant normal camera, so every other script can use it."""
    if not C.get('flat'):
        return C
    f = C['scale'] * FAR
    place = np.array([(C['cx'] - C['shift'][0]) / C['scale'], (C['cy'] - C['shift'][1]) / C['scale'], -FAR])
    return dict(R=C['R'], pos=(np.array(C['R']).T @ place).tolist(), f=float(f), cx=C['cx'], cy=C['cy'],
                W=C['W'], H=C['H'])


def main(job, cams_out, points_out):
    known, unknown = job.get('points', {}), job['unknown']
    centre, names, views = set(job.get('centre', [])), list(unknown), list(job['views'])
    cams = [starting_camera(v, job['views'][v], known) for v in views]
    size = [job['views'][v].get('px', max(cl.view_size(job['views'][v])) / 500) for v in views]

    # where each unknown starts
    begin = []
    for n in names:
        if unknown[n]:
            begin.append(unknown[n])
            continue
        rays = []
        for v, C in zip(views, cams):
            for pick, uv in job['views'][v]['picks'].items():
                if pick.lstrip('-') == n and (not C.get('flat')):
                    o, d = cl.ray(C, uv)
                    m = cl.MIRROR if pick[0] == '-' else 1
                    rays += [(o * m, d * m)] + ([(o * cl.MIRROR, d * cl.MIRROR)] if n in centre else [])
        if len(rays) < 2:
            raise SystemExit(f'{n}: seen once only, give it a rough start position')
        begin.append(cl.meet(rays)[0])
    begin = np.array(begin, float)

    # one flat table of picks
    slot = {n: i for i, n in enumerate(list(known) + names)}
    fixed = np.array([known[n] for n in known], float).reshape(-1, 3)
    picks = [(k, slot[p.lstrip('-')], -1 if p[0] == '-' else 1, uv, p)
             for k, v in enumerate(views) for p, uv in job['views'][v]['picks'].items() if p.lstrip('-') in slot]
    lost = {p for v in views for p in job['views'][v]['picks'] if p.lstrip('-') not in slot}
    if lost:
        print('ignored picks without a point:', sorted(lost))
    which, who = np.array([p[0] for p in picks]), np.array([p[1] for p in picks])
    flip = np.array([[p[2], 1, 1] for p in picks], float)
    uv = np.array([p[3] for p in picks], float)
    weight = 1 / np.array(size)[which]
    rows = [np.where(which == k)[0] for k in range(len(views))]
    nc = 7 * len(views)

    def unpack(x):
        X = np.concatenate([fixed, x[nc:].reshape(-1, 3)])
        for n in centre:
            X[slot[n], 0] = 0
        return [moved(C, x[7 * k:7 * k + 7]) for k, C in enumerate(cams)], X

    def coordinate(X, name):
        return X[slot[name.lstrip('-')]] * (cl.MIRROR if name[0] == '-' else 1)

    def pixel_error(now, X):
        P, e = X[who] * flip, np.zeros((len(picks), 2))
        for k, C in enumerate(now):
            e[rows[k]] = project(C, P[rows[k]]) - uv[rows[k]]
        return e

    def error(x):
        now, X = unpack(x)
        r = [(pixel_error(now, X) * weight[:, None]).ravel(), 0.5 * (x[nc:] - begin.ravel()), 1e-3 * x[:nc]]
        for n, want in job.get('pins', {}).items():
            r.append([1000 * (X[slot[n], i] - t) for i, t in enumerate(want) if t is not None])
        for a, b, axis in job.get('same', []):
            r.append([500 * (coordinate(X, a) - coordinate(X, b))['xyz'.index(axis)]])
        for a, b, length in job.get('distances', []):
            r.append([1000 * (np.linalg.norm(coordinate(X, a) - coordinate(X, b)) - length)])
        if job.get('same_lens'):
            f = np.log([C['f'] for C in now if not C.get('flat')])
            r.append(20 * (f - f.mean()))
        return np.concatenate([np.ravel(q) for q in r])

    s = least_squares(error, np.r_[np.zeros(nc), begin.ravel()], loss='soft_l1', f_scale=1.5, x_scale='jac',
                      max_nfev=600)
    now, X = unpack(s.x)
    e, final = pixel_error(now, X), {v: as_camera(C) for v, C in zip(views, now)}
    for k, v in enumerate(views):
        cl.report(v, final[v], X[who[rows[k]]] * flip[rows[k]], [picks[i][4] for i in rows[k]], e[rows[k]])
    print(f'all picks: rms {np.sqrt((e**2).mean()):.2f} px per axis, median {np.median(np.linalg.norm(e, axis=1)):.2f} px')
    print('found points (times seen):')
    for n in names:
        seen = (who == slot[n]).sum()
        note = '  <-- seen once, depth is a guess' if seen < 2 else ''
        print(f'   {n:14s} {X[slot[n]].round(4).tolist()}  ({seen}){note}')
    json.dump(final, open(cams_out, 'w'), indent=1)
    json.dump({n: X[slot[n]].tolist() for n in names}, open(points_out, 'w'), indent=1)
    print('wrote', cams_out, points_out)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('job')
    ap.add_argument('-o', '--out', default='cams.json')
    ap.add_argument('--points', default='points.json')
    a = ap.parse_args()
    main(json.load(open(a.job)), a.out, a.points)
