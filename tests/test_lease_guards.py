"""Linux lease policy replay. All identities, file descriptors and signals are simulated."""
from dataclasses import replace
import json
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zen.actions import execute_action
from zen.config import Policy
from zen.models import Lease, ProcessInfo
from zen.policy import plan_actions
from zen.util import parse_ttl


class LeaseGuards(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.start(patch.dict(os.environ, ZEN_STATE_DIR=tmp.name))
        self.path = Path(tmp.name, "leases.json")
        self.start(patch("zen.policy.boot_id", return_value="boot"))
        self.elapsed = self.start(patch("zen.policy.boot_time", return_value=11))
        self.start(patch("os.getuid", return_value=502, create=True))
        self.open = self.start(patch("os.pidfd_open", return_value=77, create=True))
        self.send = self.start(patch("signal.pidfd_send_signal", create=True))
        self.proc = ProcessInfo(9, 1, 9, 9, "fake", "S", 0, 0, 0, "fake", uid=502, start_time_ticks=10)
        self.identity = dict(pid=9, pgid=9, sid=9, uid=502, boot_id="boot", start_time_ticks=10)
        self.lease = Lease("test", "run", ["fake"], 9, 9, 1, 1, ".",
                           allow_kill=True, identity=self.identity, started_boot=10)
        self.procs = {9: self.proc, 10: replace(self.proc, pid=10, tags={"protect"})}

    def start(self, context):
        value = context.start()
        self.addCleanup(context.stop)
        return value

    def plan(self, **fields):
        lease = replace(self.lease, **fields)
        self.path.write_text(json.dumps([vars(lease)]))
        return plan_actions(self.procs, [], Policy())

    def test_wall_clock_does_not_expire_new_leases(self):
        self.elapsed.return_value = 10
        self.assertEqual(self.plan(), [])

    def test_unsafe_or_unverified_review_only(self):
        for fields in [dict(pgid=1), dict(started_boot=None), dict(session_owned=True),
                       dict(identity=dict(self.identity, boot_id="old")),
                       dict(identity=dict(self.identity, start_time_ticks=11))]:
            with self.subTest(fields=fields):
                self.assertEqual(self.plan(**fields)[0].kind, "review")

    def test_no_state_repair_on_inspection(self):
        self.assertEqual(self.plan(allow_kill="false"), [])
        self.path.write_bytes(b"[")
        self.assertEqual(plan_actions({}, [], Policy()), [])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), b"[")

    def test_adoption_only_signals_pinned_pid(self):
        action = self.plan()[0]
        self.start(patch("zen.actions.default_policy", return_value=Policy()))
        self.start(patch("zen.actions.scan_processes", return_value=self.procs))
        self.start(patch("zen.actions.log_event"))
        self.start(patch("zen.util.process_identity", return_value=self.identity))
        poll = self.start(patch("select.poll", create=True))
        poll.return_value.poll.return_value = [(77, 1)]
        with patch("select.POLLIN", 1, create=True), patch("zen.actions.os.close"):
            self.assertIn("stopped", execute_action(action))
        self.open.assert_called_once_with(9)
        self.send.assert_called_once_with(77, signal.SIGTERM)
        self.proc.tags.add("protect")
        self.assertIn("blocked", execute_action(action))
        self.send.assert_called_once()

    def test_ttl(self):
        self.assertEqual(parse_ttl("1.5m"), 90)
        for bad in ["-1", "0s", "1w", "nan", ""]:
            with self.assertRaises(ValueError):
                parse_ttl(bad)
