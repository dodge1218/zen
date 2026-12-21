from __future__ import annotations

import argparse
import struct
import subprocess
import sys
import unittest

if sys.platform != "linux":
    raise unittest.SkipTest("legacy Linux integration")
from unittest.mock import Mock, patch

from zen import smoke
from zen.smoke_capture import destination


class SmokeTests(unittest.TestCase):
    def test_packet_parser_uses_destination_headers(self) -> None:
        packet = bytearray(64)
        packet[0] = 0x45
        packet[9] = 17
        packet[16:20] = bytes([127, 0, 0, 1])
        struct.pack_into("!H", packet, 22, 5353)
        self.assertEqual(destination(bytes(packet)), ("127.0.0.1", 17, 5353))
        struct.pack_into("!H", packet, 6, 1)
        self.assertEqual(destination(bytes(packet)), ("127.0.0.1", 17, None))
        self.assertIsNone(destination(packet[:10]))
        packet[0] = 0x60
        packet[6] = 6
        packet[39] = 1
        struct.pack_into("!H", packet, 42, 443)
        self.assertEqual(destination(bytes(packet)), ("::1", 6, 443))

    def test_workload_and_listener_are_scoped_and_timeout_cleans_both(self) -> None:
        order = []
        listener = Mock()
        args = argparse.Namespace(command=["--", "agent"], timeout=60, image="agent:local",
                                  listen="python:test", network="none", prompt_file=None, test_prompt=True)
        container_id = "b" * 64

        def docker(*argv):
            order.append(argv[0])
            if argv[0] == "run":
                self.assertIn("--no-healthcheck", argv)
                self.assertIn("--read-only", argv)
                self.assertNotIn("--mount", argv)
                self.assertEqual(argv[argv.index("--network") + 1], "none")
            return subprocess.CompletedProcess(argv, 0, (container_id + "\n").encode(), b"")

        def workload(cid, command, prompt, timeout, check_reply):
            order.append("workload")
            self.assertEqual((cid, command, prompt, timeout, check_reply),
                             (container_id, ["agent"], smoke.TEST_PROMPT, 60, True))
            raise subprocess.TimeoutExpired("agent", 60)

        with (
            patch.object(smoke, "_image_id", return_value="sha256:" + "a" * 64),
            patch.object(smoke, "_docker", side_effect=docker),
            patch.object(smoke, "_start_listener", return_value=listener),
            patch.object(smoke, "_wait_ready", side_effect=lambda _: order.append("ready")),
            patch.object(smoke, "_run_workload", side_effect=workload),
            patch.object(smoke, "_finish_capture", side_effect=lambda *_: order.append("capture")),
            patch.object(smoke, "_remove", side_effect=lambda name: order.append("remove-capture" if name.endswith("-capture") else "remove") or True),
        ):
            report = smoke.run(args)
        self.assertEqual(order, ["run", "ready", "workload", "kill", "capture", "remove-capture", "remove"])
        self.assertEqual(report["status"], "timed-out")
        self.assertEqual(report["cleanup_failed"], [])

    def test_builtin_prompt_match_is_bounded(self) -> None:
        popen = subprocess.Popen

        def launch(script):
            return lambda _argv, **kwargs: popen([sys.executable, "-c", script], **kwargs)

        for script, expected in (
            ("import sys; sys.stdin.buffer.read(); print('ZEN_SMOKE_OK')", True),
            ("print('ZEN_SMOKE_OK' + ' ' * 100000)", False),
        ):
            with self.subTest(expected=expected), patch.object(smoke.subprocess, "Popen", side_effect=launch(script)):
                code, matched = smoke._run_workload("container", ["agent"], smoke.TEST_PROMPT, 5, True)
                self.assertEqual((code, matched), (0, expected))

    def test_rejects_noninternal_network(self) -> None:
        with patch.object(smoke, "_docker", return_value=Mock(returncode=0, stdout=b"a" * 64 + b" false bridge")):
            with self.assertRaisesRegex(ValueError, "dedicated internal"):
                smoke._network_id("bridge")


if __name__ == "__main__":
    unittest.main()
