# Zen 0.2.0rc2 release notes

[Prerelease and downloads](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc2) · [Release summary](GITHUB-RELEASE.md) · [Hosted tests](https://github.com/dodge1218/zen/actions/workflows/tests.yml) · [v1 contract](TASKRAIL-V1.md)

RC2 adds sampled trees alongside existing queue counters, explicit historical comparison and opt-in MCP diagnostics. The [demonstration](DIAGNOSTICS.md#follow-the-helpers) explains the 4.56 MiB launcher and 80.90 MiB sampled tree observation. Review the [coverage, overhead and false leads](AGENT-DIAGNOSTICS.md) before sizing jobs. The separate TaskRail example now ignores relative and empty search paths. Neither package requires automatic discovery.

Upgrade by installing the RC2 wheel in an isolated Python 3.10+ environment. Keep the same user and state directory for queue coordination. Older receipts may lack tree fields. Avoid changing installations beneath active launchers. See [operations and recovery](OPERATIONS.md).

Local release checks passed on native Windows (47 tests, 3 skipped) and an isolated Alpine Linux guest (99 tests, 1 skipped). The guest exercised a live baseline and measured PSS for all three fixture processes. Platform skips and emulation limit coverage. The hosted matrix covers Ubuntu and Windows with Python 3.10, 3.13 and 3.14.

# Archive · Zen 0.2.0rc1

[Published prerelease v0.2.0rc1](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc1) at 0791453. [All six hosted jobs passed](https://github.com/dodge1218/zen/actions/runs/50941240159) on Ubuntu and Windows with Python 3.10, 3.13 and 3.14. See the [release text](https://github.com/dodge1218/zen/releases/tag/v0.2.0rc1), [independent launcher check](RESULTS.md#two-independent-verifiers) and [subsequent diagnostic comparison](DIAGNOSTICS.md). The latter and the presentation assets are in the current checkout, outside the original release archives. The [changelog](../CHANGELOG.md) lists compatibility changes and the [operator guide](OPERATIONS.md) covers upgrade, removal and recovery.

## What changed

Zen can answer a resource question before a person or agent launches work. A check is free of state changes. An optional SQLite queue coordinates independent foreground command launches. Linux management remains a separate interface. Native Windows uses standard library bindings to OS counters. TaskRail is optional.

## Baseline and design decisions

The release branch descends from runtime-audit-precursor f43107a, which contained main fe6b278 plus runtime audit and disposable smoke commands. Repository issue search returned no items. The earlier design notes remain historical. Current user behavior is documented in the README and operator guide.

| Existing area | Audit result and RC disposition |
|---|---|
| Linux procfs, buckets, protection | Implemented. Classification is heuristic. RSS sums can double count. Load average and occupied swap were crude inputs. Preserve legacy load policy, use actual swap activity for the new gate. |
| Leases, reaper, adoption | Real process fixtures and a locked store. Prior group/tree signaling exceeded identity checks. Require matching boot and process identity, pin targets and replan. Old records can lose automatic cleanup eligibility. |
| Docker and budgets | Command construction and fallback exercised in fixtures. Engine, real delegated cgroups and systemd enforcement remain unverified. Require complete ownership labels for stops. Backend intent does not certify enforcement. |
| Swap cycle | RAM arithmetic alone was insufficient. Added rechecks and device verification. No evidence of a speed benefit. Keep manual only. |
| Reports, history, runtime audit, smoke | Operational metadata remains sensitive. Restrict event export and avoid mutating leases during inspection. Docker smoke and capture have fixture coverage only. Runtime audit observes supplied events. No independent coverage guarantee. |
| Packaging and CI | Baseline Windows discovery failed with four errors. Separate Linux integration modules and add portable test cases plus installed-package matrix checks. |

The public TaskRail reference was cc4d202. The local development checkout at 23843fe supplied its newer capability registry, skillpack and onboarding examples. Its reservation tests motivated rechecking admission in one serialized transaction. With 8 units available and 4 reserved, independent requests for 4 and 1 can both pass separately yet exceed the allowance. Z3 and cvc5 reproduced that witness and rejected it under a joint cap. The regression suite replays both cases. This is a check of the arithmetic, not a proof of OS scheduling.

## Evidence and review

The [results](RESULTS.md) include eager and bounded controls and the slower results. The independent reviewer reproduced acceptance of impossible timing data, malformed reservation arithmetic and cleanup status mismatches. The corrected replay validates order, durations and windows even under optimized Python. Ticket validation, pool refusal, shared Docker label checks, nonzero failure status, swap device checks and explicit unverified backend limits were rechecked independently. Remaining uncertainty includes manual recovery of interrupted launches, operating-system limits, sampled root attribution and comparable work under real contention.

Run the commands in [contributing](../CONTRIBUTING.md). Review all Windows and Linux release artifacts together. Before calling this stable, test WSL alongside the Windows host, exercise Docker and delegated limits on disposable Linux infrastructure, and obtain long-duration workload results on independent hardware. Treat those as future qualification, not evidence in this release.

## Local validation on December 21, 2026

* Clean Windows checkout, Python 3.13.15. 26 portable tests passed and three Linux modules were skipped. The separate optimized-mode replay test passed. Wheel and sdist built. Fresh wheel installation, version, status, check, read-only MCP handshake and tool call, child exit 7 and receipt, uninstall and upgrade from main 0.1.0 were exercised outside the source directory.
* Linux compatibility was exercised under a disposable single-CPU, 256 MiB v86 Alpine x86 guest with Python 3.12.16. Initial bring-up hit an emulator time limit and init-session fixture problems. A checkpoint ran 70 tests successfully after creating a normal process session and raising the audit harness timeout from 15 to 60 seconds. With the reviewed code at da407ae, 80 of 81 tests passed together. The runtime-audit record subprocess in test_report_correlates_denials_and_reports_input_quality timed out at 60 seconds. All four audit tests passed in a separate rerun with the same timeout. Keep this as a timing caveat. Guest timings have no performance interpretation. The subsequent edits were documentation and trailing blank lines only.
* Hosted validation followed this local run. WSL, dedicated Linux hardware, live Docker, systemd limits, swap cycling and signed-in agent clients remain unverified.
