import datetime as dt
import json
import pathlib
import sys

import pytest
import trimesh
from PIL import Image

import harness
import iou
import paths
import render
import run
import settings
import usage
from exam import freeze_exam
from render import VIEWS

PARTS = ("caliper", "wheel")
BUDGET = {"runs_per_week": 3, "part_max_turns": 60, "part_max_minutes": 45}


def make_exam(root):
    v = root / "packs" / "v1"
    for pid in PARTS:
        d = v / pid
        (d / "photos").mkdir(parents=True)
        (d / "photos" / "a.jpg").write_bytes(b"A" + pid.encode())
        (d / "photos" / "h.jpg").write_bytes(b"H" + pid.encode())
        (d / "exam.json").write_text(json.dumps({
            "part_id": pid, "part_type": pid, "product": f"Test {pid}",
            "sizes_mm": {"x": 100, "y": 50, "z": 80}, "sizes_source": "test",
            "builder_photos": ["photos/a.jpg"], "heldout_photos": ["photos/h.jpg"],
            "cameras": {}, "focus_points_mm": [[0, 0, 0]] * 3, "hashes": {}}))
    (v / "pack.json").write_text(json.dumps({"id": "v1", "title": "test", "kind": "open", "licence": "CC0-1.0",
                                             "contamination_words": ["secret-cad-folder"]}), encoding="utf-8")
    freeze_exam(v)
    return v


@pytest.fixture
def env(tmp_path, monkeypatch):
    make_exam(tmp_path)
    monkeypatch.setattr(paths, "BUILTIN_PACKS", tmp_path / "packs")
    monkeypatch.setattr(paths, "USER_PACKS", tmp_path / "user-packs")
    monkeypatch.setattr(paths, "CALIBRATION_DIR", tmp_path / "calibration")
    monkeypatch.setattr(paths, "PACKETS_ROOT", tmp_path / "tmp" / "b3g")
    monkeypatch.setattr(paths, "BLENDER", pathlib.Path(sys.executable))     # any file that exists
    monkeypatch.setattr(settings, "budget", lambda home_dir=None: dict(BUDGET))
    monkeypatch.setattr(paths, "JOBS_ROOT", tmp_path / "bench-tmp" / "jobs")
    monkeypatch.setattr(paths, "USAGE_LOG", tmp_path / "usage-log.json")
    monkeypatch.setattr(paths, "RUNS_DIR", tmp_path / "runs")
    calls = []
    plan = {}          # part_id -> {"status": ..., "log": ...}

    def fake_builder(contestant, exam, job, max_turns, max_minutes):
        calls.append(("builder", exam["part_id"], job, paths.USAGE_LOG.read_text(encoding="utf-8")))
        p = plan.get(exam["part_id"], {})
        (job / "builder-log.txt").write_text(p.get("log", "clean log"), encoding="utf-8")
        status = p.get("status", "done")
        if status == "done":
            (job / "out").mkdir(exist_ok=True)
            trimesh.creation.box(extents=[100, 80, 50]).export(job / "out" / "part.glb")
        return {"status": status, "turns": 3, "minutes": 0.1}

    def fake_render(glb, out_dir, sizes, focus, only=None, timeout_s=900):
        out_dir.mkdir(parents=True, exist_ok=True)
        pngs = []
        for v in VIEWS:
            Image.new("RGB", (4, 4)).save(out_dir / f"{v}.png")
            pngs.append(out_dir / f"{v}.png")
        return {"ok": True, "scale": 1.0}, pngs

    monkeypatch.setattr(harness, "run_builder", fake_builder)
    monkeypatch.setattr(render, "render_views", fake_render)
    monkeypatch.setattr(iou, "heldout_iou", lambda glb, exam, out: {p: "skipped" for p in exam["heldout_photos"]})
    return {"tmp": tmp_path, "calls": calls, "plan": plan}


def read_run(env):
    (d,) = list((env["tmp"] / "runs").iterdir())
    return d, json.loads((d / "run.json").read_text(encoding="utf-8"))


def _all_needles(hits):
    """A non-empty hit list, every hit one of the runner's needles (or an escape)."""
    n = run.needles()
    return bool(hits) and all(h in n or h == "escape: /.." for h in hits)


def test_run_json_one_entry_per_part(env):
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"]) == 0
    d, j = read_run(env)
    assert sorted(j["parts"]) == list(PARTS) and j["mode"] == "cold" and j["model"] == "claude-fable-5-2"
    assert j["finished"] and j["grader_version"] is None and j["calibration"] is False
    for pid, p in j["parts"].items():
        assert p["status"] == "done" and p["hygiene"]["triangles"] == 12 and p["alignment"]["ok"]
        assert len(p["renders"]) == 8 and p["contaminated"] is False and p["resume"] is False
        assert (d / pid / "part.glb").exists()


def test_job_folders_outside_runs(env):
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    jobs = [c[2] for c in env["calls"]]
    assert all(paths.JOBS_ROOT in j.parents for j in jobs)
    assert not any(paths.RUNS_DIR in j.parents for j in jobs)
    assert all((j / "BRIEF.md").exists() and not (j / "photos" / "h.jpg").exists() for j in jobs)


def tool_use(name, **inp):
    """One stream-json line: an assistant message with one tool call."""
    return json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": inp}]}}) + "\n"


def tool_result(text):
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": text}]}}) + "\n"


def test_contaminated_log_flags_part(env):
    env["plan"]["wheel"] = {"log": tool_use("Read", file_path=str(paths.RUNS_DIR / "other-run" / "wheel" / "part.glb"))}
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    _, j = read_run(env)
    assert j["parts"]["wheel"]["contaminated"] is True and j["parts"]["caliper"]["contaminated"] is False
    assert _all_needles(j["parts"]["wheel"]["contamination"])
    assert run._norm(paths.RUNS_DIR) in j["parts"]["wheel"]["contamination"]


def test_allowed_tool_paths_are_not_contamination():
    look = paths.TOOL_DIR / "look.py"
    bash = paths.TOOL_DIR.as_posix()
    log = (tool_use("Bash", command=f'py "{look}" out/part.glb front x.png')
           + tool_use("Bash", command=f"py /{bash[0].lower()}/{bash[3:]}/look.py out/part.glb side y.png"))
    assert run.contamination(log, allowed=[paths.TOOL_DIR]) == []
    hits = run.contamination(tool_use("Bash", command=f"cat {paths.BUILTIN_PACKS.as_posix()}/v1/x/photos/h.jpg"),
                             allowed=[paths.TOOL_DIR])
    assert _all_needles(hits) and run._norm(paths.BUILTIN_PACKS) in hits


def test_echoed_method_text_in_a_tool_result_is_not_contamination():
    """An honest builder reads the method file; its text comes back as a tool_result, and that text could name a
    forbidden folder. Only tool INPUTS count."""
    method = paths.TOOL_DIR / "prompts" / "method.md"
    echoed = method.read_text(encoding="utf-8") + f"\nsee {paths.RUNS_DIR / 'r1' / 'run.json'}\n"
    assert run.contamination(tool_use("Bash", command=echoed)) != []     # as an input it would count
    log = tool_use("Read", file_path=str(method)) + tool_result(echoed)
    assert run.contamination(log, allowed=run._allowed_paths()) == []


def test_codex_tool_inputs_are_scanned():
    line = json.dumps({"type": "item.completed", "item": {"type": "command_execution",
                                                          "command": f"type {paths.RUNS_DIR / 'r1' / 'a.py'}"}})
    change = json.dumps({"type": "item.completed", "item": {"type": "file_change", "changes": [
        {"path": f"{paths.JOBS_ROOT.as_posix()}/r9/wheel/a.glb"}]}})
    msg = json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                                                         "text": f"see {paths.CALIBRATION_DIR}"}})
    hits = run.contamination("\n".join([line, change, msg]))
    assert _all_needles(hits)
    assert run._norm(paths.RUNS_DIR) in hits and run._norm(paths.JOBS_ROOT) in hits
    assert run._norm(paths.CALIBRATION_DIR) not in hits                  # a message is not a tool call


def test_needles_own_job_siblings_runs_and_escapes():
    job = paths.JOBS_ROOT / "2026-run" / "caliper"
    a = [paths.TOOL_DIR]
    assert run.contamination(tool_use("Read", file_path=str(job / "photos" / "a.jpg")), a, job=job) == []
    sib = job.parent / "caliper-r2" / "out" / "part.glb"
    hits = run.contamination(tool_use("Read", file_path=str(sib)), a, job=job)
    assert _all_needles(hits) and run._norm(paths.JOBS_ROOT) in hits
    hits = run.contamination(tool_use("Glob", pattern=f"{paths.RUNS_DIR.as_posix()}/**/part.glb"), a, job=job)
    assert _all_needles(hits) and run._norm(paths.RUNS_DIR) in hits
    assert run.contamination(tool_use("Read", file_path=str(paths.TOOL_DIR / ".." / ".." / "x.txt")), a,
                             job=job) == ["escape: /.."]
    assert run.contamination(tool_use("Bash", command="ls ../wheel/out"), a, job=job) == ["escape: /.."]


def test_full_log_scanned_forbidden_read_at_start_of_a_huge_log(tmp_path, monkeypatch):
    big = (tool_use("Read", file_path=str(paths.RUNS_DIR / "old" / "wheel" / "part.glb")) + ("y" * 999 + "\n") * 700
           + json.dumps({"type": "result", "num_turns": 1}) + "\n")
    monkeypatch.setattr(harness, "run_cli", lambda *a, **k: (big, "", None))
    monkeypatch.setattr(harness, "sweep_orphans", lambda job, **k: 0)
    harness.run_builder({"harness": "claude-cli", "model": "m"}, {"product": "X", "part_type": "w",
                        "sizes_mm": {"x": 1, "y": 2, "z": 3}, "focus_points_mm": [[0, 0, 0]] * 3,
                        "sizes_source": "s"}, tmp_path, 5, 1)
    log = (tmp_path / "builder-log.txt").read_text(encoding="utf-8")
    hits = run.contamination(log, job=tmp_path)
    assert len(log) > 600_000 and _all_needles(hits) and run._norm(paths.RUNS_DIR) in hits


def test_part_crash_in_make_job_dir_does_not_end_the_run(env, monkeypatch):
    import jobdir
    real = jobdir.make_job_dir

    def flaky(root, exam, brief, **kw):
        if exam["part_id"] == "caliper":
            raise OSError("disk full")
        return real(root, exam, brief, **kw)
    monkeypatch.setattr(jobdir, "make_job_dir", flaky)
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"]) == 0
    _, j = read_run(env)
    assert j["parts"]["caliper"]["status"] == "failed: crash" and "disk full" in j["parts"]["caliper"]["error"]
    assert j["parts"]["wheel"]["status"] == "done"


def test_run_id_skips_a_taken_job_folder(env):
    base = f"{dt.date.today():%Y-%m-%d}-claude-fable-5-2-cold"
    (paths.JOBS_ROOT / base).mkdir(parents=True)
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheel"])
    assert read_run(env)[0].name == base + "-2"


def test_parts_typo_refused_before_a_slot_is_used(env, capsys):
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheeel"]) != 0
    assert "wheeel" in capsys.readouterr().err and not paths.USAGE_LOG.exists()
    assert not (env["tmp"] / "runs").exists() or not any((env["tmp"] / "runs").iterdir())


def test_paused_part_resume_flag_no_renders(env):
    env["plan"]["caliper"] = {"status": "paused"}
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    _, j = read_run(env)
    assert j["parts"]["caliper"]["resume"] is True and j["parts"]["caliper"]["renders"] == []
    assert j["parts"]["wheel"]["status"] == "done"


def test_resume_reruns_only_paused_without_a_slot(env):
    env["plan"]["caliper"] = {"status": "paused"}
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    d, _ = read_run(env)
    env["plan"].clear()
    env["calls"].clear()
    assert run.main(["--resume", d.name]) == 0
    assert [c[1] for c in env["calls"]] == ["caliper"] and env["calls"][0][2].name == "caliper-r2"
    _, j = read_run(env)
    assert j["parts"]["caliper"]["status"] == "done" and j["parts"]["caliper"]["resume"] is False
    assert len(json.loads(paths.USAGE_LOG.read_text())) == 1


def test_resume_finishes_parts_a_dead_run_never_finished(env, monkeypatch):
    """2026-11-12: run.py was killed mid-part. Resume rebuilds the unfinished part clean (its partial job folder
    moved aside) and the parts never started, records the prompt version per part, and uses no new slot."""
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    d, j = read_run(env)
    j["parts"]["wheel"] = run._empty_part()                 # what a killed run leaves: status "" and resume False
    j["finished"] = ""
    for p in j["parts"].values():
        p.pop("build_prompt_sha", None)                     # parts built before per-part versions existed
    (d / "run.json").write_text(json.dumps(j), encoding="utf-8")
    partial = paths.JOBS_ROOT / d.name / "wheel"
    partial.mkdir(parents=True, exist_ok=True)                 # the killed build's folder
    (partial / "half.blend").write_text("x")
    env["calls"].clear()
    monkeypatch.setattr(harness, "build_prompt_sha", lambda: "newsha00")
    assert run.main(["--resume", d.name]) == 0
    assert [c[1] for c in env["calls"]] == ["wheel"] and env["calls"][0][2].name == "wheel"
    assert not (env["calls"][0][2] / "half.blend").exists()
    assert (paths.JOBS_ROOT / d.name / "wheel.aborted" / "half.blend").exists()
    _, j = read_run(env)
    assert j["parts"]["wheel"]["status"] == "done" and j["parts"]["wheel"]["build_prompt_sha"] == "newsha00"
    assert j["parts"]["caliper"]["build_prompt_sha"] == j["build_prompt_sha"]     # backfilled with the run's
    assert j["finished"] and len(json.loads(paths.USAGE_LOG.read_text())) == 1


def test_each_part_records_its_prompt_version(env):
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    _, j = read_run(env)
    assert all(p["build_prompt_sha"] == j["build_prompt_sha"] for p in j["parts"].values())


def test_weekly_cap_and_run_recorded_before_builder(env, capsys):
    now = dt.datetime.now(dt.timezone.utc)
    for i in range(3):
        usage.record_run(paths.USAGE_LOG, f"old-{i}", now - dt.timedelta(days=1))
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"]) != 0
    assert "cap" in capsys.readouterr().err and env["calls"] == []
    paths.USAGE_LOG.unlink()
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    run_id = read_run(env)[0].name
    assert run_id in env["calls"][0][3]                  # usage log had the run before the first builder call


def test_run_that_raises_still_counts(env, monkeypatch):
    """A run that dies after it started keeps its weekly slot. (A broken pack is now refused before the slot:
    test_tampered_pack_refused_before_a_slot_is_used.)"""
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(run, "run_part", boom)
    with pytest.raises(RuntimeError):
        run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"])
    assert len(json.loads(paths.USAGE_LOG.read_text())) == 1


def test_warm_mode_refused(env, capsys):
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "warm"]) != 0
    assert "cold only" in capsys.readouterr().err and not paths.USAGE_LOG.exists()


def test_second_run_same_day_gets_suffix(env):
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheel"])
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheel"])
    names = sorted(p.name for p in (env["tmp"] / "runs").iterdir())
    assert len(names) == 2 and any(n.endswith("-2") for n in names)


def test_alignment_failure(env, monkeypatch):
    monkeypatch.setattr(render, "render_views", lambda *a, **k: ({"ok": False, "reason": "axes"}, []))
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheel"])
    _, j = read_run(env)
    assert j["parts"]["wheel"]["status"] == "failed: alignment" and j["parts"]["wheel"]["renders"] == []


def test_run_json_records_build_prompt_sha(env):
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheel"])
    _, j = read_run(env)
    assert j["build_prompt_sha"] == harness.build_prompt_sha()
    assert len(j["build_prompt_sha"]) == 8


def test_build_prompt_sha_covers_build_and_method(tmp_path, monkeypatch):
    (tmp_path / "prompts").mkdir()
    b, m = tmp_path / "prompts" / "build.md", tmp_path / "prompts" / "method.md"
    b.write_bytes(b"build\r\n")
    m.write_bytes(b"method\n")
    monkeypatch.setattr(harness, "TOOL_DIR", tmp_path)
    first = harness.build_prompt_sha()
    b.write_bytes(b"build\n")
    assert harness.build_prompt_sha() == first                 # CRLF folded, like grader_version
    m.write_bytes(b"method 2\n")
    assert harness.build_prompt_sha() != first


def test_scratch_run_records_scratch_and_no_car(env):
    run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold", "--parts", "wheel"])
    _, j = read_run(env)
    assert j["context"] == "scratch" and "context_prompt_sha" not in j


# --- packs, settings and the runner's own folders (stage 2) ---

def test_needles_are_the_runners_own_folders_plus_the_packs_words(env):
    n = run.needles(paths.BUILTIN_PACKS / "v1" / "wheel")
    for p in (paths.RUNS_DIR, paths.CALIBRATION_DIR, paths.JOBS_ROOT, paths.USER_PACKS, paths.BUILTIN_PACKS,
              paths.PACKETS_ROOT):
        assert run._norm(p) in n
    assert "secret-cad-folder" in n
    assert "/" + "/".join(run._norm(paths.RUNS_DIR).split("/")[-2:]) in n       # the short form too


def test_another_spelling_of_the_data_folder_is_still_caught(env):
    tail = "/".join(run._norm(paths.RUNS_DIR).split("/")[-2:])
    log = tool_use("Bash", command=f'type "Z:/redirected/{tail}/r1/run.json"')
    assert run.contamination(log) != []


def test_pack_words_flag_a_builder(env):
    log = tool_use("Read", file_path="D:/stuff/Secret-CAD-Folder/spacer.step")
    assert run.contamination(log, needle_list=run.needles(paths.BUILTIN_PACKS / "v1" / "wheel")) == ["secret-cad-folder"]


def test_own_job_python_and_tools_are_clean(env):
    job = paths.JOBS_ROOT / "r1" / "wheel"
    cmd = f'"{sys.executable}" "{paths.TOOL_DIR / "look.py"}" "{job / "out" / "part.glb"}" front "{job / "v.png"}"'
    assert run.contamination(tool_use("Bash", command=cmd), run._allowed_paths(), job=job) == []


def test_run_refused_without_blender(env, capsys, monkeypatch):
    monkeypatch.setattr(paths, "BLENDER", None)
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1"]) == 2
    assert "Blender not found" in capsys.readouterr().err
    assert not paths.USAGE_LOG.exists()                       # no weekly slot used


def test_unknown_pack_refused_before_a_slot_is_used(env, capsys):
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "nope"]) == 2
    assert "no pack" in capsys.readouterr().err and not paths.USAGE_LOG.exists()


def test_tampered_pack_refused_before_a_slot_is_used(env, capsys):
    f = next((paths.BUILTIN_PACKS / "v1").glob("*/exam.json"))
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1"]) == 2
    assert "fingerprint" in capsys.readouterr().err and not paths.USAGE_LOG.exists()


def test_run_id_can_be_given(env):
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--run-id", "my-run"]) == 0
    assert (paths.RUNS_DIR / "my-run" / "run.json").exists()
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--run-id", "my-run"]) == 2   # taken


def test_preflight_checks_everything_and_touches_nothing(env):
    contestant, budget, exam = run.preflight("claude-fable-5-2", "cold", "all", "v1")
    assert contestant["id"] == "claude-fable-5-2" and budget["runs_per_week"] >= 1 and len(exam) >= 1
    assert not paths.USAGE_LOG.exists() and not paths.RUNS_DIR.exists()
    for bad in (("claude-fable-5-2", "warm", "all", "v1"), ("nobody", "cold", "all", "v1"),
                ("claude-fable-5-2", "cold", "no-such-part", "v1"), ("claude-fable-5-2", "cold", "all", "nope")):
        with pytest.raises(run.RunRefused):
            run.preflight(*bad)


def test_direct_entry_refuses_a_per_use_key(tmp_path, monkeypatch, capsys):
    """py run.py ... (a developer's direct entry) has the same refusal cli.py has."""
    monkeypatch.setattr(paths, "HEAVY_LOCK", tmp_path / "heavy.lock")
    monkeypatch.setenv("CLAUDE_CODE_USE_VERTEX", "1")
    monkeypatch.setattr(run, "start_run", lambda *a, **k: pytest.fail("must not build"))
    monkeypatch.setattr(run, "resume_run", lambda *a, **k: pytest.fail("must not build"))
    assert run.main(["--contestant", "claude-fable-5-2"]) == 2
    assert run.main(["--resume", "r1"]) == 2
    assert "CLAUDE_CODE_USE_VERTEX" in capsys.readouterr().err


def test_direct_entry_holds_the_heavy_job_lock(tmp_path, monkeypatch, capsys):
    import joblimit
    from test_joblimit import held_elsewhere
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(paths, "HEAVY_LOCK", lock)
    for k in settings.PAID_ENV:
        monkeypatch.delenv(k, raising=False)
    seen = []
    monkeypatch.setattr(run, "start_run", lambda c, m, parts, pack, run_id: seen.append(joblimit.holder(lock)) or 0)
    assert run.main(["--contestant", "claude-fable-5-2", "--run-id", "r-9"]) == 0
    assert seen[0]["label"] == "run r-9" and joblimit.holder(lock) == {}
    with held_elsewhere(lock):
        assert run.main(["--contestant", "claude-fable-5-2"]) == 2
    assert "another heavy job" in capsys.readouterr().err and len(seen) == 1


def test_direct_entry_refuses_a_damaged_settings_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "HEAVY_LOCK", tmp_path / "heavy.lock")
    for k in settings.PAID_ENV:
        monkeypatch.delenv(k, raising=False)

    def broken(*a, **k):
        raise settings.SettingsBroken(tmp_path / "settings.json", "not valid JSON")
    monkeypatch.setattr(run, "start_run", broken)
    assert run.main(["--contestant", "claude-fable-5-2"]) == 2
    assert "delete it" in capsys.readouterr().err


# A shared result must say under which limits and with which version of the tool it was built: 60 turns is not
# 200 turns, and two versions of Claude Code are not one builder.
def test_a_part_records_its_caps_and_the_builder_tools_version(env):
    init = json.dumps({"type": "system", "subtype": "init", "claude_code_version": "2.1.321"})
    later = json.dumps({"type": "assistant", "text": '"claude_code_version":"9.9.9"'})
    env["plan"]["wheel"] = {"log": init + "\n" + later + "\n"}
    assert run.main(["--contestant", "claude-fable-5-2", "--pack", "v1", "--mode", "cold"]) == 0
    _, j = read_run(env)
    for p in j["parts"].values():
        assert p["caps"] == {"turns": BUDGET["part_max_turns"], "minutes": BUDGET["part_max_minutes"]}
    assert j["parts"]["wheel"]["builder_tool_version"] == "2.1.321"          # the first line that names it
    assert j["parts"]["caliper"]["builder_tool_version"] is None             # a log that does not say: not guessed


def test_the_tool_version_is_only_ever_a_version():
    assert run.tool_version('{"claude_code_version": "2.1.321"}') == "2.1.321"
    for bad in ('{"claude_code_version": "<script>"}', '{"claude_code_version": ""}', "nothing",
                '{"claude_code_version": "' + "1" * 80 + '"}'):
        assert run.tool_version(bad) is None
