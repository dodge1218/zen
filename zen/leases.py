from __future__ import annotations

from contextlib import contextmanager
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

from .config import state_dir
from .events import log_event
from .models import Lease, ProcessInfo
from .util import boot_time, process_identity


def lease_path() -> Path:
    return state_dir() / "leases.json"


def lock_path() -> Path:
    return state_dir() / "leases.lock"


def load_leases() -> list[Lease]:
    with _locked(exclusive=True):
        return _read_leases_unlocked()


def snapshot_leases() -> list[Lease]:
    """Read one atomically replaced generation. No locks, repair or directory creation."""
    return _read_leases_unlocked(repair=False)


def _valid(lease: Lease) -> bool:
    def timestamp(value):
        return type(value) in (int, float) and 0 <= value < 2**53

    return (
        isinstance(lease.id, str) and bool(lease.id)
        and isinstance(lease.klass, str)
        and isinstance(lease.command, list) and all(isinstance(c, str) for c in lease.command)
        and all(type(v) is int and 0 < v < 2**31 for v in (lease.pid, lease.pgid))
        and type(lease.allow_kill) is bool and type(lease.session_owned) is bool
        and timestamp(lease.started_at)
        and (lease.started_boot is None or timestamp(lease.started_boot))
        and (lease.ttl_seconds is None or (type(lease.ttl_seconds) is int and timestamp(lease.ttl_seconds)))
        and all(isinstance(v, dict) for v in (lease.identity, lease.budget, lease.runtime))
    )


def _read_leases_unlocked(repair: bool = True) -> list[Lease]:
    path = state_dir(create=False) / "leases.json"
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, list):
            raise ValueError("expected lease list")
        leases = [Lease(**item) for item in data]
        if not all(map(_valid, leases)) or len({lease.id for lease in leases}) != len(leases):
            raise ValueError("invalid or duplicate lease")
        return leases
    except FileNotFoundError:
        return []
    except (ValueError, TypeError, RecursionError) as exc:
        if not repair:
            print("warning: invalid Zen lease store, cleanup disabled", file=sys.stderr)
            return []
        corrupt_path = _quarantine_corrupt_lease_file(path)
        if corrupt_path == path:
            raise OSError("cannot quarantine invalid lease store") from exc
        log_event("lease_store_corrupt", path=str(path), quarantined_as=str(corrupt_path))
        print(f"warning: quarantined corrupt Zen lease store {path} -> {corrupt_path}: {exc}", file=sys.stderr)
        return []


def save_leases(leases: list[Lease]) -> None:
    with _locked(exclusive=True):
        _write_leases_unlocked(leases)


def _write_leases_unlocked(leases: list[Lease]) -> None:
    path = lease_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps([lease.__dict__ for lease in leases], indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".leases.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as tmp:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def create_lease(
    klass: str,
    command: list[str],
    pid: int,
    pgid: int,
    ttl_seconds: int | None,
    cleanup: str | None,
    cwd: str | None = None,
    allow_kill: bool = False,
    budget: dict | None = None,
    runtime: dict | None = None,
    session_owned: bool = False,
    expected_proc: ProcessInfo | None = None,
) -> Lease:
    identity = process_identity(pid)
    if expected_proc is not None and allow_kill:
        if (expected_proc.protected or expected_proc.uid != os.getuid()
                or any(identity.get(key) is None or identity[key] != getattr(expected_proc, key)
                       for key in ("pid", "uid", "pgid", "sid", "start_time_ticks"))):
            raise ValueError("refusing kill permission for protected, foreign or changed process")
    lease = Lease(
        id=str(uuid.uuid4()),
        klass=klass,
        command=command,
        pid=pid,
        pgid=pgid,
        started_at=time.time(),
        started_boot=boot_time(),
        session_owned=session_owned,
        ttl_seconds=ttl_seconds,
        cwd=cwd or os.getcwd(),
        cleanup=cleanup,
        allow_kill=allow_kill,
        budget=budget or {},
        identity=identity,
        runtime=runtime or {},
    )
    with _locked(exclusive=True):
        leases = _read_leases_unlocked()
        leases.append(lease)
        _write_leases_unlocked(leases)
    log_event(
        "lease_created",
        lease_id=lease.id,
        klass=lease.klass,
        pid=lease.pid,
        pgid=lease.pgid,
        ttl_seconds=lease.ttl_seconds,
        allow_kill=lease.allow_kill,
        budget=lease.budget,
        runtime=lease.runtime,
    )
    return lease


def prune_dead_leases() -> list[Lease]:
    live: list[Lease] = []
    with _locked(exclusive=True):
        leases = _read_leases_unlocked()
        for lease in leases:
            try:
                Path(f"/proc/{lease.pid}").stat()
                live.append(lease)
            except FileNotFoundError:
                log_event("lease_pruned_dead", lease_id=lease.id, pid=lease.pid, klass=lease.klass)
                continue
            except PermissionError:
                live.append(lease)
        _write_leases_unlocked(live)
    return live


def _quarantine_corrupt_lease_file(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = path.with_name(f"{path.name}.corrupt-{stamp}")
    counter = 0
    while candidate.exists():
        counter += 1
        candidate = path.with_name(f"{path.name}.corrupt-{stamp}-{counter}")
    try:
        os.replace(path, candidate)
    except OSError:
        return path
    return candidate


@contextmanager
def _locked(exclusive: bool):
    import fcntl

    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
