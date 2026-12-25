"""The photo kit: the mesh maker keeps its lines and fills the outline, a made panel exports and reads back clean, and
the camera solver finds a camera it was not told. Numbers only: no Blender, no AI, no pictures judged."""
import pathlib
import re
import subprocess
import sys

import numpy as np
import pytest

KIT = pathlib.Path(__file__).resolve().parent.parent / "photo_kit"
sys.path.insert(0, str(KIT))
import cdt  # noqa: E402


def _ring(points, start=0):
    k = np.arange(len(points))
    return np.stack([start + k, start + (k + 1) % len(points)], 1)


def _area(P, F):
    a, b = P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]]
    return (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2


def _edges(F):
    return {tuple(sorted((int(f[i]), int(f[(i + 1) % 3])))) for f in F for i in range(3)}


def _circle(r, n, at=(0, 0)):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.c_[np.cos(t), np.sin(t)] * r + at


def test_a_shape_with_a_notch_is_filled_exactly_and_keeps_its_edges():
    P = np.array([[0, 0], [4, 0], [4, 3], [2.2, 3], [2, .5], [1.8, 3], [0, 3]], float)
    V, F = cdt.triangulate(P, _ring(P))
    x, y = P.T
    want = abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
    assert len(V) == len(P) and _area(V, F).min() > 0
    assert _area(V, F).sum() == pytest.approx(want)
    assert {tuple(sorted(map(int, s))) for s in _ring(P)} <= _edges(F)


def test_a_hole_stays_open():
    A, B = _circle(2, 60), _circle(.7, 40, (.4, .2))
    V, F = cdt.triangulate(np.concatenate([A, B]), np.concatenate([_ring(A), _ring(B, 60)]), holes=[(.4, .2)])
    want = 60 / 2 * 4 * np.sin(2 * np.pi / 60) - 40 / 2 * .49 * np.sin(2 * np.pi / 40)
    assert _area(V, F).sum() == pytest.approx(want)


def test_a_line_across_the_middle_survives_and_the_triangles_are_even():
    edge = np.concatenate([np.c_[np.linspace(0, 1, 20, False), np.zeros(20)], np.c_[np.ones(10), np.linspace(0, .5, 10, False)],
                           np.c_[np.linspace(1, 0, 20, False), np.full(20, .5)], np.c_[np.zeros(10), np.linspace(.5, 0, 10, False)]])
    t = np.linspace(.1, .9, 17)
    line = np.c_[t, .25 + .08 * np.sin(6 * t)]
    S = np.concatenate([_ring(edge), np.stack([60 + np.arange(16), 61 + np.arange(16)], 1)])
    V, F = cdt.triangulate(np.concatenate([edge, line]), S, spacing=.05)
    assert np.allclose(V[:77], np.concatenate([edge, line]))            # given points first, in their order
    assert {tuple(sorted(map(int, s))) for s in S} <= _edges(F)
    assert _area(V, F).sum() == pytest.approx(.5)
    T = V[F]
    sides = np.linalg.norm(np.roll(T, -1, 1) - T, axis=2)
    a, b, c = np.sort(sides, 1).T
    smallest = np.degrees(np.arccos(np.clip((b * b + c * c - a * a) / (2 * b * c), -1, 1)))
    assert np.percentile(smallest, 5) > 20 and len(V) > 150


def test_a_panel_follows_its_guide_and_is_calm():
    import surf
    # a shallow bowl, 0.6 x 0.4 m: only its edges and one middle line are given
    def z(x, y):
        return .10 * (1 - (x / .5) ** 2) - .05 * (y / .4) ** 2
    x, y = np.linspace(-.3, .3, 31), np.linspace(-.2, .2, 21)
    line = lambda X, Y: np.c_[X, z(X, Y), Y]
    edges = [('front', line(x, np.full(31, .2))), ('right', line(np.full(21, .3), y[::-1])),
             ('back', line(x[::-1], np.full(31, -.2))), ('left', line(np.full(21, -.3), y))]
    p = surf.Panel(edges, lambda P: P[:, [0, 2]], (0, 1, 0), h=.02, guides=[(line(x[2:-2], np.zeros(27)), .01)])
    off = p.V[:, 1] - z(p.V[:, 0], p.V[:, 2])
    assert abs(off).max() < .004
    M = surf.Mesh()
    p.add_to(M)
    assert len(p.F) > 200 and M.get()


def test_the_kit_needs_nothing_that_is_not_in_the_requirements():
    """A library that is not free for every use (Triangle) was in the first draft; it must not come back."""
    have = {"numpy", "scipy", "PIL", "shapely", "cv2", "trimesh", "bpy", "mathutils"} | {p.stem for p in KIT.glob("*.py")}
    for p in KIT.glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert text.startswith("# SPDX-License-Identifier: Apache-2.0 OR GPL-3.0-or-later\n"), p.name
        for name in re.findall(r"^(?:import|from)\s+([A-Za-z_0-9]+)", text, re.M):
            assert name in have or name in sys.stdlib_module_names, (p.name, name)


@pytest.mark.parametrize("name", sorted(p.name for p in KIT.glob("*.py")
                                        if p.name not in ("surf.py", "cdt.py", "render.py", "assemble.py")))
def test_every_tool_explains_itself(name):
    r = subprocess.run([sys.executable, "-I", "-c", f"import sys, runpy; sys.path.insert(0, {str(KIT)!r}); "
                        f"sys.argv = [{name!r}, '--help']; runpy.run_path({str(KIT / name)!r}, run_name='__main__')"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "usage" in r.stdout.lower(), r.stderr[-600:]


def _sheet(bump):
    """Triangles and exact normals of a shallow bowl plus bump(x, z)"""
    import dots
    x, z = np.meshgrid(np.linspace(-.3, .3, 181), np.linspace(-.2, .2, 121))
    y = .1 * (1 - (x / .5) ** 2) - .05 * (z / .4) ** 2 + bump(x, z)
    gz, gx = np.gradient(y, z[:, 0], x[0])
    P, N = np.stack([x, y, z], -1).reshape(-1, 3), dots.unit(np.stack([-gx, np.ones_like(y), -gz], -1)).reshape(-1, 3)
    a = (np.arange(180) + np.arange(120)[:, None] * 181).ravel()
    F = np.concatenate([np.stack([a, a + 181, a + 1], 1), np.stack([a + 1, a + 181, a + 182], 1)])
    d, n, at, mesh, pixel = dots.look(P[F], N[F], np.zeros(len(F), int), (.3, 1, .5), 500)
    off = dots.wobble(dots.mirrored(d, n), mesh, pixel, 25)
    return off, dots.worst(off, at, pixel)


def test_the_reflection_test_sees_a_ripple_and_finds_a_dent():
    calm, _ = _sheet(lambda x, z: 0 * x)
    ripple, _ = _sheet(lambda x, z: .0001 * np.sin(x / .04 * 2 * np.pi))            # a tenth of a millimetre
    _, places = _sheet(lambda x, z: -.0006 * np.exp(-((x - .1) ** 2 + z ** 2) / 2 / .015 ** 2))
    assert np.nanpercentile(calm, 99) < .1 < .5 < np.sqrt(np.nanmean(ripple ** 2))
    assert places[0][0] > 4 * places[1][0] and np.hypot(places[0][1][0] - .1, places[0][1][2]) < .025


def test_a_clean_crease_is_not_called_a_wobble():
    crease, _ = _sheet(lambda x, z: -.3 * np.abs(x))
    assert np.isfinite(crease).mean() > .3 and np.nanpercentile(crease, 99) < .3


def test_a_texture_torn_at_the_seam_is_named_and_does_not_hang_the_check():
    """A tube whose last column of faces runs back over the whole picture instead of on past its edge"""
    import verify
    rows, cols = 400, 200
    a = np.arange(cols + 1) / cols
    u, v = np.meshgrid(a, np.linspace(0, .9, rows + 1))
    P = np.stack([np.cos(u * 2 * np.pi) * .1, v, np.sin(u * 2 * np.pi) * .1], -1).reshape(-1, 3)
    UV = np.stack([u, v], -1)
    k = (np.arange(cols) + np.arange(rows)[:, None] * (cols + 1)).ravel()
    F = np.concatenate([np.stack([k, k + cols + 1, k + 1], 1), np.stack([k + 1, k + cols + 1, k + cols + 2], 1)])
    T = P[F]
    area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
    assert verify.uv_faults(UV.reshape(-1, 2)[F], area)[3] == 0
    UV[:, -1, 0] = 0
    assert verify.uv_faults(UV.reshape(-1, 2)[F], area)[3] == 2 * rows
