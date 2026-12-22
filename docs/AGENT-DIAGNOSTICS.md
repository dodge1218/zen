# Where did the memory go?

A launcher can stay small while its workers grow. From this checkout, use `python -m zen` instead of `zen` if you haven't installed the development build.

1. Run `zen history --baseline` once when your machine feels responsive. You choose the reference. Zen cannot judge whether the desktop felt fast.
2. On Windows, optionally run `zen history --record` while agents have active helpers. This saves another observation without replacing your reference.
3. Run `zen doctor` when the machine feels busy. Look for the tightest margin, changes in visible groups, and high CPU or memory concentrated under one PID. Confirm the owner and job in your terminal or native process viewer. Use `zen check --mib 2048 --workers 4` with your actual estimates before adding work.

A comparison after setup takes one read-only invocation. The old Windows CLI had no baseline comparison. We did not measure human time, clicks, troubleshooting outcomes or savings.

## How to interpret a tree

* The local view identifies the five largest recognized groups by PID. The JSON and opt-in MCP view omit PIDs, paths, free-form names and command lines. Zen recognizes executable names such as codex, claude, gemini, openclaw, ollama, llama-server, node and python. These are hints. A script hidden behind a generic runtime can remain anonymous.
* Each visible process contributes once. An outer agent owns its descendants, including nested agents. An agent under a generic runtime forms a separate group. An inference server takes precedence over a surrounding generic runtime. A process count is not a session count. Group changes can reflect reparenting, permissions or process churn.
* Windows uses [private working sets](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex2) where available. Shared pages are excluded. The separate largest-working-set list can overlap these groups. Linux reads proportional set size (PSS) from [procfs smaps_rollup](https://docs.kernel.org/filesystems/proc.html) and apportions shared pages. Missing counters stay unknown. Neither quantity is guaranteed reclaimable memory. Do not compare one platform's byte values directly with the other's.
* CPU is the change for matched process identities during a short interval, with 100% equal to one logical CPU. A process can use multiple cores. Different sample windows, exited processes, hidden namespaces and concurrent allocation make totals approximate. Host counters include unrelated work.
* For queued jobs, root RSS sampling continues at about 200 ms. Tree sampling starts at launch, retries after about 400 ms and then about once a second. Traversal adds overhead, especially on Linux with large memory maps. The peak is the largest observed sum in a single scan. No individual high-water marks are added together. Counter deltas cover matched identities only. Partial intervals flag known membership changes or missing members. Even a complete scan can miss brief or detached work. The foreground root still controls the reservation lifetime.

## Windows review boundaries

Only previously observed agent-associated runtimes can be listed for review. Zen checks a local fingerprint over PID, creation time and creator PID, current account ownership, protected executable names and the visible child list. The creator must be absent from both process inventories. Unreadable, still-listed parents do not qualify. CPU and read/write byte counters must be present and unchanged across the sample.

A missing parent can be intentional. Quiet time alone proves nothing. A review result never authorizes cleanup. Windows has no automatic reaper. The Linux cleanup policy is separate.

Explicit saves use the existing local history and event logs in the Zen state directory. The latest compatible marked snapshot in the active file supplies the baseline. Only Windows helper observations from the past seven days in that file are considered. This limits use, not retention. Rotated logs can persist. Host and process fingerprints are linkable. Linux history keeps its legacy process summaries. Use a private `ZEN_STATE_DIR` and do not share it across hosts.

## Evidence from 21 December 2026

[Raw observations](../bench/windows-diagnostics.json) from native Windows with Python 3.13.15. Five isolated runs used a foreground parent, child, grandchild and a separate control process. Each descendant touched 32 MiB. All processes finished on their own. We measured changes before and after allocation using the same private working-set counter for both comparisons. For the group comparison we restricted the input to fixture PIDs, with no host changes inferred from those inputs.

| Observation | Result |
|---|---|
| Correct membership before and after, unrelated control excluded | 5 of 5 trials |
| Root-only change | 0 MiB in each trial |
| Tree and group change | 64.0078125 MiB in each trial, 8 KiB above the 64 MiB payload |
| Queue receipts | 3 members seen in 5 of 5, median sampled peak 85.67 MiB including interpreters |
| Synthetic Windows review | 1 of 2 abandoned helpers flagged, 1 of 10 non-abandoned controls flagged |

The [policy replay](../bench/helper_review.py) deliberately includes indistinguishable cases. The false lead was an intentionally detached server. The missed helper was never recorded. These counts describe selected fixtures and cannot establish field accuracy.

Five alternating pairs timed `python -m zen doctor --json` on a live host with a private baseline. Commit `43bbe83` returned a host summary. The new command also collected two inventories and compared history. The timer includes interpreter startup, sampling and output capture. Windows process counters provided CPU and peak working set.

| Metric | Earlier median | Development median | Median paired increase |
|---|---:|---:|---:|
| Wall time | 466 ms | 530 ms | 62 ms |
| Process CPU | 156 ms | 250 ms | 78 ms |
| Peak working set | 23.75 MiB | 25.25 MiB | 1.55 MiB |

Paired wall differences ranged from 61 to 82 ms. A prior five-pair development check before streaming history and adding the descendant breakdown showed a 35 ms median difference. Host conditions varied. These are small samples of diagnostic cost. They do not show a workload speedup.

A separate isolated Alpine Linux guest exercised a live baseline and three-process tree with all three PSS readings available. This was a functionality check under emulation. No Linux timing, WSL, GPU memory or live Docker/systemd/swap results are claimed.

To repeat from the repository root, use `python -m bench.helper_review` for the offline cases. On Windows use base Python with `python -m bench.diagnose PATH_TO_TRUSTED_43BBE83_CHECKOUT` for the paired timings and bounded fixtures. Omit the path to exercise only the fixtures. This executes the specified checkout. Use a quiet machine with sufficient memory and normal foreground authority. A capacity refusal or missing private memory counters can prevent collection.
