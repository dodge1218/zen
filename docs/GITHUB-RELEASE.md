# Zen 0.2.0rc1 — Coordinate independent jobs on one computer

**Prerelease for testing on Windows and Linux.** When a build, an inference process and an agent start from different terminals, each launcher has only part of the picture. Zen lets them share a declared memory allowance. If one launcher controls the batch, start with its built-in concurrency limit.

Download the wheel and SHA256SUMS from the release assets and verify the checksum. In a fresh Python 3.10+ virtual environment, run

```sh
python -m pip install ./zen_agent-0.2.0rc1-py3-none-any.whl
zen
zen check --mib 2048 --workers 4
```

Check is read-only. To wait and reserve, submit each authorized foreground command separately through `zen queue`. All submitters need the same local state and allowance. Optional read-only MCP tools expose status and forecasts. No account or model call is required.

**What we observed.** On Windows, a second independent verifier requesting 128 MiB could not start alongside another 128 MiB reservation under a 192 MiB pool. The same command passed after release. This tests declared allocations. It does not establish lower machine memory use, fewer failures or cost savings.

Across 45 earlier synthetic trials, Zen was slower in every pair. A fixed worker cap matched the constrained payload peaks. Zen added a median 1.43–1.74 seconds per three-job batch versus that cap, depending on workload. Five separate probes measured a median 25.3 MiB peak working set per queue wrapper.

**Limits and upgrade notes.** Reservations are cooperative. Receipts sample the root process and can miss descendant work. Detached children may outlive reservations. A crash during launch handoff can block new admissions until an operator verifies the jobs and recovers the queue. WSL, real systemd limits, Docker operations and swap cycling remain unverified. Linux users should drain existing jobs and back up state before upgrading. Older leases without verified boot identity become review-only. Cleanup can lose work.

See README.md, docs/OPERATIONS.md, docs/RESULTS.md and docs/RELEASE.md in the source archive for usage, evidence, the Linux emulator timeout and recovery details.
