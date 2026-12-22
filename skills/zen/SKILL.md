---
name: zen
description: Check local memory and CPU headroom before starting optional workers or benchmarks. Use for host contention and workload admission.
---

Use the installed zen_status and zen_check MCP tools, or zen status --json and zen check --mib 2048 --workers 4 --json. Replace 2048 with a defensible per-worker peak in MiB including descendants and margin. If unknown, say so. Don't guess an ETA or a GPU fit. Check both host and guest when using WSL.

For unexplained pressure, use zen doctor --json or zen_status with diagnostics=true on supported versions. Baseline deltas and helper flags are leads only. Never save history without permission.

Report workers_fit, sample time window, observed constraints, and unknowns. Exit 75 means defer the full batch. Missing measurements or errors are not permission. A check reserves nothing. Confirm separate budget and task authorization. For authorized foreground work use one zen queue --mib N --cores C --wait 120 -- COMMAND per worker, sharing local state. A queue is cooperative, never a hard cap. Inspect zen stats locally after completion. Never run cleanup, force flags, swap changes or new workloads on the strength of this skill alone.
