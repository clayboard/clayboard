"""Weekly run cap. Protects the owner's subscription usage limits; no money is involved.

The log path is always passed in (run.py passes paths.USAGE_LOG). run.py calls record_run at the START
of a run, right after can_start_run, so a crashed run still uses its slot.
All times are stored and compared in UTC; a naive datetime (or old naive log row) is read as UTC.
"""
import datetime as dt
import json
import pathlib


def _utc(when: dt.datetime) -> dt.datetime:
    if when.tzinfo is None:
        return when.replace(tzinfo=dt.timezone.utc)
    return when.astimezone(dt.timezone.utc)


def _read(log: pathlib.Path) -> list[dict]:
    log = pathlib.Path(log)
    return json.loads(log.read_text(encoding="utf-8")) if log.exists() else []


def record_run(log: pathlib.Path, run_id: str, when: dt.datetime) -> None:
    log = pathlib.Path(log)
    rows = _read(log)
    rows.append({"run_id": run_id, "at": _utc(when).isoformat()})
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps(rows, indent=2), encoding="utf-8")


def can_start_run(budget: dict, log: pathlib.Path, now: dt.datetime) -> tuple[bool, str]:
    week_ago = _utc(now) - dt.timedelta(days=7)
    recent = [r for r in _read(log) if _utc(dt.datetime.fromisoformat(r["at"])) > week_ago]
    cap = budget["runs_per_week"]
    if len(recent) >= cap:
        return False, f"{len(recent)} runs in the last 7 days (cap {cap})"
    return True, ""
