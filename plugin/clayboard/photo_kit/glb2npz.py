# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later
"""GLB file(s) -> npz with world-space vertices and triangles per mesh.

    python glb2npz.py neighbours.glb part.glb -o work/        writes work/neighbours.npz, work/part.npz
    python glb2npz.py neighbours.glb -o work/ --list          also prints every mesh with its size

npz keys: "<mesh>|v" (n,3) metres, "<mesh>|f" (m,3).
Import: load(glb) with UVs, normals and materials; read_meshes(glb or npz) -> {name: (v, f)}; weld; sample.
"""
import argparse
import json
import os
import struct

import numpy as np

TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}


def node_matrix(node):
    if 'matrix' in node:
        return np.array(node['matrix'], float).reshape(4, 4).T
    x, y, z, w = node.get('rotation', [0, 0, 0, 1])
    R = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * np.array(node.get('scale', [1, 1, 1]))
    M[:3, 3] = node.get('translation', [0, 0, 0])
    return M


def load(path):
    """{mesh name: dict(v, f, uv or None, n or None, mats, parent)} in world space."""
    data = open(path, 'rb').read()
    size = struct.unpack('<I', data[12:16])[0]
    doc = json.loads(data[20:20 + size])
    blob = data[28 + size:]
    packed = {'KHR_draco_mesh_compression', 'EXT_meshopt_compression'} & set(doc.get('extensionsRequired', []))
    if packed:
        raise SystemExit(f'{path} is compressed ({", ".join(packed)}); export it plain first')

    def read(index):
        acc = doc['accessors'][index]
        view = doc['bufferViews'][acc['bufferView']]
        kind, width = np.dtype(TYPES[acc['componentType']]), WIDTH[acc['type']]
        start = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
        step = view.get('byteStride', kind.itemsize * width)
        rows = np.ndarray((acc['count'], width), kind, blob, start, (step, kind.itemsize))
        out = rows.astype(np.int64 if kind.kind in 'iu' and not acc.get('normalized') else float)
        return out / np.iinfo(kind).max if acc.get('normalized') else out

    out = {}

    def add(node, M, parent):
        parts = {'v': [], 'f': [], 'uv': [], 'n': []}
        mats, count = [], 0
        for prim in doc['meshes'][node['mesh']]['primitives']:
            if prim.get('mode', 4) != 4:
                continue
            att = prim['attributes']
            v = read(att['POSITION'])
            f = read(prim['indices']) if 'indices' in prim else np.arange(len(v))
            parts['v'].append(v)
            parts['f'].append(f.reshape(-1, 3) + count)
            parts['uv'].append(read(att['TEXCOORD_0']) if 'TEXCOORD_0' in att else None)
            parts['n'].append(read(att['NORMAL']) if 'NORMAL' in att else None)
            mats.append(doc['materials'][prim['material']].get('name', '?') if 'material' in prim else None)
            count += len(v)
        if not count:
            return
        A = M[:3, :3]
        f = np.concatenate(parts['f'])
        whole = {k: None if any(x is None for x in parts[k]) else np.concatenate(parts[k]) for k in ('uv', 'n')}
        if np.linalg.det(A) < 0:
            f = f[:, ::-1]
        if whole['n'] is not None:
            whole['n'] = whole['n'] @ np.linalg.inv(A)
        name = base = node.get('name', 'mesh')
        i = 1
        while name in out:
            name, i = f'{base}.{i}', i + 1
        out[name] = dict(v=np.concatenate(parts['v']) @ A.T + M[:3, 3], f=f, mats=mats, parent=parent, **whole)

    def walk(index, M, parent):
        node = doc['nodes'][index]
        M = M @ node_matrix(node)
        if 'mesh' in node:
            add(node, M, parent)
        for child in node.get('children', []):
            walk(child, M, node.get('name', '?'))

    for index in doc['scenes'][doc.get('scene', 0)]['nodes']:
        walk(index, np.eye(4), None)
    return out


def read_meshes(path, only=None, skip=()):
    """{mesh name: (vertices, triangles)} from a .glb or .npz"""
    if path.lower().endswith('.npz'):
        d = np.load(path)
        out = {k[:-2]: (d[k].astype(float), d[k[:-2] + '|f']) for k in d.files if k.endswith('|v')}
    else:
        out = {k: (m['v'], m['f']) for k, m in load(path).items()}
    wrong = [k for k in only or () if k not in out]
    if wrong:
        raise SystemExit(f'{path} has no mesh {wrong}; it has {sorted(out)}')
    return {k: m for k, m in out.items() if (not only or k in only) and k not in skip}


def one_number(Q):
    """Rows of whole numbers as one number per row, so that sorting millions of them takes a second, not minutes"""
    Q = Q - Q.min(0)
    span = [int(s) for s in Q.max(0) + 1]
    if np.prod([float(s) for s in span]) > 2 ** 62:
        return np.unique(Q, axis=0, return_inverse=True)[1].ravel()
    key = np.zeros(len(Q), np.int64)
    for k, s in enumerate(span):
        key = key * s + Q[:, k]
    return key


def weld(v, f, grid=1e-5):
    """Join vertices at the same place (exports split them at sharp edges and UV seams)"""
    _, first, back = np.unique(one_number(np.round(v / grid).astype(np.int64)), return_index=True, return_inverse=True)
    return v[first], back.ravel()[f]


def sample(T, spacing):
    """Points on triangles T (n,3,3), edges and corners included, no further apart than spacing.  (points, triangle)"""
    sides = np.linalg.norm(np.roll(T, -1, 1) - T, axis=2)
    turn = (sides.argmax(1)[:, None] + np.arange(3)) % 3
    A, B, C = np.moveaxis(T[np.arange(len(T))[:, None], turn], 1, 0)
    long = sides.max(1)
    high = np.linalg.norm(np.cross(B - A, C - A), axis=1) / np.maximum(long, 1e-12)
    m, n = np.ceil(long / spacing).astype(int) + 1, np.ceil(high / spacing).astype(int) + 1
    tri = np.repeat(np.arange(len(T)), m * n)
    k = np.arange(len(tri)) - np.repeat(np.cumsum(m * n) - m * n, m * n)
    s, t = (k % m[tri]) / np.maximum(m[tri] - 1, 1), (k // m[tri]) / np.maximum(n[tri] - 1, 1)
    base = A[tri] + s[:, None] * (B - A)[tri]
    return base + t[:, None] * (C[tri] - base), tri


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('glb', nargs='+')
    ap.add_argument('-o', '--out', default='.', help='output folder')
    ap.add_argument('--list', action='store_true', help='print every mesh: triangles, min, max')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for path in a.glb:
        meshes = load(path)
        target = os.path.join(a.out, os.path.splitext(os.path.basename(path))[0] + '.npz')
        np.savez(target, **{f'{k}|{c}': m[c] for k, m in meshes.items() for c in 'vf'})
        print(target, len(meshes), 'meshes', sum(len(m['f']) for m in meshes.values()), 'triangles')
        if a.list:
            for k, m in meshes.items():
                print(f'  {k:36s} {len(m["f"]):7d}', m['v'].min(0).round(3), m['v'].max(0).round(3))
