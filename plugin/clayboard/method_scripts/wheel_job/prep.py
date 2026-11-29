# SKILL COPY (scripted-part-from-photos)
# Copied unchanged from the MadTrace wheel job. Normal Python (shapely), never inside Blender.
# WHEEL-SPECIFIC: every constant (K_BODY, K_PLATE, K_PADDLE, RIM_BAND, GAP), plate spline points, spoke corridors,
# paddle gap line, logo ROI, spoke station tables, the procedural textures.
# REUSABLE: mirror_x, sym, resample_closed, spline_through, ring, poly_json, with_inset, one, with_round, smooth.
# Same code, importable: ../shape_prep.py. Patterns to copy: raised regions = outline minus grown keep-out;
# cutters with an overshoot ring on both ends (ramp2, pocket2_right).
"""2D shape preparation (true mm) -> out/shapes.json for the Blender build.

Everything measured lives here as named constants; build.py only turns shapes into solids.
Frame: origin on the wheel axis at the wheel mounting face, +x right, +y up (driver's view), +z toward the driver.
"""
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.interpolate import CubicSpline
from scipy.ndimage import gaussian_filter1d
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Polygon, box
from shapely.ops import unary_union

J = Path(__file__).resolve().parents[1]
O = J / 'out'
T = json.loads((O / 'trace.json').read_text())

K_BODY = 0.948      # rl-08 mm -> true mm at pod height (bolt-circle check in rl-01)
K_PLATE = 0.953     # rl-01 "hub mm" grid -> true mm on the wheel-plate plane
K_PADDLE = 0.96     # rl-09 mm -> true mm at paddle depth (checked against rl-01)
RIM_BAND = 32.2     # measured face-on band of the rim (median 31.9, 31.0-32.5)
GAP = 1.2           # pod-to-plate gap


def mirror_x(g):
    return affinity.scale(g, xfact=-1, yfact=1, origin=(0, 0))


def sym(g):
    """Left-right symmetric version: right half + its mirror."""
    half = g.intersection(box(0, -1000, 1000, 1000))
    u = unary_union([half, mirror_x(half)]).buffer(0.03).buffer(-0.03)
    return max(u.geoms, key=lambda q: q.area) if u.geom_type == 'MultiPolygon' else u


def resample_closed(coords, n):
    p = np.asarray(coords, float)
    if np.allclose(p[0], p[-1]):
        p = p[:-1]
    q = np.vstack([p, p[:1]])
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
    s = np.linspace(0, d[-1], n, endpoint=False)
    return np.stack([np.interp(s, d, q[:, 0]), np.interp(s, d, q[:, 1])], 1)


def spline_through(pts, n=40):
    p = np.asarray(pts, float)
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    cs = CubicSpline(d, p, bc_type='natural')
    return cs(np.linspace(0, d[-1], n))


def ring(g):
    return [[round(float(x), 4), round(float(y), 4)] for x, y in np.asarray(g.exterior.coords)[:-1]]


def poly_json(g):
    return {'ext': ring(g), 'holes': [[[round(float(x), 4), round(float(y), 4)] for x, y in np.asarray(h.coords)[:-1]] for h in g.interiors]}


S = {}

# ------------------------------------------------------------------ F1 rim centreline
ro = np.asarray(T['rim_outer'], float)                       # true mm at the rim plane (OD = 330)
th = np.arctan2(ro[:, 1], ro[:, 0])
r = np.hypot(ro[:, 0], ro[:, 1])
# symmetrise the polar radius about the vertical axis: r(theta) with r(pi - theta)
order = np.argsort(th)
th_s, r_s = th[order], r[order]
r_m = np.interp(np.mod(np.pi - th_s + np.pi, 2 * np.pi) - np.pi, th_s, r_s, period=2 * np.pi)
r_sym = gaussian_filter1d(0.5 * (r_s + r_m), 2, mode='wrap')
outer = Polygon(np.stack([r_sym * np.cos(th_s), r_sym * np.sin(th_s)], 1)).buffer(0)
centre = outer.buffer(-RIM_BAND / 2, join_style=1)
cl = resample_closed(centre.exterior.coords, 220)
cl = np.stack([gaussian_filter1d(cl[:, 0], 1.5, mode='wrap'), gaussian_filter1d(cl[:, 1], 1.5, mode='wrap')], 1)
S['rim_centreline'] = cl.round(4).tolist()
S['rim_half_radial'] = RIM_BAND / 2
S['rim_half_axial'] = 13.5
b = outer.bounds
print('rim outer bbox', [round(v, 1) for v in b], ' centreline bbox', [round(v, 1) for v in centre.bounds])
S['rim_outer'] = ring(outer.simplify(0.05))
inner = Polygon(np.asarray(T['rim_inner'], float)).buffer(0)
S['rim_inner_traced'] = ring(inner.simplify(0.05))

# ------------------------------------------------------------------ F3 wheel plate (true mm, plate plane)
top_arc = spline_through([(0, 44.9), (28.6, 43.2), (57.2, 38.1), (66.7, 35.7), (84.0, 31.5)], 30)
low_edge = spline_through([(84.0, -11.5), (67.7, -9.05), (53.1, -13.0), (43.6, -23.8), (34.0, -37.5), (25.8, -52.4),
                           (20.4, -66.0), (17.7, -79.7), (17.5, -96.0)], 60)
right = np.vstack([top_arc, low_edge])
plate_half = Polygon(np.vstack([right, [(0, -96.0)]]))
plate = unary_union([plate_half, mirror_x(plate_half)]).buffer(0.02).buffer(-0.02)
S['plate'] = poly_json(plate.simplify(0.03))
S['plate_centre_hole_r'] = 26.0
print('plate bbox', [round(v, 1) for v in plate.bounds])

# ------------------------------------------------------------------ F4 hub body
body = sym(Polygon(np.asarray(T['body_outline'], float) * K_BODY).buffer(0)).simplify(0.05)
print('body bbox', [round(v, 1) for v in body.bounds], 'pts', len(body.exterior.coords))
S['body'] = poly_json(body)

corr_h = box(58, -14.0, 140, 40.0)
corridors = unary_union([corr_h, mirror_x(corr_h), box(-23, -130, 23, -78)])
keepout = unary_union([plate, corridors]).buffer(GAP, join_style=1)
raised = body.difference(keepout).buffer(-0.4).buffer(0.4)
pieces = [g for g in getattr(raised, 'geoms', [raised]) if g.area > 120]
top_band = max(pieces, key=lambda g: g.centroid.y)
pods = sorted([g for g in pieces if g is not top_band], key=lambda g: g.centroid.x)
print('raised pieces:', [(round(g.centroid.x, 1), round(g.centroid.y, 1), round(g.area)) for g in pieces])
assert len(pods) == 2, len(pods)
pod_r = sym(unary_union([pods[1], mirror_x(pods[0])]).buffer(0.2).buffer(-0.2)) if False else pods[1]
S['top_band'] = poly_json(sym(top_band).simplify(0.04))
S['pod_right'] = poly_json(pod_r.simplify(0.04))
S['keepout'] = [ring(g.simplify(0.05)) for g in getattr(keepout, 'geoms', [keepout])]

caps = [{'x': c['x'] * K_BODY, 'y': c['y'] * K_BODY, 'r_cap': c['r_cap'] * K_BODY, 'r_bore': c['r_bore'] * K_BODY}
        for c in T['caps_right']]
for c in caps:
    c['small'] = c['r_cap'] < 6.0
    c['zone'] = 'upper' if c['y'] > 0 else 'lower'
S['caps_right'] = caps
S['knob'] = {'x': T['knob']['x'] * K_BODY, 'y': T['knob']['y'] * K_BODY, 'r': T['knob']['r'] * K_BODY}
print('caps true:', [(round(c['x'], 1), round(c['y'], 1), round(2 * c['r_cap'], 2), round(2 * c['r_bore'], 2)) for c in caps])
print('knob true:', {k: round(v, 2) for k, v in S['knob'].items()})

S['led'] = {'n': 9, 'pitch': 5.17, 'r': 1.55, 'y': 55.2, 'slot_w': 49.0, 'slot_h': 6.0}
S['display'] = {'r': 26.5, 'screen_w': 33.7, 'screen_h': 18.8, 'screen_y': 0.8, 'sensor_y': -20.5, 'sensor_r': 1.25,
                'text_y': 15.2, 'text_w': 24.5}
S['bolts'] = {'pcd': 70.0, 'angles': [90, 30, 330, 270, 210, 150], 'washer_r': 5.4, 'head_r': 3.6}

# ------------------------------------------------------------------ F2 spokes (plan data)
S['spoke_h'] = {  # right spoke; left = mirror. stations: x, y_centre, width, z_centre
    'stations': [[60.0, 13.3, 44.6], [67.5, 13.3, 44.6], [90.0, 9.2, 39.0], [115.0, 4.5, 35.5], [130.0, 1.6, 38.0],
                 [141.0, -0.3, 47.0], [150.0, -1.5, 58.0]]}
S['spoke_b'] = {  # bottom spoke: y, half_width
    'stations': [[-76.0, 18.5], [-82.3, 18.5], [-100.0, 19.5], [-112.0, 22.5], [-122.0, 28.0], [-134.0, 36.0]]}

# ------------------------------------------------------------------ F9 paddles (left traced = dual blades)
regs = [Polygon(np.asarray(p, float)).buffer(0) for p in T['paddle_regions']]
left = min(regs, key=lambda g: g.centroid.x)
MOD = (-98.7, -6.7, -66.0, 32.2)                       # module box in rl-09 mm (x0, y0, x1, y1)
blades = left.intersection(box(-200, -100, MOD[0] - 0.0, 100))
gap = LineString([(-131.0, 31.8), (-125.5, 28.5), (-110.0, 19.5), (-108.7, 17.5), (-108.7, 13.0), (-107.5, 12.2),
                  (-96.0, 12.2)]).buffer(0.45, cap_style=2)
parts = blades.difference(gap)
parts = sorted([g for g in getattr(parts, 'geoms', [parts]) if g.area > 60], key=lambda g: -g.centroid.y)
print('blade parts:', [(round(g.centroid.x, 1), round(g.centroid.y, 1), round(g.area)) for g in parts])
assert len(parts) == 2, len(parts)
sc = lambda g: affinity.scale(g, xfact=K_PADDLE, yfact=K_PADDLE, origin=(0, 0))
S['paddle_left_upper'] = poly_json(sc(parts[0]).buffer(-0.25).buffer(0.25).simplify(0.04))
S['paddle_left_lower'] = poly_json(sc(parts[1]).buffer(-0.25).buffer(0.25).simplify(0.04))
S['paddle_module_left'] = [v * K_PADDLE for v in MOD]
S['paddle_screws_left'] = [[-100.0 * K_PADDLE, y * K_PADDLE] for y in (23.0, 15.8, 8.5, 1.3)]

# ------------------------------------------------------------------ F11 sparco print, traced from rl-02
img = cv2.imread(str(J / 'refs' / 'rl-02.png'))
H, W = img.shape[:2]
k = W / 1500.0
x0, x1, y0, y1 = int(520 * k), int(990 * k), int(1330 * k), int(1475 * k)
roi = img[y0:y1, x0:x1]
hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
up = cv2.resize(((hsv[..., 2] > 150) & (hsv[..., 1] < 70)).astype(np.uint8) * 255, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
up = cv2.GaussianBlur(up, (0, 0), 1.6)
white = (up > 127).astype(np.uint8)
cs, hier = cv2.findContours(white, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
logo = []
if hier is not None:
    for i, c in enumerate(cs):
        if hier[0][i][3] != -1 or cv2.contourArea(c) < 400:
            continue
        ext = cv2.approxPolyDP(c, 0.8, True)[:, 0, :].astype(float)
        holes = []
        ch = hier[0][i][2]
        while ch != -1:
            if cv2.contourArea(cs[ch]) > 60:
                holes.append(cv2.approxPolyDP(cs[ch], 0.8, True)[:, 0, :].astype(float))
            ch = hier[0][ch][0]
        if len(ext) >= 3:
            logo.append(Polygon(ext, [h for h in holes if len(h) >= 3]).buffer(0))
lg = unary_union(logo)
bx = lg.bounds
kx = 36.1 / (bx[2] - bx[0])
lg = affinity.translate(lg, -0.5 * (bx[0] + bx[2]), -0.5 * (bx[1] + bx[3]))
lg = affinity.scale(lg, xfact=kx, yfact=-kx, origin=(0, 0))
lg = affinity.translate(lg, 0, -54.0)
glyphs = [g for g in getattr(lg, 'geoms', [lg]) if g.area > 0.3]
print('logo glyph polys:', len(glyphs), 'bbox', [round(v, 2) for v in lg.bounds])
S['logo'] = [poly_json(g.simplify(0.02)) for g in glyphs]

# ------------------------------------------------------------------ chamfer insets (computed here: Blender has no shapely)
CH_POD = 2.6


def with_inset(g, c):
    ins = g.buffer(-c, join_style=1)
    ins = [q for q in getattr(ins, 'geoms', [ins]) if q.area > 1.0]
    return {'ext': ring(g), 'insets': [ring(q.simplify(0.02)) for q in ins], 'c': c}


S['top_band_ch'] = with_inset(sym(top_band).simplify(0.04), 0.9)
S['body_seam'] = ring(body.buffer(-0.35, join_style=1).simplify(0.03))
# apron: the top band slopes down to the wheel plate along its inner edge (rl-03). Ramp cutter = region within
# RAMP_W of the keep-out edge; build.py lifts the outer ring to the band top and the inner ring to the ramp foot.
RAMP_W = 5.5
clipbox = box(-56, 30, 56, 120)
keep_c = keepout.intersection(box(-130, 20, 130, 120)).buffer(0)
keep_c = max(getattr(keep_c, 'geoms', [keep_c]), key=lambda q: q.area)
k5 = keep_c.buffer(RAMP_W, join_style=1)
S['ramp'] = {'ext': ring(k5.simplify(0.04)), 'insets': [ring(keep_c.simplify(0.04))], 'c': RAMP_W}
S['pod_right_ch'] = with_inset(pod_r.simplify(0.04), CH_POD)
S['body_ch'] = with_inset(body, 1.0)
S['plate_ch'] = with_inset(Polygon(plate.exterior).simplify(0.03), 0.45)
for nm in ('paddle_left_upper', 'paddle_left_lower'):
    S[nm + '_ch'] = with_inset(Polygon(S[nm]['ext']).buffer(0), 0.5)

# pocket between the three turrets of a lower pod (right side)
lowc = [c for c in caps if c['zone'] == 'lower']
kn = S['knob']
tri = Polygon([(lowc[0]['x'], lowc[0]['y']), (lowc[1]['x'], lowc[1]['y']), (kn['x'], kn['y'])])
from shapely.geometry import Point
blockers = unary_union([Point(c['x'], c['y']).buffer(c['r_bore'] + 3.4, 48) for c in lowc] + [Point(kn['x'], kn['y']).buffer(kn['r'] + 1.4, 48)])
pk = tri.difference(blockers).buffer(-0.5).buffer(0.5)
pk = max(getattr(pk, 'geoms', [pk]), key=lambda q: q.area)
S['pocket_right'] = with_inset(pk.simplify(0.03), 1.2)
print('pocket area', round(pk.area, 1), 'bbox', [round(v, 1) for v in pk.bounds])

# ------------------------------------------------------------------ build-ready rings (2026-11-09 pm, after the detail crops)
def one(g, what=''):
    qs = [p for p in getattr(g, 'geoms', [g]) if p.area > 1.0]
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


band = sym(top_band).simplify(0.04)
S['top_band_rd'] = with_round(band, 2.8, 4)
S['body_rd'] = with_round(body, 2.0, 3)
assert len(S['pod_right_ch']['insets']) == 1 and len(S['top_band_ch']['insets']) == 1

# base under the wheel plate: body minus the raised regions (tiny overlap so no slit shows)
core = body.intersection(keepout.buffer(0.1))
core = one(max(getattr(core, 'geoms', [core]), key=lambda q: q.area), 'core')
S['base_core'] = ring(core.simplify(0.03))
print('base core area', round(core.area), 'of body', round(body.area))

# apron ramp cutter with overshoot both ends (so no cutter edge lies on a target face)
OV = 0.6
S['ramp2'] = {'inner': ring(one(keep_c.buffer(-OV, join_style=1), 'ramp-in').simplify(0.04)),
              'outer': ring(one(keep_c.buffer(RAMP_W + OV, join_style=1), 'ramp-out').simplify(0.04)),
              'w': RAMP_W, 'ov': OV}

# lower-pod pocket: the floor between the three turrets, reaching out between them (rl-04, rl-00 crops).
# Turret flares are unioned AFTER this cut, so the pocket may run under them.
P_SLOPE, P_OVER = 1.2, 0.8
hull = Polygon([(c['x'], c['y']) for c in lowc] + [(kn['x'], kn['y'])]).buffer(3.0, join_style=1)
p_in = pod_r.buffer(-(CH_POD + 0.7), join_style=1)
p_cut = unary_union([Point(c['x'], c['y']).buffer(c['r_bore'] + 2.2, 64) for c in lowc] +
                    [Point(kn['x'], kn['y']).buffer(kn['r'] + 0.9, 64)])
pk2 = hull.intersection(p_in).difference(p_cut).buffer(-0.6).buffer(0.6)
pk2 = one(max(getattr(pk2, 'geoms', [pk2]), key=lambda q: q.area), 'pocket2').simplify(0.03)
S['pocket2_right'] = {'top': ring(pk2), 'floor': ring(one(pk2.buffer(-P_SLOPE, join_style=1), 'pk-floor').simplify(0.03)),
                      'over': ring(one(pk2.buffer(P_OVER, join_style=1), 'pk-over').simplify(0.03)),
                      'slope': P_SLOPE, 'ov': P_OVER}
print('pocket2 area', round(pk2.area, 1), 'bbox', [round(v, 1) for v in pk2.bounds])
S['pod_right_tall'] = ring(pod_r.simplify(0.04))

# saddle between the LED ledge and each upper pod: x range of the outline notch
bx = np.asarray(band.exterior.coords)
m = (bx[:, 0] > 18) & (bx[:, 0] < 50) & (bx[:, 1] > 46)
i_min = np.argmin(np.where(m, bx[:, 1], 1e9))
S['saddle'] = {'x': float(bx[i_min, 0]), 'y': float(bx[i_min, 1])}
print('saddle notch bottom', S['saddle'])

# dense spoke tables: [pos, centre, width, thick, rise 0..1, superellipse p]
from scipy.interpolate import PchipInterpolator


def smooth(u):
    u = np.clip(u, 0, 1)
    return u * u * (3 - 2 * u)


st = np.asarray(S['spoke_h']['stations'], float)
xs = np.unique(np.r_[67.5, 74.4, 74.6, np.linspace(76, 150, 38)])
yc = PchipInterpolator(st[:, 0], st[:, 1])(xs)
ww = PchipInterpolator(st[:, 0], st[:, 2])(xs)
s = np.clip((xs - 100) / 50, 0, 1)
tt = 9.0 + 15.0 * s ** 2
hem = xs < 74.5
tt[hem] += 0.8
ww[hem] += 0.8
S['spoke_h_dense'] = np.stack([xs, yc, ww, tt, smooth((xs - 72) / (146 - 72)), 5.0 - 2.4 * s], 1).round(4).tolist()
sb = np.asarray(S['spoke_b']['stations'], float)
ys = np.unique(np.r_[82.3, 89.2, 89.4, np.linspace(91, 134, 26)])
hw = PchipInterpolator(-sb[:, 0], sb[:, 1])(ys)
s = np.clip((ys - 100) / 34, 0, 1)
tt = 9.0 + 15.0 * s ** 2
hem = ys < 89.3
tt[hem] += 0.8
hw[hem] += 0.4
S['spoke_b_dense'] = np.stack([-ys, np.zeros_like(ys), 2 * hw, tt, smooth((ys - 86) / (131 - 86)), 5.0 - 2.4 * s], 1).round(4).tolist()

# ------------------------------------------------------------------ textures (tileable)
TX = O / 'tex'
TX.mkdir(exist_ok=True)
rng = np.random.default_rng(7)


def tile_blur(a, sx, sy):
    a = gaussian_filter1d(a, sx, axis=1, mode='wrap') if sx > 0 else a
    return gaussian_filter1d(a, sy, axis=0, mode='wrap') if sy > 0 else a


def norm01(a):
    return (a - a.min()) / (a.max() - a.min() + 1e-9)


def normal_from_height(h, strength):
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * strength
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * strength
    n = np.stack([-dx, dy, np.ones_like(h)], 2)
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    rgb = ((n * 0.5 + 0.5) * 255).astype(np.uint8)
    return rgb[..., ::-1]  # BGR for cv2


N = 512
# brushed aluminium: long horizontal streaks (grain runs along U)
streak = norm01(tile_blur(rng.standard_normal((N, N)), 60, 0.6)) * 0.75 + norm01(tile_blur(rng.standard_normal((N, N)), 14, 0.5)) * 0.25
cv2.imwrite(str(TX / 'brushed-height.png'), (norm01(streak) * 255).astype(np.uint8))
cv2.imwrite(str(TX / 'brushed-normal.png'), normal_from_height(norm01(streak), 2.2))
rough = 0.30 + 0.16 * norm01(streak)
orm = np.stack([np.full((N, N), 255, np.uint8), (rough * 255).astype(np.uint8), np.full((N, N), 255, np.uint8)], 2)  # R=occ G=rough B=metal
cv2.imwrite(str(TX / 'brushed-rough.png'), (rough * 255).astype(np.uint8))
# suede: fine fibre grain + soft nap patches
fine = norm01(tile_blur(rng.standard_normal((N, N)), 1.1, 1.1))
nap = norm01(tile_blur(rng.standard_normal((N, N)), 60, 60))
h = 0.8 * fine + 0.2 * nap
cv2.imwrite(str(TX / 'suede-normal.png'), normal_from_height(h, 3.0))
alb = 0.020 + 0.022 * nap + 0.010 * fine           # linear albedo, very dark
srgb = np.clip(alb, 0, 1) ** (1 / 2.2)
cv2.imwrite(str(TX / 'suede-albedo.png'), (np.stack([srgb * 0.98, srgb, srgb], 2) * 255).astype(np.uint8))
# anodised billet: faint machining sweep + bead-blast grain in roughness
grain = norm01(tile_blur(rng.standard_normal((N, N)), 0.9, 0.9))
sweep = norm01(tile_blur(rng.standard_normal((N, N)), 40, 1.6))
cv2.imwrite(str(TX / 'anodised-rough.png'), ((0.40 + 0.10 * grain + 0.07 * sweep) * 255).astype(np.uint8))
cv2.imwrite(str(TX / 'anodised-normal.png'), normal_from_height(0.6 * grain + 0.4 * sweep, 1.0))
print('textures ->', TX)

(O / 'shapes.json').write_text(json.dumps(S))

# ------------------------------------------------------------------ debug plot
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

fig, ax = plt.subplots(figsize=(12, 12), dpi=110)


def draw(g, **kw):
    for q in getattr(g, 'geoms', [g]):
        x, y = q.exterior.xy
        ax.plot(x, y, **kw)
        for h in q.interiors:
            hx, hy = h.xy
            ax.plot(hx, hy, **kw)


draw(outer, color='k', lw=1)
draw(inner, color='orange', lw=0.8)
ax.plot(*np.vstack([cl, cl[:1]]).T, color='gray', lw=0.6, ls='--')
draw(body, color='tab:blue', lw=1.2)
draw(plate, color='tab:red', lw=1.2)
draw(sym(top_band), color='tab:green', lw=1.5)
draw(pod_r, color='tab:green', lw=1.5)
draw(mirror_x(pod_r), color='tab:green', lw=1.5)
for c in caps:
    for sgn in (1, -1):
        ax.add_patch(plt.Circle((sgn * c['x'], c['y']), c['r_cap'], fill=False, color='m'))
        ax.add_patch(plt.Circle((sgn * c['x'], c['y']), c['r_bore'], fill=False, color='c'))
for sgn in (1, -1):
    ax.add_patch(plt.Circle((sgn * S['knob']['x'], S['knob']['y']), S['knob']['r'], fill=False, color='r'))
for name in ('paddle_left_upper', 'paddle_left_lower'):
    e = np.asarray(S[name]['ext'])
    ax.plot(*np.vstack([e, e[:1]]).T, color='tab:purple')
    ax.plot(*(np.vstack([e, e[:1]]) * [-1, 1]).T, color='tab:purple')
for g in glyphs:
    draw(g, color='k', lw=0.6)
for st in S['spoke_h']['stations']:
    ax.plot([st[0], st[0]], [st[1] - st[2] / 2, st[1] + st[2] / 2], color='brown')
    ax.plot([-st[0], -st[0]], [st[1] - st[2] / 2, st[1] + st[2] / 2], color='brown')
for st in S['spoke_b']['stations']:
    ax.plot([-st[1], st[1]], [st[0], st[0]], color='brown')
ax.set_aspect('equal'); ax.grid(True, lw=0.3); ax.set_xlim(-175, 175); ax.set_ylim(-165, 175)
fig.savefig(str(O / 'shapes.png'), bbox_inches='tight')
print('wrote shapes.json + shapes.png')
