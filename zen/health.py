"""Short host samples. Unknown counters stay unknown."""
import os
from pathlib import Path
import sys
import time

from .util import read_text


def _linux():
    from .scanner import read_memory
    memory = read_memory()
    lines = read_text(Path("/proc/stat")).splitlines()
    if not lines or not lines[0].startswith("cpu "):
        raise ValueError("CPU counters unavailable")
    cpu = list(map(int, lines[0].split()[1:9]))
    out = dict(ticks=sum(cpu), idle=sum(cpu[3:5]),
               available_mib=memory.mem_available_kb // 1024,
               total_mib=memory.mem_total_kb // 1024, swap_used_mib=memory.swap_used_kb // 1024)
    for line in lines + read_text(Path("/proc/vmstat")).splitlines():
        if line.startswith(("pswpin ", "pswpout ", "processes ")):
            key, value = line.split()
            out[key] = int(value)
    for kind in ("memory", "io", "cpu"):
        pressure = read_text(Path("/proc/pressure") / kind)
        for line in pressure.splitlines():
            if line.startswith("some "):
                out[kind + "_stall_pct_10s"] = float(line.split()[1].split("=")[1])
    # Intersect visible ancestor limits with host capacity. Hidden ancestors may be tighter.
    for line in read_text(Path("/proc/self/cgroup")).splitlines():
        if not line.startswith("0::/") or ".." in Path(line[3:]).parts:
            continue
        base = Path("/sys/fs/cgroup")
        directory = base / line[4:].lstrip("/")
        while directory == base or base in directory.parents:
            cap = read_text(directory / "memory.max").strip()
            if cap.isdigit():
                used = read_text(directory / "memory.current").strip()
                margin = max(0, int(cap) - int(used)) >> 20 if used.isdigit() else 0
                out["cgroup_free_mib"] = min(out.get("cgroup_free_mib", margin), margin)
            quota = read_text(directory / "cpu.max").split()
            if len(quota) == 2 and quota[0].isdigit() and int(quota[1]) > 0:
                limit = int(quota[0]) / int(quota[1])
                out["quota_cores"] = min(out.get("quota_cores", limit), limit)
            directory = directory.parent
    return out


def counters():
    if sys.platform == "win32":
        from .windows import counters as windows_counters
        return windows_counters()
    if sys.platform == "linux":
        return _linux()
    raise ValueError("Zen requires Linux or native Windows")


def sample(delay=0.25):
    before = counters()
    start = time.monotonic()
    time.sleep(delay)
    now = counters()
    duration = time.monotonic() - start
    elapsed = now.pop("ticks") - before["ticks"]
    idle = now.pop("idle") - before["idle"]
    if not now["total_mib"] or elapsed <= 0 or not 0 <= idle <= elapsed:
        raise ValueError("machine counters unavailable or reset")
    cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    now.update(schema_version=1, platform=sys.platform, interval_s=round(duration, 3),
               cpu_busy_pct=round(100 * (1 - idle / elapsed), 1),
               cores=min(cores, now.get("quota_cores", cores)), swap_pages_s=None)
    if sys.platform == "linux":
        for key in ("pswpin", "pswpout", "processes"):
            value = now.pop(key, None)
            if value is not None and key in before and value >= before[key]:
                now[key + "_s"] = round((value - before[key]) / duration, 1)
        if "pswpin_s" in now and "pswpout_s" in now:
            now["swap_pages_s"] = now["pswpin_s"] + now["pswpout_s"]
    now["usable_mib"] = min(now[k] for k in ("available_mib", "commit_free_mib", "cgroup_free_mib") if k in now)
    return now


def reasons(s):
    issues = []
    if s["usable_mib"] < 4096:
        issues.append("low memory headroom (<4 GiB)")
    if s.get("memory_stall_pct_10s", 0) >= 5:
        issues.append("tasks stalled for memory")
    if (s["swap_pages_s"] or 0) >= 256:
        issues.append("active swap traffic")
    if s.get("io_stall_pct_10s", 0) >= 10:
        issues.append("tasks waiting on I/O")
    if s["cpu_busy_pct"] >= 90 or s.get("cpu_stall_pct_10s", 0) >= 20:
        issues.append("little CPU headroom")
    if s.get("processes_s", 0) >= 200:
        issues.append("rapid task creation")
    return issues


def describe(s, *, advice=True):
    reasons_now = reasons(s)
    paging = s["swap_pages_s"]
    print("Machine health:", ", ".join(reasons_now) or "no warning in sampled counters")
    print(f"Available RAM: {s['available_mib']/1024:.1f} / {s['total_mib']/1024:.1f} GiB"
          f"   CPU busy: {s['cpu_busy_pct']:.1f}%")
    if "cgroup_free_mib" in s:
        print(f"Visible cgroup margin: {s['cgroup_free_mib']/1024:.1f} GiB")
    if "commit_free_mib" in s:
        print(f"Commit margin: {s['commit_free_mib']/1024:.1f} GiB")
    if s.get("swap_used_mib") and paging == 0:
        print("Occupied swap may be historical. No transfers seen during the sample.")
    print("Swap traffic:", "unknown" if paging is None else f"{paging:.1f} pages/s")
    if not advice:
        return
    if reasons_now:
        print("Wait and sample again before heavy work. A delay may reduce contention but costs time.")
    else:
        print("Check the next job with zen check --mib 2048. Short samples can miss spikes.")
    print("Zen made no changes.")
