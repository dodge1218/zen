"""Advisory capacity checks and a cooperating, same-user launch queue."""
from contextlib import closing, contextmanager
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

from .trees import TreeMeter
from .config import state_dir
from .health import sample, reasons
from .util import read_text


def validate(mib, cores=1, workers=1, reserve_mib=4096, reserve_cores=1, pool_mib=None):
    for n in (mib, workers, reserve_mib, pool_mib if pool_mib is not None else 1):
        if type(n) is not int or not 0 <= n <= 2**31:
            raise ValueError("expected a nonnegative integer up to 2^31")
    for n in (cores, reserve_cores):
        if type(n) not in (int, float) or not 0 <= n <= 65536:
            raise ValueError("invalid core count")
    if not mib or not workers or cores < 0.01 or pool_mib == 0:
        raise ValueError("positive memory, workers and >=0.01 cores required")


def forecast(s, active=(), *, mib, cores=1, workers=1, reserve_mib=4096,
             reserve_cores=1, pool_mib=None):
    validate(mib, cores, workers, reserve_mib, reserve_cores, pool_mib)
    memory = sum(row["mib"] for row in active)
    cpu = sum(row["cores"] for row in active)
    pools = [r["pool"] for r in active if r["pool"] is not None]
    if pool_mib is not None:
        pools.append(pool_mib)
    ram = s["usable_mib"] - max([reserve_mib] + [r["ram_floor"] for r in active])
    usable = min([ram] + pools) - memory
    idle = s["cores"] * (1 - s["cpu_busy_pct"] / 100)
    spare = idle - cpu - max([reserve_cores] + [r["cpu_floor"] for r in active])
    blocked = []
    if usable < mib * workers:
        blocked.append("memory or pool headroom")
    if spare < cores * workers:
        blocked.append("CPU headroom")
    stalls = [r for r in reasons(s) if "swap" in r or "stalled for memory" in r]
    count = 0 if stalls else max(0, min(workers, usable // mib, math.floor(spare / cores)))
    return dict(schema_version=1, decision="fit" if count == workers else "wait",
                workers_fit=count, requested=workers, reasons=blocked + stalls,
                free_mib=max(0, usable), free_cores=round(max(0, spare), 3),
                reserved_mib=memory, reserved_cores=cpu, advisory=True, warnings=reasons(s), sample=s)


def process(pid, handle=None):
    if sys.platform == "win32":
        from .windows import process as windows_process
        return windows_process(pid, handle)
    from .util import boot_id
    path = Path("/proc") / str(pid)
    try:
        fields = (path / "stat").read_text(errors="replace").rsplit(")", 1)[1].split()
    except (FileNotFoundError, ProcessLookupError):
        return None
    if fields[0] in ("Z", "X"):
        return None
    boot = boot_id()
    if not boot or len(fields) < 22:
        raise ValueError("cannot verify Linux process identity")
    data = dict(identity=f"{boot}/{fields[19]}",
                cpu_s=(int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"),
                major_faults=int(fields[9]))
    for line in read_text(path / "status").splitlines():
        if line.startswith(("VmRSS:", "VmHWM:")):
            data["rss_bytes" if line.startswith("VmRSS") else "peak_bytes"] = int(line.split()[1]) * 1024
    for line in read_text(path / "io").splitlines():
        if line.startswith(("read_bytes:", "write_bytes:")):
            data[line.split(":")[0]] = int(line.split()[1])
    return data


def db_path():
    return state_dir(create=False) / "queue-v1.sqlite3"


@contextmanager
def transaction():
    state_dir()
    with closing(sqlite3.connect(db_path(), timeout=1, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS tickets(
            id INTEGER PRIMARY KEY AUTOINCREMENT, pid INTEGER, birth TEXT, rank REAL,
            state TEXT, mib INTEGER, cores REAL, pool INTEGER, ram_floor INTEGER, cpu_floor REAL)""")
        db.execute("CREATE TABLE IF NOT EXISTS receipts (body TEXT)")
        yield db
        db.commit()


def validate_ticket(row):
    if (type(row["pid"]) is not int or not 0 < row["pid"] < 2**32 or
            not isinstance(row["birth"], str) or not row["birth"] or
            row["state"] not in ("waiting", "starting", "running") or
            type(row["rank"]) not in (int, float) or not math.isfinite(row["rank"])):
        raise ValueError("invalid ticket, inspect queue state")
    validate(row["mib"], row["cores"], 1, row["ram_floor"], row["cpu_floor"], row["pool"])
    if row["pool"] is not None and row["pool"] < row["mib"]:
        raise ValueError("ticket exceeds pool")


def live(db, prune=False):
    rows = []
    for row in db.execute("SELECT * FROM tickets ORDER BY rank, id").fetchall():
        validate_ticket(row)
        try:
            owner = process(row["pid"])
        except PermissionError:
            rows.append(row)  # unknown is still held
            continue
        if owner and owner["identity"] == row["birth"]:
            rows.append(row)
        elif row["state"] == "starting":
            raise ValueError("interrupted launch, inspect running jobs and queue state before resetting")
        elif prune:
            db.execute("DELETE FROM tickets WHERE id=?", (row["id"],))
    return rows


def inspect_queue(history=False):
    path = db_path()
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if history:
            items = []
            for row in db.execute("SELECT body FROM receipts ORDER BY rowid DESC LIMIT 100"):
                try:
                    item = json.loads(row[0])
                    if isinstance(item, dict) and item.get("schema_version") == 1:
                        items.append(item)
                    else:
                        raise ValueError
                except (ValueError, TypeError):
                    print("zen: skipped invalid receipt", file=sys.stderr)
            return items
        return [r for r in live(db) if r["state"] != "waiting"]


def check(history_class=None, **options):
    validate(**options)
    peaks = []
    if history_class is not None:
        for item in inspect_queue(history=True):
            values = [item.get(k) for k in ("peak_bytes", "tree_peak_bytes")]
            peak = max((v for v in values if type(v) is int and 0 < v < 2**63), default=0)
            if (item.get("workload") == history_class and item.get("status") == "completed"
                    and peak):
                peaks.append((peak + 1048575) // 1048576)
        options["mib"] = max([options["mib"]] + peaks)
    result = forecast(sample(), inspect_queue(), **options)
    result.update(estimate_mib=options["mib"], historical_samples=len(peaks))
    return result


def acquire(db, ticket, s, options):
    rows = live(db, True)
    first = next((r for r in rows if r["state"] == "waiting"), None)
    if first is None or first["id"] != ticket:
        return None
    decision = forecast(s, [r for r in rows if r["state"] != "waiting"], **options)
    if decision["decision"] == "wait":
        return None
    db.execute("UPDATE tickets SET state='starting' WHERE id=?", (ticket,))
    return decision


def monitor(child, identity):
    stats = {}
    tree = TreeMeter()
    total = count = 0
    while True:
        try:
            snap = process(child.pid, getattr(child, "_handle", None))
        except OSError:
            snap = None
        if snap and snap["identity"] == identity:
            if snap.get("rss_bytes"):
                total += snap["rss_bytes"]
                count += 1
            snap.pop("identity")
            snap.pop("rss_bytes", None)
            stats.update(snap)
            if child.poll() is None:
                tree.observe(child.pid, identity)
        if child.poll() is not None:
            break
        try:
            child.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            continue
    return dict(stats, **tree.stats, rss_samples=count, mean_rss_bytes=total // count if count else None)


def queue(command, *, wait, priority, label, **options):
    validate(**options)
    if options.get("pool_mib") is not None and options["mib"] > options["pool_mib"]:
        raise ValueError("requested memory exceeds the declared pool")
    if not command or not 0 <= wait <= 86400 or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,48}", label):
        raise ValueError("expected command, wait 0..86400 and short plain class name")
    start = time.monotonic()
    pid = os.getpid()
    birth = process(pid)["identity"]
    rank = start - {"high": 10, "normal": 5, "low": 0}[priority]
    with transaction() as db:
        ticket = db.execute("INSERT INTO tickets VALUES(NULL,?,?,?,'waiting',?,?,?,?,?)",
                            (pid, birth, rank, options["mib"], options["cores"], options.get("pool_mib"),
                             options["reserve_mib"], options["reserve_cores"])).lastrowid
    child = None
    launched = None
    receipt = dict(schema_version=1, workload=label, requested=options, enforced=False,
                   status="cancelled", exit_code=None)
    try:
        while True:
            s = sample()
            with transaction() as db:
                if wait and time.monotonic() - start > wait:
                    decision = None
                else:
                    decision = acquire(db, ticket, s, options)
            if decision:
                break
            if time.monotonic() - start >= wait:
                receipt.update(status="timeout", sample=s)
                print("Zen timed out waiting for capacity or earlier jobs", file=sys.stderr)
                return 75
            time.sleep(min(0.25, max(0, start + wait - time.monotonic())))
        receipt.update(sample=s, status="launch_failed")
        launched = time.monotonic()
        child = subprocess.Popen(command)
        receipt.update(status="interrupted")
        info = process(child.pid, getattr(child, "_handle", None))
        if info:
            with transaction() as db:
                db.execute("UPDATE tickets SET state='running',pid=?,birth=? WHERE id=?",
                           (child.pid, info["identity"], ticket))
            receipt.update(monitor(child, info["identity"]))
        code = child.wait()
        receipt.update(exit_code=code, status="signal" if code < 0 else "failed" if code else "completed")
        return code if code >= 0 else 128 - code
    finally:
        end = time.monotonic()
        receipt.update(wait_s=round((launched or end) - start, 4),
                       elapsed_s=round(end - launched, 4) if launched else 0, finished=time.time())
        with transaction() as db:
            if child is None or child.poll() is not None:
                db.execute("DELETE FROM tickets WHERE id=?", (ticket,))
            db.execute("INSERT INTO receipts VALUES(?)", (json.dumps(receipt),))
            db.execute("DELETE FROM receipts WHERE rowid NOT IN (SELECT rowid FROM receipts ORDER BY rowid DESC LIMIT 100)")
