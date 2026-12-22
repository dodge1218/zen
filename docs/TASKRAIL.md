# Optional TaskRail and Zen example

Start with the [published v1 CLI contract](TASKRAIL-V1.md). The adapter looks for native executables in absolute PATH entries only. Use trusted directories and absolute worker paths. No automatic discovery by production TaskRail has been established.

[The adapter](../examples/taskrail_zen.py) is a separate Python script. Neither package loads it. Both CLIs work independently. Invoke it only in a trusted, initialized TaskRail workspace, with trusted `taskrail` and `zen` executables on PATH on the execution host. It uses subprocesses, not shared storage, SDKs, providers or a background service. No model call is part of admission.

## What can be decided

TaskRail 0.2.0 exposes the task token cap via `taskrail tasks show TASK_ID --json`. That command does **not** report uncommitted money, token headroom after concurrent reservations or an authorized worker count. TaskRail queue preflight describes readiness. A usage report describes past consumption. Neither is a spending authorization.

The trusted TaskRail-side launcher must supply a fresh, scoped allowance accounting for commitments and external limits. This is an example interface, **not a built-in TaskRail export**. Without an authoritative allowance, defer. The adapter also checks the actual task ID, draft or checkpointed state and token cap on the host. The current TaskRail task display is unversioned, so this shim validates the required fields. Grant, decision, Zen check, Zen receipt and TaskRail usage event formats use version 1.

The upper bound is the smallest of the requested count, explicitly approved slots, remaining tokens divided by worst-case tokens per worker, remaining microdollars divided by worst-case microdollars per worker, and Zen's `workers_fit`. Divide with integer rounding down. A zero per-worker amount means a **known zero** requirement. Never substitute zero for unknown usage. One USD equals 1,000,000 microdollars.

## Example with no paid worker

In a disposable workspace with a TaskRail task you created, set the paths in the example to the checkout. The task must have at least 1,000 tokens of declared budget for this illustrative plan. Only issue an allowance you are authorized to grant.

```python
import json, pathlib, time, uuid

now = int(time.time())
grant = dict(schema_version=1, task="task-REPLACE", run=uuid.uuid4().hex,
             issued=now, expires=now + 60, workers=6, economic_slots=5,
             remaining_tokens=1000, worker_tokens=250,
             remaining_micro_usd=0, worker_micro_usd=0,
             mib=256, cores=0.1, pool_mib=512)
pathlib.Path("grant.json").write_text(json.dumps(grant), encoding="utf-8")
```

```sh
python /path/to/zen/examples/taskrail_zen.py plan grant.json
```

The allowance permits up to four workers. The declared pool permits up to two. Host conditions may reduce that further. The plan reserves nothing. Exit 75 defers the full request. Inspect `economic_fit`, `hardware_fit` and `workers_fit`. If information is missing or invalid, the result is a deferral with zero workers. A probe timeout never applies to a running job.

## One approved foreground job

Issue a new, **single-worker** grant with a unique run ID, `workers=1`, `economic_slots=1` and fresh remaining balances. For the following local computation only, both per-worker amounts can be zero. Keep the allowance file private, never include credentials, and use a different file for each concurrent launch.

```sh
python /path/to/zen/examples/taskrail_zen.py run grant.json -- python -c "print(sum(range(10000)))"
python /path/to/zen/examples/taskrail_zen.py receipt RUN_ID
```

The launcher first probes both tools. If economics allow, `zen queue` can wait up to 30 seconds for a valid hardware forecast to become a fit. It rechecks headroom and reserves cooperatively. Inside the reservation, the adapter checks the unchanged grant, expiry and TaskRail cap again just before starting the explicit foreground command. A revoked, changed or expired allowance defers launch. The internal recheck is plumbing, never a standalone launch interface. An ordinary child can itself exit 75. Check the receipt before retrying.

**There is no atomic cross-tool reservation.** A grant is a trusted input, not a signature, payment guard or guarantee of execution rights. The caller must allocate disjoint allowances, prevent simultaneous reuse, bind each grant to the approved task and command, and refresh external authorization if needed. Do not issue copies of a common remaining balance to independent launchers. TaskRail's actual routing, per-call reservations and any provider-side limits must still apply. The adapter does not choose a provider, enforce the price of an arbitrary command, reclaim money or control existing work. The hardware queue is local to one host, user, PID namespace and Zen state directory.

## Correlating measurements

Use the run ID as the Zen class and the exact TaskRail run label. The script assigns the Zen class. Your launcher must label TaskRail usage independently. Provide one trusted, complete [TaskRail usage event](https://github.com/dodge1218/taskrail-cli/blob/main/taskrail/resources.py) for that run, exported as a separate JSON file. Never point the script at a live ledger. If a run spans several rows without a reconciled total, omit the file.

```sh
python /path/to/zen/examples/taskrail_zen.py receipt RUN_ID --usage usage.json
```

The command joins exactly one retained Zen receipt to a matching schema-1 usage event. Observed token components are summed once. Metered USD is labeled observed or calculated according to the source. It is not proof of cash billed. Missing or uncertain data remains null. The example never scans transcripts or ingests data. Duplicate or mismatched IDs are rejected. Zen retains only the last 100 queue receipts. Elapsed time includes the inner check and wrapper. Tree readings can miss work. Use a comparable run's ID with `zen check --history-class RUN_ID --mib 256` and keep a margin for missing helpers. Review actual resource use before reducing any allowance.

## Local validation

On Windows with separate virtual environments, Zen ran diagnostics and MCP without TaskRail. TaskRail showed its task without Zen. In either environment the explicit adapter deferred. With both installed, six requested workers yielded 2 under a 512 MiB pool, 1 after reducing the economic allowance, and 0 for a positive-cost request against zero cash. A test receipt ingested by the TaskRail CLI contained **synthetic** 30 input tokens including 10 cached and 5 output. The join reported 35 processed, not 45. This validates accounting arithmetic only. No provider was contacted. See [failure fixtures](../tests/test_taskrail_example.py).

A separate [recorded dispatch](../bench/agent-bridge.json) ran the actual TaskRail acceptance check for this work via `run grant.json -- taskrail verify --task TASK_ID`. The check passed in 4.40 s inside the reservation after 0.29 s of waiting. The launcher's working-set high-water mark was 4.56 MiB. The largest of five sampled private tree totals was 80.90 MiB. These are different memory bases. One tree sample and all four CPU intervals were partial. The 0.42 s of matched CPU is incomplete. There was no linked provider usage event, so the correlated receipt leaves tokens and cost unknown. This local run did not invoke a model.
