"""Read-only point samples. No command lines, environment or working directories."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import sys
import time

from .util import boot_id, parse_stat_with_start_time

METRIC = "private_working_set" if sys.platform == "win32" else "pss"
AGENTS = {"claude", "codex", "openclaw", "gemini"}
RUNTIMES = {"python", "pythonw", "node", "bun", "deno", "java", "dotnet"}
INFERENCE = {"ollama", "llama-server"}
KNOWN = AGENTS | RUNTIMES | INFERENCE


@dataclass
class Node:
    pid: int
    parent: int
    name: str
    birth: int
    cpu: float
    memory: int | None = None
    rss: int | None = None
    io: tuple | None = None

    @property
    def kind(self):
        name = self.name.lower().removesuffix(".exe")
        if re.fullmatch(r"python3(?:\.\d+)?", name):
            return "python"
        return name if name in KNOWN else None


@dataclass
class Snapshot:
    nodes: dict[int, Node]
    listed: set[int]
    when: float
    skipped: int = 0


def descendants(entries, root):
    children = {}
    for pid, (parent, _) in entries.items():
        children.setdefault(parent, []).append(pid)
    pending, seen = [root], set()
    while pending:
        pid = pending.pop()
        if pid not in seen and pid in entries:
            seen.add(pid)
            yield pid
            pending.extend(children.get(pid, ()))


def parent_of(nodes, node):
    parent = nodes.get(node.parent)
    # A stale creator PID can refer to an entirely unrelated, younger process.
    return parent if parent and parent.birth <= node.birth and parent != node else None


def _linux_stat(path):
    text = (path / "stat").read_text(errors="replace")
    name, state, parent, _, _, birth = parse_stat_with_start_time(text)
    if state in ("Z", "X") or birth is None:
        return None
    fields = text.rsplit(")", 1)[1].split()
    return Node(int(path.name), parent, name, birth,
                (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"))


def _pss(path, node):
    try:
        with (path / "smaps_rollup").open() as f:
            for line in f:
                if line.startswith("Pss:"):
                    current = _linux_stat(path)
                    if current and (current.birth, current.parent) == (node.birth, node.parent):
                        return int(line.split()[1]) * 1024
                    break
    except (OSError, ValueError, IndexError):
        pass
    return None


def snapshot(root=None, *, proc=Path("/proc")):
    """Observe all visible processes for doctor or just one queue subtree."""
    when = time.monotonic()
    nodes = {}
    if sys.platform == "win32":
        from .windows import entries, process
        table, cutoff = entries()
        selected = table if root is None else list(descendants(table, root))
        for pid in selected:
            try:
                data = process(pid)
            except OSError:
                continue
            if not data or not 0 < int(data["identity"]) <= cutoff:
                continue
            ppid, name = table[pid]
            io = (data["read_bytes"], data["write_bytes"]) if "read_bytes" in data else None
            nodes[pid] = Node(pid, ppid, name, int(data["identity"]), data["cpu_s"],
                              data.get("private_ws_bytes"), data.get("rss_bytes"), io)
        return Snapshot(nodes, set(table), when, len(selected) - len(nodes))
    listed = set()
    for path in proc.iterdir():
        if not path.name.isdigit():
            continue
        listed.add(int(path.name))
        try:
            node = _linux_stat(path)
        except (OSError, ValueError, IndexError):
            continue
        if node:
            nodes[node.pid] = node
    return Snapshot(nodes, listed, when, len(listed) - len(nodes))


def measure(members, proc=Path("/proc")):
    if sys.platform == "linux":
        for node in members:
            node.memory = _pss(proc / str(node.pid), node)
    values = [n.memory for n in members if n.memory is not None]
    return sum(values) if values else None, len(values)


def cpu_delta(members, before):
    delta = 0.0
    matched = 0
    for node in members:
        old = before.nodes.get(node.pid)
        if old and old.birth == node.birth and node.cpu >= old.cpu:
            delta += node.cpu - old.cpu
            matched += 1
    return delta, matched


def subtree(snap, pid, identity):
    node = snap.nodes.get(pid)
    if not node:
        return []
    expected = str(node.birth) if sys.platform == "win32" else f"{boot_id()}/{node.birth}"
    if identity != expected:
        return []
    edges = {}
    for child in snap.nodes.values():
        parent = parent_of(snap.nodes, child)
        edges[child.pid] = (parent.pid if parent else None, child.name)
    return [snap.nodes[p] for p in descendants(edges, pid)]


class TreeMeter:
    """Sample simultaneous totals. Never add historical peaks or shared RSS."""
    def __init__(self):
        self.next_at = 0
        self.before = None
        self.cpu = 0.0
        self.stats = dict(tree_metric=METRIC, tree_samples=0, tree_max_processes=0,
                          tree_peak_bytes=None, tree_partial_samples=0, tree_skipped=0,
                          tree_cpu_s=None, tree_cpu_intervals=0, tree_cpu_partial_intervals=0)

    def observe(self, pid, identity):
        if time.monotonic() < self.next_at:
            return
        stats = self.stats
        try:
            snap = snapshot(pid)
            members = subtree(snap, pid, identity)
            if not members:
                raise ValueError("root identity unavailable")
            total, measured = measure(members)
            stats["tree_samples"] += 1
            stats["tree_max_processes"] = max(stats["tree_max_processes"], len(members))
            missing = sys.platform == "win32" and (snap.skipped or len(members) < len(snap.nodes))
            if measured != len(members) or missing:
                stats["tree_partial_samples"] += 1
            if total is not None and total > (stats["tree_peak_bytes"] or 0):
                stats.update(tree_peak_bytes=total, tree_peak_measured=measured,
                             tree_peak_processes=len(members))
            if self.before:
                delta, matched = cpu_delta(members, self.before)
                stats["tree_cpu_intervals"] += 1
                if matched != len(members) or matched != len(self.before.nodes) or missing:
                    stats["tree_cpu_partial_intervals"] += 1
                if matched:
                    self.cpu += delta
                    stats["tree_cpu_s"] = round(self.cpu, 6)
            snap.nodes = {n.pid: n for n in members}
            self.before = snap
        except (ValueError, OSError):
            # Optional telemetry must never interrupt supervision or release a ticket.
            stats["tree_skipped"] += 1
            self.before = None
        self.next_at = time.monotonic() + (0.4 if stats["tree_samples"] == 1 else 1.0)
