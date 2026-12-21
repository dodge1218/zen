from __future__ import annotations

import os
import signal
import time

from .config import Policy
from .docker import verified_labels, MANAGED_LABEL, docker_container_expired, docker_container_has_expiry
from .leases import snapshot_leases
from .util import boot_id, boot_time
from .models import Action, DockerContainer, MemoryInfo, ProcessInfo


def pressure_level(memory: MemoryInfo, load1: float, policy: Policy) -> str:
    t = policy.thresholds
    if memory.mem_available_gb <= 1:
        return "black"
    if memory.mem_available_gb <= t.red_available_gb or load1 >= t.red_load_1m:
        return "red"
    if memory.mem_available_gb <= t.yellow_available_gb or load1 >= t.yellow_load_1m:
        return "yellow"
    return "green"


def plan_actions(
    processes: dict[int, ProcessInfo],
    containers: list[DockerContainer],
    policy: Policy,
    tier: str = "normal",
) -> list[Action]:
    actions: list[Action] = []
    actions.extend(_expired_lease_actions(processes))
    actions.extend(_ephemeral_process_actions(processes, tier=tier))
    actions.extend(_docker_actions(containers, policy, tier=tier))
    return _dedupe_actions(actions)


def _expired_lease_actions(processes: dict[int, ProcessInfo]) -> list[Action]:
    actions: list[Action] = []
    now = time.time()
    boot, elapsed = boot_id(), boot_time()
    for lease in snapshot_leases():
        if lease.ttl_seconds is None:
            continue
        reliable = bool(boot and boot == lease.identity.get("boot_id")
                        and lease.started_boot is not None and elapsed is not None)
        expired = (elapsed >= lease.started_boot + lease.ttl_seconds if reliable
                   else now >= lease.expired_at)
        if expired:
            proc = processes.get(lease.pid)
            if proc and proc.protected:
                continue
            if lease.allow_kill:
                if (not reliable or not proc or lease.pid <= 1 or lease.pgid != proc.pgid
                        or not _lease_identity_matches(lease.identity, proc)
                        or not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal")
                        or not _eligible_group(lease, processes)):
                    actions.append(
                        Action(
                            kind="review",
                            target=f"lease:{lease.id}",
                            reason=f"expired {lease.klass} lease has stale or unverifiable identity, unsafe group or missing pidfd support",
                            pids=[lease.pid],
                            risk="blocked",
                            meta={
                                "pgid": lease.pgid,
                                "command": " ".join(lease.command),
                                "lease_id": lease.id,
                                "budget": lease.budget,
                            },
                        )
                    )
                    continue
                actions.append(
                    Action(
                        kind="kill-tree",
                        target=f"lease:{lease.id}",
                        reason=f"expired {lease.klass} lease",
                        pids=[lease.pid],
                        risk="safe",
                        meta={
                            "pgid": lease.pgid,
                            "command": " ".join(lease.command),
                            "owned_by_zen": True,
                            "lease_id": lease.id,
                            "budget": lease.budget,
                            "identity": lease.identity,
                            "runtime": lease.runtime,
                            "session_owned": lease.session_owned,
                        },
                    )
                )
            else:
                actions.append(
                    Action(
                        kind="review",
                        target=f"lease:{lease.id}",
                        reason=f"expired {lease.klass} lease without kill permission",
                        pids=[lease.pid],
                        risk="blocked",
                        meta={"pgid": lease.pgid, "command": " ".join(lease.command), "budget": lease.budget},
                    )
                )
    return actions


def _eligible_group(lease, processes):
    if not lease.session_owned:
        return True
    return lease.pid == lease.pgid == processes[lease.pid].sid and all(
        not p.protected and p.uid == os.getuid() and p.sid == lease.pid
        and p.start_time_ticks is not None
        for p in processes.values() if p.pgid == lease.pid
    )


def _lease_identity_matches(identity: dict, proc: ProcessInfo) -> bool:
    if not identity or proc.uid != os.getuid():
        return False
    checks = {
        "uid": proc.uid,
        "pid": proc.pid,
        "pgid": proc.pgid,
        "sid": proc.sid,
        "start_time_ticks": proc.start_time_ticks,
    }
    for key, value in checks.items():
        if type(identity.get(key)) is not int or identity.get(key) != value:
            return False
    return True


def _ephemeral_process_actions(processes: dict[int, ProcessInfo], tier: str) -> list[Action]:
    actions: list[Action] = []
    roots: list[ProcessInfo] = []
    for proc in processes.values():
        if "ephemeral" not in proc.tags or proc.protected:
            continue
        parent = processes.get(proc.ppid)
        if parent and "ephemeral" in parent.tags and not parent.protected:
            continue
        roots.append(proc)
    for proc in sorted(roots, key=lambda p: p.cpu_pct + p.rss_kb / 1024 / 1024, reverse=True):
        actions.append(
            Action(
                kind="review",
                target=f"pid:{proc.pid}",
                reason=f"possible ephemeral workload: {proc.name}",
                pids=[proc.pid],
                risk="review",
                meta={"cmdline": proc.cmdline[:300], "cwd": proc.cwd},
            )
        )
    return actions


def _docker_actions(containers: list[DockerContainer], policy: Policy, tier: str) -> list[Action]:
    actions: list[Action] = []
    for container in containers:
        if container.name in policy.keep_container_names:
            continue
        expired = docker_container_expired(container.labels, now=time.time())
        if expired and verified_labels(container.container_id, container.labels):
            actions.append(
                Action(
                    kind="docker-stop",
                    target=container.name,
                    reason=f"expired Zen-owned container: {container.image}",
                    command=["docker", "stop", container.container_id],
                    risk="safe",
                    meta={
                        "owned_by_zen": True,
                        "container_id": container.container_id,
                        "labels": container.labels,
                    },
                )
            )
            continue
        if _is_zen_owned_container(container) and (expired or not docker_container_has_expiry(container.labels)):
            actions.append(
                Action(
                    kind="review",
                    target=container.name,
                    reason=f"Zen-owned container without verified identity and expiry labels: {container.image}",
                    risk="blocked",
                    meta={
                        "container_id": container.container_id,
                        "labels": container.labels,
                    },
                )
            )
            continue
        name_match = container.name in policy.poc_container_names
        image_match = any(container.image.startswith(prefix) for prefix in policy.poc_container_images)
        if name_match or (tier == "aggressive" and image_match):
            actions.append(
                Action(
                    kind="review",
                    target=container.name,
                    reason=f"possible disposable container: {container.image}",
                    risk="review",
                    meta={
                        "container_id": container.container_id,
                        "image": container.image,
                    },
                )
            )
    return actions


def _is_zen_owned_container(container: DockerContainer) -> bool:
    return container.labels.get(MANAGED_LABEL) == "true"


def _dedupe_actions(actions: list[Action]) -> list[Action]:
    seen: set[tuple[str, str]] = set()
    out: list[Action] = []
    for action in actions:
        key = (action.kind, action.target)
        if key in seen:
            continue
        seen.add(key)
        out.append(action)
    return out
