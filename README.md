# Zen

[![tests](https://github.com/dodge1218/zen/actions/workflows/tests.yml/badge.svg)](https://github.com/dodge1218/zen/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

**See what your AI agents are doing and clean up the work Zen owns.**

Agent runs leave things behind: shells, browsers, containers, test loops, and
sometimes other agents. Zen is a small Linux CLI for answering two questions
from the terminal. What is still running? What did my agent and its tools
report doing?

## Field notes

**When the machine feels slow.** Start with `zen clean`. It shows CPU, RAM,
swap, Docker containers, and cleanup candidates. The default is a dry run.
If you ask Zen to execute, it can stop expired workloads it owns and can
re-identify. A process name that looks like an agent is a clue for review.
Zen protects a number of common browser, terminal, desktop, model, and agent
processes during cleanup.

**When you need to reconstruct a run.** Start your agent with
`zen run --runtime-audit -- <command>`. Zen assigns a session ID and records
the launch and exit it sees. An agent, gateway, proxy, or secret manager can
supply its own audit events with that ID. You can then follow a call across
the policy decision, the tool invocation, and any network access that was
reported.

**When you need enforcement.** Zen is a runtime security precursor. It gives
you an audit trail to review before you decide where to put controls. Zen
doesn't sandbox agents, apply network or access policies, block tool calls or
prompt injection, prevent data exfiltration, or manage secret values. Keep
those controls at the agent, gateway, sandbox, or operating-system boundary.
Zen's cleanup protections are safety checks for Zen's own actions.

**When the audit is quiet.** Look at the input coverage before drawing a
conclusion. Zen can record its own launch gate, but a policy-blocked call
inside an agent needs a policy event from that agent or its gateway. The
same applies to network destinations, secret operations, skills, MCP,
packages, file activity, and approvals. A missing event could mean the
activity never happened, the source didn't emit it, or the log is missing.
Treat the local journal as operational evidence. Anyone who can write as
your user can alter it.

## Install

From source:

```bash
git clone https://github.com/dodge1218/zen.git
cd zen
python3 -m pip install -e .
```

Or run directly from the checkout:

```bash
PYTHONPATH=. python3 -m zen.cli clean
```

## Quick Start

```bash
zen status
zen doctor
zen clean
zen clean --json
```

Example output shape:

```text
CPU/RAM audit:
  pressure: yellow
  load: 4.21 3.80 3.10
  ram available: 8.4 GiB / 16.0 GiB
  swap used: 3.1 GiB / 10.0 GiB (31.0%)

  by workload:
    agents       cpu=120.0% rss=1.2 GiB swap=512.0 MiB procs=8
    browsers     cpu= 15.0% rss=2.8 GiB swap=300.0 MiB procs=24
    docker/kube  cpu= 10.0% rss=600.0 MiB swap= 20.0 MiB procs=12

  recommendations:
    [review] Agent CPU is the top pressure source; inspect active runs before stopping anything.
    [protect] Browsers are large but protected; Zen cleanup does not close browser tabs or browser processes by default.
```

## Command Map

```bash
zen status                         # pressure summary
zen doctor                         # resource summary and proposed actions
zen explain                        # why each cleanup action is gated
zen explain --json                 # JSON explanation of cleanup gates
zen clean                          # CPU/RAM audit + dry-run cleanup
zen clean --json                   # machine-readable audit, never executes
zen clean --execute                # execute only Zen-owned expired leases
zen clean --execute --allow-docker # additionally allow Zen-owned Docker stops
zen ps --top 25                    # hot processes
zen swap                           # processes using swap
zen swap-refresh                   # explain swapoff/swapon safety gates
zen swap-refresh --execute         # refresh swap after a RAM-headroom gate passes
zen docker                         # container classification
zen docker-run --ttl 30m IMAGE     # run labeled Docker container
zen run --ttl 30m -- command       # run command under a Zen-owned TTL lease
zen adopt PID --ttl 30m            # observe-only lease for existing process
zen reap                           # continuously enforce expired owned leases
zen reap --once                    # one TTL enforcement pass
zen leases                         # active Zen leases
zen events                         # recent lifecycle/cleanup events
zen runtime-audit show --blocked   # reported policy denials
zen runtime-audit show --json      # runtime events and input coverage
zen smoke --image IMAGE -- COMMAND # run a program in Docker for up to 60 seconds
zen history --record               # record one pressure snapshot
zen history --json                 # show pressure history
zen report                         # redacted host report
zen config --init                  # create editable policy config
```

## Runtime audit

```bash
zen run --runtime-audit -- codex
zen runtime-audit show
zen runtime-audit show --blocked
zen runtime-audit show --category network --session SESSION_ID
zen runtime-audit show --category mcp --call CALL_ID --input gateway.jsonl --json
```

Zen's launcher supplies `ZEN_RUNTIME_SESSION_ID` to the child. Integrations
can pass it through their own request context or write their own session IDs
for runs launched elsewhere. Share a call ID to connect a tool decision
with related events. A local hook can append one event through stdin:

```bash
printf '%s\n' '{"source":"example-gateway","session_id":"demo-42","call_id":"call-7","category":"tool","action":"call","outcome":"blocked","target":"workspace.write","policy":"read-only-workspace"}' |
  zen runtime-audit record
zen runtime-audit show --blocked --session demo-42
```

The example records a decision that the gateway already made. For network
activity, send a hostname or IP address and an optional port. For secret
operations, send an action and, if useful, an opaque resource ID you assign.
Send inventory identifiers for tools, skills, MCP servers, and packages.
Keep prompts, arguments, file paths, URLs, and secret values out of the feed.

Run `zen runtime-audit show --limit 0` for counts across the available inputs.
The default output includes the latest 50 matching events and reports missing,
unreadable, or malformed input. See the [runtime audit schema](docs/JSON_SCHEMA.md#runtime-audit)
for the event contract and data-handling details.

## Give a new program one minute

Start with a disposable Docker run and the network off. Use a local
image you have reviewed, with the program already installed. The image should
provide `/bin/sh` and `sleep`, declare no automatic volumes, and support
running the program as UID 65534. Zen uses the configured Docker daemon.

```bash
# Try a new program with a packet listener in its network namespace.
zen smoke --image my-program:local --listen python:3.12-slim -- /usr/local/bin/my-program

# Run an offline agent adapter that reads a prompt from stdin and prints its reply.
zen smoke --image my-agent:local --test-prompt --listen python:3.12-slim --json -- /usr/local/bin/ask-stdin
```

The workload gets up to 60 seconds after setup. Zen stops the sandbox on timeout,
removes the containers when it exits, and reports any cleanup failures.
`--test-prompt` asks for `ZEN_SMOKE_OK` and checks the reply. Use
`--prompt-file` to send your own input. Zen reports the exit status and the
built-in reply check without including workload stdout, stderr, or the prompt
in the report.

**What the listener sees.** The optional listener starts before the program
and runs in a separate trusted local Python image with packet capture
permission. It shares only the workload's network namespace. The report shows
outgoing IP packet counts grouped by destination IP, protocol number, and
destination port when available. Zen saves no packet payloads or packet dump.
The listener can miss packets and provides a kernel drop count. Traffic from
any process in that sandbox namespace can appear. Failed connections that
never sent a packet require separate agent or policy telemetry.

**Which sandbox to use.** For a quick local smoke test, use rootless Docker
where available. Zen uses a read-only root filesystem, a small temporary
filesystem, resource limits, a non-root workload, and no host mounts.
The default `--network none` gives you loopback only. For a lab fixture,
`--network NAME` accepts a preconfigured, dedicated internal Docker bridge.
Use a deliberate, allowlisted egress gateway if a live agent needs an API.
Zen verifies the bridge type and internal flag. The gateway's actual
rules and other reachable services need their own review. Use a separate
VM or microVM for genuinely untrusted programs, since containers share
the host kernel.

## Safety Model

Zen only kills through a narrow path:

- `zen clean` is dry-run.
- `zen clean --json` is read-only and cannot be combined with `--execute`.
- `zen clean --execute` can stop only expired leases with verified process
  identity.
- `zen adopt PID` is observe-only unless `--allow-kill` is explicit.
- Docker cleanup requires Zen ownership labels, expiry labels, and
  `--allow-docker`.
- Heuristic matches only get reported. They are never enough to kill a process.
- Browsers, terminals, desktop/session processes, and active LLM sessions are
  protected by default.

Classification and protection are policy-driven heuristics. Unknown tools,
renamed binaries, unusual terminal/browser builds, or custom agent launchers may
need entries in `~/.config/zen/policy.json`.

The test suite uses real subprocesses for process-safety checks and unit-level
coverage for Docker gates, JSON read-only behavior, event logging, history
logging, and swap-refresh headroom checks.

Run it:

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

## Leases

Run future work with a TTL:

```bash
zen run --class test --ttl 30m -- pytest
zen run --class agent-scan --ttl 45m -- codex exec "scan this repository"
```

When a Zen-owned lease expires, `zen clean --execute` or `zen reap` can stop its
process group. Before sending a signal, Zen re-checks the process UID, process
group, session, and Linux start-time tick recorded in the lease. Stale or
hand-edited lease state is reported but not killed.

Run Docker work with Zen labels:

```bash
zen docker-run --ttl 30m --name test-db postgres:16
zen docker-run --ttl 30m --mem 1g --cpu 1 --pids 128 redis:7
```

Only expired containers launched with Zen ownership and expiry labels are
eligible for `zen clean --execute --allow-docker`.

Zen does not manage Kubernetes resources directly. Kubernetes-related pressure
is currently process/container visibility, not cluster object lifecycle
management.

## Budgets

Leases can also carry resource budgets:

```bash
zen run --class eval --ttl 2h --mem 8g --cpu 4 --pids 128 -- command
```

When `systemd-run --user --scope` is available, Zen runs budgeted commands in a
transient systemd scope with `MemoryMax`, `CPUQuota`, and `TasksMax`. If systemd
is unavailable, Zen tries a delegated cgroup v2 backend. If neither backend is
available, the command still runs and the lease records that Zen could not
enforce the budgets.

`zen swap-refresh --execute` is still a system-wide swap operation. Review the
plan before execution, especially on production, remote, or shared hosts.

Redacted reports hide commands, cwd, hostnames, and container details by
default, but they may still include operational metadata such as PIDs, tags,
platform data, and action reasons.

## Docs

- [Safety model](docs/SAFETY.md)
- [Browser/session safety](docs/BROWSER_SAFETY.md)
- [JSON schema](docs/JSON_SCHEMA.md)
- [systemd units](docs/SYSTEMD.md)
- [Product notes](docs/PRD.md)
- [Market map](docs/MARKET_COMPETITORS.md)

## Non-Goals

Zen is Linux-only today. It relies on `/proc`, POSIX process groups, optional
`systemd-run --user`, optional cgroup v2, and the Docker CLI when Docker
features are used. macOS, Windows, WSL, containers, and locked-down CI hosts may
have partial or unsupported behavior.

Zen does not create more RAM, replace Linux memory management, or make large
models smaller. It does not prove that a workload is abandoned. It records
ownership and expiry metadata for agent work so expired Zen-owned processes,
containers, and runners can be reviewed or stopped safely.
