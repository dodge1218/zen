# See Zen in action

## Follow the helpers

A Windows TaskRail verification started behind a small launcher. Replay the [recorded development run](../bench/agent-bridge.json) from the source root without starting a worker. The following reads the saved receipt only.

```console
$ python -c "import json; r=json.load(open('bench/agent-bridge.json'))['verification']; print(r['status'], r['elapsed_s'], r['root_peak_bytes'], r['tree_peak_bytes'])"
completed 4.4033 4784128 84828160
```

| Same foreground job | Measurement | Observation |
|---|---|---:|
| Launcher | Windows working-set high-water mark | **4.56 MiB** |
| Visible tree including launcher | Largest sum of private working sets in five scans | **80.90 MiB** |

One scan and all four CPU intervals were partial. Do not subtract the two memory readings or treat either as reclaimable. For a same-basis comparison, [five Windows fixtures](AGENT-DIAGNOSTICS.md) measured 0 MiB change at the launcher and 64.01 MiB in its tree after helpers touched 64 MiB.

For your own comparison save `zen history --baseline` when the desktop feels responsive. Later run `zen doctor` and compare groups. To try the read-only forecast, use the installed RC2 CLI.

```sh
zen check --mib 256 --cores 0.1 --pool-mib 512 --workers 6 --json
```

The [recorded RC2 response](zen-v1.examples.json) returned `wait` with two workers fitting and exit 75. No workers started. Your host may have less room. The [earlier animation](assets/zen.gif) and comparison below use RC1.

## How long does it take to decide?

A prepared PowerShell helper answered the same core questions faster on this laptop. Zen's practical advantage is a ready-made command, a result an agent can read and optional coordination with other terminals. We did not observe people using either workflow.

## Windows comparison

On 21 December 2026, we compared the installed Zen 0.2.0rc1 wheel against Windows PowerShell 5.1 in the same warm shell on a Dell Latitude 5450 with 32 GB RAM and 14 logical processors. The observer submitted no compute jobs or queues and performed no cleanup, swap operations or system configuration changes.

| Required information | Native median | Zen median | Extra Zen wall time, paired range |
|---|---:|---:|---:|
| Available physical memory, commit margin and CPU busy | 263 ms | 676 ms | 302–618 ms |
| Same plus five largest visible working sets and PIDs | 289 ms | 676 ms | 291–444 ms |
| Headroom and number of workers fitting after reserves | 260 ms | 629 ms | 357–510 ms |
| Inventory and admission together | 288 ms | 1,261 ms | 865–1,366 ms |

Each row used one warmup per method, then six pairs alternating which method went first. Four tasks × six pairs × two methods gave 48 timed observations. No timed rows were excluded. The timer covers invocation through collection of output or objects in the caller. It includes Zen process startup. It excludes PowerShell helper preparation and compilation, startup of the common shell, validation, reading the result and human decisions. Available memory, CPU load and visible processes could change between calls.

The native helper used GetPerformanceInfo and two GetSystemTimes readings about 250 ms apart, with Get-Process for inventory. Zen used the same host counter APIs and sampled interval target. Native code returned a PowerShell object. Zen emitted CLI output. The two enumeration approaches can differ in permissions and timing. We required five results in both, without recording actual IDs or testing exact PID agreement. Process working set includes shared pages and does not measure exclusive physical consumption. This comparison does not rank instantaneous CPU usage by process.

For the forecast both used the smaller of available physical memory and commit margin, a 4096 MiB and one logical CPU reserve, four workers of 2048 MiB and one core each, and no current reservations. Both returned zero in all six forecast pairs and six combined pairs. The largest recorded commit margin across the timed numeric samples was 5,221 MiB. One additional worker would need 6,144 MiB including the reserve. This checks one constrained situation. It is not a calibration of forecast accuracy.

| Workflow | Prepared PowerShell | Zen |
|---|---|---|
| Host reading | 1 helper call | 1 status call |
| Inventory with host reading | 1 helper call | 1 doctor call |
| Estimate | 1 helper call | 1 check call |
| Combined | 1 call, one sampling interval | 2 calls, two intervals |
| Application switches in the script | 0 | 0 |
| Abandonment classification | None | None on Windows |

Zen’s combined median exceeded the prepared helper by about 0.97 seconds. No reduction in commands or automated time was observed. The helper shares one sample for both answers. Zen samples again at admission. A separate [wrapper study](RESULTS.md) measured the status process at 0.344 CPU seconds and 23.7 MiB median peak working set. Those measurements are from earlier probes. We did not infer human time, money saved, desktop responsiveness or background-job productivity from the stopwatch.

### What about Task Manager and Linux?

Task Manager already provides CPU and memory in Performance, including committed memory, and sortable per-process views. Match working-set definitions when comparing. For a one-off diagnosis it may be enough. A user still has to choose reserves and compare the proposed workload with headroom. We did not time a person, count clicks or change an existing application.

On Linux, try `free -h`, `vmstat 1 2` (use the second data row for recent activity) and `ps -eo pid,rss --sort=-rss | head -6`. PSI is available under `/proc/pressure` on supporting kernels. These are native alternatives for inspection. Their sampling windows and outputs differ. No comparable live Linux host was used for timing. The Windows results cannot be transferred to Linux, WSL or a different machine.

### Reproduce the comparison

Use a trusted PowerShell session and the installed wheel. From a checkout run the following with a fresh local state path. Use the executable from your own installation if it differs.

```powershell
$old = $env:ZEN_STATE_DIR
try {
    $env:ZEN_STATE_DIR = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
    ./bench/diagnostics.ps1 -Zen "$PWD/.venv/Scripts/zen.exe"
} finally {
    $env:ZEN_STATE_DIR = $old
}
```

[Read the script](../bench/diagnostics.ps1) · [48 redacted observations](../bench/diagnostics-windows.json)

The harness measures `status --json`, `doctor`, `check --mib 2048 --workers 4 --json` and then doctor plus check. The doctor text is validated for five rows but discarded. Its numeric columns are null in the raw file. No process names, IDs or commands are retained. The run uses only an isolated state path. An individual check reserves nothing.

## Which jobs warrant review?

There was no live Windows cleanup inventory. The actual Windows working sets in the demo have unknown purpose. No candidate count or recoverable memory estimate follows from them.

The [policy replay](../bench/review.py) feeds five in-memory Linux process records and two observe-only expired lease records into the installed Zen classifier and planner. It never enumerates the host, calls Docker or signals a PID. Use `python bench/review.py` with Zen installed. Ground truth and counter values below are synthetic inputs.

| Scenario | RSS MiB | CPU % | Policy result |
|---|---:|---:|---|
| Job left behind after its owner finished | 180 | 0 | Review expired lease |
| Productive build matching a temporary-work rule | 320 | 65 | Review despite being useful |
| Idle pool kept for reuse | 64 | 0 | No flag |
| Protected database with an expired lease | 256 | 1.5 | Protected |
| Unknown owner and purpose | 72 | 0 | No flag |

The two review rows total **500 MiB of synthetic RSS and 65% synthetic CPU**. One was deliberately productive. The planner had no access to the ground-truth labels. The result demonstrates why a review flag is insufficient evidence of abandonment. It provides no live recovery estimate or population false-positive rate. Inactivity alone is inconclusive. No real process was created to play these roles.

## Demo transcript

Three terminal frames use xterm.js to display actual captured command output, with Windows PIDs masked and headings added outside the terminal. The final frame visualizes the [previously recorded two-launcher check](RESULTS.md#two-independent-verifiers). Timing is edited for a ten-second loop. The five-terminal opening is an example situation. A process count would not establish how many terminals or productive agents were present.

[Windows doctor screenshot](assets/doctor.png) · [Forecast screenshot](assets/forecast.png) · [Coordination diagram](assets/coordination.svg)

These separate readings came from an installed copy on Windows. They were recorded after the timed trials. The middle command uses the same package with the offline example.

```text
> zen doctor
Machine health: no warning in sampled counters
Available RAM: 7.0 / 31.5 GiB   CPU busy: 18.3%
Commit margin: 6.2 GiB
Swap traffic: unknown
Check the next job with zen check --mib 2048. Short samples can miss spikes.
Zen made no changes.
Largest visible working sets (may share pages):
  PID ****: 849 MiB
  PID ****: 835 MiB
  PID ****: 678 MiB
  PID ****: 616 MiB
  PID ****: 562 MiB

> python bench/review.py
Linux policy fixture   /   synthetic readings
Scenario           RSS MiB    CPU     Result
finished owner        180    0.0%    review
active build          320   65.0%    review
idle by design         64    0.0%    no flag
protected DB          256    1.5%    protected
unknown                72    0.0%    no flag
2 to review, including an active build. No action.

> zen check --mib 2048 --workers 4
WAIT  0/4 workers fit the forecast.
After reserves: 1834 MiB, 6.98 idle CPU cores.
Wait and recheck: memory or pool headroom
Estimate only. No resources reserved. Use zen queue to coordinate launches.
```

The final frame shows a 192 MiB declared allowance. The test suite requested 128 MiB. A second 128 MiB request deferred with 64 MiB left and succeeded on retry after release. Neither execution nor cleanup was performed to make this frame.
