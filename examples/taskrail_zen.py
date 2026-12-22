"""Optional cooperative example. See docs/TASKRAIL.md. No SDK imports or router."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import os
import subprocess
import sys
import time


class Unavailable(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Unavailable(reason)


def count(value):
    require(type(value) is int and 0 <= value <= 2**63 - 1, "invalid count")
    return value


def label(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}", value),
            "invalid identifier")
    return value


def tool(name):
    # Older Windows which() implicitly searches the workspace before PATH.
    # A missing companion must defer, never execute a workspace namesake.
    filename = name + ".exe" if os.name == "nt" else name
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / filename
        if candidate.is_absolute() and candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())
    raise Unavailable(f"{name} unavailable")


def query(name, *args):
    # Bound read-only probes only. Never apply a timeout to the worker.
    proc = subprocess.run([tool(name), *args], capture_output=True, timeout=8)
    require(proc.returncode in ((0, 75) if name == "zen" else (0,)), f"{name} probe failed")
    return proc.returncode, json.loads(proc.stdout)


def fresh(grant):
    now = time.time()
    start, end = count(grant["issued"]), count(grant["expires"])
    require(start <= now < end <= start + 60, "missing or stale economic approval")


def economics(grant):
    require(count(grant["schema_version"]) == 1, "unsupported grant")
    fresh(grant)
    label(grant["run"])
    task = label(grant["task"])
    _, spec = query("taskrail", "tasks", "show", task, "--json")
    require(spec["id"] == task, "task mismatch")
    require(spec["state"] in ("draft", "checkpointed"), "task not in an eligible state")
    cap = count(spec["budget"]["max_tokens"])
    remaining = count(grant["remaining_tokens"])
    cost, cash = count(grant["worker_micro_usd"]), count(grant["remaining_micro_usd"])
    tokens = count(grant["worker_tokens"])
    require(remaining <= cap, "allowance exceeds task cap")
    slots = count(grant["economic_slots"])
    fresh(grant)
    return min(slots, remaining // tokens if tokens else slots, cash // cost if cost else slots)


def options(g):
    cores = g["cores"]
    require(type(cores) in (int, float) and 0.01 <= cores <= 65536, "invalid CPU estimate")
    return ["--mib", str(count(g["mib"])), "--cores", str(cores),
            "--pool-mib", str(count(g["pool_mib"]))]


def plan(g):
    wanted = count(g["workers"])
    require(wanted > 0, "missing worker count")
    affordable = economics(g)
    code, check = query("zen", "check", *options(g), "--workers", str(wanted), "--json")
    fits = count(check["workers_fit"])
    require(count(check["schema_version"]) == 1 and check["advisory"] is True
            and count(check["estimate_mib"]) == g["mib"]
            and count(check["requested"]) == wanted and fits <= wanted
            and (code, check["decision"]) == ((0, "fit") if fits == wanted else (75, "wait")),
            "inconsistent hardware forecast")
    fresh(g)
    allowed = min(wanted, affordable, fits)
    return dict(schema_version=1, run=g["run"], requested=wanted, economic_limit=affordable,
                economic_fit=affordable >= wanted, hardware_fit=fits >= wanted,
                hardware_limit=fits, workers_fit=allowed, advisory=True,
                decision="fit" if allowed == wanted else "defer")


def fingerprint(grant):
    return hashlib.sha256(json.dumps(grant, sort_keys=True).encode()).hexdigest()


def run(file, grant, command):
    require(command and grant["workers"] == 1, "one explicit foreground command per grant")
    limits = plan(grant)
    require(limits["economic_limit"] > 0, "economic limit reached")
    code, previous = query("zen", "stats", "--json")
    require(code == 0 and isinstance(previous, list)
            and all(r["workload"] != grant["run"] for r in previous), "missing stats or reused run ID")
    fresh(grant)
    # Zen samples again while waiting. Re-read the same approval inside the queue.
    wait = min(30, max(0, int(grant["expires"] - time.time())))
    return subprocess.call([tool("zen"), "queue", *options(grant), "--class", grant["run"],
                            "--wait", str(wait), "--", sys.executable, str(Path(__file__).resolve()),
                            "_recheck", str(file.resolve()), fingerprint(grant), *command])


def receipt(run_id, usage=None):
    label(run_id)
    code, rows = query("zen", "stats", "--json")
    require(code == 0 and isinstance(rows, list), "stats unavailable")
    matches = [r for r in rows if r["workload"] == run_id]
    require(len(matches) == 1 and count(matches[0]["schema_version"]) == 1, "missing or ambiguous receipt")
    z = matches[0]
    result = dict(schema_version=1, run=run_id, processed_tokens=None, usd_metered=None,
                  cost_basis="unavailable",
                  status=z["status"], exit_code=z["exit_code"], elapsed_s=z["elapsed_s"],
                  wait_s=z["wait_s"], root_cpu_s=z.get("cpu_s"), root_peak_bytes=z.get("peak_bytes"))
    result.update({k: z.get(k) for k in ("tree_metric", "tree_cpu_s", "tree_peak_bytes",
                                         "tree_samples", "tree_partial_samples", "tree_skipped",
                                         "tree_cpu_intervals", "tree_cpu_partial_intervals")})
    if usage is not None:
        require(count(usage["schema"]) == 1 and usage["kind"] == "usage" and usage["run"] == run_id,
                "usage mismatch")
        quality = usage["q"]
        if quality.get("tokens") == "observed":
            result["processed_tokens"] = sum(count(usage["tokens"][k]) for k in ("in", "out", "cr", "cw"))
        cost = usage.get("usd_metered")
        if quality.get("usd_metered") in ("observed", "calculated") and cost is not None:
            require(type(cost) in (float, int) and math.isfinite(cost) and cost >= 0, "invalid metered cost")
            result.update(usd_metered=cost, cost_basis=quality["usd_metered"])
    return result


def read(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def main(argv):
    try:
        if argv[:1] == ["_recheck"]:
            _, path, expected, *command = argv
            grant = read(Path(path))
            require(fingerprint(grant) == expected and economics(grant) > 0, "economic approval changed")
            return subprocess.call(command)
        parser = argparse.ArgumentParser(description=__doc__)
        actions = parser.add_subparsers(dest="action", required=True)
        for name in ("plan", "run"):
            action = actions.add_parser(name)
            action.add_argument("file", type=Path)
            if name == "run":
                action.add_argument("command", nargs=argparse.REMAINDER)
        show = actions.add_parser("receipt")
        show.add_argument("run")
        show.add_argument("--usage", type=Path)
        args = parser.parse_args(argv)
        if args.action == "run":
            return run(args.file, read(args.file), args.command)
        data = (plan(read(args.file)) if args.action == "plan" else
                receipt(args.run, read(args.usage) if args.usage else None))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError, OSError,
            subprocess.TimeoutExpired) as error:
        reason = str(error) if isinstance(error, Unavailable) else f"unavailable or invalid data ({type(error).__name__})"
        data = dict(schema_version=1, decision="defer", workers_fit=0, reason=reason)
    print(json.dumps(data))
    return 75 if data.get("decision") == "defer" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
