# Operating Zen

## Reading the sample

For development builds, see [agent trees, known-good snapshots and Windows review](AGENT-DIAGNOSTICS.md). Run `zen history --baseline` when the machine feels responsive. `zen doctor` compares against that reference without writing a sample.

Each summary uses roughly a quarter second of host CPU counters. Linux uses MemAvailable so normal file caching alone need not trigger a warning. It also reads swap page movements, task creation including threads and available 10-second PSI averages. The estimate takes the minimum of visible ancestor cgroup v2 memory margins and host availability. Quotas and affinity can reduce effective logical CPU count. Aggregate busy percentage cannot establish that the CPUs a particular process can use are idle. Hidden limits, reservations by other users and host load behind WSL may invalidate the forecast.

On Windows GetPerformanceInfo supplies physical availability and current commit margin. Zen uses the smaller value. GetSystemTimes includes idle in kernel time. Windows swap rate is unknown. A high commit level cannot tell you whether the computer is actively paging. `zen doctor` shows the largest visible PIDs by working set, which may share memory. Match PID in Task Manager's Details tab. Linux doctor includes process classification and planned cleanup. Process CPU and memory rankings are hints. Neither system identifies GPU, memory bandwidth, thermal throttling or which container caused a stall. Check native performance counters and per-container tools for those questions.

These are heuristic warning thresholds, without calibration to a particular machine.

| Observation | Interpretation and next step |
|---|---|
| Usable memory below 4 GiB | Less space for spikes. Defer heavy work or lower fanout. The per-job reserve can differ. |
| Linux memory PSI some ≥5% or swap movement ≥256 pages/s | The check defers. Resample after work subsides. A burst does not establish thrashing. Discard benchmark timings only by a predefined benchmark policy. |
| CPU busy ≥90% or some CPU stall ≥20% | Busy can be productive. Check idle capacity before adding workers. |
| Some I/O stall ≥10% or ≥200 new tasks/s | Inspect disk activity or worker churn. These and CPU warnings alone do not veto a fit. |

## Admission and recovery

`zen check --mib 3072 --workers 4 --cores 1 --history-class proof --json` uses the larger of 3072 MiB and the largest available root high-water mark or sampled tree peak from successful jobs for that label among the last 100 receipts. A label is user-supplied. Do not mix different projects or input sizes. Give the resulting estimate plus any needed tree margin to queue. No automatic learning or ETA. Missing peaks do not lower your estimate.

The calculation subtracts the larger of requested and active floors and all running or starting reservations. A pool additionally caps total declared memory. The tightest active pool applies. Divide spare MiB and spare idle logical cores by per-worker requests and round down, bounded by requested workers. Already resident jobs may be counted in both the sample and reservations. This can cause false waits. Sampling and launching take time and unrelated work can consume the space. A check writes nothing and does not consider waiter order.

Queue commits a ticket and uses SQLite BEGIN IMMEDIATE to serialize admission. Samples are taken outside the lock. The first waiter gets a turn. High and normal priority advance arrival rank by ten and five seconds respectively. Equal rank uses insertion order. Newcomers cannot continually jump an older eligible waiter. An infeasible first job can block followers until timeout. The wait bound defaults to 60 seconds, maximum one day. Zero attempts once. Sampling and database access can add latency. Ctrl+C cancels a wait. Timeout never imposes a child runtime limit. After launch the foreground child may also receive terminal interrupts.

Only use trusted, non-daemonizing foreground commands that keep their root alive. All clients must use the same local database, user, host and PID namespace. Do not share across containers, network drives or WSL and Windows. Queue has no lease reaper or hard limits. Separate Linux `zen run` does not participate. A child that detaches may outlive its reservation. Closing a terminal can interrupt the child. Zen never suspends or changes priorities to honor a reservation.

On later submissions, absent owners and mismatched creation times release tickets. Linux also compares boot ID. Permission uncertainty holds capacity. A crash between grant and child registration can leave an ambiguous starting ticket. Zen refuses new admissions in this case. After an error, stop new submissions, let existing jobs finish, check the actual processes and confirm no queue client or child is still running. Preserve the entire state directory including SQLite sidecars. Only then move the queue database and its sidecars together to a private backup before starting a fresh queue. Never reset a live queue to bypass a wait. A crash may leave no receipt.

## State, privacy and removal

The default state path is `~/.local/state/zen` on both platforms. Set ZEN_STATE_DIR to a private local directory to isolate projects. The queue database stores workload label, resource requests, sampled host counters, timing, exit status and sampled root and tree counters where available. Active tickets store PID and creation identity. Queue never persists argv. No data is sent to a service. MCP clients can forward tool results, so configure only trusted clients.

Root sampling is approximately every 200 ms. RSS mean is a sample mean. Peak is an observed OS high-water mark. CPU and I/O are last observed cumulative root counters. Short Linux jobs may have no measurements. Windows launchers can hide the real worker behind a wrapper. Windows transfer bytes include non-disk I/O. Linux uses procfs storage counters and reports major faults, which also include file-backed reads. Tree memory is measured separately using private working sets or proportional shares. Zen cannot attribute host swap to an individual child. Exit status and signal alone cannot establish OOM. Logical retention is 100 queue receipts. SQLite may retain deleted pages.

Legacy Linux leases can store paths and full commands. Events and history rotate by size with three backups. Audit journal and corrupt-file backups need manual retention. Reports can expose process names, tags, PIDs, user-supplied labels and linkable host IDs. Redaction reduces detail and does not anonymize. Avoid secrets in arguments and labels. Keep state private and review exports before sharing. See [safety](SAFETY.md).

Upgrade with the same environment's `python -m pip install --upgrade .` after jobs drain. Back up state first. Pre-RC leases missing boot identity become review-only. Run `python -m pip uninstall zen-agent` to remove the package. Separately remove any client registrations and disable any timers you installed before uninstalling. State and policy remain until you remove them. Do not discard active leases.

If the command is missing, check the virtual environment and try `python -m zen`. Missing counter data can produce exit 2. For persistent waits inspect warnings, requests, database permissions, existing reservations and CPU load. Use a smaller job only when that lowers real demand. Waiting changes launch time and can be cancelled. Cleanup and swap operations may be irreversible.
