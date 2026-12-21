# Before a worker starts

Use the CLI directly from Claude Code, Codex, OpenClaw or any runtime that can run approved local commands. A model is unnecessary for sampling, queuing and offsetting reservations.

1. Supply the actual workload estimate. Run `zen check --workers 6 --mib 2048 --cores 1 --json`.
2. Read decision, workers_fit, warnings and sample. Decline to promise a start time. A zero exit means only that the requested batch fits the estimate at that instant.
3. For approved work with independent launchers, use a separate foreground `zen queue --class projectA --mib 2048 --cores 1 --wait 120 -- command` for each worker. Bound the number of waiters too. Do not execute a second copy after timeout without checking receipts and actual process state. A child may itself exit 75.
4. Inspect `zen stats` locally for receipts. Correct estimates for future runs using comparable project labels. Receipts do not measure token use or total process-tree memory.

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

The newline JSON-RPC implementation negotiates 2025-06-18, 2025-03-26 or 2024-11-05. Initialize and send notifications/initialized, then list tools. The complete registry is zen.mcp.TOOLS. zen_status takes no arguments. zen_check takes mib and optional workers, cores, reserve_mib, reserve_cores, pool_mib. Neither tool exposes commands, receipts, process identity, writes, launch or cleanup. Test on the real client before relying on the integration. Protocol tests do not attest to live client support.

## Alongside TaskRail

TaskRail can constrain agent spend and verify results. Keep financial admission separate. If TaskRail allows four calls and Zen estimates two workers, submit at most two immediately and defer or queue the others within the authorized task. Recheck budgets just before starting work and account for wall time spent waiting. Independent systems cannot atomically commit both budgets. Never infer economic authorization from host capacity. No dependency runs between the projects.

A local Windows integration check queued the installed TaskRail deterministic benchmark verifier. It completed with exit 0 after a 0.297 s admission wait and 1.079 s elapsed. The receipt saw a roughly 4.7 MiB launcher and 0.0 CPU seconds. The verifier did real work in descendants. This is a concrete reason to supply your own whole-job estimates and avoid attributing an entire agent session to a launcher receipt.
