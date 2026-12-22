# Portable output contracts

See the [stable v1 CLI contract](TASKRAIL-V1.md), [JSON Schema](zen-v1.schema.json) and [captured responses](zen-v1.examples.json) for integration.

Summary and check JSON objects have schema_version 1. Summary includes platform, interval_s, available_mib, total_mib, usable_mib, cores, cpu_busy_pct, swap_pages_s and warnings. Unknown swap activity is null. Platform counters are optional. See [interpretation](OPERATIONS.md).

Check includes sample, advisory, decision (fit or wait), workers_fit, requested, estimate_mib, historical_samples, free_mib, free_cores, reserved_mib, reserved_cores, reasons and warnings. The estimate never creates a reservation. Warnings can coexist with a fit.

Stats returns an array of up to 100 receipts, newest insertion first. Each carries schema_version 1, workload, requested, enforced, status, exit_code, wait_s, elapsed_s and finished (Unix seconds). Status can be completed, failed, signal, cancelled, timeout, interrupted or launch_failed. Optional fields include sample, cpu_s, peak_bytes, mean_rss_bytes, rss_samples, major_faults, read_bytes and write_bytes. Treat absent measurements as unknown. Child exit codes are raw, including negative Linux signals. An interrupted wrapper may have no exit code for the child.

### RC2 additions

`zen doctor --json` adds `inventory_available` and `recommendations`. If inventory is available, `tree_metric` names the memory basis, `tree_interval_s` the observation interval, and `skipped_processes` the number of listed entries missing from the final sample. `trees` contains PID-free groups with kind, processes, measured, memory_bytes, root_bytes, descendant_bytes, cpu_pct and cpu_measured. CPU uses 100% per logical core. `groups` aggregates by recognized root kind. `since_baseline` is null without a compatible marker. Otherwise it reports the reference timestamp, changes in available and usable MiB, CPU percentage points and group changes. Missing memory coverage yields a null group delta. Windows review uses `review_evidence_available`, `review_count` and `review_observations`. These fields never authorize action.

`zen stats` keeps the original root counters. New receipts may add `tree_metric` (private_working_set or pss), `tree_peak_bytes`, `tree_peak_processes`, `tree_peak_measured`, `tree_max_processes`, `tree_samples`, `tree_partial_samples`, `tree_skipped`, `tree_cpu_s`, `tree_cpu_intervals` and `tree_cpu_partial_intervals`. Null or missing means unknown. See [measurement limits](AGENT-DIAGNOSTICS.md). Older receipts remain readable.

The following contracts cover the Linux management commands. In this candidate, redacted report events expose only kind and ts when present. Runtime metadata may include limits_requested and budgets_enforced. The latter remains false without verification.

# `zen clean --json` Schema

`zen clean --json` emits a read-only audit document. It cannot be combined with
`--execute`, so consumers can collect this payload from active developer
machines, CI runners, or agent workers without granting cleanup authority.
Command lines, cwd values, and container details are redacted by default. Use
`zen clean --json --verbose` only for trusted local debugging.

## Stability

Current schema version:

```text
1
```

Backwards-compatible additions may add fields. Removing fields or changing field
types requires a schema version bump.

`zen report` also emits schema version `1`. Its top-level object wraps the
redacted `zen clean --json` audit under `audit` and adds host metadata, leases,
recent history, recent events, and optional history delta.

## Top-Level Object

```json
{
  "schema_version": 1,
  "pressure": "yellow",
  "load": {},
  "memory": {},
  "workloads": [],
  "recommendations": [],
  "top_cpu": [],
  "top_memory": [],
  "actions": [],
  "containers": []
}
```

Fields:

- `schema_version`: integer schema version.
- `pressure`: one of `green`, `yellow`, `red`, `black`.
- `load`: load averages.
- `memory`: host memory and swap summary.
- `workloads`: grouped process buckets.
- `recommendations`: advisory messages. They do not bypass safety gates.
- `top_cpu`: top sampled CPU processes.
- `top_memory`: top RSS processes.
- `actions`: cleanup candidates. These are not executed in JSON mode.
- `containers`: visible Docker containers.

## `zen report`

```json
{
  "schema_version": 1,
  "generated_at": 1770000000.0,
  "zen_version": "0.1.0",
  "host": {},
  "policy": {},
  "audit": {},
  "leases": [],
  "history": [],
  "events": []
}
```

Fields:

- `host`: redacted host metadata plus a stable hostname hash.
- `policy`: policy config path metadata. Path is redacted by default.
- `audit`: same shape as `zen clean --json`.
- `leases`: active Zen leases, with commands and cwd redacted by default.
- `history`: recent `zen history` snapshots.
- `history_delta`: present when at least two snapshots are available.
- `events`: recent lifecycle events.

## `load`

```json
{
  "1m": 1.23,
  "5m": 2.34,
  "15m": 3.45
}
```

## `memory`

```json
{
  "mem_total_kb": 16119004,
  "mem_available_kb": 9000000,
  "swap_total_kb": 10485752,
  "swap_used_kb": 4000000,
  "swap_used_pct": 38.1
}
```

## `workloads[]`

```json
{
  "name": "agents",
  "count": 12,
  "cpu_pct": 142.3,
  "rss_kb": 1200000,
  "swap_kb": 800000
}
```

Known workload names:

- `agents`
- `browsers`
- `docker/kube`
- `terminals`
- `desktop`
- `build/tools`
- `kernel/system`
- `services`
- `other`

CPU can exceed `100.0` because it is summed across processes and CPU cores.

## `recommendations[]`

```json
{
  "level": "review",
  "message": "Agent CPU is the top pressure source; inspect active coding-agent runs before stopping anything."
}
```

Known levels:

- `ok`
- `watch`
- `review`
- `protect`
- `optional`
- `safe`

Recommendations are advisory. Execution is controlled only by action kind,
ownership metadata, `--execute`, `--allow-docker`, and `--allow-kill`.

## `top_cpu[]` / `top_memory[]`

```json
{
  "pid": 1234,
  "ppid": 1,
  "pgid": 1234,
  "name": "codex",
  "state": "S",
  "rss_kb": 100000,
  "swap_kb": 50000,
  "cpu_pct": 35.5,
  "cmdline": "<redacted>",
  "cwd": null,
  "tags": ["agent", "protect"],
  "protected": true
}
```

`cwd` may be `null` when the process directory is not readable.

## `actions[]`

```json
{
  "kind": "docker-stop",
  "target": "<redacted>",
  "reason": "PoC/ephemeral container: kindest/node:v1.35.0",
  "command": null,
  "pids": [],
  "risk": "safe",
  "meta": {}
}
```

Known action kinds:

- `review`: report-only; never executes.
- `kill-tree`: executable only for Zen-owned expired leases.
- `docker-stop`: executable only for expired Zen-owned containers when
  `--allow-docker` is present.

Known risk values:

- `safe`
- `normal`
- `review`
- `blocked`

## `containers[]`

```json
{
  "container_id": "<redacted>",
  "name": "<redacted>",
  "image": "<redacted>",
  "status": "Up 2 days"
}
```

Container presence in JSON does not imply Zen will stop it. Docker cleanup
requires Zen ownership/expiry labels and `zen clean --execute --allow-docker`.

## Runtime audit

`zen runtime-audit record` accepts one schema version 1 JSON object on
stdin. Omit `ts` to use the local clock, or omit `session_id` to inherit
`ZEN_RUNTIME_SESSION_ID` when present. `zen runtime-audit show --input FILE`
reads existing JSONL exports in place and requires timestamps and session
IDs on those rows. Supply `--input` more than once to review multiple sources.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. Defaults to `1`. |
| `ts` | Unix timestamp in seconds, optionally fractional. |
| `source` | Producer identifier such as `agent-gateway`. Zen uses `zen` for local launcher events. |
| `session_id` | Correlation identifier reused across producers for the same run. |
| `call_id` | Optional correlation identifier reused for related events within the run. |
| `category`, `action` | Required event type and operation. See the table below. |
| `outcome` | `attempted`, `observed`, `allowed`, `blocked`, or `failed`. Use `blocked` for an explicit policy denial and `failed` for operational errors. |
| `policy` | Identifier of the policy or gate. Required for `blocked`. |
| `target` | Optional short metadata identifier. For network events use a bare hostname or IP address. Excluded for secret and file events. |
| `resource_id` | Optional opaque UUID. Use a randomly assigned reference for a secret or file. Zen uses the lease UUID for its observed start event. |
| `port` | Optional integer from 1 to 65535 when a network target is present. |
| `exit_code` | Optional integer on a session end. Negative values indicate a signal for Zen-launched runs. |

| Category | Actions |
| --- | --- |
| `session` | `start`, `end` |
| `tool` | `call` |
| `network` | `connect`, `resolve`, `request` |
| `secret` | `read`, `inject`, `create`, `rotate`, `revoke`, `delete` |
| `skill` | `load`, `invoke`, `install`, `remove` |
| `mcp` | `discover`, `connect`, `call`, `read` |
| `package` | `resolve`, `install`, `update`, `remove`, `load` |
| `file` | `read`, `write`, `delete`, `execute` |
| `process` | `start`, `end` |
| `approval` | `request`, `grant`, `deny` |
| `policy` | `check`, `change` |

The local journal lives at `$ZEN_STATE_DIR/runtime-audit.jsonl` or
`~/.local/state/zen/runtime-audit.jsonl`. Zen creates it with owner-only
permissions and holds a file lock when appending or reading it. The journal
grows until an operator archives it. Use trusted local inputs. Keep named
destinations and inventory identifiers in mind when sharing report output.
Zen validates the metadata shape but cannot tell whether a syntactically
valid identifier contains sensitive information.

`show --json` returns `schema_version`, input coverage (`inputs`), counts by
producer across readable inputs (`sources`), active `filters`, and filtered
`matched`, `sessions`, `by_category`, `by_outcome`, and `events`. The event
list is newest first and limited by `--limit`. Counts include all matching
rows, including multiple records for the same call or launch. Coverage counts
include malformed rows that were skipped. Unreadable inputs produce a nonzero
exit status while still reporting available data. Copied exports can duplicate
events, so point Zen at one copy of each feed.

Local launcher events reflect what Zen observed. Producer events reflect
what the producer reported. The report has no way to verify that a producer
saw every call or that a missing session end means the process is still alive.
