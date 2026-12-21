from __future__ import annotations

from contextlib import ExitStack
import os
import select
import signal
import time

from .models import Action
from .events import log_event
from .util import identity_matches, run_cmd
from .config import default_policy
from .scanner import scan_processes
from .policy import _expired_lease_actions


def execute_action(action: Action, force: bool = False, allow_docker: bool = False) -> str:
    if action.kind == "review":
        log_event("action_review", target=action.target, reason=action.reason, risk=action.risk)
        return f"review only: {action.target}"
    if action.kind == "kill-tree":
        if not action.meta.get("owned_by_zen"):
            log_event("action_blocked", kind=action.kind, target=action.target, reason="non-owned process")
            return f"blocked non-owned process kill: {action.target}"
        try:
            return _stop_lease(action, force)
        except OSError as exc:
            return f"cleanup incomplete {action.target}: {exc}"
    if action.kind == "docker-stop" and action.command:
        if not action.meta.get("owned_by_zen"):
            log_event("action_blocked", kind=action.kind, target=action.target, reason="non-owned docker")
            return f"blocked non-owned docker stop: {action.target}"
        if not allow_docker:
            log_event("action_blocked", kind=action.kind, target=action.target, reason="docker gate")
            return f"blocked docker stop without --allow-docker: {action.target}"
        from .scanner import scan_docker
        from .policy import _docker_actions
        policy = default_policy()
        if action not in _docker_actions(scan_docker(policy), policy, "safe"):
            return f"blocked changed or unverifiable container: {action.target}"
        result = run_cmd(action.command, timeout=30)
        if result.returncode != 0:
            return f"failed {action.target}: {result.stderr.strip()}"
        log_event("action_executed", kind=action.kind, target=action.target, reason=action.reason)
        return f"stopped container {action.target}"
    return f"unknown action {action.kind}:{action.target}"


def _stop_lease(action: Action, force: bool) -> str:
    # Replan from disk before each signal round. Never follow an arbitrary
    # unit name, saved group number, or descendants that left the group.
    if len(action.pids) != 1 or not identity_matches(action.pids[0], action.meta.get("identity")):
        return f"blocked stale process identity: {action.target}"
    root = action.pids[0]
    with ExitStack() as stack:
        handles = {}
        for sig in ([signal.SIGTERM, signal.SIGKILL] if force else [signal.SIGTERM]):
            processes = scan_processes(default_policy())
            if action not in _expired_lease_actions(processes):
                return f"blocked changed or protected lease: {action.target}"
            members = [processes[root]]
            if action.meta["session_owned"]:
                members.extend(p for p in processes.values() if p.pgid == root and p.pid != root)
            # Pin every target before sending the first signal. Never escalate
            # against a new process, including one reusing a previous PID.
            pending = set()
            for p in members:
                if sig == signal.SIGTERM:
                    fd = os.pidfd_open(p.pid)
                    handles[p.pid] = fd
                    stack.callback(os.close, fd)
                elif p.pid not in handles:
                    return f"blocked changed membership: {action.target}"
                expected = dict(action.meta["identity"], pid=p.pid, start_time_ticks=p.start_time_ticks)
                if not identity_matches(p.pid, expected):
                    return f"blocked stale process identity: {action.target}"
                pending.add(handles[p.pid])

            poll = select.poll()
            for fd in pending.copy():
                try:
                    signal.pidfd_send_signal(fd, sig)
                    poll.register(fd, select.POLLIN)
                except ProcessLookupError:
                    pending.remove(fd)
            deadline = time.monotonic() + 2
            while pending and time.monotonic() < deadline:
                for fd, _ in poll.poll(max(0, int(1000 * (deadline - time.monotonic())))):
                    pending.remove(fd)
                    poll.unregister(fd)
            if not pending:
                log_event("action_executed", action_kind=action.kind, target=action.target, reason=action.reason)
                return f"stopped {action.target}"
    return f"exit unconfirmed: {action.target}"
