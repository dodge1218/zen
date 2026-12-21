# Where a local admission check helps

Reviewed December 21, 2026. This is a bounded review of upstream documentation and selected source. It identifies design choices and alternatives. It does not establish superiority, market demand or benchmark results.

**Start with the existing scheduler if all work runs through one.** The case for Zen is a shared laptop where a proof build, two independent agents and an inference server have different launchers. Each launcher can obey its own limit while their combined demand exceeds the memory available. A local check gives each caller a reason to wait before adding load. Independent checks can race. Only callers participating in the same reservation protocol can coordinate.

## What already works

| Need | Existing options | Implication for Zen |
| --- | --- | --- |
| Find a heavy process | [htop](https://htop.dev/) provides interactive process inspection. [btop](https://github.com/aristocratos/btop) and [bottom](https://github.com/ClementTsang/bottom) graph machine activity. | Keep the first screen short. Point users to an interactive monitor for drill-down. |
| Investigate a slowdown later | [atop](https://www.atoptool.nl/) records Linux system and process activity, including exited tasks with accounting enabled. [Glances](https://github.com/nicolargo/glances) offers cross-platform monitoring and an API. | A job receipt should link a decision, wait and outcome. Avoid keeping a second continuous process inventory. |
| Recover from severe pressure | [earlyoom](https://github.com/rfjakob/earlyoom) uses available memory and swap thresholds. [nohang](https://github.com/hakavlad/nohang) offers configurable corrective actions including signals. [systemd-oomd](https://www.freedesktop.org/software/systemd/man/latest/systemd-oomd.service.html) can kill eligible cgroups using pressure and swap policy. | Delay new work first. Zen protection cannot exempt a job from kernel OOM, system policy or a separate daemon. |
| Run services or schedule a fleet | [Supervisor](https://supervisord.org/) manages long-running processes. [Slurm](https://slurm.schedmd.com/overview.html) allocates resources and schedules cluster jobs. [Ray](https://docs.ray.io/en/latest/core/scheduling/resources.html) schedules tasks using logical resource requests. | Use the scheduler's allocation on managed systems. A logical CPU request does not pin a process or limit its threads. |
| Manage coding agents | [Claude Code](https://code.claude.com/docs/en/sub-agents) and [Codex](https://developers.openai.com/codex/subagents) provide concurrency caps. [Docker Sandboxes](https://docs.docker.com/sandboxes/) gives agents isolated environments. | Retain runtime caps and isolation. Check the physical host before fan-out. A count of agents says little about how many compilers each will start. |
| Serve a local model | [Ollama](https://docs.ollama.com/faq) exposes parallelism and loaded-model controls. Its [scheduler](https://github.com/ollama/ollama/blob/main/server/sched.go) queues requests on a bounded channel. [vLLM](https://docs.vllm.ai/en/latest/configuration/engine_args/) has device memory utilization controls. | Leave model placement to the engine. Size host requests for the specific context, batch, backend and parallelism. Free system RAM cannot establish GPU fit or predict tokens per second. |

## Linux signals and controls

Use [MemAvailable](https://www.kernel.org/doc/html/latest/filesystems/proc.html) as an estimate of usable headroom. A small free list can coexist with a large reclaimable cache. Take deltas of [pswpin and pswpout](https://man7.org/linux/man-pages/man5/proc_vmstat.5.html) over a known interval. Repeated page movement alongside sustained memory stalls is stronger evidence of thrashing than a single burst. A quiet sample cannot rule out an earlier incident.

[Pressure stall information](https://docs.kernel.org/accounting/psi.html) distinguishes time when some tasks stall from time when all non-idle tasks stall. CPU contention, memory reclaim and I/O wait need separate explanations. I/O pressure alone cannot identify a faulty disk. These signals cannot isolate thermal or memory bandwidth limits. Missing counters leave a blind spot.

[cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) and [systemd scopes](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) can constrain a new process tree. A high memory threshold can induce reclaim and delay. A hard maximum can trigger OOM inside the group. CPU quotas cap CPU time. [Docker](https://docs.docker.com/engine/containers/resource_constraints/) exposes comparable limits. An ancestor's tighter limit can dominate. Host capacity may overstate a container's allowance. Check the actual controller and effective limits before claiming enforcement.

[nice](https://man7.org/linux/man-pages/man1/nice.1.html) adjusts scheduling priority and [ionice](https://man7.org/linux/man-pages/man1/ionice.1.html) sets I/O priority where supported. Neither reserves RAM. Any such tuning should be explicit and confined to newly launched work.

[zram](https://docs.kernel.org/admin-guide/blockdev/zram.html) provides compressed RAM block devices. [zswap](https://docs.kernel.org/admin-guide/mm/zswap.html) caches compressed pages ahead of backing swap. Both trade CPU and memory for potential I/O reduction. Swap activity need not mean physical disk traffic. Cycling swap can force cold pages into scarce RAM, compete with useful work and leave less protection if reactivation fails. Prefer deferral and measurement. Leave swap configuration to the operator.

## Windows and WSL

[GlobalMemoryStatusEx](https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-globalmemorystatusex) offers a volatile physical memory snapshot. [GetPerformanceInfo](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-performance_information) exposes committed pages and the current commit limit. A narrow commit margin can constrain new allocations even with available RAM. Neither value measures active paging. [GetSystemTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getsystemtimes) includes idle in kernel time. Count idle once when deriving busy time.

[Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) are a possible future boundary for Windows child accounting and limits. Validate nested jobs and child breakaway before relying on them. [WSL 2](https://learn.microsoft.com/en-us/windows/wsl/wsl-config) runs inside a configurable VM. Check guest limits and Windows headroom separately. Do not add the two available-memory numbers together or infer Windows desktop health from guest counters.

No third-party implementation was incorporated into this review. Linked projects retain their respective licenses. Consult the installed version before changing settings.
