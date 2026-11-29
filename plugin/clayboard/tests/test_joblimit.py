"""The heavy-job lock: direct entries, the read-only probe, the background copy's short wait."""
import contextlib
import os

import pytest

import joblimit


@contextlib.contextmanager
def held_elsewhere(lock_path):
    """The lock held the way ANOTHER process holds it: a locked handle this process's bookkeeping knows nothing of."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as f:
        if f.seek(0, os.SEEK_END) == 0:
            f.write(b"\0")
            f.flush()
        joblimit._lock(f)
        try:
            yield f
        finally:
            joblimit._unlock(f)


def test_direct_job_refuses_a_per_use_key(tmp_path):
    with pytest.raises(joblimit.PaidKey, match="ANTHROPIC_API_KEY"):
        with joblimit.direct_job(tmp_path / "heavy.lock", "grade r1", paid=["ANTHROPIC_API_KEY"]):
            pytest.fail("must not start")
    assert not (tmp_path / "heavy.lock").exists()


def test_direct_job_holds_the_lock(tmp_path):
    lock = tmp_path / "heavy.lock"
    with joblimit.direct_job(lock, "run r1", paid=[]):
        assert joblimit.holder(lock)["label"] == "run r1"
    assert joblimit.holder(lock) == {}


def test_direct_job_is_busy_when_another_process_holds_the_lock(tmp_path):
    lock = tmp_path / "heavy.lock"
    with held_elsewhere(lock):
        with pytest.raises(joblimit.Busy):
            with joblimit.direct_job(lock, "grade r1", paid=[]):
                pytest.fail("must not start")


def test_direct_job_inside_a_job_this_process_holds_does_not_lock_twice(tmp_path):
    """cli.py takes the lock, then calls grade.main: that inner entry must run, not refuse itself."""
    lock = tmp_path / "heavy.lock"
    ran = []
    with joblimit.heavy_job(lock, "grade r1"):
        with joblimit.direct_job(lock, "grade r1", paid=[]):
            ran.append(1)
        assert joblimit.holder(lock)["label"] == "grade r1"        # the outer holder's record is untouched
    assert ran == [1]
    with joblimit.direct_job(lock, "after", paid=[]):            # released afterwards, and usable again
        pass


def test_probe_reads_without_creating_or_holding_anything(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(joblimit, "_lock", lambda f: pytest.fail("the probe must not take the lock"))
    assert joblimit.probe(lock) is None
    assert not lock.exists() and not (tmp_path / "heavy.lock.json").exists()


def test_probe_sees_a_job_and_ignores_a_dead_holders_note(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    with joblimit.heavy_job(lock, "run r2"):
        before = lock.stat().st_size, lock.stat().st_mtime_ns      # (a locked byte cannot be read on Windows)
        assert joblimit.probe(lock)["label"] == "run r2"
        assert (lock.stat().st_size, lock.stat().st_mtime_ns) == before
    (tmp_path / "heavy.lock.json").write_text('{"pid": 4242, "label": "run old"}', encoding="utf-8")
    monkeypatch.setattr(joblimit, "_alive", lambda pid: False)       # a crashed job's note: the system freed its lock
    monkeypatch.setattr(joblimit, "_lock", lambda f: pytest.fail("a dead holder needs no lock check"))
    assert joblimit.probe(lock) is None


def test_probe_ignores_a_note_whose_number_a_new_process_reused(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    lock.write_bytes(b"\0")
    (tmp_path / "heavy.lock.json").write_text('{"pid": 4242, "label": "run old"}', encoding="utf-8")
    monkeypatch.setattr(joblimit, "_alive", lambda pid: True)
    assert joblimit.probe(lock) is None                              # the lock itself is free
    with held_elsewhere(lock):
        assert joblimit.probe(lock)["label"] == "run old"


def test_alive_knows_this_process_and_a_number_nobody_has():
    assert joblimit._alive(os.getpid())
    assert not joblimit._alive(None) and not joblimit._alive(0)


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_wait_gets_the_lock_once_the_holder_lets_go(tmp_path):
    lock = tmp_path / "heavy.lock"
    clock = FakeClock()
    holder = held_elsewhere(lock)
    holder.__enter__()

    def sleep(s):
        clock.sleep(s)
        if len(clock.sleeps) == 2:
            holder.__exit__(None, None, None)
    with joblimit.heavy_job(lock, "run r1", wait_s=2, sleep=sleep, clock=clock.now):
        assert joblimit.holder(lock)["label"] == "run r1"
    assert len(clock.sleeps) == 2 and clock.t <= 2


def test_wait_gives_up_after_about_two_seconds(tmp_path):
    lock = tmp_path / "heavy.lock"
    clock = FakeClock()
    with held_elsewhere(lock):
        with pytest.raises(joblimit.Busy):
            with joblimit.heavy_job(lock, "run r1", wait_s=2, sleep=clock.sleep, clock=clock.now):
                pytest.fail("must not start")
    assert 2 <= clock.t <= 2.5


def test_no_wait_by_default(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    with held_elsewhere(lock):
        with pytest.raises(joblimit.Busy):
            with joblimit.heavy_job(lock, "run r1", sleep=lambda s: pytest.fail("no wait asked for")):
                pass


def test_busy_text_says_when_on_this_pcs_clock():
    import clock
    at = "2026-11-13T05:51:00+00:00"
    text = joblimit.busy_text({"label": "run r2", "pid": 7, "at": at})
    assert f"started {clock.local(at)}," in text and "+00:00" not in text and "run r2" in text
    assert "started unknown" in joblimit.busy_text({})
