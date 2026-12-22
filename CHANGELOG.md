# Changelog

## [0.2.0rc1](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc1) · prerelease

* Add Windows and Linux host sampling, JSON status, check, cooperative queue, receipts and read-only MCP tools. Bare zen shows a summary.
* Preserve the Linux runtime-audit and smoke branch. Remove occupied swap alone from pressure gating. Legacy swap percentage fields remain readable but do not trigger refusal. Linux legacy run still evaluates configured load averages and now checks sampled memory activity.
* Revalidate Linux leases with boot identity, elapsed time and pidfds. Older unverifiable leases remain review-only. Adopted cleanup targets the adopted PID. Validate Docker ownership and report failed actions. Invalid protection config blocks operation.
* Reject abbreviated options and ambiguous swap execution with JSON. Budget requests no longer imply confirmed enforcement. Redacted event detail is restricted. See [migration and limitations](docs/OPERATIONS.md).

## 0.1.0

Linux process and container audit, leases, optional budgets, pressure history, reaper examples, swap planning and reports.
