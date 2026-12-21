import contextlib
import io
import json
from pathlib import Path
import unittest

from run import replay


class Evidence(unittest.TestCase):
    def test_invalid_timings(self):
        rows = json.loads(Path(__file__).with_name("windows.json").read_text())
        with contextlib.redirect_stdout(io.StringIO()):
            replay(rows)
            for replacement in [dict(seconds=.001, intervals=[[1,1]]*3, payload_peak_mib=0),
                                dict(seconds=.001), dict(hold_s=5), dict(block=3),
                                dict(payload_peak_mib=0), dict(wait_s=[])]:
                changed = rows.copy()
                changed[2] = dict(changed[2], **replacement)
                with self.assertRaises(ValueError):
                    replay(changed)

