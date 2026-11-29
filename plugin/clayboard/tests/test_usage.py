import datetime as dt, json
import settings
from usage import can_start_run, record_run

BUDGET = {"runs_per_week": 3, "part_max_turns": 60, "part_max_minutes": 45}


def test_under_cap(tmp_path):
    log = tmp_path / "usage-log.json"
    now = dt.datetime(2026, 11, 12, 12)
    ok, why = can_start_run(BUDGET, log, now)
    assert ok and why == ""


def test_cap_counts_last_7_days_only(tmp_path):
    log = tmp_path / "usage-log.json"
    now = dt.datetime(2026, 11, 12, 12)
    for days in (1, 2, 3):
        record_run(log, "r", now - dt.timedelta(days=days))
    ok, why = can_start_run(BUDGET, log, now)
    assert not ok and "3 runs" in why
    ok, _ = can_start_run(BUDGET, log, now + dt.timedelta(days=5))
    assert ok


def test_shipped_budget_has_caps():
    b = settings.budget()
    for k in ("runs_per_week", "part_max_turns", "part_max_minutes"):
        assert isinstance(b[k], int) and not isinstance(b[k], bool) and b[k] >= 1


def test_naive_and_aware_mix_as_utc(tmp_path):
    log = tmp_path / "usage-log.json"
    utc = dt.timezone.utc
    record_run(log, "a", dt.datetime(2026, 11, 11, 12))                       # naive = UTC
    record_run(log, "b", dt.datetime(2026, 11, 11, 13, tzinfo=utc))
    record_run(log, "c", dt.datetime(2026, 11, 11, 8, tzinfo=dt.timezone(dt.timedelta(hours=-6))))
    rows = json.loads(log.read_text(encoding="utf-8"))
    assert all(r["at"].endswith("+00:00") for r in rows)
    assert rows[2]["at"].startswith("2026-11-11T14:00")
    ok, why = can_start_run(BUDGET, log, dt.datetime(2026, 11, 12, 12, tzinfo=utc))
    assert not ok and "3 runs" in why
    ok, _ = can_start_run(BUDGET, log, dt.datetime(2026, 11, 12, 12))
    assert not ok


def test_old_naive_log_rows_read_as_utc(tmp_path):
    log = tmp_path / "usage-log.json"
    log.write_text(json.dumps([{"run_id": "x", "at": "2026-11-11T12:00:00"}] * 3), encoding="utf-8")
    ok, _ = can_start_run(BUDGET, log, dt.datetime(2026, 11, 12, 12, tzinfo=dt.timezone.utc))
    assert not ok
