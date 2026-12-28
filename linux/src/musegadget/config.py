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

"""Persistent device state: identity and pairing credentials."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

STATE_DIR_ENV = "MUSEGADGET_STATE_DIR"
SOCKET_ENV = "MUSEGADGET_SOCKET"
DEFAULT_SOCKET = Path("/run/musegadget/musegadget.sock")
DEFAULT_STATE_DIR = Path("/var/lib/musegadget")
IDENTITY_FILE = "identity.json"
PAIRING_FILE = "pairing.json"
# A hash of a pairing the Muse removed or revoked whose cleanup hasn't gone
# through yet: never connected with again, across restarts. Goes with the owner.
REJECTED_FILE = "rejected.json"
SDK_TOKEN_ENV = "MUSEGADGET_SDK_TOKEN"
SDK_TOKEN_FILE = "sdk_token"
ERROR_REPORT_FILE = "error_report.json"
OWNER_LOCK_FILE = ".owner.lock"
# Written when this package makes the state directory: unpairing sweeps only a directory that's the default one or
# carries it, never one MUSEGADGET_STATE_DIR points at that holds other things.
OWNED_MARK_FILE = ".musegadget-state"
# What unpairing keeps in the state directory: the device's identity, its maker's SDK token, the file of the run
# record error_report.py keeps while the service runs (what's in it goes with the owner), the lock that
# orders pairing and unpairing (owner_lock()), and the command guard example's ledger where its earlier versions kept
# it: an administrator's audit record of the commands Muse ran, kept on purpose across owners (archive or remove it
# when the device changes hands). Everything else there is the owner's and goes (forget_owner()), so a file added
# later goes too.
KEEP_FILES = (IDENTITY_FILE, SDK_TOKEN_FILE, ERROR_REPORT_FILE, OWNER_LOCK_FILE, OWNED_MARK_FILE, "guard-ledger.jsonl")
# A new pairing, written beside the one it replaces until the earlier owner's files are gone (save_pairing()).
_NEXT_PAIRING_FILE = ".pairing.next"
# The device token rotation's journal (begin_rotation()): which refresh token a rotation presented (its hash, never
# the token), saved before the request goes and removed once the rotated pair is saved. Still there later, a
# request with that token may have reached the Muse API with no rotated pair saved for its answer. The owner's:
# unpairing removes it.
ROTATION_FILE = ".rotation.json"
# A pairing set aside, without its tokens, after the Muse API refused the refresh token of a rotation cut short
# (reject(hold=True)): the device is unpaired, and a new pairing or an unpair removes it.
HELD_PAIRING_FILE = ".pairing.held"
# What a held pairing keeps of the pairing: the device's own id, nothing of the owner's (an unpair keeps none of it).
_HELD_FIELDS = ("node_id",)
# save_json()'s copy of a file before it takes the file's place: hidden, at most the name's first 32 characters,
# then a random part, so it is short whatever the name. The pairing's files are written only under owner_lock(), so
# theirs is NAME.tmp, which _drop_pairing_copies() finds without listing the directory.
_COPY_NAME_CHARS = 32
_LOCKED_FILES = (PAIRING_FILE, _NEXT_PAIRING_FILE)
# "1": pairing and the saved pairing take any server host (server_hosts.py).
# Off by default; turn it on only for development.
CUSTOM_SERVER_HOSTS_ENV = "MUSEGADGET_CUSTOM_SERVER_HOSTS"
COMMANDS_DIR_ENV = "MUSEGADGET_COMMANDS_DIR"
DEFAULT_COMMANDS_DIR = Path("/etc/musegadget/commands.d")
# mgst_ plus 43 canonical base64url characters, as issued by gadgets.muse.ai.
_SDK_TOKEN = re.compile(r"mgst_[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]")
# A node id as a pairing stores it (identity.py).
NODE_ID_RE = re.compile(r"[a-z]+-[0-9a-f]{6}")
NO_NODE_ID = "Saved pairing has no node id (it was made by an earlier version)."


def custom_server_hosts() -> bool:
    """Whether any server host is accepted (CUSTOM_SERVER_HOSTS_ENV), for development."""
    return os.environ.get(CUSTOM_SERVER_HOSTS_ENV) == "1"


def state_dir() -> Path:
    return Path(os.environ.get(STATE_DIR_ENV) or DEFAULT_STATE_DIR)


def socket_path() -> Path:
    """Local socket where programs on this device hand messages to the service."""
    return Path(os.environ.get(SOCKET_ENV) or DEFAULT_SOCKET)


def commands_dir() -> Path:
    """Where the device's owner adds commands (see ``musegadget.commands``)."""
    return Path(os.environ.get(COMMANDS_DIR_ENV) or DEFAULT_COMMANDS_DIR)


def sdk_token(directory: Path | None = None) -> str | None:
    """The SDK token from $MUSEGADGET_SDK_TOKEN or the state dir, if any.

    Raises ValueError for a token that gadgets.muse.ai could not have issued.
    """
    token = os.environ.get(SDK_TOKEN_ENV)
    if not token:
        try:
            token = ((directory or state_dir()) / SDK_TOKEN_FILE).read_text(encoding="utf-8")
        except OSError:
            return None
    token = token.strip()
    if not token:
        return None
    if not _SDK_TOKEN.fullmatch(token):
        raise ValueError("the SDK token is not valid; copy it again from gadgets.muse.ai")
    return token


def sdk_token_hint(token: str | None) -> str:
    """The part of an SDK token gadgets.muse.ai shows, or "none" without a token.
    Kept in the root-only pairing file to tell which token pairing used; never
    printed or logged (sdk_token_fingerprint is what output shows)."""
    return token[:12] if token else "none"


def sdk_token_fingerprint(token: str | None) -> str:
    """What output may show of an SDK token: "none", or its length and a SHA-256
    prefix ("48 chars, sha256 1a2b3c4d"), never any of its characters (as the
    ESP32 firmware logs it)."""
    if not token:
        return "none"
    return f"{len(token)} chars, sha256 {hashlib.sha256(token.encode()).hexdigest()[:8]}"


def load_json(name: str, directory: Path | None = None) -> dict | None:
    path = (directory or state_dir()) / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except PermissionError:
        # Not the same as a missing file: identity.load_or_create() would
        # otherwise mint a new identity over one it merely can't read.
        raise
    except (OSError, ValueError):  # ValueError covers bad JSON and bad UTF-8
        return None
    return data if isinstance(data, dict) else None


def pairing_problem(saved: object) -> str | None:
    """Describe an invalid saved pairing without including credential values."""
    if not isinstance(saved, dict) or not all(
        isinstance(saved.get(key), str) and saved[key].strip()
        for key in ("access_token", "refresh_token")
    ):
        return "Saved pairing lacks device tokens."
    # Older records omit the timestamp and are refreshed on first use.
    stamp = saved.get("access_token_saved_at", 0)
    if type(stamp) not in (int, float) or not 0 <= stamp < float("inf"):
        return "Saved pairing has an invalid token timestamp."
    # The id its tokens were issued for, stored with them since pairings
    # stored it (identity.py). One made before has tokens for another id.
    node_id = saved.get("node_id")
    if not isinstance(node_id, str) or not NODE_ID_RE.fullmatch(node_id):
        return NO_NODE_ID
    return None


def save_json(name: str, data: dict, directory: Path | None = None) -> None:
    """Atomically and durably write ``data``, readable only by the owner.

    A crash or a power cut leaves either the old file or the new one, never a partial file; once this returns, the
    new one survives a power cut (the file and then its directory are synced).
    """
    directory = directory or state_dir()
    _make_dir(directory)
    path = directory / name
    # A copy beside it, its own unless it is one of _LOCKED_FILES, so writers at once never share one; a cut in
    # between leaves it there.
    while True:
        if name in _LOCKED_FILES:
            tmp = _tmp_path(path)
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
        else:
            tmp = path.parent / f".{path.name[:_COPY_NAME_CHARS]}.{secrets.token_hex(8)}.tmp"
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        try:
            fd = os.open(tmp, flags, 0o600)
            break
        except FileExistsError:
            continue
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _sync_dir(directory)


def _sync_dir(directory: Path) -> None:
    """Make a rename into ``directory`` survive a power cut: the file's own sync doesn't cover its name, and without
    this a cut soon after can bring back the file it replaced (on ext4, for the next few seconds)."""
    fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EBADF):   # a filesystem that can't sync a directory
            raise
    finally:
        os.close(fd)


def _tmp_path(path: Path) -> Path:
    """Where save_json() writes one of _LOCKED_FILES before it takes the file's place: a cut in between leaves it."""
    return path.with_suffix(path.suffix + ".tmp")


def _drop_pairing_copies(directory: Path) -> None:
    """The copies of a pairing a cut left mid-write (save_json()), the new pairing's and the saved one's: in a
    directory this package didn't make, which no sweep empties, they'd keep the tokens."""
    for name in (_NEXT_PAIRING_FILE, PAIRING_FILE):
        try:
            _tmp_path(directory / name).unlink()
        except FileNotFoundError:
            pass


def _make_dir(directory: Path) -> None:
    """The state directory, made (and marked as this package's) if it isn't there yet."""
    if directory.is_dir():
        return
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    (directory / OWNED_MARK_FILE).touch(mode=0o600)


def _owned(directory: Path) -> bool:
    """Whether unpairing may sweep the directory: the default one (by identity, through any path to it), or
    one this package made. OSError when that can't be told."""
    try:
        here = os.stat(directory)
    except FileNotFoundError:   # not made yet: the default by name; any other isn't the package's yet
        return Path(directory) == DEFAULT_STATE_DIR
    try:
        default = os.stat(DEFAULT_STATE_DIR)
    except FileNotFoundError:
        default = None
    if default is not None and (here.st_dev, here.st_ino) == (default.st_dev, default.st_ino):
        return True
    try:   # any error but "not there" is raised: whether it is can't be told
        os.stat(directory / OWNED_MARK_FILE)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


@contextlib.contextmanager
def owner_lock(directory: Path | None = None, blocking: bool = True, shared: bool = False,
               timeout: float | None = None):
    """Held while a pairing is saved or its owner forgotten, by every process: one never runs inside the other.
    Without ``blocking``, a lock held elsewhere raises BlockingIOError; with ``timeout``, one still held elsewhere
    after that many seconds does. ``shared`` is a reader's: the existing lock file, opened read-only (a read-only
    state directory allows it), locked against those changes only; with no lock file, nothing has changed the
    pairing under one, and nothing is locked. Yields the descriptor that holds the lock (None: nothing locked),
    open until the block ends."""
    directory = directory or state_dir()
    if shared:
        try:
            fd = os.open(directory / OWNER_LOCK_FILE, os.O_RDONLY)
        except FileNotFoundError:
            yield None
            return
        mode = fcntl.LOCK_SH
    else:
        _make_dir(directory)
        fd = os.open(directory / OWNER_LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
        mode = fcntl.LOCK_EX
    try:
        if timeout is None:
            fcntl.flock(fd, mode if blocking else mode | fcntl.LOCK_NB)
        else:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, mode | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
        yield fd
    finally:
        os.close(fd)   # and with it the lock


def forget_owner(directory: Path | None = None, *, pairing: dict | None = None, blocking: bool = True) -> bool:
    """Unpair: remove everything in the state directory but KEEP_FILES, the pairing and whatever else the owner left.

    `pairing`: only the owner of that one; paired again meanwhile, the new owner's state stays (False). The pairing
    goes last: cut short, the device is still paired, so the next unpair (the user's, or the Muse's when the device
    connects) finishes it. A directory this package didn't make (a MUSEGADGET_STATE_DIR pointed at another) gives up
    only the pairing. Without ``blocking``, a lock held elsewhere raises BlockingIOError."""
    directory = directory or state_dir()
    if not directory.is_dir():
        return True
    with owner_lock(directory, blocking=blocking):
        return _forget_locked(directory, pairing)


def reject(pairing: dict, directory: Path | None = None, *, blocking: bool = True,
           hold: bool = False) -> bool | None:
    """A pairing the Muse removed or revoked, in one owner transaction: if it is still the one saved, marked
    (mark_rejected()), so it is never used again across restarts, then its owner forgotten as forget_owner()
    does; the mark goes last, with the rest. True if none is saved (nothing of it left: a removal heard twice);
    False, touching nothing, if another pairing is saved now; None, touching nothing, if the saved one, or the
    state directory, can't be read (still to do). A mark that can't be written (no room for it) still lets the
    removal, which needs none, go on. Without ``blocking``, an owner lock held elsewhere raises BlockingIOError.

    ``hold``: the Muse API refused the refresh token of a token rotation cut short (``rotation_journaled()``). The
    pairing's record is also set aside as the device's id alone (HELD_PAIRING_FILE), so it can be told from a
    revocation, when that note can be written. Nothing uses it: the refused tokens are gone, and a new pairing or an
    unpair removes it. A note there already is this pairing's (any other owner's went with that owner), so a
    removal tried again without ``hold`` keeps it."""
    directory = directory or state_dir()
    try:
        os.stat(directory)
    except FileNotFoundError:   # no state directory: nothing left of it
        return True
    except OSError:   # can't be told: still to do
        return None
    with owner_lock(directory, blocking=blocking):
        try:
            current = load_json(PAIRING_FILE, directory)
        except OSError:
            return None
        if current is None:   # gone, or there but not read
            try:
                os.stat(directory / PAIRING_FILE)
            except FileNotFoundError:   # gone already: done, not "paired again"
                return True
            except OSError:
                pass
            return None
        if current != pairing:
            return False
        with contextlib.suppress(OSError):
            mark_rejected(pairing, directory)
        if hold:
            held = {key: pairing[key] for key in _HELD_FIELDS if key in pairing}
            held["held_at"] = int(time.time())
            # Only a note: a write that fails (a full disk) never keeps the refused pairing, which the removal below
            # removes all the same.
            with contextlib.suppress(OSError):
                save_json(HELD_PAIRING_FILE, held, directory)
        return _forget_locked(directory, None, keep=(HELD_PAIRING_FILE,))


def _forget_locked(directory: Path, pairing: dict | None, keep: tuple[str, ...] = ()) -> bool:
    if pairing is not None and load_json(PAIRING_FILE, directory) != pairing:
        return False
    if _owned(directory):
        _forget_owner_locked(directory, keep=keep)
    else:
        _drop_pending_report(directory)
        delete_json(_NEXT_PAIRING_FILE, directory)   # a new pairing a cut stopped writing
        _drop_pairing_copies(directory)
        _drop_rotation_records(directory, keep=keep)
        delete_json(PAIRING_FILE, directory)
        with contextlib.suppress(OSError):   # its removal lasts through a power loss, where a directory syncs
            _sync_dir(directory)
    return True


def held_pairing(directory: Path | None = None) -> dict | None:
    """The record reject(hold=True) set aside, while the device hasn't been paired again or unpaired since."""
    return load_json(HELD_PAIRING_FILE, directory)


def token_hash(token: object) -> str:
    """What names a token in the device's own records: a SHA-256 prefix, never any of its characters."""
    return hashlib.sha256(token.encode()).hexdigest()[:32] if isinstance(token, str) and token else ""


def begin_rotation(pairing: dict, directory: Path | None = None) -> bool:
    """Journal a token rotation of ``pairing`` before its request goes (ROTATION_FILE): saved and synced, so a stop,
    crash or power cut before the rotated pair is saved leaves it. Under owner_lock(). Returns whether this pairing's
    refresh token was journalled already (an earlier rotation of it was cut short, or had no answer). Raises OSError
    when it can't be saved: a rotation that can't journal couldn't save its pair either, so it doesn't start."""
    journaled = rotation_journaled(pairing, directory)
    if not journaled:
        save_json(ROTATION_FILE, {"refresh_token_hash": token_hash(pairing.get("refresh_token")),
                                  "started_at": int(time.time())}, directory)
    return journaled


def rotation_journaled(pairing: object, directory: Path | None = None) -> bool:
    """Whether a rotation that presented this pairing's refresh token was cut short or had no answer: the journal
    names that token. One that can't be read names none."""
    record = load_json(ROTATION_FILE, directory)
    token = pairing.get("refresh_token") if isinstance(pairing, dict) else None
    return bool(record and token and record.get("refresh_token_hash") == token_hash(token))


def end_rotation(directory: Path | None = None) -> None:
    """Close the journal: the rotated pair is saved, or the request provably never used the token. Under
    owner_lock(). A journal left by a failed delete names a token no pairing has any more, so it's harmless."""
    with contextlib.suppress(OSError):
        delete_json(ROTATION_FILE, directory)


def _drop_rotation_records(directory: Path, keep: tuple[str, ...] = ()) -> None:
    """The rotation's journal and a held pairing (unless kept), the last owner's: in a directory this package
    didn't make, which no sweep empties."""
    delete_json(ROTATION_FILE, directory)
    if HELD_PAIRING_FILE not in keep:
        delete_json(HELD_PAIRING_FILE, directory)


def pairing_is(owner: object) -> bool:
    """Whether the pairing saved now is still that owner's (pairing_owner()), read as every reader reads it
    (pairing_state()): what anything acting for an owner (a session's sends and commands, a voice call's audio)
    asks at the moment it acts. One the Muse removed (its mark matches, its cleanup not done yet) is nobody's, and
    one that can't be told (a failed read, a mark that can't be read) is as if gone."""
    state, pairing = pairing_state()
    return state not in (REJECTED, UNCLEAR) and pairing_owner(pairing) == owner


def pairing_owner(pairing: object) -> object:
    """What names a pairing's owner whatever its tokens: the id save_pairing() gave it, or, for one saved before
    pairings had ids, one its refresh token names (a hash, never the token). A token rotation keeps it: the service
    writes it into the rotated pairing as its id. None: not paired."""
    if not isinstance(pairing, dict):
        return None
    if pairing.get("pairing_id"):
        return pairing["pairing_id"]
    token = pairing.get("refresh_token")
    if not isinstance(token, str) or not token:
        return ""
    return "token-" + hashlib.sha256(token.encode()).hexdigest()[:32]


class PairedMeanwhile(Exception):
    """save_pairing(replacing=...): the saved pairing isn't the one setup opened over any more."""


ANY = object()   # save_pairing(replacing=ANY): whatever is saved now (a forced pairing)


def save_pairing(record: dict, directory: Path | None = None, *, replacing: object = ANY) -> None:
    """A new pairing, first or forced over another: it starts from the device's files alone (KEEP_FILES), as an
    unpair leaves them, so nothing an earlier owner or a hand-set gadget left reaches the new owner.

    The new pairing is written first beside the old one, so a write that fails leaves the old pairing and its files;
    then the earlier owner's files go, then it takes the old one's place in one step (a step that fails drops both
    pairings, as an unpair would, rather than leave the old one without its files). Cut short after the files went,
    the device is still paired to the old owner, with nothing of theirs left; the next pairing or unpair replaces or
    drops what was written. A running service sees the change (pairing_owner()) and moves to it.

    A removed pairing's mark stays: it names only that pairing, and goes with the next owner sweep. One that can't
    be read names no pairing and would keep the new one from being used: it goes. With ``replacing``, not over
    another record than that one (none there, or content that isn't one, is fine): PairedMeanwhile, with nothing
    changed, as when the saved pairing can't be read."""
    directory = directory or state_dir()
    record = {**record, "pairing_id": secrets.token_hex(16)}
    with owner_lock(directory):
        owned = _owned(directory)   # these, once, before anything is written
        if replacing is not ANY:
            current = _saved_record(directory)
            if current is not None and current != replacing:
                raise PairedMeanwhile()
        unclear = _unclear_mark(directory) if owned else None
        save_json(_NEXT_PAIRING_FILE, record, directory)
        if owned:
            _forget_owner_locked(directory, keep_pairing=True)
        else:
            _drop_pending_report(directory)
            _drop_pairing_copies(directory)   # the earlier owner's
            _drop_rotation_records(directory)
        try:
            os.replace(directory / _NEXT_PAIRING_FILE, directory / PAIRING_FILE)
        except OSError:
            # Not put in place: the new pairing goes, and, with the earlier owner's files gone, so does their pairing,
            # as an unpair leaves the device, rather than stay without them.
            with contextlib.suppress(OSError):
                delete_json(_NEXT_PAIRING_FILE, directory)
            if owned:
                with contextlib.suppress(OSError):
                    delete_json(PAIRING_FILE, directory)
            raise
        # In place: the device's pairing now, whatever the directory's sync says (a failed one only leaves the rename
        # to the filesystem's own time).
        with contextlib.suppress(OSError):
            _sync_dir(directory)
        if unclear is not None:
            _drop_mark(directory, unclear)


def _saved_record(directory: Path) -> dict | None:
    """The saved pairing record, or None if none is there (absent, or content that isn't one); one that can't
    be read raises PairedMeanwhile: what is there can't be told, so nothing is replaced."""
    try:
        record = json.loads((directory / PAIRING_FILE).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return None
    except OSError:
        raise PairedMeanwhile() from None
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _unclear_mark(directory: Path) -> os.stat_result | None:
    """The removal mark, if one is there that can't be read (it would keep a new pairing from being used); a
    failed look raises."""
    try:
        read = os.stat(directory / REJECTED_FILE)
    except FileNotFoundError:
        return None
    return read if _mark(directory) is None else None


def _drop_mark(directory: Path, read: os.stat_result) -> None:
    """That mark goes, if it is still the one read; or this raises."""
    path = directory / REJECTED_FILE
    try:
        now = os.stat(path)
        if (now.st_dev, now.st_ino) == (read.st_dev, read.st_ino):
            path.unlink()
    except FileNotFoundError:
        pass


def _drop_pending_report(directory: Path) -> None:
    """A crash report waiting to be sent, and what the run record holds of the last owner's time (a stopped or crashed
    service's record, whose next start would make a report of it; a running one's fault and count), are the last
    owner's: none reaches the next one. A service still running starts its record afresh, so a crash after the change
    is the new owner's to hear of. Under owner_lock(), as error_report.py's run start is."""
    report = load_json(ERROR_REPORT_FILE, directory)
    if not isinstance(report, dict):
        # One there that can't be read now (or isn't a record) can't be told from a report waiting: it goes, never
        # read later for the next owner.
        if (directory / ERROR_REPORT_FILE).exists():
            delete_json(ERROR_REPORT_FILE, directory)
        return
    changed = report.pop("pending", None) is not None
    run = report.get("run")
    if run is not None:
        from . import error_report   # it imports this module
        if isinstance(run, dict) and error_report.run_alive(run):
            fresh = {k: run[k] for k in ("boot_id", "pid", "version") if k in run}
            fresh["count"] = 0
            changed = changed or fresh != run
            report["run"] = fresh
        else:
            del report["run"]
            changed = True
    if not changed:
        return
    if report:
        save_json(ERROR_REPORT_FILE, report, directory)
    else:
        delete_json(ERROR_REPORT_FILE, directory)


def _forget_owner_locked(directory: Path, keep_pairing: bool = False, keep: tuple[str, ...] = ()) -> None:
    _drop_pending_report(directory)
    try:   # the pairing next to last, and a removed pairing's mark last, once the pairing is gone
        entries = sorted(directory.iterdir(), key=lambda p: (p.name == REJECTED_FILE, p.name == PAIRING_FILE))
    except FileNotFoundError:
        return
    for path in entries:
        if path.name in KEEP_FILES or path.name in keep or (
                keep_pairing and path.name in (PAIRING_FILE, _NEXT_PAIRING_FILE, REJECTED_FILE)):
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        if path.name == PAIRING_FILE:   # its removal lasts through a power loss, before any mark goes
            with contextlib.suppress(OSError):
                _sync_dir(directory)


GONE, VALID, INVALID, UNCLEAR, REJECTED = "gone", "valid", "invalid", "unclear", "rejected"


def pairing_fingerprint(pairing: dict) -> str:
    """A pairing's hash: what a removed pairing's mark holds, never its tokens."""
    return hashlib.sha256(json.dumps(pairing, sort_keys=True).encode()).hexdigest()


def pairing_state(directory: Path | None = None) -> tuple[str, dict | None]:
    """The saved pairing as every reader takes it: (VALID, the pairing); (GONE, None) when it is confirmed
    absent; (REJECTED, the record) when the Muse removed or revoked it and its cleanup hasn't gone through
    (its mark matches); (INVALID, the record) for one the service doesn't use (pairing_problem()), or (INVALID,
    None) for content that was read but isn't a JSON object (empty, partial); (UNCLEAR, the record or None)
    when it can't be told: a failed read, a mark that can't be read.
    Only REJECTED is reason to remove anything. The mark is read first: cleanup removes the pairing before
    it, so a matching mark is never missed."""
    directory = directory or state_dir()
    mark = _mark(directory)
    try:
        pairing = load_json(PAIRING_FILE, directory)
    except OSError:
        return UNCLEAR, None
    if pairing is None:   # gone, unreadable, or not a record: told apart by reading it as it is
        try:
            raw = (directory / PAIRING_FILE).read_bytes()
        except FileNotFoundError:
            return GONE, None
        except OSError:
            return UNCLEAR, None
        try:
            record = json.loads(raw.decode("utf-8"))   # as load_json reads it
        except ValueError:   # empty, partial, not UTF-8
            return INVALID, None
        # A record after all: the first read failed, so what it holds can't be told.
        return (UNCLEAR if isinstance(record, dict) else INVALID), None
    if mark is None:
        return UNCLEAR, pairing
    if mark == pairing_fingerprint(pairing):
        return REJECTED, pairing
    return (VALID if pairing_problem(pairing) is None else INVALID), pairing


def _mark(directory: Path) -> str | bool | None:
    """The removal mark's digest; False without one (or outside a state directory of the package's); None
    when it can't be read."""
    try:
        if not _owned(directory):   # the mark is kept only where this package keeps its state
            return False
        mark = json.loads((directory / REJECTED_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):   # unreadable, not UTF-8, not JSON
        return None
    digest = mark.get("pairing") if isinstance(mark, dict) else None
    return digest if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) else None


def mark_rejected(pairing: dict, directory: Path | None = None) -> bool:
    """Mark a pairing the Muse removed or revoked, so it is never used again across restarts while its cleanup
    hasn't gone through. Only in a state directory this package owns (it never writes a file it didn't make
    elsewhere): False there."""
    directory = directory or state_dir()
    if not _owned(directory):
        return False
    # save_json syncs the directory too: the mark is there for good before any of the owner's state goes.
    save_json(REJECTED_FILE, {"pairing": pairing_fingerprint(pairing)}, directory)
    return True


def delete_json(name: str, directory: Path | None = None) -> None:
    try:
        ((directory or state_dir()) / name).unlink()
    except FileNotFoundError:
        pass
