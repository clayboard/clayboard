# SKILL COPY (scripted-part-from-photos)
# Reusable 2D shape helpers extracted from the MadTrace wheel job (wheel_job/prep.py). Code copied exactly;
# only collected into one file with docstrings. Normal Python with shapely, numpy, scipy (NOT inside Blender:
# Blender's Python has no shapely). Output rings go into <job>/out/shapes.json for the Blender build.
"""2D shape preparation in true millimetres (shapely), run before Blender.

Typical use in a job's prep.py:
    from shape_prep import *
    body = sym(Polygon(traced_mm).buffer(0)).simplify(0.05)
    raised = body.difference(unary_union([plate, corridors]).buffer(GAP, join_style=1))
    S['pod_ch'] = with_inset(pod, 2.6)          # chamfer: ext ring + one inset ring
    S['band_rd'] = with_round(band, 2.8, 4)     # quarter round: n+1 rings with drops
    cutter rings: one(g.buffer(-OV)) and one(g.buffer(W + OV)) so the cutter overshoots both faces
"""
import numpy as np
from scipy.interpolate import CubicSpline
from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.ops import unary_union


def mirror_x(g):
    """Mirror a shapely geometry across x = 0."""
    return affinity.scale(g, xfact=-1, yfact=1, origin=(0, 0))


def sym(g):
    """Left-right symmetric version: right half + its mirror."""
    half = g.intersection(box(0, -1000, 1000, 1000))
    u = unary_union([half, mirror_x(half)]).buffer(0.03).buffer(-0.03)
    return max(u.geoms, key=lambda q: q.area) if u.geom_type == 'MultiPolygon' else u


def resample_closed(coords, n):
    """n points evenly spaced by arc length along a closed ring."""
    p = np.asarray(coords, float)
    if np.allclose(p[0], p[-1]):
        p = p[:-1]
    q = np.vstack([p, p[:1]])
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
    s = np.linspace(0, d[-1], n, endpoint=False)
    return np.stack([np.interp(s, d, q[:, 0]), np.interp(s, d, q[:, 1])], 1)


def spline_through(pts, n=40):
    """Natural cubic spline through hand-read grid points (chord-length parameter), n samples."""
    p = np.asarray(pts, float)
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    cs = CubicSpline(d, p, bc_type='natural')
    return cs(np.linspace(0, d[-1], n))


def ring(g):
    """Exterior of a polygon as a JSON-ready list of [x, y] (closing point dropped, 4 decimals)."""
    return [[round(float(x), 4), round(float(y), 4)] for x, y in np.asarray(g.exterior.coords)[:-1]]


def poly_json(g):
    """Polygon with holes as {'ext': ring, 'holes': [ring, ...]}."""
    return {'ext': ring(g), 'holes': [[[round(float(x), 4), round(float(y), 4)] for x, y in np.asarray(h.coords)[:-1]] for h in g.interiors]}


def with_inset(g, c):
    """Chamfer rings: the outline plus its inset by c (all inset pieces over 1 mm2). Build with
    stack([(ext, z0), (ext, top - c), (inset, top)])."""
    ins = g.buffer(-c, join_style=1)
    ins = [q for q in getattr(ins, 'geoms', [ins]) if q.area > 1.0]
    return {'ext': ring(g), 'insets': [ring(q.simplify(0.02)) for q in ins], 'c': c}


def one(g, what=''):
    """The single polygon (> 1 mm2) of g, holes dropped; asserts there is exactly one."""
    qs =[p for p in getattr(g, 'geoms', [g]) if p.area > 1.0]
    assert len(qs) == 1, (what, len(qs))
    return Polygon(qs[0].exterior)


def with_round(g, R, n=4, tol=0.02):
    """Quarter-round edge as n+1 offset rings: ring k inset R(1-cos t), dropped R(1-sin t) below the top."""
    rings, ins, drop = [], [], []
    for k in range(n + 1):
        t = np.pi / 2 * k / n
        d = R * (1 - np.cos(t))
        q = g if k == 0 else one(g.buffer(-d, join_style=1), 'round').simplify(tol)
        rings.append(ring(q))
        ins.append(float(d))
        drop.append(float(R * (1 - np.sin(t))))
    return {'rings': rings, 'ins': ins, 'drop': drop, 'R': R}


def smooth(u):
    """Smoothstep on [0, 1] (spoke rise along a loft)."""
    u = np.clip(u, 0, 1)
    return u * u * (3 - 2 * u)
