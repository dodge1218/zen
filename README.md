# Zen

**Share a memory allowance across separate terminals, agents and local compute jobs.** Zen checks host headroom and can make new foreground jobs wait. Existing jobs keep their priorities. No daemon, account, telemetry or model call is required.

**One launcher?** Use its worker limit. A fixed cap matched Zen's constrained payload peaks and finished faster in our tests.

**Several independent launchers?** Give each the same local Zen queue and allowance. In a [Windows test](docs/RESULTS.md#two-independent-verifiers), Zen deferred the second of two 128 MiB requests under a 192 MiB pool. The identical command ran after the first finished.

These are cooperative declarations. Zen does not enforce actual memory use. We measured no general speedup. Compared with a fixed cap, Zen added a median 1.43–1.74 seconds per three-job batch across the three fixtures. Each waiting launcher has a cost.

Local release candidate · Python 3.10+ · [MIT](LICENSE) · [Measurements](docs/RESULTS.md) · [Linux commands](docs/LINUX.md) · [Agent setup](docs/AGENTS.md)

## First minute

From a checkout of this revision, with Python on PATH, use a fresh environment.

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\zen.exe
.\.venv\Scripts\zen.exe check --mib 1024 --workers 4
```

```sh
# Linux
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
zen
zen check --mib 1024 --workers 4
```

A Windows check on a busy 32 GB Latitude returned the following. One worker means one estimated idle logical CPU and 1 GiB peak RAM in this example.

```text
WAIT  1/4 workers fit the forecast.
After reserves: 6359 MiB, 1.058 idle CPU cores.
Wait and recheck: CPU headroom
Estimate only. No resources reserved. Use zen queue to coordinate launches.
```

This was a short sample. Another run can differ. A fit cannot guarantee completion. Ask for the whole process tree's peak plus margin. For a model, include context and runtime overhead and check VRAM separately.

## Make independent jobs cooperate

Run these with the environment active or use the full executable path. Replace the Python example with a trusted foreground command. Submit one queue invocation per job.

```sh
zen doctor
zen check --mib 2048 --cores 1 --workers 6 --json
zen queue --mib 2048 --pool-mib 6144 --class build --wait 120 -- python -c "print('started')"
zen stats
```

The pool allows at most three such declared jobs together. Host checks may reduce that further. All participants must share one local state directory. Use the same pool on every submission. Default reserves are 4096 MiB and one idle logical CPU. A fixed worker limit is simpler and faster when one launcher owns everything. See the [experiment and counterexamples](docs/RESULTS.md).

```mermaid
flowchart TD
  A[Host counters] --> B[Pressure sample]
  B --> C[Read-only check]
  B --> D[Queue request]
  E[Local SQLite reservations] <--> D
  D -->|insufficient headroom| F[Wait or timeout]
  F -->|retry| B
  D -->|admitted| G[Your foreground command]
  G --> H[Local receipt and release]
```

| Capability | Linux | Native Windows | WSL |
|---|---|---|---|
| Default summary, check, queue, stats, read-only MCP | Yes | Yes | Guest only, unverified |
| Diagnostic details | procfs, PSI where exposed, visible cgroup v2 limits | Commit margin and largest visible working sets | Host pressure can be hidden |
| Existing leases, cleanup, Docker, budgets, history, runtime audit | Linux only, backend dependent | Unavailable | Depends on guest and services, unverified |

`zen` reads counters only. `zen doctor` adds local detail. For automation use `zen status --json` or `zen check --json --mib N`. Exit 75 means defer a requested batch or queue timeout. Exit 2 indicates invalid input or unavailable state. A queued child can return its own exit code. Use receipts to distinguish these cases.

## Before relying on Zen

Receipts measure the root process and may miss the worker tree. Check GPU memory separately. An interrupted launch handoff can require [manual recovery](docs/OPERATIONS.md#admission-and-recovery). Live Linux systemd limits, Docker operations and swap cycling remain unverified. See [safety boundaries](docs/SAFETY.md) before using Linux management commands.

## Give this prompt to your agent

For a standing instruction use the [short agent snippet](docs/AGENT-INSTRUCTION.md).

> Read the Zen README and docs/AGENTS.md in this checkout. Use a dedicated virtual environment. Run zen status --json and check the proposed workers using their peak memory and CPU estimates. Report unknowns and how many fit. Reserve only for foreground commands I've authorized. Leave existing processes, services, swap and client configuration alone.

Read the [operator guide](docs/OPERATIONS.md) before changing resources. It covers limits, privacy, upgrade and removal. See [prior art](docs/LANDSCAPE.md), [changes](CHANGELOG.md), [release evidence](docs/RELEASE.md) and [contributing](CONTRIBUTING.md).
