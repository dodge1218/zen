"""Agent diagnostics. No command-line inspection or workload controls."""
from collections import defaultdict
import hashlib
import os
import sys
import time

from . import health, trees
from .config import default_policy
from .history import references, compare_baseline


def groups(snap):
    """One owner per PID. Prefer an enclosing agent to its runtime wrapper."""
    owners = {}
    grouped = defaultdict(list)
    for pid in snap.nodes:
        path = []
        seen = set()
        node = snap.nodes[pid]
        while node and node.pid not in owners and node.pid not in seen:
            path.append(node)
            seen.add(node.pid)
            node = trees.parent_of(snap.nodes, node)
        if node and node.pid in seen:  # malformed or ambiguous parent chain
            for child in path:
                owners[child.pid] = None
            continue
        owner = owners.get(node.pid) if node else None
        for child in reversed(path):
            if child.kind and (not owner or
                    (child.kind in trees.AGENTS and owner.kind not in trees.AGENTS) or
                    (child.kind in trees.INFERENCE and owner.kind in trees.RUNTIMES)):
                owner = child
            owners[child.pid] = owner
            if owner and child.pid != os.getpid():
                grouped[owner.pid].append(child)
    return grouped


def helper_key(node):
    # A linkable local fingerprint, never a raw PID or a command.
    return hashlib.sha256(f"{node.pid}/{node.birth}/{node.parent}".encode()).hexdigest()


def review_helpers(before, now, previous, protected, same_user):
    """Return leads only for previously observed agent helpers, never actions."""
    children = {n.parent for n in now.nodes.values()}
    review = []
    for node in now.nodes.values():
        if (node.kind not in trees.RUNTIMES or node.pid in children or node.pid == os.getpid()
                or node.kind in protected or node.name.lower() in protected
                or not node.parent or helper_key(node) not in previous):
            continue
        old = before.nodes.get(node.pid)
        if (not old or old.birth != node.birth or old.parent != node.parent
                or old.name != node.name or node.cpu != old.cpu
                or node.io is None or node.io != old.io):
            continue
        # An inaccessible parent is still present. Never treat it as missing.
        if node.parent in before.listed or node.parent in now.listed:
            continue
        if same_user(node):
            review.append(node)
    return review


def summarize(before, now, *, recording=False):
    groups_by_kind = {}
    helpers = []
    rows = []
    elapsed = now.when - before.when
    for pid, members in groups(now).items():
        root = now.nodes[pid]
        kind = root.kind
        total, measured = trees.measure(members)
        cpu, matched = trees.cpu_delta(members, before)
        pct = round(cpu * 100 / elapsed, 1) if elapsed > 0 and matched else None
        own = root.memory if root.pid != os.getpid() else None
        descendants = [n.memory for n in members if n.pid != pid]
        child_bytes = None if None in descendants else sum(descendants)
        rows.append(dict(pid=pid, kind=kind, processes=len(members), measured=measured,
                         memory_bytes=total, root_bytes=own, descendant_bytes=child_bytes,
                         cpu_pct=pct, cpu_measured=matched))
        group = groups_by_kind.setdefault(kind, dict(roots=0, processes=0, measured=0, memory_bytes=0))
        group["roots"] += 1
        group["processes"] += len(members)
        group["measured"] += measured
        group["memory_bytes"] += total or 0
        if recording and sys.platform == "win32" and kind in trees.AGENTS:
            from .windows import same_user
            for n in members:
                if n.kind in trees.RUNTIMES and same_user(n):
                    helpers.append(helper_key(n))
    for group in groups_by_kind.values():
        if group["measured"] == 0:
            group["memory_bytes"] = None
    return groups_by_kind, rows, helpers


def recommendations(s, delta, review_count):
    advice = []
    if s["usable_mib"] < 4096:
        constraint = "Available RAM"
        if s.get("commit_free_mib") == s["usable_mib"]:
            constraint = "Windows commit margin"
        elif s.get("cgroup_free_mib") == s["usable_mib"]:
            constraint = "Visible cgroup margin"
        advice.append(f"{constraint} is below 4 GiB. Defer extra workers and recheck after a job finishes.")
    if s.get("memory_stall_pct_10s", 0) >= 5 or (s["swap_pages_s"] or 0) >= 256:
        advice.append("Memory stalls or swap transfers are active. Postpone timing benchmarks and resample.")
    if s["cpu_busy_pct"] >= 90 or s.get("cpu_stall_pct_10s", 0) >= 20:
        advice.append("CPU contention is possible. Reduce parallelism on the next build or agent batch.")
    if s.get("io_stall_pct_10s", 0) >= 10:
        advice.append("Tasks are waiting on I/O. Stagger large reads and writes before adding workers.")
    if s.get("processes_s", 0) >= 200:
        advice.append("Rapid task creation. Check agent logs for repeated launches or retries.")
    if delta:
        growing = [r for r in delta["groups"] if (r["memory_bytes"] or 0) >= 128 << 20]
        if growing:
            biggest = max(growing, key=lambda r: r["memory_bytes"])
            advice.append(f"Check {biggest['kind']} sessions first. Their visible trees grew by "
                          f"{biggest['memory_bytes'] / 2**20:.0f} MiB. This alone does not establish a cause.")
    if review_count:
        advice.append("Match the helper to its terminal and logs. A missing parent can be intentional. No cleanup inferred.")
    if not advice:
        advice.append("Before another job, run zen check --mib 2048 with your estimated peak including helpers.")
    return advice


def diagnose(*, recording=False, local=False):
    """Sample twice around the host interval. Never persist a doctor's visit."""
    s = None
    try:
        before = trees.snapshot()
        s = health.sample()
        now = trees.snapshot()
    except OSError:
        if recording:
            raise
        s = s or health.sample()
        return dict(s, warnings=health.reasons(s), inventory_available=False,
                    recommendations=recommendations(s, None, 0)), None
    totals, rows, helpers = summarize(before, now, recording=recording)
    summary = dict(metric=trees.METRIC, groups=totals, helpers=helpers, skipped=now.skipped,
                   cpu_busy_pct=s["cpu_busy_pct"], available_mib=s["available_mib"],
                   usable_mib=s["usable_mib"])
    previous, known_helpers = (None, set()) if recording else references()
    delta = compare_baseline(previous, summary) if previous else None
    review = []
    if sys.platform == "win32" and known_helpers:
        from .windows import same_user
        protected = {name.lower() for name in default_policy().protect_names}
        review = review_helpers(before, now, known_helpers, protected, same_user)
    rows.sort(key=lambda r: r["memory_bytes"] or 0, reverse=True)
    result = dict(s, warnings=health.reasons(s), inventory_available=True,
                  tree_metric=trees.METRIC, skipped_processes=now.skipped,
                  tree_interval_s=round(now.when - before.when, 3), groups=totals,
                  trees=[{k: v for k, v in r.items() if local or k != "pid"} for r in rows],
                  since_baseline=delta, review_count=len(review),
                  review_evidence_available=bool(known_helpers),
                  review_observations=[dict(kind=n.kind, memory_bytes=n.memory,
                                            reason="previous_agent_helper_missing_parent_quiet_sample")
                                       for n in review],
                  recommendations=recommendations(s, delta, len(review)))
    if local:
        result["review"] = [(n.pid, n.kind) for n in review]
        result["largest"] = sorted(((n.rss, n.pid) for n in now.nodes.values() if n.rss), reverse=True)[:5]
    return result, summary


def describe(report):
    health.describe(report, advice=False)
    if not report["inventory_available"]:
        print("Process inventory unavailable. Tree attribution and comparison skipped.")
    else:
        metric = "private working set" if report["tree_metric"] == "private_working_set" else "PSS"
        print(f"Visible agent and runtime groups ({metric}, 100% CPU = one logical core). "
              f"{report['skipped_processes']} processes unreadable or exited.")
        for r in report["trees"][:5]:
            memory = f"{r['memory_bytes']/2**20:.0f} MiB" if r["memory_bytes"] is not None else "unknown MiB"
            cpu = f"{r['cpu_pct']:.1f}%" if r["cpu_pct"] is not None else "unknown"
            children = r["descendant_bytes"]
            detail = f"{r['measured']}/{r['processes']} measured"
            if children is not None and r["measured"] == r["processes"]:
                detail = f"{r['processes']} processes, {children/2**20:.0f} MiB in descendants"
            print(f"  {r['kind']} PID {r['pid']}  {memory} ({detail})"
                  f"  CPU {cpu} ({r['cpu_measured']}/{r['processes']})")
        busiest = max(report["trees"], key=lambda r: r["cpu_pct"] or 0, default=None)
        if busiest and (busiest["cpu_pct"] or 0) >= 50 and busiest not in report["trees"][:5]:
            print(f"  Highest CPU outside this list: {busiest['kind']} PID {busiest['pid']} "
                  f"at {busiest['cpu_pct']:.1f}%")
        if not report["trees"]:
            print("  No recognized trees visible.")
        delta = report["since_baseline"]
        if delta:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(delta["ts"]))
            print(f"Since your baseline ({stamp}): available RAM {delta['available_mib']:+} MiB,"
                  f" usable {delta['usable_mib']:+} MiB, CPU {delta['cpu_points']:+.1f} points.")
            if delta["previous_skipped"] != report["skipped_processes"]:
                print("Visibility changed. Some differences may be due to unreadable or exited processes.")
            for row in delta["groups"][:5]:
                change = row["memory_bytes"]
                text = f"{change/2**20:+.0f} MiB" if change is not None else "memory incomplete"
                print(f"  {row['kind']} {row['processes']:+} processes, {text}")
        else:
            print("No compatible baseline. When things run well, save one with zen history --baseline.")
        if sys.platform == "win32":
            print("Largest visible working sets (overlap the groups and may share pages):")
            for size, pid in report["largest"]:
                print(f"  PID {pid}: {size >> 20} MiB")
            if not report["review_evidence_available"]:
                print("No recent agent helper history. Use zen history --record while agents are running.")
            elif not report["review"]:
                print("No previously observed helper met all review criteria.")
            if report["review"]:
                print("Review only. Previously under an agent, parent now missing, no sampled CPU or read/write traffic:")
                for pid, kind in report["review"][:5]:
                    print(f"  {kind} PID {pid}")
    for advice in report["recommendations"]:
        print(advice)
    print("Short samples can miss spikes. Zen made no changes.")
