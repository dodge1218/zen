"""Offline Linux policy example. All PIDs, readings and ground truth are invented.
Run with the installed zen-agent package. No real inventories, signals or containers.
"""
from unittest.mock import patch

from zen.config import Policy
from zen.models import Lease, ProcessInfo
from zen.policy import plan_actions
from zen.scanner import tag_process


def preview():
    # pid, executable, command text, scenario, RSS MiB, CPU percent
    examples = [
        (101, "python", "python experiment", "finished owner", 180, 0.0),
        (102, "node", "pnpm -r build", "active build", 320, 65.0),
        (103, "python", "python pool", "idle by design", 64, 0.0),
        (104, "postgres", "postgres", "protected DB", 256, 1.5),
        (105, "worker", "worker", "unknown", 72, 0.0),
    ]
    policy = Policy()
    processes = {}
    leases = []
    for pid, name, cmd, label, mib, cpu in examples:
        proc = ProcessInfo(pid, 1, pid, pid, name, "R" if cpu else "S",
                           mib * 1024, 0, cpu, cmd)
        tag_process(proc, policy)
        processes[pid] = proc
        if pid in (101, 104):
            leases.append(Lease(str(pid), "fixture", [cmd], pid, pid, 1, 1, ".",
                                allow_kill=False))
    with patch("zen.policy.snapshot_leases", return_value=leases), \
         patch("zen.policy.boot_id", return_value="fixture"), \
         patch("zen.policy.boot_time", return_value=10):
        actions = plan_actions(processes, [], policy)
    if sorted((a.pids, a.kind) for a in actions) != [([101], "review"), ([102], "review")]:
        raise ValueError("unexpected preview")
    print("Linux policy fixture   /   synthetic readings")
    print("Scenario           RSS MiB    CPU     Result")
    for pid, _, _, label, mib, cpu in examples:
        result = "protected" if processes[pid].protected else "no flag"
        if any(pid in a.pids for a in actions):
            result = "review"
        print(f"{label:17} {mib:7} {cpu:6.1f}%    {result}")
    print("2 to review, including an active build. No action.")


if __name__ == "__main__":
    preview()
