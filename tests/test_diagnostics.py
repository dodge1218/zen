"""Synthetic histories, PID graphs, Win32 policy and Linux procfs fixtures."""
import contextlib
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from zen import admission, cli, diagnostics as d, health, history, mcp, trees
from zen.events import log_history, read_history
from zen.trees import Node, Snapshot

HOST = dict(available_mib=8000, total_mib=16000, usable_mib=7500,
            cpu_busy_pct=20, cores=4, swap_pages_s=None)
AGENT = Node(101, 99, "codex.exe", 5, .25, 100)
HELPER = Node(102, 101, "python.exe", 10, .1, 200, io=(12, 1))
GRANDCHILD = Node(103, 102, "private-project", 15, .1, 300)


def snap(*nodes, when=1):
    table = {n.pid: n for n in nodes}
    return Snapshot(table, set(table), when)


def summary(**options):
    return dict(dict(metric=trees.METRIC, cpu_busy_pct=15, available_mib=8000, usable_mib=7000,
                     groups={}, helpers=[], skipped=0), **options)


def record(data, **options):
    return dict(dict(schema_version=1, scope=history.scope(), ts=time.time()-10,
                     baseline=True, diagnostics=data), **options)


class Groups(unittest.TestCase):
    def test_disjoint_nested_agents_and_runtime_wrappers(self):
        wrapper = Node(99, 0, "node", 3, .1, 60)
        other = Node(104, 1, "python3.12", 20, .2, 90)
        data = snap(GRANDCHILD, HELPER, AGENT, wrapper, other)
        with patch.object(sys, "platform", "win32"):
            totals, rows, _ = d.summarize(data, replace(data, when=2))
        self.assertEqual(totals["codex"]["memory_bytes"], 600)
        agent = next(r for r in rows if r["kind"] == "codex")
        self.assertEqual((agent["root_bytes"], agent["descendant_bytes"]), (100, 500))
        self.assertEqual(sum(r["memory_bytes"] for r in rows), 750)
        self.assertEqual(sum(r["processes"] for r in rows), 5)
        self.assertEqual(totals["python"]["processes"], 1)

    def test_pid_reuse_missing_parent_and_cycle(self):
        data = snap(replace(AGENT, birth=20), HELPER, GRANDCHILD)
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(trees.subtree(data, 101, "5"), [])
            self.assertEqual([n.pid for n in trees.subtree(data, 101, "20")], [101])
        self.assertEqual(len(d.groups(data)[102]), 2)
        self.assertEqual(d.groups(snap(replace(AGENT, parent=102, birth=10), HELPER)), {})
        self.assertEqual(trees.cpu_delta([replace(HELPER, birth=22, cpu=90)], data), (0.0, 0))

    def test_simultaneous_peak_not_sum_of_peaks(self):
        meter = trees.TreeMeter()
        a = snap(AGENT, HELPER)
        b = snap(replace(AGENT, memory=200, cpu=.35), replace(HELPER, memory=100, cpu=.25))
        c = snap(replace(AGENT, memory=None), HELPER)
        with patch.object(sys, "platform", "win32"), patch.object(trees, "snapshot", side_effect=[a, b, c, OSError()]):
            for _ in range(4):
                meter.next_at = 0
                meter.observe(101, "5")
        self.assertEqual(meter.stats["tree_peak_bytes"], 300)
        self.assertEqual(meter.stats["tree_cpu_s"], .25)
        self.assertEqual(meter.stats["tree_cpu_intervals"], 2)
        self.assertEqual(meter.stats["tree_cpu_partial_intervals"], 1)
        self.assertEqual(meter.stats["tree_partial_samples"], 1)
        self.assertEqual(meter.stats["tree_skipped"], 1)

    def test_linux_pss_no_shared_rss_fallback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "platform", "linux"), \
                patch.object(os, "sysconf", return_value=100, create=True), patch.object(trees, "boot_id", return_value="boot"):
            root = Path(tmp)
            for n in (AGENT, HELPER, GRANDCHILD):
                path = root / str(n.pid)
                path.mkdir()
                fields = ["S", str(n.parent)] + ["0"] * 17 + [str(n.birth)]
                fields[11], fields[12] = "100", "50"
                (path/"stat").write_text(f"{n.pid} ({n.name}) " + " ".join(fields))
                if n != GRANDCHILD:
                    (path/"smaps_rollup").write_text("Rss: 128 kB\nPss: 64 kB\n")
            shot = trees.snapshot(proc=root)
            self.assertEqual(trees.subtree(shot, 101, "old/5"), [])
            members = trees.subtree(shot, 101, "boot/5")
            self.assertEqual(len(members), 3)
            self.assertEqual(trees.measure(members, root), (128 * 1024, 2))
            self.assertEqual(members[0].cpu, 1.5)
            (root/"101"/"stat").write_text("101 (reused) S 0 0 0 " + "0 " * 15 + "100")
            self.assertIsNone(trees._pss(root/"101", members[0]))

    @unittest.skipUnless(sys.platform == "win32", "Win32 counters")
    def test_real_self_identity(self):
        from zen import windows
        me = trees.snapshot().nodes[os.getpid()]
        self.assertTrue(windows.same_user(me))
        self.assertFalse(windows.same_user(replace(me, birth=me.birth+1)))
        if me.memory is not None:
            self.assertTrue(0 < me.memory <= me.rss)


class Observations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state"
        env = patch.dict(os.environ, ZEN_STATE_DIR=str(self.path), ZEN_CONFIG_DIR=tmp.name)
        env.start()
        self.addCleanup(env.stop)

    def test_baseline_command_and_redacted_mcp(self):
        a = snap(AGENT, HELPER, GRANDCHILD)
        b = snap(AGENT, replace(HELPER, memory=200 << 20, cpu=.7), when=2)
        with patch.object(sys, "platform", "win32"), patch.object(health, "sample", return_value=HOST), \
                patch.object(trees, "snapshot", side_effect=[a, a, a, b]), \
                patch.dict(sys.modules, {"zen.windows": type("W", (), {"same_user": lambda n: True})}):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["history", "--baseline"]), 0)
            old = read_history()
            result = mcp.call(dict(name="zen_status", arguments={"diagnostics": True}))
            self.assertEqual(read_history(), old)
        self.assertEqual(result["since_baseline"]["groups"][0]["processes"], -1)
        self.assertEqual(result["trees"][0]["cpu_pct"], 60)
        self.assertIn("codex", " ".join(result["recommendations"]))
        self.assertNotIn("pid", json.dumps(result))
        self.assertNotIn("private-project", json.dumps([result, old]))
        self.assertNotIn(d.helper_key(HELPER), json.dumps(result))
        with self.assertRaises(ValueError):
            mcp.call(dict(name="zen_status", arguments={"diagnostics": 1}))

    def test_old_or_incompatible_references_and_later_observations(self):
        self.assertEqual(history.references(), (None, set()))
        self.assertFalse(self.path.exists())
        self.path.mkdir()
        (self.path/"history.jsonl").write_text('{"invalid":\n' + '[' * 1500 + '\n')
        base = record(summary(helpers=["0"*64]), ts=time.time()-8*86400)
        log_history(base)
        log_history(record(summary(helpers=["1"*64]), baseline=False))
        log_history(record(summary(), scope="other"))
        log_history(record(summary(), ts=time.time()+3600))
        log_history(record(summary(cpu_busy_pct=float("nan"))))
        log_history(record(summary(groups={"codex": {"measured": "bad"}})))
        log_history(record(summary(metric="unrelated")))
        self.assertEqual(history.references(), (base, {"1"*64}))

    def test_partial_comparison(self):
        group = dict(processes=3, roots=1, measured=2, memory_bytes=400)
        old = record(summary(groups={"codex": group}))
        delta = history.compare_baseline(old, summary(available_mib=7000, cpu_busy_pct=45))
        self.assertEqual(delta["cpu_points"], 30)
        self.assertEqual(delta["available_mib"], -1000)
        self.assertIsNone(delta["groups"][0]["memory_bytes"])

    def test_fail_soft_inventory_fail_closed_record(self):
        with patch.object(trees, "snapshot", side_effect=OSError()), patch.object(health, "sample", return_value=HOST):
            self.assertFalse(d.diagnose()[0]["inventory_available"])
            with self.assertRaises(OSError):
                d.diagnose(recording=True)
        self.assertFalse(self.path.exists())

    def test_review_cases(self):
        from bench.helper_review import replay
        rows = list(replay())
        self.assertEqual([r["label"] for r in rows if r["review"]],
                         ["abandoned agent helper", "intentional detached server"])
        self.assertEqual([r["label"] for r in rows if r["abandoned"] and not r["review"]],
                         ["abandoned but never recorded"])

    def test_review_requires_stable_missing_creator_and_leaf(self):
        a = snap(HELPER)
        b = snap(HELPER, GRANDCHILD)
        for before, now in [(a, b), (snap(AGENT, HELPER), a), (a, snap(AGENT, HELPER)),
                            (snap(replace(HELPER, birth=99)), a)]:
            self.assertEqual(d.review_helpers(before, now, {d.helper_key(HELPER)}, set(), lambda _: True), [])

    def test_specific_advice(self):
        words = " ".join(d.recommendations(dict(HOST, usable_mib=3000, commit_free_mib=3000), None, 0))
        self.assertIn("commit margin", words)
        self.assertNotIn("paging", words)
        for feature, value, expected in [("cpu_busy_pct", 92, "parallelism"), ("swap_pages_s", 600, "benchmarks"),
                                         ("io_stall_pct_10s", 11, "I/O"), ("processes_s", 205, "retries")]:
            self.assertIn(expected, " ".join(d.recommendations(dict(HOST, **{feature: value}), None, 0)))

    def test_history_class_uses_larger_per_receipt(self):
        with admission.transaction() as db:
            for status, peak in [("completed", 321), ("failed", 451)]:
                row = dict(schema_version=1, status=status, workload="test", peak_bytes=100 << 20,
                           tree_peak_bytes=peak << 20)
                db.execute("INSERT INTO receipts VALUES(?)", (json.dumps(row),))
        with patch.object(admission, "sample", return_value=HOST):
            result = admission.check(history_class="test", mib=10)
        self.assertEqual((result["estimate_mib"], result["historical_samples"]), (321, 1))
