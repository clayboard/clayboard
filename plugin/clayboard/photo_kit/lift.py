# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""Photo pixels -> 3D: points seen in 2+ photos, curves seen in 2 photos, or pixels dropped onto a known surface.

    python lift.py job.json --cams cams.json [--mesh work/known-part.npz] [-o lifted.json]

job.json, any of the three (camera names as in cams.json; "-name" = the mirrored side, x -> -x):
    {"points": {"tip":  {"top": [2180, 1852], "-top": [3778, 1858], "front": [3986, 1664]}},   same point in each photo
     "curves": {"fold": {"top": [[2165,1713], [2200,1612]], "tq": [[2640,1662], [2745,1635]]}},   same LINE; the pixels need not match
     "on":     {"lip":  {"top": [[2100,1828], [2000,1787]]}}}                                  first hit on --mesh
points print the miss per photo in mm (good = under 5), curves the miss in px (good = under 3; a line that runs towards
the second camera gives nonsense), and with --mesh how far each point stands above the mesh.
"""
import argparse
import json

import numpy as np
from scipy.spatial import cKDTree

import camlib as cl
from glb2npz import read_meshes
from surf import resample


def ray(cams, name, uv):
    o, d = cl.ray(cams[name.lstrip('-')], uv)
    return (o * cl.MIRROR, d * cl.MIRROR) if name[0] == '-' else (o, d)


def curve(cams, a, A, b, B, near, far):
    """each pixel of line A walks along its ray until it lies on line B in the other photo"""
    tree, out = cKDTree(resample(np.array(B, float), 2)), []
    for uv in A:
        o, d = ray(cams, a, uv)
        P = o + np.linspace(near, far, 8001)[:, None] * d
        e, _ = tree.query(cl.project(cams[b.lstrip('-')], P * cl.MIRROR if b[0] == '-' else P))
        i = e.argmin()
        out.append((P[i], e[i]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('job')
    ap.add_argument('--cams', required=True)
    ap.add_argument('--mesh')
    ap.add_argument('--near', type=float, default=.3, help='curves: search from this distance to the camera, metres')
    ap.add_argument('--far', type=float, default=12)
    ap.add_argument('-o')
    a = ap.parse_args()
    J, C, out = json.load(open(a.job)), json.load(open(a.cams)), {}
    T = cl.triangles(read_meshes(a.mesh))[0] if a.mesh else None
    for name, seen in J.get('points', {}).items():
        R = [ray(C, c, uv) for c, uv in seen.items()]
        P, _ = cl.meet(R)
        miss = {c: round(1000 * float(np.linalg.norm((np.eye(3) - np.outer(d, d)) @ (P - o))), 1) for c, (o, d) in zip(seen, R)}
        up = ''
        if T is not None:
            h, _ = cl.cast(T, P + [0, 3, 0], np.array([0, -1., 0]))
            up = '  above mesh mm ' + ('-' if h is None else str(round(1000 * float(P[1] - h[1]), 1)))
        out[name] = P.tolist()
        print(name, P.round(4), 'miss mm', miss, up)
    for name, seen in J.get('curves', {}).items():
        (ca, A), (cb, B) = seen.items()
        got = curve(C, ca, A, cb, B, a.near, a.far)
        out[name] = [p.tolist() for p, _ in got]
        print(name, 'worst px', round(max(e for _, e in got), 1))
        for uv, (p, e) in zip(A, got):
            print('  ', uv, p.round(4), 'px', round(float(e), 1))
    for name, seen in J.get('on', {}).items():
        if T is None:
            raise SystemExit('"on" needs --mesh')
        out[name] = []
        for c, uvs in seen.items():
            for uv in uvs:
                P, _ = cl.cast(T, *ray(C, c, uv))
                out[name].append(None if P is None else P.tolist())
                print(name, c, uv, None if P is None else P.round(4))
    if a.o:
        json.dump(out, open(a.o, 'w'), indent=1)


if __name__ == '__main__':
    main()
