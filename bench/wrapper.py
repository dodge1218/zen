"""Supplementary Windows wrapper measurements, no child payload accounting."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zen.windows import process

with tempfile.TemporaryDirectory() as folder:
    for i in range(5):
        for mode in ("status", "queue"):
            args = (["status", "--json"] if mode == "status" else
                    ["queue", "--mib", "32", "--cores", "0.05", "--wait", "10", "--",
                     sys.executable, "-c", "import time; time.sleep(.3)"])
            start = time.perf_counter()
            proc = subprocess.Popen([sys.executable, "-m", "zen", *args], cwd=ROOT,
                                    stdout=subprocess.DEVNULL, env=dict(os.environ, ZEN_STATE_DIR=folder))
            code = proc.wait(timeout=20)
            result = process(proc.pid, proc._handle)
            print(json.dumps(dict(mode=mode, exit=code, elapsed=time.perf_counter()-start,
                                  cpu_s=result["cpu_s"], peak_bytes=result["peak_bytes"])))
