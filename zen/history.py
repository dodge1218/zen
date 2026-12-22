from __future__ import annotations

import hashlib
import socket
import sys
import time
from typing import Any

from .audit import ProcessBucket
from .events import iter_history
from .models import MemoryInfo, ProcessInfo


def build_pressure_snapshot(
    pressure: str,
    memory: MemoryInfo,
    load: tuple[float, float, float],
    buckets: list[ProcessBucket],
    processes: list[ProcessInfo],
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "ts": time.time(),
        "pressure": pressure,
        "load": {
            "1m": load[0],
            "5m": load[1],
            "15m": load[2],
        },
        "memory": {
            "mem_total_kb": memory.mem_total_kb,
            "mem_available_kb": memory.mem_available_kb,
            "swap_total_kb": memory.swap_total_kb,
            "swap_used_kb": memory.swap_used_kb,
            "swap_used_pct": memory.swap_used_pct,
        },
        "workloads": [bucket.__dict__ for bucket in buckets],
        "top_swap": [_process_summary(proc) for proc in _top_processes(processes, "swap_kb")],
        "top_rss": [_process_summary(proc) for proc in _top_processes(processes, "rss_kb")],
        "top_cpu": [_process_summary(proc) for proc in _top_processes(processes, "cpu_pct")],
    }


def history_delta(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    previous_memory = previous.get("memory", {})
    current_memory = current.get("memory", {})
    previous_workloads = _workload_map(previous)
    current_workloads = _workload_map(current)
    names = sorted(set(previous_workloads) | set(current_workloads))
    return {
        "seconds": current.get("ts", 0) - previous.get("ts", 0),
        "swap_used_kb": current_memory.get("swap_used_kb", 0) - previous_memory.get("swap_used_kb", 0),
        "mem_available_kb": current_memory.get("mem_available_kb", 0) - previous_memory.get("mem_available_kb", 0),
        "workloads": [
            {
                "name": name,
                "cpu_pct": current_workloads.get(name, {}).get("cpu_pct", 0)
                - previous_workloads.get(name, {}).get("cpu_pct", 0),
                "rss_kb": current_workloads.get(name, {}).get("rss_kb", 0)
                - previous_workloads.get(name, {}).get("rss_kb", 0),
                "swap_kb": current_workloads.get(name, {}).get("swap_kb", 0)
                - previous_workloads.get(name, {}).get("swap_kb", 0),
                "count": current_workloads.get(name, {}).get("count", 0)
                - previous_workloads.get(name, {}).get("count", 0),
            }
            for name in names
        ],
    }


def _top_processes(processes: list[ProcessInfo], field: str, limit: int = 5) -> list[ProcessInfo]:
    return sorted(processes, key=lambda proc: getattr(proc, field), reverse=True)[:limit]


def _process_summary(proc: ProcessInfo) -> dict[str, Any]:
    return {
        "pid": proc.pid,
        "name": proc.name,
        "rss_kb": proc.rss_kb,
        "swap_kb": proc.swap_kb,
        "cpu_pct": proc.cpu_pct,
        "tags": sorted(proc.tags),
        "protected": proc.protected,
    }


def _workload_map(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    workloads = snapshot.get("workloads", [])
    if not isinstance(workloads, list):
        return {}
    return {
        item["name"]: item
        for item in workloads
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def scope():
    """History is local. Do not compare Windows and Linux or different hosts."""
    return hashlib.sha256(f"{sys.platform}/{socket.gethostname()}".encode()).hexdigest()[:16]


def valid_summary(data):
    from .trees import KNOWN, METRIC
    if not isinstance(data, dict) or data.get("metric") != METRIC:
        return False

    def count(n):
        return type(n) is int and 0 <= n < 2**63

    if not all(count(data.get(k)) for k in ("available_mib", "usable_mib", "skipped")):
        return False
    cpu = data.get("cpu_busy_pct")
    if type(cpu) not in (float, int) or not 0 <= cpu <= 100:
        return False
    helpers = data.get("helpers")
    if not isinstance(helpers, list) or not all(isinstance(x, str) and len(x) == 64 for x in helpers):
        return False
    if not isinstance(data.get("groups"), dict):
        return False
    for kind, group in data["groups"].items():
        if kind not in KNOWN or not isinstance(group, dict):
            return False
        if not all(count(group.get(k)) for k in ("roots", "processes", "measured")):
            return False
        if not count(group.get("memory_bytes")) and (group["measured"] or group.get("memory_bytes") is not None):
            return False
        if not (group["roots"] <= group["processes"] and group["measured"] <= group["processes"]):
            return False
    return True


def references():
    """Use an explicit baseline for trends and recent observations for helper origin."""
    expected = scope()
    baseline = None
    helpers = set()
    now = time.time()
    for row in iter_history():
        if row.get("scope") != expected or row.get("schema_version") != 1:
            continue
        ts = row.get("ts")
        if (type(ts) not in (int, float) or not 1 <= ts <= now
                or not valid_summary(row.get("diagnostics"))):
            continue
        if row.get("baseline") is True:
            baseline = row
        if now - ts <= 7 * 86400:
            helpers.update(row["diagnostics"]["helpers"])
    return baseline, helpers


def compare_baseline(previous, current):
    old = previous["diagnostics"]
    a, b = old["groups"], current["groups"]
    changes = []
    for kind in sorted(set(a) | set(b)):
        first, last = a.get(kind, {}), b.get(kind, {})
        change = {k: last.get(k, 0) - first.get(k, 0) for k in ("roots", "processes")}
        change["memory_bytes"] = (last.get("memory_bytes") or 0) - (first.get("memory_bytes") or 0)
        if any(g.get("measured") != g.get("processes") for g in (first, last)):
            change["memory_bytes"] = None
        if any(change.values()) or change["memory_bytes"] is None:
            changes.append(dict(kind=kind, **change))
    changes.sort(key=lambda r: abs(r["memory_bytes"] or 0), reverse=True)
    return dict(ts=previous["ts"], available_mib=current["available_mib"] - old["available_mib"],
                usable_mib=current["usable_mib"] - old["usable_mib"],
                cpu_points=round(current["cpu_busy_pct"] - old["cpu_busy_pct"], 1),
                previous_skipped=old["skipped"], groups=changes)
