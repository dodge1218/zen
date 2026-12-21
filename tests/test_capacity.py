import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from zen import admission as a, health, mcp, __version__
from zen.cli import main
from zen.config import Policy, default_policy
from zen.models import MemoryInfo
from zen.policy import pressure_level

HOST = dict(usable_mib=8192, available_mib=8192, cpu_busy_pct=10, cores=8,
            swap_pages_s=0, swap_used_mib=4000)
OPTS = dict(mib=4096, cores=1, reserve_mib=4096, reserve_cores=1)


class Capacity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, ZEN_STATE_DIR=str(self.root / "state"),
                         ZEN_CONFIG_DIR=tmp.name)
        env.start()
        self.addCleanup(env.stop)

    def test_high_historical_swap_and_cache(self):
        mem = MemoryInfo(32000000, 9000000, 1000000, 1)
        self.assertEqual(pressure_level(mem, 0, Policy()), "green")
        self.assertEqual(a.forecast(HOST, **OPTS)["decision"], "fit")
        for change in [dict(swap_pages_s=1000), dict(memory_stall_pct_10s=10),
                       dict(cpu_busy_pct=98), dict(usable_mib=4095)]:
            self.assertEqual(a.forecast(dict(HOST, **change), **OPTS)["decision"], "wait")
        self.assertEqual(a.forecast(dict(HOST, cores=4, cpu_busy_pct=0),
                                    mib=512, workers=6)["workers_fit"], 3)

    def test_stall_warnings_are_independent_of_fit(self):
        decision = a.forecast(dict(HOST, io_stall_pct_10s=90, cpu_stall_pct_10s=60), **OPTS)
        self.assertEqual(decision["decision"], "fit")
        self.assertEqual(len(decision["warnings"]), 2)

    def test_windows_commit_and_linux_swap_deltas(self):
        for key, limit in [("commit_free_mib", 3000), ("cgroup_free_mib", 1024)]:
            start = dict(idle=10, ticks=100, total_mib=16000, available_mib=9000,
                         pswpin=1, pswpout=2, **{key: limit})
            end = dict(start, ticks=200, idle=60, pswpout=6)
            with patch.object(health, "counters", side_effect=[start, end]), patch.object(
                    health.time, "monotonic", side_effect=[0, 1]):
                snap = health.sample(0)
            self.assertEqual(snap["usable_mib"], limit)
            self.assertEqual(snap["swap_pages_s"], 4 if sys.platform == "linux" else None)
            self.assertEqual(snap["cpu_busy_pct"], 50)

    def test_replay_overcommit_witness_and_negative_control(self):
        self.assertEqual(a.forecast(HOST, mib=1024)["decision"], "fit")
        row = dict(mib=4096, cores=1, pool=None, ram_floor=4096, cpu_floor=1)
        self.assertEqual(a.forecast(HOST, [row], mib=1024, reserve_mib=0)["decision"], "wait")
        self.assertEqual(a.forecast(HOST, mib=1024, workers=5)["workers_fit"], 4)

    def test_historical_peaks_only_raise_estimates(self):
        with a.transaction() as db:
            for status, size in (("completed", 4500), ("failed", 9000)):
                row = dict(schema_version=1, status=status, workload="lean", peak_bytes=size << 20)
                db.execute("INSERT INTO receipts VALUES(?)", (json.dumps(row),))
        with patch.object(a, "sample", return_value=HOST):
            result = a.check(history_class="lean", mib=1024)
            self.assertEqual(result["estimate_mib"], 4500)
            self.assertEqual(result["decision"], "wait")
            self.assertEqual(a.check(history_class="lean", mib=5000)["estimate_mib"], 5000)
            self.assertEqual(a.check(history_class="other", mib=1024)["historical_samples"], 0)

    def test_validation(self):
        for opt in [dict(mib=-1), dict(cores=float("nan")), dict(workers=True),
                    dict(reserve_mib=-1), dict(cores=float("inf"))]:
            with self.assertRaises(ValueError):
                a.validate(**dict(OPTS, **opt))
        (self.root / "policy.json").write_text('{"extra_protect_names":false}')
        with self.assertRaises(ValueError):
            default_policy()

    def test_non_mutating_cli(self):
        for args in [["status","--json"], ["doctor","--json"], ["check","--mib","32","--json"]]:
            buf = io.StringIO()
            with patch.object(health, "sample", return_value=HOST), patch.object(
                    a, "sample", return_value=HOST), contextlib.redirect_stdout(buf):
                self.assertEqual(main(args), 0)
            self.assertIsInstance(json.loads(buf.getvalue()), dict)
        self.assertFalse(list(self.root.iterdir()))

    def test_queue_state_recovery(self):
        with a.transaction() as db:
            db.execute("INSERT INTO tickets VALUES(1,?,'wrong-birth',1,'running',64,1,64,0,0)", (os.getpid(),))
        with a.transaction() as db:
            self.assertEqual(a.live(db, True), [])
        with self.assertRaises(RuntimeError), a.transaction() as db:
            db.execute("INSERT INTO receipts VALUES('bad')")
            raise RuntimeError
        self.assertEqual(a.inspect_queue(True), [])
        a.db_path().write_bytes(b"corrupt")
        with self.assertRaises(sqlite3.DatabaseError):
            a.inspect_queue()

    def test_missing_command_and_timeout(self):
        with patch.object(a, "sample", return_value=HOST):
            for mib, exc in ((9000, False), (1024, True)):
                with self.subTest(mib=mib):
                    try:
                        code = a.queue([str(self.root/"no-such-command")], wait=0, priority="normal",
                                       label="test", **dict(OPTS, mib=mib))
                    except FileNotFoundError:
                        self.assertTrue(exc)
                    else:
                        self.assertFalse(exc)
                        self.assertEqual(code, 75)
                    self.assertFalse(a.inspect_queue())
        self.assertEqual([r["status"] for r in a.inspect_queue(True)], ["launch_failed", "timeout"])

    def test_mcp_lifecycle(self):
        requests = [("tools/list", {}), ("initialize", {"protocolVersion":"2025-03-26"}),
                    ("notifications/initialized", {}), ("tools/list", {}),
                    ("tools/call", {"name":"zen_check","arguments":{"mib":100}}),
                    ("tools/call", {"name":"zen_queue"})]
        lines = [json.dumps(dict(jsonrpc="2.0", method=k, params=v,
                                 **({} if i == 2 else {"id":i}))) for i,(k,v) in enumerate(requests)]
        out = io.StringIO()
        with patch("sys.stdin", io.StringIO("\n".join(lines))), contextlib.redirect_stdout(out), patch.object(
                a, "sample", return_value=HOST):
            mcp.main()
        answers = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertIn("error", answers[0])
        self.assertEqual(answers[1]["result"]["serverInfo"]["version"], __version__)
        self.assertEqual([x["name"] for x in answers[2]["result"]["tools"]], ["zen_status","zen_check"])
        self.assertIn("fit", answers[3]["result"]["content"][0]["text"])
        self.assertIn("error", answers[4])
        self.assertFalse(list(self.root.iterdir()))

    def test_live_sample(self):
        snap = health.sample()
        self.assertGreater(snap["total_mib"], 0)
        self.assertLessEqual(snap["usable_mib"], snap["total_mib"])
        self.assertIsNotNone(a.process(os.getpid()))

    def test_simultaneous_submitters(self):
        # Exercise SQLite and actual child identities without relying on host load.
        marker = self.root / "exclusive"
        payload = ("from pathlib import Path; import time; "
                   f"p=Path({str(marker)!r}); p.touch(exist_ok=False); time.sleep(.4); p.unlink()")
        code = """
import sys
from zen import admission as a
a.sample = lambda: %r
sys.exit(a.queue([sys.executable,'-c',%r],
                 wait=60,priority='normal',label='test', **%r))
""" % (HOST, payload, OPTS)
        jobs = [subprocess.Popen([sys.executable,"-c",code]) for _ in range(2)]
        try:
            self.assertEqual([j.wait(timeout=90) for j in jobs], [0,0])
        finally:
            for job in jobs:
                if job.poll() is None:
                    job.wait(timeout=90)
        rows = a.inspect_queue(True)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["status"] == "completed" and not r["enforced"] for r in rows))
        self.assertNotIn("time.sleep", str(rows))
        self.assertEqual(a.inspect_queue(), [])

