# Changelog

## [0.2.0rc2](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc2) · prerelease

* Compare agent and runtime groups with an explicit baseline using `zen history --baseline` and `zen doctor`. Windows can review previously observed helpers without cleanup authority.
* Preserve root counters and add sampled descendant memory and CPU to queue receipts. Historical estimates take the larger observed peak.
* Add an optional CLI example for TaskRail allowance checks and correlated receipts. No runtime dependency. Restrict companion lookup to absolute PATH entries to avoid implicit Windows workspace lookup.
* Publish the [v1 JSON contract](docs/TASKRAIL-V1.md) and captured responses.
* In a [recorded Windows verification](docs/DIAGNOSTICS.md#follow-the-helpers), the launcher peaked at 4.56 MiB of working set versus 80.90 MiB sampled across private tree working sets. Accounting differs. Five paired checks added a median 62 ms. The Windows policy flagged one legitimate server and missed one abandoned helper.
* Extend the existing read-only MCP status tool with opt-in diagnostics. See [measurements and limits](docs/AGENT-DIAGNOSTICS.md).

## [0.2.0rc1](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc1) · prerelease

* Add Windows and Linux host sampling, JSON status, check, cooperative queue, receipts and read-only MCP tools. Bare zen shows a summary.
* Preserve the Linux runtime-audit and smoke branch. Remove occupied swap alone from pressure gating. Legacy swap percentage fields remain readable but do not trigger refusal. Linux legacy run still evaluates configured load averages and now checks sampled memory activity.
* Revalidate Linux leases with boot identity, elapsed time and pidfds. Older unverifiable leases remain review-only. Adopted cleanup targets the adopted PID. Validate Docker ownership and report failed actions. Invalid protection config blocks operation.
* Reject abbreviated options and ambiguous swap execution with JSON. Budget requests no longer imply confirmed enforcement. Redacted event detail is restricted. See [migration and limitations](docs/OPERATIONS.md).

## 0.1.0

Linux process and container audit, leases, optional budgets, pressure history, reaper examples, swap planning and reports.
