# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tell the Muse, once, that the previous run of the service crashed.

``watch_run`` wraps the service's whole run and keeps a small record in the
state directory. A run that ends in an exception, or that vanishes while the
machine stays up (killed, out of memory), leaves the record behind; the next
run turns it into one ``link.error_report`` message (protocols/ERROR_REPORT.md)
and the service sends it after it registers.

The report names the exception's type and where it was raised (file name, line
and function). It never carries the exception's message, a path, a log line or
anything else that could name the device, its network or its owner.
"""

from __future__ import annotations

import contextlib
import logging
import os
import time
import traceback
from pathlib import Path
from typing import Iterator

from musegadget import config

log = logging.getLogger(__name__)

RECORD_FILE = config.ERROR_REPORT_FILE   # kept by unpairing (config.KEEP_FILES)
# "0" turns crash reports off: nothing is recorded and nothing is sent.
ENABLE_ENV = "MUSEGADGET_ERROR_REPORT"
SCHEMA_VERSION = 1
MAX_VERSION_CHARS = 31
MAX_CAUSE_CHARS = 47
MAX_DETAIL_CHARS = 95
# At most, for the pairing's lock around a read and save of the record: one held longer (a cleanup stalled on a hung
# mount, in this process or another) never holds up the service's start, its stop or its event loop. Past it, the
# record is neither read nor saved (_locked()).
RECORD_LOCK_WAIT_S = 2.0

_BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
_started = time.monotonic()
# What this process left undone for want of the pairing's lock, per state directory, done by its next record
# transaction that gets it (_catch_up_locked()): "run", the version of a run whose start never took up the record;
# "sent", a report sent and still saved.
_undone: dict[Path, dict] = {}


def enabled() -> bool:
    return os.environ.get(ENABLE_ENV) != "0"


@contextlib.contextmanager
def watch_run(version: str, directory: Path | None = None) -> Iterator[None]:
    """Wrap the service's run: an exception that escapes it is a crash.

    Stopping on a signal, ``KeyboardInterrupt`` and ``SystemExit`` are clean
    exits.
    """
    if not enabled():
        yield
        return
    _begin_run(version, directory)
    crashed = False
    try:
        yield
    except Exception as exc:
        crashed = True
        _record_exception(exc, directory)
        raise
    finally:
        if not crashed:
            _end_run(directory)


def pending_message(directory: Path | None = None) -> dict | None:
    """The ``link.error_report`` message waiting to be sent, if any.

    What this run couldn't do to the record for want of the pairing's lock is done first, if the lock is free now
    (never waiting for it: this runs on the event loop): a start's crash report is made, a sent one goes. A report
    this run sent is never given again."""
    if not enabled():
        return None
    if _undone_in(directory):
        _locked(directory, lambda: _catch_up_locked(directory), wait=0)
    report = _load(directory).get("pending")
    if not isinstance(report, dict) or report == _undone_in(directory).get("sent"):
        return None
    return {"method": "link.error_report", "report": report}


def mark_sent(directory: Path | None = None, *, report: dict | None = None) -> None:
    """``report`` (or whatever is waiting) was sent: it goes. While the pairing's lock can't be had, it stays saved,
    but this run doesn't send it again, and it goes with the run's next record transaction that gets the lock."""
    def mark() -> None:
        _catch_up_locked(directory)
        saved = _load(directory)
        if "pending" in saved and (report is None or saved["pending"] == report):
            del saved["pending"]
            _save(saved, directory)
    if not _locked(directory, mark) and report is not None:
        _undone_in(directory)["sent"] = report


def run_alive(run: object) -> bool:
    """Whether the service that wrote this run record is still running: no fault recorded (one that escaped ends it),
    this boot's, its pid alive."""
    if not isinstance(run, dict) or "fault" in run:
        return False
    boot_id = _boot_id()
    pid = run.get("pid")
    return (bool(boot_id) and run.get("boot_id") == boot_id and type(pid) is int and pid > 0
            and (pid == os.getpid() or _is_running(pid)))


def _locked(directory: Path | None, transaction, wait: float | None = None) -> bool:
    """Runs ``transaction`` under the pairing's lock, which every read of the record and its save hold: an owner
    change (config.forget_owner(), save_pairing()) never lands between the two, which would bring the last owner's
    report or run back to the next owner. No lock to be had within ``wait`` (RECORD_LOCK_WAIT_S by default: one held
    elsewhere, or a state directory that can't be made): False, and the record is neither read nor saved, so the run
    goes on at once without it."""
    try:
        lock = config.owner_lock(directory, timeout=RECORD_LOCK_WAIT_S if wait is None else wait)
        lock.__enter__()
    except BlockingIOError:
        if wait is None:
            log.warning("the pairing's lock is held elsewhere; the run record is left as it is for now")
        return False
    except OSError:
        return False
    try:
        transaction()
    finally:
        lock.__exit__(None, None, None)
    return True


def _undone_in(directory: Path | None) -> dict:
    return _undone.setdefault(Path(directory or config.state_dir()), {})


def _catch_up_locked(directory: Path | None) -> None:
    """Under the lock, what this run left undone for want of it: a report it sent goes (if it is still the one
    saved), then the start's work, if it never got the lock, is done now, from the record as it is now (anything of
    an owner since replaced has gone with them)."""
    undone = _undone_in(directory)
    sent = undone.pop("sent", None)
    if sent is not None:
        saved = _load(directory)
        if saved.get("pending") == sent:
            del saved["pending"]
            _save(saved, directory)
    version = undone.pop("run", None)
    if version is not None:
        _begin_run_locked(version, directory)


def _begin_run(version: str, directory: Path | None) -> None:
    """Until it gets the lock, the record isn't this run's: what the last run left stays as it is, for this run's
    next record transaction (pending_message(), the run's end or crash) or the next run's start to take up."""
    global _started
    _started = time.monotonic()
    _undone_in(directory)["run"] = version
    _locked(directory, lambda: _catch_up_locked(directory))


def _begin_run_locked(version: str, directory: Path | None) -> None:
    saved = _load(directory)
    previous = saved.get("run")
    reason = _how_it_ended(previous)
    count = 0
    if reason is not None:
        count = _count(previous) + 1
        report: dict = {
            "schema_version": SCHEMA_VERSION,
            "kind": "crash",
            "reason": reason,
            "consecutive_count": count,
        }
        if isinstance(previous.get("version"), str) and previous["version"]:
            report["version"] = _printable(previous["version"], MAX_VERSION_CHARS)
        if reason == "unhandled_exception":
            uptime = previous.get("uptime_seconds")
            if type(uptime) is int and uptime >= 0:
                report["uptime_seconds"] = uptime
            report["fault"] = previous["fault"]
        saved["pending"] = report
        log.warning("the previous run ended in %s (%d in a row)", reason, count)
    saved["run"] = {
        "boot_id": _boot_id(),
        "pid": os.getpid(),
        "version": version,
        "count": count,
    }
    _save(saved, directory)


def _how_it_ended(run: object) -> str | None:
    """Why the run that left this record counts as a crash; None if it doesn't."""
    if not isinstance(run, dict):
        return None
    if isinstance(run.get("fault"), dict):
        return "unhandled_exception"
    # No exception was recorded, so the process was killed or the machine went
    # down. Only the first is a crash, and only the boot id tells them apart.
    boot_id = _boot_id()
    pid = run.get("pid")
    if (not boot_id or run.get("boot_id") != boot_id
            or type(pid) is not int or pid <= 0):
        return None
    if pid != os.getpid() and _is_running(pid):
        return None     # another service is still running from this state
    return "unclean_exit"


def _record_exception(exc: Exception, directory: Path | None) -> None:
    """Without the lock, the record stays as it is: the next start reports this run, if it had taken the record up,
    as an unclean exit, or else what the last run left."""
    def record() -> None:
        _catch_up_locked(directory)
        _record_exception_locked(exc, directory)
    if not _locked(directory, record):
        _undone_in(directory).pop("run", None)   # over: nothing takes the record up for it any more


def _record_exception_locked(exc: Exception, directory: Path | None) -> None:
    saved = _load(directory)
    run = saved.get("run")
    if not isinstance(run, dict):
        return
    fault = {"cause": _printable(type(exc).__name__, MAX_CAUSE_CHARS)}
    frames = traceback.extract_tb(exc.__traceback__)
    if frames:
        raised = frames[-1]
        fault["detail"] = _printable(
            f"{Path(raised.filename).name}:{raised.lineno} in {raised.name}",
            MAX_DETAIL_CHARS,
        )
    run["fault"] = fault
    run["uptime_seconds"] = max(0, int(time.monotonic() - _started))
    _save(saved, directory)


def _end_run(directory: Path | None) -> None:
    """Without the lock, the record stays as it is: the next start reports this run, if it had taken the record up,
    as an unclean exit, or else what the last run left."""
    def end() -> None:
        _catch_up_locked(directory)
        _end_run_locked(directory)
    if not _locked(directory, end):
        _undone_in(directory).pop("run", None)   # over: nothing takes the record up for it any more


def _end_run_locked(directory: Path | None) -> None:
    saved = _load(directory)
    if saved.pop("run", None) is None:
        return
    if saved:
        _save(saved, directory)
    else:
        try:
            config.delete_json(RECORD_FILE, directory)
        except OSError as exc:
            log.warning("could not clear the crash record: %s", type(exc).__name__)


def _count(run: dict) -> int:
    count = run.get("count")
    return count if type(count) is int and count >= 0 else 0


def _printable(text: str, limit: int) -> str:
    return "".join(c if " " <= c <= "~" else " " for c in text)[:limit]


def _boot_id() -> str:
    try:
        return _BOOT_ID.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""


def _is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True     # it exists but belongs to another account
    return True


def _load(directory: Path | None) -> dict:
    try:
        return config.load_json(RECORD_FILE, directory) or {}
    except OSError:
        return {}


def _save(saved: dict, directory: Path | None) -> None:
    try:
        config.save_json(RECORD_FILE, saved, directory)
    except OSError as exc:
        log.warning("could not save the crash record: %s", type(exc).__name__)
