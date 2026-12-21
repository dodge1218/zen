"""From checkout root: python bench/run.py > results.json or --replay FILE."""
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zen import health

PAYLOAD = """
import json, sys, time
n = int(sys.argv[1]) * 1048576
x = bytearray(b'a') * n
start = time.perf_counter()
time.sleep(float(sys.argv[2]))
if x.count(97) != n: raise RuntimeError("payload mismatch")
print(json.dumps([start, time.perf_counter()]))
"""
ARMS = ["eager", "bounded", "zen"]


def trial(arm, mib, delay, block):
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, ZEN_STATE_DIR=folder)
        cmd = [sys.executable, "-c", PAYLOAD, str(mib), str(delay)]
        if arm == "zen":
            cmd = [sys.executable, "-m", "zen.cli", "queue", "--mib", str(mib),
                   "--cores", "0.05", "--wait", "30", "--pool-mib", "64", "--", *cmd]
        slots = 64 // mib if arm == "bounded" else 3
        before = health.counters()["available_mib"]
        if before < 4096:
            raise RuntimeError("stop: low host headroom")
        jobs, jitter, windows = [], [], []
        start = time.perf_counter()
        while len(jobs) < 3 or any(p.poll() is None for p in jobs):
            while len(jobs) < 3 and sum(p.poll() is None for p in jobs) < slots:
                jobs.append(subprocess.Popen(cmd, stdout=subprocess.PIPE, env=env, cwd=ROOT))
            tick = time.perf_counter()
            time.sleep(0.01)
            jitter.append((time.perf_counter() - tick - 0.01) * 1000)
        elapsed = time.perf_counter() - start
        after = health.counters()["available_mib"]
        for job in jobs:
            raw, _ = job.communicate()
            if not job.returncode:
                windows.append([round(t - start, 7) for t in json.loads(raw)])
        peak = max((sum(a <= t < b for a, b in windows) for t, _ in windows), default=0)
        row = dict(arm=arm, mib=mib, hold_s=delay, block=block, seconds=round(elapsed, 4),
                   intervals=windows, payload_peak_mib=peak * mib,
                   oversleep_p95_ms=round(sorted(jitter)[math.ceil(len(jitter)*0.95)-1], 3),
                   available_mib=[before, after], exits=[j.returncode for j in jobs])
        if arm == "zen":
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(Path(folder)/"queue-v1.sqlite3")) as db:
                row["wait_s"] = [json.loads(r[0])["wait_s"] for r in db.execute("SELECT body FROM receipts")]
        return row


def replay(rows):
    expected = [(mib, delay, block, ARMS[(i + block) % 3])
                for mib, delay in [(4, .1), (32, .6), (48, 4)]
                for block in range(5) for i in range(3)]
    if [(r["mib"], r["hold_s"], r["block"], r["arm"]) for r in rows] != expected:
        raise ValueError("wrong workloads, number of trials or rotation")
    for mib in (4, 32, 48):
        groups = {}
        for arm in ARMS:
            data = sorted((r for r in rows if r["mib"] == mib and r["arm"] == arm), key=lambda r:r["block"])
            for r in data:
                windows = r["intervals"]
                seconds = r["seconds"]
                if not math.isfinite(seconds) or seconds <= 0 or not all(
                        0 <= start < end <= seconds + .000051 and end-start >= r["hold_s"] - .000001
                        for start, end in windows):
                    raise ValueError("invalid payload interval")
                if (len(r["exits"]) != 3 or r["exits"].count(0) != len(windows)
                        or r["available_mib"][0] < 4096 or not 0 <= r["oversleep_p95_ms"] < math.inf):
                    raise ValueError("invalid trial")
                if arm == "zen" and (len(r["wait_s"]) != 3 or
                                     any(not 0 <= t <= seconds + .001 for t in r["wait_s"])):
                    raise ValueError("missing or invalid receipt waits")
                peak = max((sum(a <= t < b for a,b in windows) for t,_ in windows), default=0)
                if peak * mib != r["payload_peak_mib"] or arm != "eager" and peak * mib > 64:
                    raise ValueError("payload peak mismatch or allowance exceeded")
                if arm == "zen" and len(windows) != 3:
                    raise ValueError("Zen did not complete all jobs")
            groups[arm] = [r["seconds"] for r in data]
            print(mib, arm, sum(len(r["intervals"]) for r in data),
                  *[statistics.median(r[k] for r in data) for k in ("payload_peak_mib","seconds","oversleep_p95_ms")],
                  round(statistics.median(len(r["intervals"])/r["seconds"] for r in data),3))
        for control in ARMS[:2]:
            diffs = [a-b for a,b in zip(groups["zen"], groups[control])]
            print("Zen minus",control, *[round(f(diffs),4) for f in (min, statistics.median, max)])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--replay"]:
        replay(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8-sig")))
    else:
        rows = []
        for size, duration in [(4, .1), (32, .6), (48, 4)]:
            for block in range(5):
                for i in range(3):
                    rows.append(trial(ARMS[(i+block)%3], size, duration, block))
                    print(len(rows), file=sys.stderr, flush=True)
        print(json.dumps(rows, indent=2))
