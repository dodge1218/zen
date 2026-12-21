# Three jobs on a busy laptop

The queue kept concurrent declared payload within 64 MiB. A fixed fanout achieved the same constrained peaks with less overhead. Use a fixed cap if a single launcher knows the job sizes. Use Zen when different launchers need to share the same allowance or react to host conditions.

The [plan](../bench/PLAN.md) was frozen at 105e034 before measurement. [Raw trials](../bench/windows.json) came from a native Windows Dell Latitude 5450, 32 GB installed, 14 logical processors, CPython 3.13.15. Other work continued. These are repeated blocks on one laptop. Resource conditions were comparable by design but not identical. Available RAM at arm start ranged from 9,157 to 12,348 MiB. No attempt was made to force paging.

## Observed medians

Five blocks per size. Each entry covers three independent jobs. Eager launches all at once. Bounded runs at most 3, 2 or 1 respectively. Zen starts three independent submission processes, each declaring the payload, 0.05 CPU and a shared pool. All 135 payload checks passed. No job interruptions or incorrect interventions were observed in this experiment, which did not enable cleanup.

| MiB held per job × seconds | Launch | Overlapping payload MiB | Drain seconds | Jobs/s | Timer p95 oversleep ms |
|---|---|---:|---:|---:|---:|
| 4 × 0.1 | Eager | 12 | 0.392 | 7.659 | 0.591 |
| | Bounded | 12 | 0.447 | 6.705 | 0.600 |
| | Zen | 8 | 2.147 | 1.397 | 0.612 |
| 32 × 0.6 | Eager | 96 | 1.019 | 2.945 | 0.586 |
| | Bounded | 64 | 1.873 | 1.602 | 0.607 |
| | Zen | 64 | 3.513 | 0.854 | 0.634 |
| 48 × 4 | Eager | 144 | 4.464 | 0.672 | 1.537 |
| | Bounded | 48 | 12.813 | 0.234 | 3.043 |
| | Zen | 48 | 14.243 | 0.211 | 1.583 |

Median recorded queue wait per job was 0.510, 0.487 and 4.777 seconds respectively. Zen took longer in every paired comparison. Median extra seconds and observed paired range follow. The intervals are descriptive, without population confidence bounds.

| Size | vs eager | vs bounded |
|---|---:|---:|
| Small | 1.733 [1.362, 2.042] | 1.741 [1.253, 2.042] |
| Medium | 2.499 [2.162, 2.569] | 1.548 [1.277, 1.727] |
| Sustained fixture | 9.803 [9.376, 9.951] | 1.430 [0.966, 1.609] |

Payload intervals cover allocation completion through content check, excluding startup, teardown, shared pages and interpreter memory. Startup skew alone can lower the small peak. Native launches omit Zen's extra Python processes. Their memory may outweigh the payload reduction. No claim about lower total host peak follows. A 10 ms timer in the harness is a noisy proxy for scheduling delay. This does not measure desktop interaction. Four seconds is a sustained hold within this fixture only.

In a [separate five-pair probe](../bench/wrapper.jsonl) after review changes, the status process used a median 0.344 CPU seconds and 23.7 MiB peak working set. The queue wrapper used 0.422 CPU seconds and 25.3 MiB, excluding its child. Interpreter startup is included. Median wall times were 0.693 and 1.153 seconds including a 0.3 second sleep in the queued child. Each waiting invocation has a process cost. Avoid thousands of waiters.

## Replay

From a checkout run the following offline. Replay verifies workload order, durations, payload overlap and results and recomputes the table. It cannot authenticate a measurement or prove host conditions. Review added stricter rejection checks after collection. The raw comparisons measure the implementation checkpoint before the final validation and reporting fixes. The protocol and allocation algorithm remained the same.

```sh
python bench/run.py --replay bench/windows.json
python -O -m unittest discover -s bench
```

To collect new results on a quiet Windows machine with ample headroom, run `python bench/run.py` and save UTF-8 stdout separately. It launches 135 children in sequence of groups and stops for low available memory. `python bench/wrapper.py` prints separate Windows wrapper observations.

## What would justify stronger claims

Measure the same builds, proof jobs or model runs in an isolated constrained VM, with peak process-tree memory, swap deltas, PSI duration, failures and benchmark validity defined before running. Compare eager, static and adaptive dispatch at equal peak allowance. A real time-saving case needs enough avoided retries to outweigh the queue delay. No avoided compute hours, interventions, hardware purchases, cloud rental or cash savings were demonstrated here.
