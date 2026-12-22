![Zen](docs/assets/hero.svg)

# Can your machine take one more agent?

Five terminals open, a build in the background, a local model waiting for RAM. **Zen shows what’s using memory, highlights helpers worth investigating and helps independent agents take turns.** Start with `zen doctor`. It changes nothing.

[![tests](https://github.com/dodge1218/zen/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/dodge1218/zen/actions/workflows/tests.yml) [![Release candidate 0.2.0rc2](https://img.shields.io/badge/prerelease-0.2.0rc2-176754)](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc2) [![Windows and Linux](https://img.shields.io/badge/CLI-Windows%20%7C%20Linux-345566)](#what-you-can-see) [![MIT license](https://img.shields.io/badge/license-MIT-495868)](LICENSE)

[Install Zen](#install-zen) · [Read the numbers](#how-much-work-does-a-check-take) · [Connect your agent](#connect-your-agent)

**See beyond the launcher.** In a [recorded Windows TaskRail check](docs/DIAGNOSTICS.md#follow-the-helpers), the launcher peaked at **4.56 MiB** of working set. Zen sampled **80.90 MiB** of private working sets across its tree. The measures differ and sampling can miss work. Neither number tells you how much RAM you could reclaim.

![Ten-second demo. Zen lists five working sets, a Linux fixture flags two jobs for review, a Windows forecast defers four workers, and two independent jobs share a budget.](docs/assets/zen.gif)

[RC1 demo and transcript](docs/DIAGNOSTICS.md#demo-transcript) · Windows readings with PIDs hidden, a synthetic Linux review and a recorded coordination example.

## How much work does a check take?

With RC1 on a busy 32 GB laptop, **one Zen command returned a worker estimate in 0.63 seconds**. The answer was zero of four. CPU was available, but the memory margin after reserves was too small for even one 2 GiB worker.

| Question | Prepared PowerShell | Zen |
|---|---:|---:|
| How much CPU and memory are available? | 0.26 s | 0.68 s |
| Which five processes use the most memory?¹ | 0.29 s | 0.68 s |
| How many more workers fit? | 0.26 s | 0.63 s |
| All three answers | 0.29 s · 1 call | 1.26 s · 2 calls |

¹ Largest visible working sets, which can share pages. Each row is a separate test. Medians of six paired trials on Windows. A prepared script was faster throughout. Zen gives you the checks without writing that script. No human time savings were measured. [Methods, native tools and raw results](docs/DIAGNOSTICS.md)

## Install Zen

Download the [Python wheel](https://github.com/dodge1218/zen/releases/download/v0.2.0rc2/zen_agent-0.2.0rc2-py3-none-any.whl) and [checksums](https://github.com/dodge1218/zen/releases/download/v0.2.0rc2/SHA256SUMS). Verify the wheel against SHA256SUMS with `Get-FileHash` or `sha256sum` before installing. From the download folder, use Python 3.10 or newer. No account, model, daemon or extra runtime packages required.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index .\zen_agent-0.2.0rc2-py3-none-any.whl
.\.venv\Scripts\zen.exe doctor
```

**Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index ./zen_agent-0.2.0rc2-py3-none-any.whl
zen doctor
```

Examples below use `zen` from the active environment. On Windows you can keep using `.\.venv\Scripts\zen.exe`.

## What you can see

**Windows and Linux** · Run `zen` for CPU and memory headroom. Use `zen doctor` to investigate, then check your next batch.

```sh
zen check --mib 2048 --cores 1 --workers 4
```

```text
WAIT  0/4 workers fit the forecast.
After reserves: 1834 MiB, 6.98 idle CPU cores.
Wait and recheck: memory or pool headroom
Estimate only. No resources reserved. Use zen queue to coordinate launches.
```

This Windows sample shows why a machine can feel fine and still have little room for the next job. Estimate the peak of each **whole process tree**, including model context and runtime overhead. Check GPU memory separately.

- **Windows** shows commit margin and the five largest visible working sets by PID. Match IDs in Task Manager. Swap activity is unknown.
- **Linux** adds process classification, swap traffic, pressure stalls and visible cgroup limits where available. Occupied swap alone can be historical.
- **WSL** sees the guest. Host capacity and cross-environment coordination are unverified.

### What changed since the machine felt fast?

Run `zen history --baseline` once when things feel responsive. Later, run `zen doctor`. It compares available RAM, usable headroom, CPU load and visible workload groups. The local view shows how much memory sits in descendants of a small launcher. Only explicit history commands save a snapshot.

In [five controlled Windows trials](docs/AGENT-DIAGNOSTICS.md), two helpers allocated 64 MiB together. The launcher alone showed **0 MiB change**. The tree showed **64.01 MiB**. The richer JSON diagnostic added a median 62 ms per paired check.

### Which background jobs deserve a second look?

**Windows** · Run `zen history --record` while agents have helpers. Later, `zen doctor` can point out previously observed helpers whose parent is missing. Confirm the PID, owner and purpose in Task Manager and the original terminal. A detached server can look identical. In 12 controlled cases Zen flagged one of two abandoned helpers and one of ten legitimate controls. No Windows cleanup runs.

**Linux only** · `zen clean --json` previews candidates without stopping anything. Look for expired leases and possible temporary workers. Match the PID to its owner, terminal and recent work before drawing conclusions.

In a [five-process fixture](docs/DIAGNOSTICS.md#which-jobs-warrant-review), Zen flagged an expired job **and a productive build**. An idle pool was left alone. A flag is a question about ownership and intent. It cannot tell you that memory is safe to reclaim.

## Share a budget across terminals

**One launcher?** Use its worker limit. **Separate launchers?** A build in one terminal cannot see the next agent’s plan. Use the same local Zen queue and pool for each authorized foreground command.

![Recorded example. With 192 MiB shared, the first 128 MiB job runs, the second defers and its retry runs after release.](docs/assets/coordination.svg)

```sh
zen queue --mib 2048 --pool-mib 6144 --wait 120 -- python -c "print('started')"
zen stats
```

Replace the example with your command. Three 2 GiB declarations fit this 6 GiB pool at most. Zen also leaves 4096 MiB and one idle logical CPU by default. All participants must use the same host, user, PID namespace and local state.

**Cooperative only.** The pool tracks requests. It cannot cap actual memory use or protect against an unrelated launch. Zen samples visible descendants as well as the root. Detached and short-lived work can be missed. An interrupted launch handoff may require [manual recovery](docs/OPERATIONS.md#admission-and-recovery).

## Connect your agent

For Claude Code, Codex, OpenClaw or another local runner, use the [short instruction](docs/AGENT-INSTRUCTION.md), [skill](skills/zen/SKILL.md) or [read-only MCP tools](docs/AGENTS.md). The [optional TaskRail example](docs/TASKRAIL.md) combines a caller-supplied economic allowance with Zen's hardware forecast. Both CLIs remain independent. See the [pinned v1 JSON interface and example responses](docs/TASKRAIL-V1.md). Automatic discovery by TaskRail has not been demonstrated.

> Run `zen status --json` and `zen check --mib M --workers N --json` before substantial local work. Substitute a defensible peak per worker and the requested count. Tell me how many fit and what is uncertain. Defer excess work. Leave existing jobs, services and swap alone.

## Evidence and limits

In 0.2.0rc1, across [45 timed trials](docs/RESULTS.md), Zen finished slower in every paired comparison. A fixed concurrency cap matched the constrained payload peaks. Zen added a median **1.43–1.74 seconds per three-job batch** versus that cap, depending on workload. A separate Windows probe measured 25.3 MiB median peak per queue wrapper. No general speedup, reclaimed RAM or fewer failures were demonstrated.

Live Docker operations, systemd limits and swap cycling remain unverified. Review the [Linux safety boundaries](docs/SAFETY.md) before changing resources.

[Release and CI evidence](docs/RELEASE.md) · [Linux commands](docs/LINUX.md) · [Safety](docs/SAFETY.md) · [Operation and removal](docs/OPERATIONS.md) · [JSON](docs/JSON_SCHEMA.md) · [Alternatives](docs/LANDSCAPE.md) · [Contribute](CONTRIBUTING.md) · [MIT](LICENSE)
