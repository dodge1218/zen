# Zen v1 interface for TaskRail launchers

Pin **zen-agent 0.2.0rc2**, Python 3.10+ on Windows or Linux. The portable CLI is the integration boundary. TaskRail 0.2.0 was tested separately with the [optional adapter](TASKRAIL.md). Automatic discovery and dispatch by production TaskRail remain unverified. Neither package requires the other.

[Versioned schema](https://raw.githubusercontent.com/dodge1218/zen/v0.2.0rc2/docs/zen-v1.schema.json) · [Complete installed CLI responses](https://raw.githubusercontent.com/dodge1218/zen/v0.2.0rc2/docs/zen-v1.examples.json) · [Pinned example adapter](https://github.com/dodge1218/zen/blob/v0.2.0rc2/examples/taskrail_zen.py)

## Install and identify

Download the [wheel](https://github.com/dodge1218/zen/releases/download/v0.2.0rc2/zen_agent-0.2.0rc2-py3-none-any.whl) and [SHA256SUMS](https://github.com/dodge1218/zen/releases/download/v0.2.0rc2/SHA256SUMS). Compare the wheel digest using `Get-FileHash` or `sha256sum`. In an activated, isolated environment run the following from the download directory.

```sh
python -m pip install --no-index --no-deps ./zen_agent-0.2.0rc2-py3-none-any.whl
zen --version
zen status --json
zen doctor --json
zen check --mib 256 --cores 0.1 --pool-mib 512 --workers 1 --json
zen check --mib 256 --cores 0.1 --pool-mib 512 --workers 6 --json
zen stats --json
```

Version stdout is the plain line `0.2.0rc2`. RC1 lacks the tree and baseline fields. Gate discovery behind explicit opt-in. Resolve a trusted absolute executable on the execution host, pass an argument vector without a shell and use the same user, local state directory and PID namespace as the queue. Never search an untrusted workspace. Leave standalone paths unchanged when disabled.

## Stable contract

Each successful probe emits one UTF-8 JSON value on stdout. Parse stdout separately from diagnostics on stderr. The [Draft 2020-12 schema](zen-v1.schema.json) validates `check` at its root. For another command use the indicated fragment on that same document. Required fields, units and meanings are stable within `schema_version: 1`. Ignore unknown additive fields. Breaking changes require a new schema version. Reject unknown versions, nonfinite numbers, wrong types, missing required data and contradictory responses. Validate the request against the response as well as the schema. Pin the supplied files locally, with no runtime network access.

| Command | Schema fragment | Meaning |
|---|---|---|
| `status --json` | `#/$defs/status` | Sampled host headroom and warnings |
| `doctor --json` | `#/$defs/doctor` | Status with inventory availability and recommendations. [Optional diagnostic detail](JSON_SCHEMA.md) is for display only |
| `check … --json` | `#/$defs/check` | One advisory batch forecast. No ticket or reservation |
| `stats --json` | `#/$defs/stats` | Up to 100 newest local receipts first. Version each row, empty array allowed |

Use `--mib` for the **whole-tree peak per worker** and `--workers` for the batch size (default 1). Optional `--pool-mib` bounds participating declarations. `--reserve-mib` defaults to 4096. These are integers up to 2³¹, positive except the reserve may be zero. `--cores` is per worker (0.01–65536), `--reserve-cores` is host headroom (0–65536), both default to 1. CPU units are logical cores. CLI-only `--history-class LABEL` can raise `estimate_mib` to the largest matching completed root or sampled tree peak rounded up. `historical_samples` counts contributing receipts. Pass the raised value to the queue.

The nested `sample` reports host counters. `usable_mib` takes the tightest visible memory margin. `free_mib` and `free_cores` reflect the forecast after headroom, declared reservations and any applicable pool limit. `reserved_mib` and `reserved_cores` are declarations. CPU load is a percentage. `swap_pages_s: null` means unknown. Display reasons and warnings as text, never parse their wording for decisions. A fit can carry warnings. GPU memory needs separate checks.

| Check exit | Required interpretation |
|---|---|
| 0 | `decision="fit"` and `workers_fit == requested` |
| 75 | `decision="wait"` and `0 <= workers_fit < requested`. Defer the full batch |
| Anything else | Unknown capacity. Defer. Invalid inputs or unavailable counters can return 2, interruption can return 130 |

For all other probes require exit 0. Bound probe duration (the adapter uses eight seconds). Defer affected launches on absence, timeout, invalid data or mismatches. Require `advisory=true`, `requested` equal to the requested count and `estimate_mib` equal to the supplied MiB without history. Do not reuse an old fit. The [recorded responses](zen-v1.examples.json) contain paired examples from successive Windows reads. The one-worker request returned `fit` with 1. Six returned `wait` with 2 and `reasons=["memory or pool headroom"]`. Both had `free_mib=512` and zero reservations. Host readings vary.

## Dispatch and receipts

1. Obtain an authoritative **remaining** TaskRail allowance after commitments. A task cap alone is insufficient. Use the minimum of requested workers, affordable slots and `workers_fit`. If partially feasible, explicitly resize and recheck both budgets at dispatch. Allocate disjoint economic grants. Never infer a grant from a Zen result.
2. For authorized foreground work use `zen queue --mib 128 --cores 0.1 --pool-mib 512 --class rc2-probe --wait 5 -- python -c "import time;time.sleep(1)"` as a local smoke example. In production use a trusted absolute command and a unique class per run (`[A-Za-z0-9_.-]{1,48}`). Revalidate spending authority **after waiting**, before the worker starts. The queue checks physical headroom cooperatively. No atomic cross-tool reservation or OS enforcement exists. Child output passes through. A timeout and a child may both return 75. Never blindly retry.
3. Match exactly one `stats` receipt by `workload` and TaskRail run ID. Verify status and exit code. Missing, duplicate or partial observations cannot establish complete consumption. `wait_s` precedes `elapsed_s`, `finished` is Unix seconds. Keep root and sampled tree bytes and CPU seconds separate. The tree includes the root. Check coverage before using a peak for sizing. Do not add these measures. Token and cost fields come only from a trusted usage event. Unknown stays null.

The [source archive](https://github.com/dodge1218/zen/releases/download/v0.2.0rc2/zen_agent-0.2.0rc2.tar.gz) includes `examples/taskrail_zen.py` outside the wheel. Its `plan` result uses `fit` or `defer`, distinct from Zen CLI `fit` or `wait`. See the [grant, dispatch and usage example](TASKRAIL.md). This example requires caller authorization and does not implement a TaskRail provider.

[Read-only MCP](AGENTS.md) offers `zen_status` (optional boolean `diagnostics`) and `zen_check` (same numeric arguments with underscores, no history class). Decode JSON from `result.content[0].text` after initialization. Apply the same decision checks without CLI exit codes. Treat JSON-RPC errors as unavailable. MCP cannot enqueue or read receipts.
