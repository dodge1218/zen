## See what an agent leaves running

A small launcher can hide a much larger workload. On a [recorded Windows TaskRail verification](https://github.com/dodge1218/zen/blob/v0.2.0rc2/docs/DIAGNOSTICS.md#follow-the-helpers) the launcher peaked at **4.56 MiB** of working set. The largest of five sampled private working-set totals across the tree was **80.90 MiB**. These measures differ. One memory scan and all four CPU intervals were partial. Neither figure predicts reclaimable memory.

* Save `zen history --baseline` when the computer feels responsive. Later run `zen doctor` for changes in headroom and visible agent groups. Windows can flag previously observed helpers for investigation. It never cleans them up.
* `zen stats --json` retains root counters and adds sampled tree readings. Windows uses private working sets, Linux uses proportional set size. Short-lived and detached helpers can escape observation.
* `zen-mcp` supports read-only diagnostics through `zen_status` with `{"diagnostics":true}`. The [TaskRail handoff](https://github.com/dodge1218/zen/blob/v0.2.0rc2/docs/TASKRAIL-V1.md) includes the [v1 JSON Schema](https://raw.githubusercontent.com/dodge1218/zen/v0.2.0rc2/docs/zen-v1.schema.json) and [verified example responses](https://raw.githubusercontent.com/dodge1218/zen/v0.2.0rc2/docs/zen-v1.examples.json). The optional adapter ignores relative PATH entries. Production TaskRail discovery remains unverified.

## Install

Download the wheel and SHA256SUMS below. Verify the SHA-256 digest with `Get-FileHash` or `sha256sum`. In an activated Python 3.10+ virtual environment on Windows or Linux run

```sh
python -m pip install --no-index --no-deps ./zen_agent-0.2.0rc2-py3-none-any.whl
zen --version
zen doctor
zen check --mib 256 --cores 0.1 --pool-mib 512 --workers 6 --json
```

Expect version `0.2.0rc2`. The example pool permits at most two workers. Exit 75 means the six-worker request should wait. No job starts. The source distribution includes the optional TaskRail example. No account or extra runtime package is required for Zen.

## Evidence and limits

[Five Windows trials](https://github.com/dodge1218/zen/blob/v0.2.0rc2/docs/AGENT-DIAGNOSTICS.md) measured 64.01 MiB of tree growth for a 64 MiB helper payload and zero change in the root. Five paired JSON diagnostics added a median 62 ms wall time and 1.55 MiB peak working set. In 12 selected review cases Zen flagged one of two abandoned helpers and one of ten legitimate controls. Verify ownership and intent yourself.

Admission is cooperative. The pool tracks declared requests. Actual usage can exceed the allowance. A crash during launch may require [manual recovery](https://github.com/dodge1218/zen/blob/v0.2.0rc2/docs/OPERATIONS.md#admission-and-recovery). [Earlier timing trials](https://github.com/dodge1218/zen/blob/v0.2.0rc2/docs/RESULTS.md) found overhead in every paired comparison. No general speedup or savings have been demonstrated. WSL, live Docker management, systemd limits and swap cycling remain unverified.
