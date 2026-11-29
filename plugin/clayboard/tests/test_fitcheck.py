import itertools
import math

from fitcheck import fit, frame_distance, view_dir

T = {"x": 300, "y": 100, "z": 200}


def test_exact_fit_any_unit():
    r = fit((0.3, 0.1, 0.2), T)               # delivered in metres
    assert r["ok"] and abs(r["scale"] - 1000) < 1e-6 and max(r["axis_error"]) < 1e-9


def test_wrong_proportions_fail():
    r = fit((1, 1, 1), {"x": 300, "y": 100, "z": 100})
    assert not r["ok"] and "fit error" in r["reason"]


def test_swapped_axes_named():
    r = fit((100, 300, 200), T)               # length delivered on Y
    assert not r["ok"] and "wrong axes" in r["reason"]


def test_flat_part_fails_cleanly():
    r = fit((0.3, 0.0, 0.2), T)               # zero thickness on one axis
    assert not r["ok"]


def _project(p, direction, target, dist):
    """Pinhole projection of p for a camera at target + direction*dist looking at target, world +Z up."""
    f = [-c for c in direction]
    r = (f[1], -f[0], 0.0)                     # f x Z
    n = math.hypot(r[0], r[1])
    r = (r[0] / n, r[1] / n, 0.0)
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    cam = [t + d * dist for t, d in zip(target, direction)]
    v = [a - b for a, b in zip(p, cam)]
    z = sum(a * b for a, b in zip(v, f))
    return sum(a * b for a, b in zip(v, r)) / z, sum(a * b for a, b in zip(v, u)) / z


def test_frame_distance_fits_the_box_tightly():
    hx, hy, hz = 2.45, 1.05, 0.3                # widebody-size box, metres
    corners = list(itertools.product((-hx, hx), (-hy, hy), (-hz, hz)))
    th, tv = math.tan(math.radians(27)), math.tan(math.radians(21))
    for az, el in ((0, 10), (45, 30), (270, 10)):
        d = view_dir(az, el)
        D = frame_distance(corners, d, (0, 0, 0), th, tv, fill=0.85)
        xs, ys = zip(*(_project(c, d, (0, 0, 0), D) for c in corners))
        used = max(max(abs(x) for x in xs) / th, max(abs(y) for y in ys) / tv)
        assert abs(used - 0.85) < 1e-6          # the limiting axis uses exactly 85 % of the half frame


def test_frame_view_centres_and_fills():
    from fitcheck import frame_view
    hx, hy, hz = 0.075, 0.03, 0.065             # caliper-size box, metres
    corners = list(itertools.product((-hx, hx), (-hy, hy), (-hz, hz)))
    th, tv = math.tan(math.radians(27)), math.tan(math.radians(21))
    for az, el in ((0, 10), (225, 30)):
        d = view_dir(az, el)
        D, cx, cy = frame_view(corners, d, (0, 0, 0), th, tv, fill=0.85)
        xs, ys = zip(*(_project(c, d, (0, 0, 0), D) for c in corners))
        assert abs((max(xs) + min(xs)) / 2 - cx) < 1e-9 and abs((max(ys) + min(ys)) / 2 - cy) < 1e-9
        span = max((max(xs) - min(xs)) / (2 * th), (max(ys) - min(ys)) / (2 * tv))
        assert abs(span - 0.85) < 1e-6


def test_close_distance_pushes_camera_outside_box():
    from fitcheck import close_distance
    lo, hi = (-0.075, -0.05, -0.065), (0.075, 0.05, 0.065)       # 150 x 100 x 130 mm box, metres
    d = view_dir(45, 30)
    D = close_distance((0, 0, 0), d, lo, hi, base=0.02)           # centre focus: base distance is inside
    cam = [t + c * D for t, c in zip((0, 0, 0), d)]
    assert any(c < l or c > h for c, l, h in zip(cam, lo, hi))
    assert close_distance((0.075, 0, 0.065), d, lo, hi, base=0.3) == 0.3   # already outside: unchanged
