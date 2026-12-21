# Linux safety and authority

The default `zen` and `zen check` are read-only. `zen clean`, `zen explain` and `zen clean --json` plan actions. Review-only suggestions never authorize termination. The Linux reaper is an explicit intervention, even with --once. No service is installed by the Python package.

## Protect essential work

Keep important jobs outside expiring killable leases. Use an observe-only `zen adopt PID --ttl 2h` when you need a reminder. To add exclusions, merge these fields into ~/.config/zen/policy.json (or ZEN_CONFIG_DIR/policy.json). Preserve existing settings.

```json
{
  "extra_protect_names": ["my-solver", "clang"],
  "extra_protect_cmd_substrings": ["/research/long-build/"],
  "extra_keep_container_names": ["dev-db"]
}
```

Use `zen config --init` to start a policy and `zen clean` to inspect. Keys without extra_ replace lists, including defaults. Linux process names can be truncated. Names and substring heuristics cannot guarantee protection. Missing or unreadable metadata limits visibility. The kernel, external supervisors and other users are outside Zen's control.

## Signal boundary

Only explicitly requested Linux cleanup or reaping can act on killable expired process leases. `zen run` creates a session. Passing a TTL makes the workload eligible for later cleanup. For an adopted PID, only --allow-kill grants that authority, limited to the process itself. Linux boot time governs new TTLs. The planner checks UID, PID, process group, session, start ticks, boot and protection. A new session must still have its leader and all visible members in its original group must pass checks. Revalidation uses pidfds before signaling individual members. A runtime without pidfd support cannot perform these kills. Members that escaped the group or appeared after the scan can survive. A process can also change executable without changing PID. Group cleanup is best effort.

SIGTERM can lose work. --force permits escalation to SIGKILL on pinned targets after a grace period. Neither can restore a job. Inspect first. Lease writes use a lock and atomic replacement. Inspection leaves damaged state in place. Mutating lease maintenance can quarantine invalid stores and preserve a backup. A corrupt record may prevent other valid leases from being acted on. Treat the state directory as trusted.

Containers need --execute and --allow-docker plus a matching full ID, managed flag, lease ID, creation and expired timestamps. Zen rechecks visible labels and policy. Docker wall-clock expiry is sensitive to clock changes. Labels are declarations, not authentication. Do not enable cleanup on an untrusted or shared Docker context. Docker unavailable or timing out can yield an empty inventory. A failed attempted stop is an error. There is no automatic container reaping.

## Limits and swap

`zen run --mem 4g --cpu 2 --pids 100 -- command` requests a systemd scope where available. Missing systemd-run or explicitly disabling it can select a writable delegated cgroup v2 or plain subprocess fallback. An installed but broken systemd can fail the command. The cgroup fallback attaches after launch, so early work or forks can escape. limits_requested signals backend intent. budgets_enforced stays false without verification. Check effective OS controls independently. Zen queue reservations are advisory.

Swap occupancy can be useful cold storage. A cycle can force slow reads, displace the filesystem cache, provoke OOM or leave devices disabled. Never use it as routine maintenance. The dry-run plan is a preliminary RAM test. Explicit execution rechecks headroom, activity and visible swap devices, rejects visible zram and compares device sets afterward. This cannot guarantee safety or restore priorities, transient devices or custom settings. swapoff -a and swapon -a have different scopes. A failed, interrupted or timed-out operation can require immediate administrator recovery. Inspect /proc/swaps against your previous configuration. No live swap operations were tested for this RC.

See [operator guide](OPERATIONS.md) for queue recovery, privacy and removal. The smoke command uses Docker and its own explicit flags. Audit and smoke output cannot establish that software is safe.
