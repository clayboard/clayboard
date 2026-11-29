"""Pure maths shared by tests and the Blender render script (no bpy).

Part frame: +X forward, +Y left, +Z up. fit() checks proportions against the exam sizes; view_dir() and
frame_distance() place the fixed cameras so any part, 0.15 m caliper to 4.9 m widebody, fills the frame.
"""
import itertools
import math

FAIL_ERR = 0.25
HINT_ERR = 0.10


def _fit_perm(measured, target, perm):
    m = [measured[i] for i in perm]
    if min(m) <= 0:
        return None
    s = math.exp(sum(math.log(t / v) for t, v in zip(target, m)) / 3)
    return s, [abs(v * s / t - 1) for t, v in zip(target, m)]


def fit(measured, sizes_mm: dict) -> dict:
    """Uniform scale from the delivered bbox extents to the exam sizes (mm) on the fixed axes."""
    target = [sizes_mm["x"], sizes_mm["y"], sizes_mm["z"]]
    s, err = _fit_perm(measured, target, (0, 1, 2)) or (0.0, [9.9, 9.9, 9.9])
    if max(err) <= FAIL_ERR:
        return {"ok": True, "scale": s, "axis_error": err, "reason": ""}
    reason = f"fit error {max(err):.0%} > {FAIL_ERR:.0%}"
    for perm in itertools.permutations(range(3)):
        r = _fit_perm(measured, target, perm)
        if perm != (0, 1, 2) and r and max(r[1]) < HINT_ERR:
            reason = f"delivered in wrong axes (looks like {perm}); {reason}"
            break
    return {"ok": False, "scale": s, "axis_error": err, "reason": reason}


def view_dir(az_deg, el_deg):
    """Unit vector from the target toward the camera. az 0 = in front (+X), 90 = left (+Y), el up."""
    a, e = math.radians(az_deg), math.radians(el_deg)
    return (math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))


def _basis(direction):
    f = [-c for c in direction]                          # camera forward
    r = (f[1], -f[0], 0.0)                               # forward x world Z
    n = math.hypot(r[0], r[1])
    if n < 1e-9:                                         # straight down / up: any right vector
        r, n = (0.0, -1.0, 0.0), 1.0
    r = (r[0] / n, r[1] / n, 0.0)
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    return r, u


def frame_distance(points, direction, target, tan_h, tan_v, fill=0.85):
    """Smallest camera distance along `direction` from `target` at which every point lies inside `fill`
    of the half frame (exact pinhole maths, camera rolled so world +Z is up)."""
    r, u = _basis(direction)
    best = 0.0
    for p in points:
        rel = [a - b for a, b in zip(p, target)]
        along = sum(a * b for a, b in zip(rel, direction))
        x = abs(sum(a * b for a, b in zip(rel, r)))
        y = abs(sum(a * b for a, b in zip(rel, u)))
        best = max(best, x / (tan_h * fill) + along, y / (tan_v * fill) + along)
    return best


def _project(points, direction, target, dist):
    r, u = _basis(direction)
    out = []
    for p in points:
        rel = [a - b for a, b in zip(p, target)]
        z = dist - sum(a * b for a, b in zip(rel, direction))
        out.append((sum(a * b for a, b in zip(rel, r)) / z, sum(a * b for a, b in zip(rel, u)) / z))
    return out


def frame_view(points, direction, target, tan_h, tan_v, fill=0.85):
    """Camera distance and lens shift that centre the projected points and make them span `fill` of the
    frame on the limiting axis. Returns (dist, cx, cy): cx, cy = projected centre in tan units (x / depth),
    which the camera's lens shift moves to the middle of the frame. Perspective is unchanged by the shift."""
    def need(dist):
        pr = _project(points, direction, target, dist)
        xs, ys = [q[0] for q in pr], [q[1] for q in pr]
        return max((max(xs) - min(xs)) / (2 * tan_h), (max(ys) - min(ys)) / (2 * tan_v)), xs, ys

    far = frame_distance(points, direction, target, tan_h, tan_v, fill)     # span <= fill here
    near = max(sum((a - b) * c for a, b, c in zip(p, target, direction)) for p in points)
    near += 1e-6 * max(far, 1e-9)
    for _ in range(80):                                                     # span falls as dist grows
        mid = (near + far) / 2
        if need(mid)[0] > fill:
            near = mid
        else:
            far = mid
    _, xs, ys = need(far)
    return far, (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2


def close_distance(target, direction, lo, hi, base, margin=0.02):
    """Close-up camera distance: `base`, pushed out along `direction` until the camera is outside the part's
    bbox [lo, hi] by `margin` of the bbox diagonal (a focus point inside or at the centre of the part would
    otherwise put the camera inside the part)."""
    diag = math.dist(lo, hi)
    t_exit = math.inf
    for t, d, l, h in zip(target, direction, lo, hi):
        if abs(d) > 1e-12:
            t_exit = min(t_exit, ((h if d > 0 else l) - t) / d)
    if t_exit == math.inf or t_exit < 0:                       # target already outside on that ray
        return base
    inside = all(l <= t <= h for t, l, h in zip(target, lo, hi))
    if not inside:
        return base
    return max(base, t_exit + margin * diag)
