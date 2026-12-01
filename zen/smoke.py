"""Run a bounded workload in Docker with an optional isolated packet listener."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time
from uuid import uuid4

TEST_PROMPT = b"Reply with exactly ZEN_SMOKE_OK. Do not use tools or access files.\n"
SETUP_TIMEOUT = 15
MAX_PROMPT_BYTES = 16_384
CONTAINER_ID = re.compile(r"[a-f0-9]{64}")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--image", required=True, help="An already-present workload image with /bin/sh and sleep.")
    parser.add_argument("--listen", metavar="IMAGE", help="Use an already-present trusted Linux image with python3 to listen.")
    parser.add_argument("--timeout", type=int, default=60, help="Workload timeout in seconds (default: 60).")
    prompt = parser.add_mutually_exclusive_group()
    prompt.add_argument("--test-prompt", action="store_true", help="Send the built-in benign prompt on stdin.")
    prompt.add_argument("--prompt-file", type=Path, help="Send a local prompt file on stdin.")
    parser.add_argument("--network", default="none", help="Use none or a dedicated internal Docker bridge network.")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON.")
    parser.add_argument("command", nargs=argparse.REMAINDER)


def _docker(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, timeout=SETUP_TIMEOUT, **kwargs)


def _flags(name: str, network: str) -> list[str]:
    return [
        "--name", name, "--pull", "never", "--network", network,
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "128", "--memory", "512m", "--cpus", "1",
        "--log-driver", "none", "--no-healthcheck",
    ]


def _image_id(image: str) -> str:
    result = _docker("image", "inspect", "--format", "{{.Id}}", "--", image)
    image_id = result.stdout.decode(errors="replace").strip()
    if result.returncode or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError(f"local Docker image unavailable: {image!r}")
    result = _docker("image", "inspect", "--format", "{{json .Config.Volumes}}", image_id)
    if result.returncode or result.stdout.strip() not in {b"null", b"{}"}:
        raise ValueError("smoke images must declare no automatic volumes")
    return image_id


def _network_id(name: str) -> str:
    if name == "none":
        return name
    result = _docker("network", "inspect", "--format", "{{.Id}} {{.Internal}} {{.Driver}}", "--", name)
    fields = result.stdout.decode(errors="replace").split()
    if result.returncode or len(fields) != 3 or not CONTAINER_ID.fullmatch(fields[0]) or fields[1:] != ["true", "bridge"]:
        raise ValueError("use network none or a dedicated internal Docker bridge")
    return fields[0]


def _start_listener(name: str, workload_id: str, image: str) -> subprocess.Popen:
    code = Path(__file__).with_name("smoke_capture.py").read_text()
    return subprocess.Popen(
        ["docker", "run", *_flags(name, f"container:{workload_id}"),
         "--user", "0:0", "--cap-add", "NET_RAW", "--entrypoint", "python3", image, "-I", "-u", "-c", code],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )


def _wait_ready(listener: subprocess.Popen) -> None:
    with selectors.DefaultSelector() as poll:
        poll.register(listener.stdout, selectors.EVENT_READ)
        if not poll.select(SETUP_TIMEOUT) or listener.stdout.readline(6) != b"ready\n":
            raise RuntimeError("packet listener could not start in the workload network namespace")


def _remove(name: str) -> bool:
    try:
        result = _docker("rm", "-f", "--volumes", name)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 or b"No such container" in result.stderr


def run(args) -> dict:
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or not 1 <= args.timeout <= 3600:
        raise ValueError("supply a command and a timeout between 1 and 3600 seconds")
    prompt = TEST_PROMPT if args.test_prompt else None
    if args.prompt_file:
        with args.prompt_file.open("rb") as handle:
            prompt = handle.read(MAX_PROMPT_BYTES + 1)
        if len(prompt) > MAX_PROMPT_BYTES:
            raise ValueError("smoke prompt exceeds 16 KiB")
    image = _image_id(args.image)
    listen_image = _image_id(args.listen) if args.listen else None
    network = _network_id(args.network)
    name = f"zen-smoke-{uuid4().hex}"
    capture_name = f"{name}-capture"
    report = {
        "timeout_seconds": args.timeout, "network": args.network,
        "prompt_mode": "builtin" if args.test_prompt else "file" if args.prompt_file else "none",
        "capture": {"status": "startup-failed" if listen_image else "disabled"},
        "cleanup_failed": [],
    }
    listener = None
    started = time.monotonic()
    try:
        anchor = _docker(
            "run", "-d", *_flags(name, network),
            "--user", "65534:65534", "--ipc", "none",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--entrypoint", "/bin/sh", image,
            "-c", 'exec sleep "$1"', "zen-smoke", str(args.timeout + 2 * SETUP_TIMEOUT + 10),
        )
        workload_id = anchor.stdout.decode(errors="replace").strip()
        if anchor.returncode or not CONTAINER_ID.fullmatch(workload_id):
            raise RuntimeError("could not start the workload sandbox")
        if listen_image:
            listener = _start_listener(capture_name, workload_id, listen_image)
            _wait_ready(listener)
            report["capture"]["status"] = "incomplete"
        started = time.monotonic()
        try:
            code, matched = _run_workload(workload_id, command, prompt or b"", args.timeout, args.test_prompt)
            report["exit_code"] = code
            report["status"] = "completed" if code == 0 else "failed"
            if args.test_prompt:
                report["prompt_matched"] = matched
        except subprocess.TimeoutExpired:
            report["status"] = "timed-out"
            report["exit_code"] = None
            # Killing the attached CLI alone does not stop a Docker exec process.
            _docker("kill", workload_id)
        finally:
            report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        if listen_image:
            _finish_capture(capture_name, listener, report)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        report.setdefault("status", "setup-failed")
        report["error"] = exc.strerror if isinstance(exc, OSError) else str(exc)
    finally:
        report.setdefault("elapsed_seconds", round(time.monotonic() - started, 3))
        if listener is not None:
            if not _remove(capture_name):
                report["cleanup_failed"].append(capture_name)
            if listener.poll() is None:
                listener.kill()
            listener.communicate()
        if not _remove(name):
            report["cleanup_failed"].append(name)
    return report


def _run_workload(workload_id: str, command: list[str], prompt: bytes, timeout: int, check_reply: bool):
    argv = ["docker", "exec", "-i", workload_id, *command]
    if not check_reply:
        result = subprocess.run(argv, input=prompt, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=timeout)
        return result.returncode, None
    deadline = time.monotonic() + timeout
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            # The built-in prompt fits in one pipe write. Discard output after the
            # retained prefix so even a noisy workload has bounded memory use.
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            reply = bytearray()
            overflowed = False
            with selectors.DefaultSelector() as poll:
                poll.register(proc.stdout, selectors.EVENT_READ)
                while poll.select(max(0, deadline - time.monotonic())):
                    if time.monotonic() >= deadline:
                        break
                    chunk = os.read(proc.stdout.fileno(), 4096)
                    if not chunk:
                        code = proc.wait(timeout=max(0, deadline - time.monotonic()))
                        return code, not overflowed and reply.strip() == b"ZEN_SMOKE_OK"
                    remaining = 4096 - len(reply)
                    reply.extend(chunk[:remaining])
                    overflowed |= len(chunk) > remaining
            raise subprocess.TimeoutExpired(argv, timeout)
        finally:
            if proc.poll() is None:
                proc.kill()


def _finish_capture(name: str, listener: subprocess.Popen, report: dict) -> None:
    try:
        if _docker("kill", "--signal", "TERM", name).returncode:
            return
        data, _ = listener.communicate(timeout=3)
        if listener.returncode == 0:
            report["capture"] = {"status": "observed", **json.loads(data)}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return


def run_cli(args) -> int:
    try:
        report = run(args)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"zen smoke: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"Smoke test {report['status']} in {report['elapsed_seconds']}s on network {report['network']!r}")
        if "prompt_matched" in report:
            print(f"  Prompt matched: {report['prompt_matched']}")
        if "error" in report:
            print(f"  {report['error']}")
        print(f"  Packet capture: {report['capture']['status']}")
        for target in report["capture"].get("destinations", []):
            print(f"  {target['ip']} port={target['port']} protocol={target['protocol']} packets={target['packets']}")
        if report["cleanup_failed"]:
            print(f"  Cleanup failed: {', '.join(report['cleanup_failed'])}")
    if report["cleanup_failed"] or report["capture"]["status"] in {"startup-failed", "incomplete"}:
        return 1
    if report["status"] == "timed-out":
        return 124
    if report["status"] != "completed" or report.get("prompt_matched") is False:
        return 1
    return 0
