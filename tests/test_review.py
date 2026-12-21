"""Regression fixtures from the independent RC review. No real cleanup."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from zen import admission, cli, docker, policy, runner
from zen.actions import execute_action
from zen.config import Policy
from zen.models import DockerContainer, MemoryInfo


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for cm in [patch.dict(os.environ, ZEN_STATE_DIR=tmp.name, ZEN_CONFIG_DIR=tmp.name),
                   redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO())]:
            cm.__enter__()
            self.addCleanup(cm.__exit__, None, None, None)

    def test_reject_corrupt_ticket_and_ambiguous_handoff(self):
        with admission.transaction() as db:
            db.execute("INSERT INTO tickets VALUES(1,?,'stale',1,'starting',64,1,64,0,0)", (os.getpid(),))
            with self.assertRaisesRegex(ValueError, "interrupted launch"):
                admission.live(db, True)
            for key, value in [("mib", -4096), ("state", "typo"), ("ram_floor", -5),
                               ("cpu_floor", -1), ("cores", 0), ("pool", 1)]:
                db.execute("SAVEPOINT negative")
                db.execute(f"UPDATE tickets SET {key}=?", (value,))
                with self.assertRaises(ValueError):
                    admission.live(db)
                db.execute("ROLLBACK TO negative")
        with self.assertRaisesRegex(ValueError, "exceeds"):
            admission.queue(["invalid"], wait=0, priority="low", label="test", mib=65, pool_mib=64)

    def test_cancelled_wait_releases_and_records(self):
        with patch.object(admission, "sample", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                admission.queue(["unused"], wait=1, priority="normal", label="test",
                                mib=64, cores=1, reserve_mib=4096, reserve_cores=1)
        self.assertEqual(admission.inspect_queue(), [])
        self.assertEqual(admission.inspect_queue(True)[0]["status"], "cancelled")

    def test_waiting_order_and_recovery(self):
        pid = os.getpid()
        birth = admission.process(pid)["identity"]
        with admission.transaction() as db:
            for i, rank in enumerate([20, 11, 11]):
                db.execute("INSERT INTO tickets VALUES(?,?,?,?,'waiting',64,1,64,0,0)",
                           (i+1,pid,birth,rank))
            host = dict(usable_mib=10000, cores=8, cpu_busy_pct=0, swap_pages_s=0)
            opts = dict(mib=64, pool_mib=64)
            self.assertIsNone(admission.acquire(db,1,host,opts))
            self.assertTrue(admission.acquire(db,2,host,opts))
            self.assertIsNone(admission.acquire(db,3,host,opts))
            db.execute("UPDATE tickets SET state='running',birth='stale' WHERE id=2")
            self.assertTrue(admission.acquire(db,3,host,opts))

    def test_docker_plan_and_execute_share_gate(self):
        d = DockerContainer("a"*64, "test", "private", "Up", {docker.MANAGED_LABEL:"true",docker.EXPIRES_LABEL:"1"})
        self.assertEqual(policy.plan_actions({}, [d], Policy())[0].kind, "review")
        _, d.labels = docker.build_docker_run_command("private", [], ttl_seconds=1, now=1)
        action = policy.plan_actions({}, [d], Policy())[0]
        self.assertEqual(cli.explain_action(action, True)["status"], "executable")
        with patch("zen.scanner.scan_docker", return_value=[]), patch("zen.actions.run_cmd") as run:
            self.assertIn("blocked", execute_action(action, allow_docker=True))
            run.assert_not_called()
        with patch("zen.scanner.scan_docker", return_value=[d]), patch(
                "zen.actions.run_cmd", return_value=Mock(returncode=0)) as run:
            self.assertIn("stopped", execute_action(action, allow_docker=True))
            run.assert_called_once_with(["docker", "stop", d.container_id], timeout=30)

    def test_swap_rejects_ambiguous_and_detects_partial_restore(self):
        with patch.object(cli,"run_cmd",return_value=Mock(returncode=0)) as run, patch.object(
                cli,"read_memory",return_value=MemoryInfo(16000000,8000000,100000,0)), patch.object(
                cli.health,"sample",return_value=dict(usable_mib=7500, swap_pages_s=0, cpu_busy_pct=10)), patch.object(
                cli,"swap_devices",side_effect=[{"/dev/zram0"},{"/dev/x"},set()]):
            self.assertEqual(cli.cmd_swap_refresh(True, 2, True), 2)
            self.assertEqual(cli.cmd_swap_refresh(True, 2, False), 75)
            run.assert_not_called()
            self.assertEqual(cli.cmd_swap_refresh(True, 2, False), 1)
            self.assertEqual(run.call_count, 2)

    def test_failed_intervention_propagates(self):
        with patch.object(cli,"reap_expired_leases", return_value=["blocked changed membership"]):
            self.assertEqual(cli.cmd_reap(Policy(), 1, True, False), 1)
        with patch.object(cli,"build_clean_audit"), patch.object(cli,"print_clean_audit",return_value=1):
            self.assertEqual(cli.cmd_clean(Policy(),"normal",True,False,False,False,False), 1)

    def test_budget_intent(self):
        with patch.object(runner.shutil, "which", return_value="systemd-run"), patch.dict(
                os.environ, ZEN_DISABLE_SYSTEMD="0"):
            spec = runner.build_run_spec(["echo"],{"mem":"2g"})
        self.assertTrue(spec.runtime["limits_requested"])
        self.assertFalse(spec.runtime["budgets_enforced"])

    def test_corrupted_receipt(self):
        with admission.transaction() as db:
            db.execute("INSERT INTO receipts VALUES('bad')")
        self.assertEqual(admission.inspect_queue(True), [])

    def test_large_inventory_preserves_protection(self):
        from zen.models import ProcessInfo
        rows = {p: ProcessInfo(p,0,p,p,"lean","S",1000,0,0,"lean",tags={"protect","ephemeral"})
                for p in range(2,10002)}
        self.assertEqual(policy.plan_actions(rows,[],Policy()), [])

