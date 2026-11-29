"""Scoreboard: every <home>/runs/*/run.json -> scoreboard.json + scoreboard.html (one static page).

Started by cli.py:   scoreboard.py

Runs are grouped by (exam_version, grader_version): only runs graded the same way share a chart. One line per
contestant + mode + build prompt + context (cold solid, warm dashed; prompt p1 = runs before build_prompt_sha was
recorded, p2, p3... = each later prompt sha in order of first use; context "from scratch" = photos + size only, the
only one this runner builds), x = run start date, y = run overall 0-10. A run flagged grader_drift is drawn hollow
and left off the line, but listed. Calibration runs (calibration_dir, or run.json.calibration) are never read. The
page has no scripts and opens from disk. Its opening lines explain only what the page shows: this runner builds
cold and from scratch, so a dashed line or a second context is explained only when a run.json holds one.
Times: run.json and scoreboard.json hold UTC; the page shows them on this PC's clock (clock.local), because a run's
name carries the local day and a UTC time beside it can read as the day after.
"""
import datetime as dt
import html
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import clock  # noqa: E402
import paths  # noqa: E402

UNGRADED = "ungraded"
CONTEXT_LABEL = {"scratch": "from scratch"}


def _e(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _part_row(run_id: str, pid: str, p: dict) -> dict:
    g = p.get("grade") or {}
    status = p.get("status") or ""
    if p.get("contaminated"):
        status = "contaminated"
    elif status.startswith("failed"):
        pass
    elif p.get("resume") or status == "paused":
        status = "paused"
    elif status == "done" and g.get("status") != "graded":
        status = f"done ({g.get('status') or 'not graded'})"
    if (p.get("status") or "").startswith("failed") and not p.get("contaminated"):
        score = 0                                    # grade.run_overall: failed parts count 0
    elif g.get("status") == "graded" and not p.get("contaminated"):
        score = _num(g.get("overall"))
    else:
        score = None
    hyg = p.get("hygiene") or {}
    return {"part": pid, "score": score, "status": status, "minutes": _num(p.get("minutes")),
            "turns": _num(p.get("turns")), "solids": _num(hyg.get("solids")),
            "open_edges": _num(hyg.get("open_edges")), "renders": f"runs/{run_id}/{pid}/renders/"}


def _date(run: dict) -> str:
    s = run.get("started") or ""
    try:
        return dt.datetime.fromisoformat(s).isoformat()
    except ValueError:
        return s or run.get("run_id", "")[:10]


def load_runs(runs_dir) -> list[dict]:
    runs_dir = pathlib.Path(runs_dir)
    out = []
    if not runs_dir.is_dir():
        return out
    for f in sorted(runs_dir.glob("*/run.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            print(f"skipped {f}: {err}", file=sys.stderr)
            continue
        if data.get("calibration"):
            continue
        run_id = data.get("run_id") or f.parent.name
        parts = data.get("parts") or {}
        out.append({"run_id": run_id, "contestant": data.get("contestant") or "", "model": data.get("model") or "",
                    "mode": data.get("mode") or "cold", "context": data.get("context") or "scratch",
                    "exam_version": data.get("exam_version") or "",
                    "grader_version": data.get("grader_version") or UNGRADED, "date": _date(data),
                    "overall": _num(data.get("overall")), "grader_drift": bool(data.get("grader_drift")),
                    "excluded": data.get("excluded") or {}, "prompt_sha": data.get("build_prompt_sha") or "",
                    "parts": [_part_row(run_id, pid, p) for pid, p in parts.items()]})
    _label_prompts(out)
    return out


def _label_prompts(runs: list[dict]) -> None:
    """prompt = 'p1' for runs without build_prompt_sha (before versions were recorded); each distinct sha after
    that gets p2, p3, ... in order of its first run."""
    first = {}
    for r in sorted(runs, key=lambda r: (r["date"], r["run_id"])):
        if r["prompt_sha"]:
            first.setdefault(r["prompt_sha"], len(first) + 2)
    for r in runs:
        r["prompt"] = f'p{first[r["prompt_sha"]]}' if r["prompt_sha"] else "p1"


def build(runs_dir) -> dict:
    groups = {}
    for r in load_runs(runs_dir):
        groups.setdefault((r["exam_version"], r["grader_version"]), []).append(r)
    result = []
    for (exam, grader), runs in sorted(groups.items()):
        runs.sort(key=lambda r: (r["date"], r["run_id"]))
        lines = {}
        for r in runs:
            line = lines.setdefault((r["contestant"], r["mode"], r["prompt"], r["context"]),
                                    {"contestant": r["contestant"], "mode": r["mode"], "prompt": r["prompt"],
                                     "context": r["context"], "points": [], "hollow": []})
            if r["overall"] is None:
                continue
            pt = {"run_id": r["run_id"], "date": r["date"], "overall": r["overall"]}
            line["hollow" if r["grader_drift"] else "points"].append(pt)
        result.append({"exam_version": exam, "grader_version": grader, "runs": runs,
                       "lines": [lines[k] for k in sorted(lines)]})
    return {"generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "groups": result}


# ---------------------------------------------------------------- html

W, H, L, R, T, B = 760, 300, 44, 16, 16, 40     # the legend sits under the plot, one full-width row per line
LEGEND_ROW = 18
SHADES = ("#111", "#555", "#888", "#333", "#aaa", "#777")


def _ts(s: str) -> float:
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return 0.0
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.timestamp()


def _chart(group: dict, tz=None) -> str:
    pts = [p for ln in group["lines"] for p in ln["points"] + ln["hollow"]]
    if not pts:
        return '<p class="muted">No graded runs in this group yet.</p>'
    xs = [_ts(p["date"]) for p in pts]
    lo, hi = min(xs), max(xs)
    pw, ph = W - L - R, H - T - B

    def x(p):
        return L + (pw / 2 if hi == lo else (_ts(p["date"]) - lo) / (hi - lo) * pw)

    def y(v):
        return T + (1 - max(0, min(10, v)) / 10) * ph

    full_h = H + LEGEND_ROW * len(group["lines"]) + 6
    s = [f'<svg viewBox="0 0 {W} {full_h}" role="img" aria-label="Overall score over time">']
    for v in range(0, 11, 2):
        s.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                 f'<text class="ax" x="{L - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    seen = {}
    for p in sorted(pts, key=lambda p: p["date"]):
        seen.setdefault(clock.local(p["date"], tz)[:10], p)
    for day, p in seen.items():
        s.append(f'<text class="ax" x="{x(p):.1f}" y="{H - B + 18}" text-anchor="middle">{_e(day)}</text>')
    for i, ln in enumerate(group["lines"]):
        c = SHADES[i % len(SHADES)]
        dash = ' stroke-dasharray="6 4"' if ln["mode"] == "warm" else ""
        label = f'{ln["contestant"]} ({ln["mode"]}, prompt {ln["prompt"]}, {_ctx(ln["context"])})'
        if len(ln["points"]) > 1:
            d = " ".join(f"{x(p):.1f},{y(p['overall']):.1f}" for p in ln["points"])
            s.append(f'<polyline fill="none" stroke="{c}" stroke-width="2"{dash} points="{d}"/>')
        for p in ln["points"]:
            s.append(f'<circle cx="{x(p):.1f}" cy="{y(p["overall"]):.1f}" r="4" fill="{c}">'
                     f'<title>{_e(p["run_id"])}: {p["overall"]:.1f}</title></circle>')
        for p in ln["hollow"]:
            s.append(f'<circle cx="{x(p):.1f}" cy="{y(p["overall"]):.1f}" r="5" fill="none" stroke="{c}" '
                     f'stroke-width="1.5"><title>{_e(p["run_id"])}: {p["overall"]:.1f} (grader drift, off the line)'
                     f'</title></circle>')
        ly = H + 12 + i * LEGEND_ROW
        s.append(f'<line x1="{L}" x2="{L + 24}" y1="{ly - 4}" y2="{ly - 4}" stroke="{c}" '
                 f'stroke-width="2"{dash}/><text class="lg" x="{L + 30}" y="{ly}">{_e(label)}</text>')
    s.append("</svg>")
    return "".join(s)


def _ctx(context: str) -> str:
    return CONTEXT_LABEL.get(context, context)


def _cell(v, fmt="{:g}") -> str:
    return "&ndash;" if v is None else _e(fmt.format(v))


def _run_section(r: dict, tz=None) -> str:
    overall = "&ndash;" if r["overall"] is None else f'{r["overall"]:.1f}'
    flags = ' <span class="tag">grader drift: off the line</span>' if r["grader_drift"] else ""
    rows = []
    for p in r["parts"]:
        cls = ' class="err"' if p["status"].startswith(("failed", "contaminated")) else ""
        rows.append(f'<tr><td>{_e(p["part"])}</td><td class="n">{_cell(p["score"])}</td>'
                    f'<td{cls}>{_e(p["status"])}</td>'
                    f'<td class="n">{_cell(p["minutes"], "{:.1f}")}</td><td class="n">{_cell(p["turns"])}</td>'
                    f'<td class="n">{_cell(p["solids"])}</td><td class="n">{_cell(p["open_edges"])}</td>'
                    f'<td><a href="{_e(p["renders"])}">renders</a></td></tr>')
    excl = ""
    if r["excluded"]:
        excl = '<p class="muted">Excluded from overall: ' + ", ".join(
            f"{_e(k)} ({_e(v)})" for k, v in r["excluded"].items()) + "</p>"
    model = "" if r["model"] in ("", r["contestant"]) else f'{_e(r["model"])} &middot; '    # never the name twice
    return (f'<section class="run"><h3>{_e(r["run_id"])}{flags}</h3>'
            f'<p class="muted">{_e(r["contestant"])} &middot; {_e(r["mode"])} &middot; {_e(_ctx(r["context"]))} '
            f'&middot; {model}'
            f'prompt {_e(r["prompt"])}{" (" + _e(r["prompt_sha"]) + ")" if r["prompt_sha"] else ""} &middot; '
            f'{_e(clock.local(r["date"], tz))} &middot; overall <b>{overall}</b></p>{excl}'
            '<table><thead><tr><th>Part</th><th>Score</th><th>Status</th><th>Minutes</th><th>Turns</th>'
            '<th>Solids</th><th>Open edges</th><th></th></tr></thead><tbody>' + "".join(rows) +
            "</tbody></table></section>")


CSS = """
:root{--bg:#fff;--fg:#111;--mut:#666;--line:#ddd;--err:#c0392b}
@media (prefers-color-scheme:dark){:root{--bg:#0b0b0b;--fg:#eee;--mut:#999;--line:#2a2a2a;--err:#e74c3c}
svg circle,svg polyline,svg line[stroke]{filter:invert(1)}}
body{margin:0;padding:24px 16px;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
main{max-width:960px;margin:0 auto}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px}
h3{font-size:14px;margin:20px 0 2px}.muted{color:var(--mut);margin:2px 0 8px}
svg{width:100%;height:auto;display:block}.grid{stroke:var(--line)}.ax,.lg{fill:var(--mut);font-size:11px}
.lg{fill:var(--fg)}table{border-collapse:collapse;width:100%;overflow-x:auto;display:block}
th,td{padding:4px 10px 4px 0;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
th{color:var(--mut);font-weight:500}.n{text-align:right}.err{color:var(--err)}a{color:var(--fg)}
.tag{font-weight:400;color:var(--mut);border:1px solid var(--line);border-radius:4px;padding:0 6px;font-size:12px}
"""


def _intro(board: dict, tz=None) -> str:
    """What the page's marks mean, and nothing the page does not show."""
    lines = [ln for g in board["groups"] for ln in g["lines"]]
    made = _e(clock.local(board.get("generated", ""), tz))
    said = [f"Generated {made} (times are on this PC's clock). Overall 0-10 per run (failed parts count 0).",
            "One line per contestant and build prompt version (prompt p1, p2, ...)."]
    if any(ln["mode"] == "warm" for ln in lines):
        said.append("Cold = solid line, warm = dashed.")
    if any(ln["context"] != "scratch" for ln in lines):
        said.append("Each context has its own line (from scratch = photos + size only).")
    said.append("Hollow dots = grader drift, left off the line.")
    return '<p class="muted">' + " ".join(said) + "</p>"


def render_html(board: dict, tz=None) -> str:
    """tz: the zone times are shown in (None = this PC's own; tests name one)."""
    body = ["<h1>3D bench scoreboard</h1>", _intro(board, tz)]
    if not board["groups"]:
        body.append('<p>No runs yet.</p>')
    for g in board["groups"]:
        body.append(f'<h2>Exam {_e(g["exam_version"])} &middot; grader {_e(g["grader_version"])}</h2>')
        body.append(_chart(g, tz))
        body.extend(_run_section(r, tz) for r in reversed(g["runs"]))
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Bench scoreboard</title><style>{CSS}</style></head><body><main>"
            + "".join(body) + "</main></body></html>\n")


def write(runs_dir=None, out_dir=None) -> dict:
    runs_dir = pathlib.Path(runs_dir or paths.RUNS_DIR)
    out_dir = pathlib.Path(out_dir or paths.SCOREBOARD_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    board = build(runs_dir)
    for name, text in (("scoreboard.json", json.dumps(board, indent=2)), ("scoreboard.html", render_html(board))):
        tmp = out_dir / (name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(out_dir / name)
    return board


def main(argv=None) -> int:
    board = write()
    n = sum(len(g["runs"]) for g in board["groups"])
    print(f"scoreboard: {n} runs in {len(board['groups'])} groups -> {paths.SCOREBOARD_DIR / 'scoreboard.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
