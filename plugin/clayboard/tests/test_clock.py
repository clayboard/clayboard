import datetime as dt

import clock

CT = dt.timezone(dt.timedelta(hours=-6))


def test_a_stored_utc_time_reads_as_the_clock_on_the_wall():
    assert clock.local("2026-11-13T05:51:00+00:00", CT) == "2026-11-12 23:51"
    assert clock.local("2026-11-13T05:51:00", CT) == "2026-11-12 23:51"          # no zone = UTC, what the tool writes
    assert clock.local("2026-11-12T23:51:00-06:00", dt.timezone.utc) == "2026-11-13 05:51"


def test_a_bare_day_and_things_that_are_not_times_come_back_unchanged():
    assert clock.local("2026-11-12", CT) == "2026-11-12"                          # a day has no zone to move it by
    assert clock.local("soon, I promise", CT) == "soon, I promise"
    assert clock.local("", CT) == "" and clock.local(None, CT) == ""


def test_with_no_zone_named_it_is_this_pcs_own():
    d = dt.datetime(2026, 11, 13, 5, 51, tzinfo=dt.timezone.utc)
    assert clock.local(d.isoformat()) == d.astimezone().strftime("%Y-%m-%d %H:%M")
