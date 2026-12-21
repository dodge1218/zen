from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

if sys.platform != "linux":
    raise unittest.SkipTest("legacy Linux integration")

from zen.runtime_audit import normalize


class RuntimeAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {
            **os.environ,
            "ZEN_STATE_DIR": str(self.root / "state"),
            "ZEN_CONFIG_DIR": str(self.root / "config"),
        }
        self.env.pop("ZEN_RUNTIME_SESSION_ID", None)

    def zen(self, *args: str, input: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "zen.cli", *args],
            env=self.env, input=input, capture_output=True, text=True, timeout=60,
        )

    def test_report_correlates_denials_and_reports_input_quality(self) -> None:
        call = {
            "source": "gateway", "session_id": "run-1", "call_id": "call-1",
            "category": "mcp", "action": "call", "outcome": "blocked",
            "policy": "read-only", "target": "workspace.write",
        }
        self.assertEqual(self.zen("runtime-audit", "record", input=json.dumps(call)).returncode, 0)
        other = self.root / "proxy.jsonl"
        network = dict(call, source="proxy", category="network", action="connect",
                       target="EXAMPLE.org.", port=443, ts=1)
        other.write_text(json.dumps(network) + "\n" + "?" * 9000 + "\n" + "{}\n")
        result = self.zen("runtime-audit", "show", "--blocked", "--call", "call-1",
                          "--input", str(other), "--input", str(other), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["sessions"], 1)
        self.assertEqual(report["by_category"], {"mcp": 1, "network": 1})
        self.assertEqual(report["events"][1]["target"], "example.org")
        self.assertEqual(report["inputs"][1]["invalid"], 2)
        self.assertEqual(report["inputs"][2]["status"], "duplicate")
        journal = Path(self.env["ZEN_STATE_DIR"]) / "runtime-audit.jsonl"
        self.assertEqual(stat.S_IMODE(journal.stat().st_mode), 0o600)

    def test_metadata_validation_rejects_sensitive_fields_and_ambiguous_denials(self) -> None:
        event = {"source": "agent", "session_id": "run-1", "ts": 1,
                 "category": "secret", "action": "rotate", "outcome": "observed"}
        for extra in (
            {"secret_value": "example"}, {"target": "example"}, {"outcome": "blocked"},
            {"category": "network", "action": "connect", "target": "https://example.net/private"},
            {"source": "agent\nforged"},
        ):
            with self.subTest(fields=extra), self.assertRaises(ValueError):
                normalize({**event, **extra})

    def test_show_is_read_only_and_marks_missing_external_feed(self) -> None:
        result = self.zen("runtime-audit", "show", "--input", str(self.root / "absent"), "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual([item["status"] for item in json.loads(result.stdout)["inputs"]],
                         ["missing", "unreadable"])
        self.assertFalse(Path(self.env["ZEN_STATE_DIR"]).exists())

    def test_run_supplies_session_id_and_preserves_child_exit_status(self) -> None:
        child = (
            "import subprocess, sys; "
            "p = subprocess.run([sys.executable, '-m', 'zen.cli', 'runtime-audit', 'record'], "
            "input=b'{\"source\":\"agent\",\"category\":\"skill\",\"action\":\"load\","
            "\"outcome\":\"observed\",\"target\":\"review\"}', check=True); "
            "sys.exit(3)"
        )
        result = self.zen("run", "--runtime-audit", "--force", "--", sys.executable, "-c", child)
        self.assertEqual(result.returncode, 3, result.stderr)
        report = json.loads(self.zen("runtime-audit", "show", "--json").stdout)
        self.assertEqual(report["sessions"], 1)
        self.assertEqual(report["by_category"], {"session": 3, "skill": 1})
        self.assertEqual(report["events"][0]["exit_code"], 3)
        self.assertTrue(any("resource_id" in event for event in report["events"]))
