# Before a worker starts

Use the CLI directly from Claude Code, Codex, OpenClaw or any runtime that can run approved local commands. A model is unnecessary for sampling, queuing and offsetting reservations.

1. Supply the actual workload estimate. Run `zen check --workers 6 --mib 2048 --cores 1 --json`.
2. Read decision, workers_fit, warnings and sample. Decline to promise a start time. A zero exit means only that the requested batch fits the estimate at that instant.
3. For approved work with independent launchers, use a separate foreground `zen queue --class projectA --mib 2048 --cores 1 --wait 120 -- command` for each worker. Bound the number of waiters too. Do not execute a second copy after timeout without checking receipts and actual process state. A child may itself exit 75.
4. Inspect `zen stats` locally for receipts. Correct estimates for future runs using comparable project labels. Tree peaks are sampled estimates. Supply margin for missing or short-lived children. Receipts do not measure tokens.

## Optional integrations

The [skill](../skills/zen/SKILL.md) can be placed under a runtime's supported project skill directory as zen/SKILL.md. Review it before installation. Use the client's documented setup for its current version. No client settings change automatically.

For MCP clients register a local stdio server called zen, command set to the absolute path of .venv/bin/zen-mcp or .venv\\Scripts\\zen-mcp.exe, args empty. Set ZEN_STATE_DIR consistently with your CLI if overriding it. Merge into the existing client config. This example shows the JSON shape for clients that use mcpServers.

```json
{
  "mcpServers": {
    "zen": {"command": "/absolute/path/to/.venv/bin/zen-mcp", "args": []}
  }
}
```

The newline JSON-RPC implementation negotiates 2025-06-18, 2025-03-26 or 2024-11-05. Initialize and send notifications/initialized, then list tools. The complete registry is zen.mcp.TOOLS. zen_status defaults to the brief host sample. In the development build, pass `{"diagnostics":true}` for the same PID-free groups, baseline deltas and recommendations as `zen doctor --json`. This reveals recognizable runtime categories and local resource use to the client. Keep it opt-in. Only the CLI records history. zen_check takes mib and optional workers, cores, reserve_mib, reserve_cores, pool_mib. Neither tool exposes commands, receipts, process identity, writes, launch or cleanup. Test on the real client before relying on the integration. Protocol tests do not attest to live client support.

## Alongside TaskRail

TaskRail can constrain agent spend and verify results. Keep financial admission separate. If TaskRail allows four calls and Zen estimates two workers, submit at most two immediately and defer or queue the others within the authorized task. Recheck budgets just before starting work and account for wall time spent waiting. Independent systems cannot atomically commit both budgets. Never infer economic authorization from host capacity. No dependency runs between the projects.

A local Windows integration check on 0.2.0rc1 queued the installed TaskRail deterministic benchmark verifier. It completed with exit 0 after a 0.297 s admission wait and 1.079 s elapsed. The receipt saw a roughly 4.7 MiB launcher and 0.0 CPU seconds. The verifier did real work in descendants. This is a concrete reason to supply your own whole-job estimates and avoid attributing an entire agent session to a launcher receipt.

## Optional TaskRail contract

See the [opt-in launcher example, allowance requirements and receipt contract](TASKRAIL.md).

Keep this disabled by default. For substantial local tasks only, the launcher can invoke Zen as a subprocess on the execution host. No shared library or model call is needed.

* Call `zen check --mib M --cores C --workers N --json` once with a bounded timeout. Validate schema_version 1 and the exit status. A fit offers an advisory upper bound. Wait or shrink the batch on 75. If opted in and output is absent, invalid, or unavailable, report unknown and defer. Without the integration TaskRail keeps its normal behavior.
* For independently submitted jobs, wrap the authorized foreground command in `zen queue` with a shared pool. A check alone cannot coordinate. Recheck economic authorization at actual dispatch. Preserve the child's exit code and consult receipts before retrying.
* Run separately on each authorized Windows or Linux host. Never share the database between machines or between WSL and Windows. Do not deploy to another machine as part of a check.

[Copyable agent instruction](AGENT-INSTRUCTION.md)
