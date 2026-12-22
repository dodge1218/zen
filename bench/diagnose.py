"""Bounded, self-finishing agent-shaped fixture. Run with an installed Zen."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

MIB = 1 << 20


def wait_for(path):
    deadline = time.monotonic() + 12
    while not path.exists():
        if time.monotonic() > deadline:
            raise RuntimeError("fixture handshake timed out")
        time.sleep(.025)


def command(folder, depth):
    # Windows venv redirectors create extra processes. Use the base interpreter
    # only for these stdlib-only fixture roles so the expected topology is fixed.
    return [getattr(sys, "_base_executable", sys.executable), str(Path(__file__).resolve()),
            "--fixture", str(folder), str(depth)]


def fixture(folder, depth):
    child = subprocess.Popen(command(folder, depth - 1)) if depth > 0 else None
    (folder / f"pid{depth}").write_text(str(os.getpid()))
    (folder / f"ready{depth}").touch()
    wait_for(folder / "go")
    data = bytearray(32 * MIB) if depth in (0, 1) else bytearray()
    for offset in range(0, len(data), 4096):
        data[offset] = 1
    (folder / f"loaded{depth}").touch()
    time.sleep(2.0)
    if child and child.wait():
        raise RuntimeError("fixture child failed")


def trial(folder):
    from zen import admission, diagnostics, health, history, trees
    if health.sample()["usable_mib"] < 3072:
        raise RuntimeError("insufficient margin for the bounded fixture")
    env = dict(os.environ, ZEN_STATE_DIR=str(folder / "state"))
    queued = subprocess.Popen([sys.executable, "-m", "zen", "queue", "--class", "demo",
                               "--mib", "192", "--cores", "0.1", "--reserve-mib", "2816",
                               "--wait", "3", "--", *command(folder, 2)], env=env)
    control = subprocess.Popen(command(folder, -1))
    try:
        for depth in range(-1, 3):
            wait_for(folder / f"ready{depth}")
        pids = {int((folder / f"pid{i}").read_text()) for i in range(3)}
        root = int((folder / "pid2").read_text())
        identity = admission.process(root)["identity"]

        def observe():
            snap = trees.snapshot(root)
            members = trees.subtree(snap, root, identity)
            total, measured = trees.measure(members)
            if measured != len(members) or not snap.nodes[root].memory:
                raise RuntimeError("incomplete memory coverage")
            seen = {n.pid for n in members}
            isolated = trees.Snapshot({n.pid: n for n in members}, seen, snap.when)
            groups, _, _ = diagnostics.summarize(isolated, isolated)
            return (seen == pids and control.pid not in seen, total, snap.nodes[root].memory, groups)

        before = observe()
        (folder / "go").touch()
        for depth in range(3):
            wait_for(folder / f"loaded{depth}")
        after = observe()
    finally:
        (folder / "go").touch(exist_ok=True)
        codes = queued.wait(), control.wait()
    if codes != (0, 0):
        raise RuntimeError(f"fixture declined or failed {codes}")
    stats = subprocess.check_output([sys.executable, "-m", "zen", "stats"], env=env)
    receipt, = json.loads(stats)
    # Isolate only the known fixture PIDs when checking the doctor group delta.
    # Host fields are placeholders and are not part of this comparison.
    host = dict(skipped=0, available_mib=0, usable_mib=0, cpu_busy_pct=0)
    delta = history.compare_baseline(dict(ts=0, diagnostics=dict(host, groups=before[3])),
                                     dict(host, groups=after[3]))
    change = next(r for r in delta["groups"] if r["kind"] == "python")
    return dict(group_delta=change["memory_bytes"], exact_membership=before[0] and after[0], tree_delta=after[1]-before[1],
                root_delta=after[2]-before[2], receipt_members=receipt["tree_max_processes"],
                tree_peak=receipt["tree_peak_bytes"], root_peak=receipt.get("peak_bytes"),
                samples=receipt["tree_samples"], partial=receipt["tree_partial_samples"])


def timing(repo, env):
    from zen import windows
    start = time.perf_counter()
    process = subprocess.Popen([sys.executable, "-m", "zen", "doctor", "--json"], env=env,
                               cwd=repo, stdout=subprocess.PIPE)
    out, _ = process.communicate()
    elapsed = time.perf_counter() - start
    if process.returncode:
        raise RuntimeError("doctor failed")
    json.loads(out)
    usage = windows.process(process.pid, process._handle)
    return dict(seconds=round(elapsed, 4), cpu_s=usage["cpu_s"], peak=usage["peak_bytes"])


def main():
    from zen.trees import METRIC
    results = dict(platform=sys.platform, python=sys.version.split()[0], metric=METRIC, trials=[])
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(5):
            folder = Path(tmp) / str(i)
            folder.mkdir()
            results["trials"].append(trial(folder))
        if len(sys.argv) == 2 and sys.platform == "win32":
            if sys.prefix != sys.base_prefix:
                raise RuntimeError("use base Python for a single-process Windows timing comparison")
            old = Path(sys.argv[1]).resolve()
            new = Path(__file__).resolve().parents[1]
            env = dict(os.environ, ZEN_STATE_DIR=str(Path(tmp) / "reference"), ZEN_CONFIG_DIR=tmp)
            subprocess.run([sys.executable, "-m", "zen", "history", "--baseline"],
                           cwd=new, env=env, stdout=subprocess.DEVNULL, check=True)
            results["doctor"] = []
            for i in range(5):
                order = [("old", old), ("new", new)][::(-1 if i % 2 else 1)]
                results["doctor"].append({k: timing(path, env) for k, path in order})
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--fixture" and sys.argv[3] in ("-1", "0", "1", "2"):
        fixture(Path(sys.argv[2]), int(sys.argv[3]))
    elif len(sys.argv) <= 2:
        main()
    else:
        raise SystemExit("Expected an optional path to a trusted baseline checkout")
