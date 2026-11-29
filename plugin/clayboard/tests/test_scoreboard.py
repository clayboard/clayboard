import datetime as dt
import json

import scoreboard


def _part(status="done", overall=7.0, minutes=12.5, turns=40, solids=3, open_edges=0):
    grade = {"status": "graded", "overall": overall, "spread": 1, "unstable": False} if overall is not None else None
    return {"status": status, "turns": turns, "minutes": minutes, "contaminated": False,
            "hygiene": {"solids": solids, "open_edges": open_edges, "triangles": 1000},
            "renders": ["caliper/renders/front.png"], "resume": False, "grade": grade}


def write_run(runs, run_id, contestant="claude-fable-5-2", mode="cold", grader="g1", exam="v1",
              started="2026-11-12T10:00:00+00:00", overall=6.5, drift=False, parts=None, calibration=False):
    d = runs / run_id
    d.mkdir(parents=True)
    data = {"run_id": run_id, "contestant": contestant, "model": "m", "mode": mode, "exam_version": exam,
            "grader_version": grader, "started": started, "finished": started, "calibration": calibration,
            "parts": parts if parts is not None else {"caliper": _part()},
            "overall": overall, "overall_counted": ["caliper"], "excluded": {}, "grader_drift": drift}
    (d / "run.json").write_text(json.dumps(data), encoding="utf-8")
    return d


def test_two_grader_versions_two_groups(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", grader="g1")
    write_run(runs, "r2", grader="g2", started="2026-11-13T10:00:00+00:00")
    board = scoreboard.build(runs)
    keys = sorted((g["exam_version"], g["grader_version"]) for g in board["groups"])
    assert keys == [("v1", "g1"), ("v1", "g2")]
    assert all(len(g["runs"]) == 1 for g in board["groups"])


def test_drift_run_off_line_but_listed(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", started="2026-11-12T10:00:00+00:00", overall=5)
    write_run(runs, "r2", started="2026-11-13T10:00:00+00:00", overall=9, drift=True)
    write_run(runs, "r3", started="2026-11-14T10:00:00+00:00", overall=6)
    board = scoreboard.build(runs)
    (g,) = board["groups"]
    assert [r["run_id"] for r in g["runs"]] == ["r1", "r2", "r3"]
    (line,) = g["lines"]
    assert line["contestant"] == "claude-fable-5-2" and line["mode"] == "cold"
    assert [p["run_id"] for p in line["points"]] == ["r1", "r3"]
    assert [p["run_id"] for p in line["hollow"]] == ["r2"]
    page = scoreboard.render_html(board)
    assert "r2" in page and "drift" in page.lower()


def test_html_has_every_contestant_and_no_external_script(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", contestant="claude-fable-5-2")
    write_run(runs, "r2", contestant="codex-gpt-6", mode="warm")
    page = scoreboard.render_html(scoreboard.build(runs))
    assert "claude-fable-5-2" in page and "codex-gpt-6" in page
    assert "<script src=" not in page.lower()
    assert "stroke-dasharray" in page                       # warm line is dashed
    assert "runs/r1/caliper/renders/" in page


def test_hostile_names_escaped(tmp_path):
    runs = tmp_path / "runs"
    evil = '<script>alert("x")</script>'
    write_run(runs, "r1", contestant=evil, parts={'<img src=x onerror=1>': _part()})
    page = scoreboard.render_html(scoreboard.build(runs))
    assert "<script>alert" not in page
    assert "<img src=x" not in page
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in page


def test_part_table_fields(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", parts={"caliper": _part(minutes=12.5, turns=40, solids=3, open_edges=7),
                                 "wheel": _part(status="failed: cap", overall=None)})
    board = scoreboard.build(runs)
    rows = {r["part"]: r for r in board["groups"][0]["runs"][0]["parts"]}
    assert rows["caliper"] == {"part": "caliper", "score": 7.0, "status": "done", "minutes": 12.5, "turns": 40,
                               "solids": 3, "open_edges": 7, "renders": "runs/r1/caliper/renders/"}
    assert rows["wheel"]["score"] == 0 and rows["wheel"]["status"] == "failed: cap"


def test_empty_and_calibration_ignored(tmp_path):
    runs = tmp_path / "runs"
    assert scoreboard.build(runs)["groups"] == []           # missing dir is fine
    write_run(runs, "cal", calibration=True)
    board = scoreboard.build(runs)
    assert board["groups"] == []
    page = scoreboard.render_html(board)
    assert "No runs yet" in page and "<svg" not in page


def test_write_outputs(tmp_path):
    runs = tmp_path / "bench" / "runs"
    write_run(runs, "r1")
    out = tmp_path / "bench"
    scoreboard.write(runs, out)
    data = json.loads((out / "scoreboard.json").read_text(encoding="utf-8"))
    assert data["groups"][0]["runs"][0]["run_id"] == "r1"
    assert (out / "scoreboard.html").read_text(encoding="utf-8").startswith("<!doctype html>")


def test_prompt_versions_are_separate_lines(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", started="2026-11-12T10:00:00+00:00", overall=5)            # legacy: no build_prompt_sha
    d = write_run(runs, "r2", started="2026-11-12T12:00:00+00:00", overall=7)
    j = json.loads((d / "run.json").read_text(encoding="utf-8"))
    j["build_prompt_sha"] = "abcd1234"
    (d / "run.json").write_text(json.dumps(j), encoding="utf-8")
    board = scoreboard.build(runs)
    (g,) = board["groups"]
    assert [(ln["contestant"], ln["mode"], ln["prompt"]) for ln in g["lines"]] == [
        ("claude-fable-5-2", "cold", "p1"), ("claude-fable-5-2", "cold", "p2")]
    assert [p["run_id"] for p in g["lines"][1]["points"]] == ["r2"]
    page = scoreboard.render_html(board)
    assert "prompt p1" in page and "prompt p2" in page and "abcd1234" in page


def test_prompt_labels_follow_first_use_and_same_sha_shares_a_label(tmp_path):
    runs = tmp_path / "runs"
    for rid, day, sha in (("a", 13, "bbbb"), ("b", 12, "aaaa"), ("c", 14, "aaaa")):
        d = write_run(runs, rid, started=f"2026-11-{day}T10:00:00+00:00")
        j = json.loads((d / "run.json").read_text(encoding="utf-8"))
        j["build_prompt_sha"] = sha
        (d / "run.json").write_text(json.dumps(j), encoding="utf-8")
    runs_by_id = {r["run_id"]: r for r in scoreboard.load_runs(runs)}
    assert {k: r["prompt"] for k, r in runs_by_id.items()} == {"a": "p3", "b": "p2", "c": "p2"}


def test_contexts_are_separate_labelled_lines(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", overall=5)                                         # legacy: no context = scratch
    d = write_run(runs, "r2", started="2026-11-13T10:00:00+00:00", overall=7)
    j = json.loads((d / "run.json").read_text(encoding="utf-8"))
    j["context"] = "other"
    (d / "run.json").write_text(json.dumps(j), encoding="utf-8")
    (g,) = scoreboard.build(runs)["groups"]
    assert [(ln["contestant"], ln["mode"], ln["prompt"], ln["context"]) for ln in g["lines"]] == [
        ("claude-fable-5-2", "cold", "p1", "other"), ("claude-fable-5-2", "cold", "p1", "scratch")]
    assert {r["run_id"]: r["context"] for r in g["runs"]} == {"r1": "scratch", "r2": "other"}
    page = scoreboard.render_html(scoreboard.build(runs))
    assert "cold, prompt p1, other" in page and "cold, prompt p1, from scratch" in page


def test_legend_labels_fit_inside_the_chart(tmp_path):
    """Seen on the first live run: the legend sat in a narrow side margin and its text was cut off."""
    import re
    runs = tmp_path / "runs"
    write_run(runs, "r1", contestant="claude-fable-5-2", overall=7)
    write_run(runs, "r2", contestant="a-much-longer-contestant-name-than-usual", mode="warm", overall=5)
    page = scoreboard.render_html(scoreboard.build(runs))
    w, h = map(float, re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', page).groups())
    labels = re.findall(r'<text class="lg" x="([\d.]+)" y="([\d.]+)">([^<]+)</text>', page)
    assert len(labels) == 2
    for x, y, text in labels:
        assert float(x) + len(text) * 6.5 <= w, text      # about 6.5 px a letter at the legend's 11 px
        assert float(y) <= h - 2


def _intro(page):
    return page.split('<p class="muted">', 1)[1].split("</p>", 1)[0]


def test_the_page_explains_only_what_it_shows(tmp_path):
    """Seen on the first live run: the page explained warm runs and an on-car context. This runner builds cold,
    from photos and sizes only, so a reader looked for a dashed line that can never be there."""
    runs = tmp_path / "runs"
    write_run(runs, "r1")
    intro = _intro(scoreboard.render_html(scoreboard.build(runs)))
    assert "warm" not in intro and "dashed" not in intro and "on-car" not in intro
    assert "prompt p1, p2" in intro and "Hollow dots" in intro and "failed parts count 0" in intro


def test_a_dashed_line_is_explained_when_one_is_drawn(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1")
    write_run(runs, "r2", mode="warm")
    intro = _intro(scoreboard.render_html(scoreboard.build(runs)))
    assert "warm = dashed" in intro


def test_a_second_context_is_explained_when_one_is_listed(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1")
    d = write_run(runs, "r2", started="2026-11-13T10:00:00+00:00")
    j = json.loads((d / "run.json").read_text(encoding="utf-8"))
    j["context"] = "other"
    (d / "run.json").write_text(json.dumps(j), encoding="utf-8")
    intro = _intro(scoreboard.render_html(scoreboard.build(runs)))
    assert "from scratch = photos + size" in intro and "on-car" not in intro


def test_the_run_line_names_the_contestant_once(tmp_path):
    """Seen on the first live run: 'claude-fable-5-2 . cold . from scratch . claude-fable-5-2'. A contestant
    whose id is its model's name is named once; a different model name is still shown."""
    runs = tmp_path / "runs"
    for rid, model in (("r1", "claude-fable-5-2"), ("r2", "some-other-model")):
        d = write_run(runs, rid, contestant="claude-fable-5-2")
        j = json.loads((d / "run.json").read_text(encoding="utf-8"))
        j["model"] = model
        (d / "run.json").write_text(json.dumps(j), encoding="utf-8")
    page = scoreboard.render_html(scoreboard.build(runs))
    lines = {s.split("</h3>", 1)[0].split("<h3>", 1)[1]: s.split("<table>", 1)[0].split("</h3>", 1)[1]
             for s in page.split('<section class="run">')[1:]}
    assert lines["r1"].count("claude-fable-5-2") == 1
    assert lines["r2"].count("claude-fable-5-2") == 1 and "some-other-model" in lines["r2"]


CT = dt.timezone(dt.timedelta(hours=-6))


def test_the_page_shows_this_pcs_clock_not_utc(tmp_path):
    """Seen live 2026-11-13: a run named 2026-11-12-... (started 23:51 at home) read `2026-11-13T05:51` on the
    page. The page shows the PC's own clock; the data file beside it keeps UTC."""
    runs = tmp_path / "runs"
    write_run(runs, "2026-11-12-claude-cold", started="2026-11-13T05:51:00+00:00")
    board = scoreboard.build(runs)
    board["generated"] = "2026-11-13T06:02:00+00:00"
    page = scoreboard.render_html(board, tz=CT)
    assert "2026-11-12 23:51" in page and "2026-11-13T05:51" not in page
    assert "Generated 2026-11-13 00:02" in page and "+00:00" not in page
    assert ">2026-11-12</text>" in page and ">2026-11-13</text>" not in page      # the chart's day label too
    assert board["groups"][0]["runs"][0]["date"] == "2026-11-13T05:51:00+00:00"


def test_the_page_says_whose_clock_its_times_are_on(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1")
    assert "this PC's clock" in _intro(scoreboard.render_html(scoreboard.build(runs), tz=CT))


def test_a_run_with_no_start_time_keeps_the_day_in_its_name(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "2026-11-12-claude-cold", started="")
    page = scoreboard.render_html(scoreboard.build(runs), tz=CT)
    assert "2026-11-12 &middot; overall" in page and "2026-11-11" not in page


def test_the_written_page_uses_this_pcs_own_zone(tmp_path):
    runs = tmp_path / "runs"
    write_run(runs, "r1", started="2026-11-13T05:51:00+00:00")
    scoreboard.write(runs, tmp_path / "out")
    want = dt.datetime(2026, 11, 13, 5, 51, tzinfo=dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    assert want in (tmp_path / "out" / "scoreboard.html").read_text(encoding="utf-8")
