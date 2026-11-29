"""One heavy job (a build with Blender, or a calibration) at a time, and never when memory is short.

The lock is an operating-system lock on an open file, so it is released by the system when the process ends, even
on a crash or a kill: there is no stale lock to clean up. Who holds it is written to a second file, because a
locked file cannot be read by another process on Windows.
"""
import contextlib
import ctypes
import datetime as dt
import json
import os
import pathlib
import sys
import time

import clock


class JobRefused(RuntimeError):
    """A job may not start now; the message says why and what fixes it."""


class Busy(JobRefused):
    pass


class LowMemory(JobRefused):
    pass


class PaidKey(JobRefused):
    pass


_HELD: set[str] = set()          # heavy-job locks this process holds right now (direct_job must not lock twice)


def _key(lock_path) -> str:
    return os.path.normcase(str(pathlib.Path(lock_path).resolve()))


def _lock(f) -> None:
    f.seek(0)
    if sys.platform == "win32":
        import msvcrt
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as e:
            raise Busy(str(e)) from e
    else:
        import fcntl
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Busy(str(e)) from e


def _unlock(f) -> None:
    f.seek(0)
    if sys.platform == "win32":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def holder(lock_path) -> dict:
    """What the current holder wrote ({} if unknown). Read it only to explain a Busy to the user."""
    info = pathlib.Path(str(lock_path) + ".json")
    try:
        return json.loads(info.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def busy_text(h: dict) -> str:
    return (f"another heavy job is running: {h.get('label') or 'unknown'} "
            f"(started {clock.local(h.get('at')) or 'unknown'}, pid {h.get('pid') or '?'})")


def _alive(pid) -> bool:
    """True when a process with this number is running now."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if sys.platform == "win32":                     # os.kill(pid, 0) would END the process on Windows
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.GetLastError() == 5       # access denied: it exists, it is someone else's
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))) and code.value == 259
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def probe(lock_path):
    """Who holds the heavy-job lock ({"label", "pid", "at"}), or None. Read-only: for status and the checks before a
    job, which must never hold the lock even for a moment (a background job starting then would be refused). It reads
    the holder's note; a note whose process is gone is a crashed job's (the system already freed its lock). Only when
    the note's process is alive but may be a new one that reused a crashed holder's number does it ask the lock
    itself, and that can only take a lock nobody holds."""
    h = holder(lock_path)
    if not h or not _alive(h.get("pid")):
        return None
    if h.get("pid") == os.getpid():
        return h
    try:
        f = open(lock_path, "r+b")                  # never creates or writes the file
    except OSError:
        return None
    with f:
        try:
            _lock(f)
        except Busy:
            return h
        _unlock(f)
    return None


@contextlib.contextmanager
def heavy_job(lock_path, label: str = "", wait_s: float = 0, sleep=time.sleep, clock=time.monotonic):
    """Hold the heavy-job lock for the with-block. Raises Busy (with the holder's label) if another job has it after
    wait_s seconds (0: at once)."""
    lock_path = pathlib.Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_path, "a+b")
    try:
        if f.seek(0, os.SEEK_END) == 0:                 # a byte to lock: Windows locks a range, not a file
            f.write(b"\0")
            f.flush()
        give_up = clock() + wait_s
        while True:
            try:
                _lock(f)
                break
            except Busy:
                if clock() >= give_up:
                    raise Busy(busy_text(holder(lock_path))) from None
                sleep(0.25)
        info = pathlib.Path(str(lock_path) + ".json")
        info.write_text(json.dumps({"pid": os.getpid(), "label": label,
                                    "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}),
                        encoding="utf-8")
        _HELD.add(_key(lock_path))
        try:
            yield
        finally:
            _HELD.discard(_key(lock_path))
            info.unlink(missing_ok=True)
            _unlock(f)
    finally:
        f.close()


def refuse_paid(paid) -> None:
    """paid: the per-use variables set in this shell (settings.paid_env())."""
    if paid:
        raise PaidKey(f"{', '.join(paid)} is set in this shell: the AI tool would bill per use instead of using "
                      "your subscription. Remove it and try again. To use your own key on purpose and be billed "
                      "per use, run: own-key on")


@contextlib.contextmanager
def direct_job(lock_path, label: str = "", paid=None):
    """For an entry that starts AI calls without cli.py (py run.py ..., py grade.py RUN): refuse a per-use key, then
    hold the heavy-job lock for the with-block. When this process already holds it (cli.py took it and called in),
    the block just runs. Raises PaidKey or Busy, both JobRefused."""
    if paid is None:
        import settings
        paid = settings.blocking_paid()
    refuse_paid(paid)
    if _key(lock_path) in _HELD:
        yield
        return
    with heavy_job(lock_path, label):
        yield


def free_ram_gb() -> float:
    """Memory the system can still hand out, in GB."""
    if sys.platform == "win32":
        class _Mem(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = _Mem()
        m.dwLength = ctypes.sizeof(_Mem)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            raise OSError("GlobalMemoryStatusEx failed")
        return m.ullAvailPhys / 1024 ** 3
    return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024 ** 3


def require_ram(min_gb: float, measure=free_ram_gb) -> float:
    free = measure()
    if free < min_gb:
        raise LowMemory(f"{free:.1f} GB of memory free, {min_gb:g} GB needed: close other programs and try again")
    return free
