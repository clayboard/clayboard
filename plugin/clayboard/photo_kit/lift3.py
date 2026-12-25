# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""One curve in 3D from the same line traced in 2 or more photos, mirrored views included (left/right symmetric parts).

  python lift3.py picks.json cams.json -o curves.json --centre 0.5,0.35,1.9 --z 1.4,2.3 [--n 12]

picks.json = {"curve name": {"set1": [[x, y], ...], "-set3": [[x, y], ...]}}  photo pixels (not crop pixels).
"-set3" = the line was traced on the OTHER side in that photo; the result is always on the side of the first photo.
The first photo gives the points, the others the depth. The numbers printed per point = distance in mm to the line in each other photo:
under 2 is good, over 5 = wrong line, wrong camera, or a line running straight away from the camera (depth cannot be read there).
"""
import argparse, json
import numpy as np

def proj(c, X):
    if c.get('mir'): X = X * np.array([-1., 1, 1])
    d = (X - np.array(c['pos'])) @ np.array(c['R']).T
    return np.stack([c['f'] * d[..., 0] / d[..., 2] + c['cx'], c['f'] * d[..., 1] / d[..., 2] + c['cy']], -1)

def ray(c, p):
    d = np.array([(p[0] - c['cx']) / c['f'], (p[1] - c['cy']) / c['f'], 1]) @ np.array(c['R'])
    o = np.array(c['pos'], float); d = d / np.linalg.norm(d)
    return (o * [-1, 1, 1], d * [-1, 1, 1]) if c.get('mir') else (o, d)

def resample(p, n):
    p = np.array(p, float); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]; t = np.linspace(0, s[-1], n)
    return np.stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])], 1)

def to_line(p, L):
    L = np.array(L, float); a, ab = L[:-1], L[1:] - L[:-1]
    t = np.clip(((p[..., None, :] - a) * ab).sum(-1) / (ab * ab).sum(-1), 0, 1)
    return np.linalg.norm(p[..., None, :] - a - t[..., None] * ab, axis=-1).min(-1)

if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('picks'); a.add_argument('cams'); a.add_argument('-o', required=True)
    a.add_argument('--centre', required=True, help='a point near the curve, metres'); a.add_argument('--z', required=True, help='allowed z range, metres')
    a.add_argument('--n', type=int, default=12); a = a.parse_args()
    C = np.array([float(v) for v in a.centre.split(',')]); z0, z1 = (float(v) for v in a.z.split(','))
    cams = json.load(open(a.cams)); cams = cams.get('views', cams); cams = {**cams, **{'-' + k: {**v, 'mir': 1} for k, v in cams.items()}}
    out = {}
    for name, v in json.load(open(a.picks)).items():
        first, *rest = v; print(name, 'from', first, 'depth by', *rest); pts = []
        for p in resample(v[first], a.n):
            o, d = ray(cams[first], p); D = np.linalg.norm(C - o); X = o + np.linspace(D - .7, D + .7, 2801)[:, None] * d
            e = [to_line(proj(cams[n], X), v[n]) / cams[n]['f'] * np.linalg.norm(np.array(cams[n]['pos']) * ([-1, 1, 1] if n[0] == '-' else 1) - C) * 1000 for n in rest]
            i = (sum(np.minimum(q, 30) ** 2 for q in e) + ((X[:, 2] > z1) | (X[:, 2] < z0)) * 1e6).argmin()
            pts.append(X[i].tolist()); print('  ', X[i].round(4), [round(float(q[i]), 1) for q in e])
        out[name] = pts
    json.dump(out, open(a.o, 'w'))
