"""Pure adapter tests. Neither executable nor a TaskRail account is required."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from examples import taskrail_zen as link


def grant(**changes):
    now = int(time.time())
    return dict(dict(schema_version=1, task="task-1", run="test1", issued=now, expires=now+60,
                     workers=6, mib=256, cores=.5, pool_mib=1024, economic_slots=5,
                     remaining_tokens=900, worker_tokens=200, remaining_micro_usd=300,
                     worker_micro_usd=100), **changes)


def task(cap=1000):
    return 0, dict(id="task-1", state="draft", budget=dict(max_tokens=cap))


def host(fit=4):
    return (75 if fit < 6 else 0), dict(schema_version=1, advisory=True, estimate_mib=256,
                                       workers_fit=fit, requested=6, decision="wait" if fit < 6 else "fit")


class Bridge(unittest.TestCase):
    def test_companion_requires_explicit_absolute_path_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            candidate = directory / ("zen.exe" if os.name == "nt" else "zen")
            candidate.touch(mode=0o700)
            old = os.getcwd()
            try:
                os.chdir(directory)
                with patch.dict(os.environ, PATH=os.pathsep.join([".", "", "bin"])):
                    with self.assertRaises(link.Unavailable):
                        link.tool("zen")
                with patch.dict(os.environ, PATH=str(directory)):
                    self.assertEqual(Path(link.tool("zen")), candidate)
            finally:
                os.chdir(old)

    def test_minimum_and_explicit_zero_cost(self):
        for data, fit, expected in [
            (grant(), 4, 3), (grant(), 2, 2), (grant(remaining_tokens=199), 5, 0),
            (grant(remaining_micro_usd=0), 5, 0), (grant(economic_slots=1), 4, 1),
            (grant(worker_tokens=0, worker_micro_usd=0, economic_slots=6), 6, 6),
        ]:
            with patch.object(link, "query", side_effect=[task(), host(fit)]):
                result = link.plan(data)
                self.assertEqual(result["workers_fit"], expected)
                self.assertEqual(result["decision"], "fit" if expected == 6 else "defer")

    def test_inconsistent_forecasts_and_stale_grants(self):
        for data, response in [
            (grant(), (0, host(2)[1])), (grant(), host(7)), (grant(), host(True)),
            (grant(), (75, dict(host()[1], schema_version=2))),
            (grant(), (75, dict(host()[1], advisory=False))),
            (grant(schema_version=True), host()), (grant(expires=1), host()),
            (grant(remaining_tokens=2000), host()), (grant(worker_micro_usd=-1), host()),
            (grant(worker_tokens=True), host()),
        ]:
            with patch.object(link, "query", side_effect=[task(), response]):
                with self.assertRaises(ValueError):
                    link.plan(data)

    def test_missing_tools_timeout_invalid_json_and_revocation_do_not_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "call") as launch:
            path = Path(tmp)/"grant.json"
            g = grant(workers=1)
            path.write_text(json.dumps(g))
            with redirect_stdout(io.StringIO()):
                for error in [FileNotFoundError(), subprocess.TimeoutExpired("zen", 8),
                              json.JSONDecodeError("bad", "", 0), KeyError("missing")]:
                    with patch.object(link, "query", side_effect=error):
                        self.assertEqual(link.main(["run", str(path), "--", "never"]), 75)
                for replacement, cap in [(dict(g, economic_slots=0), 1000), (g, 100)]:
                    path.write_text(json.dumps(replacement))
                    with patch.object(link, "query", return_value=task(cap)):
                        self.assertEqual(link.main(["_recheck", str(path), link.fingerprint(g), "never"]), 75)
            launch.assert_not_called()

    def test_receipt_is_exact_and_unknown_does_not_mean_zero(self):
        z = dict(schema_version=1, workload="abc", status="completed", exit_code=0,
                 tree_peak_bytes=600, cpu_s=.05, wait_s=.4, elapsed_s=4)
        usage = dict(schema=1, run="abc", kind="usage", tokens={"in": 3, "cr": 2, "cw": 1, "out": 5},
                     usd_metered=0.0, q=dict(tokens="observed", usd_metered="calculated"))
        with patch.object(link, "query", return_value=(0, [z])):
            self.assertIsNone(link.receipt("abc")["processed_tokens"])
            result = link.receipt("abc", usage)
            self.assertEqual((result["processed_tokens"], result["tree_peak_bytes"]), (11, 600))
            self.assertEqual(result["cost_basis"], "calculated")
            self.assertIsNone(link.receipt("abc", dict(usage, q={}))["usd_metered"])
            with self.assertRaises(ValueError):
                link.receipt("abc", dict(usage, run="xyz"))
        for rows in ([], [z, z]):
            with patch.object(link, "query", return_value=(0, rows)), self.assertRaises(ValueError):
                link.receipt("abc")
