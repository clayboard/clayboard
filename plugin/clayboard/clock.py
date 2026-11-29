"""Times as a person reads them.

Every file this tool writes holds UTC (run.json, the heavy-job note, the usage log, scoreboard.json), so files from
two PCs sort and compare. A run's NAME carries the local day (2026-11-12-...), so a UTC time printed beside it can
read as the next day. Anything shown to a person therefore goes through local(): this PC's own clock.
Standard library only (the job lock, the scoreboard and cli.py use it).
"""
import datetime as dt


def local(stamp, tz=None) -> str:
    """A stored time as "YYYY-MM-DD HH:MM" on this PC's clock (tz: another zone, for tests). A stamp with no zone
    is UTC, which is what this tool writes. A bare day, or text that is not a time, comes back unchanged."""
    s = "" if stamp is None else str(stamp)
    if len(s) <= 10:                                 # "2026-11-12" is a day, not a moment: no zone can move it
        return s
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return s
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(tz).strftime("%Y-%m-%d %H:%M")
