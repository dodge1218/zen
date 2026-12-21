"""Local audit trail for runtime metadata reported by Zen and its integrations."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import heapq
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from uuid import UUID

from .config import state_dir

ACTIONS = {
    "session": {"start", "end"},
    "tool": {"call"},
    "network": {"connect", "resolve", "request"},
    "secret": {"read", "inject", "create", "rotate", "revoke", "delete"},
    "skill": {"load", "invoke", "install", "remove"},
    "mcp": {"discover", "connect", "call", "read"},
    "package": {"resolve", "install", "update", "remove", "load"},
    "file": {"read", "write", "delete", "execute"},
    "process": {"start", "end"},
    "approval": {"request", "grant", "deny"},
    "policy": {"check", "change"},
}
OUTCOMES = ("attempted", "observed", "allowed", "blocked", "failed")
SESSION_ENV = "ZEN_RUNTIME_SESSION_ID"
MAX_LINE = 8192
IDENTIFIER = re.compile(r"[A-Za-z0-9_@][A-Za-z0-9_.@:/-]{0,127}", re.ASCII)
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", re.ASCII)
FIELDS = {
    "schema_version", "ts", "source", "session_id", "call_id", "category",
    "action", "outcome", "target", "resource_id", "port", "policy", "exit_code",
}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="audit_cmd", required=True)
    commands.add_parser("record", help="Append one metadata event from JSON on stdin.")
    show = commands.add_parser("show", help="Review retained runtime events and their coverage.")
    show.add_argument("--input", action="append", type=Path, default=[], help="Also read a producer JSONL file.")
    show.add_argument("--category", choices=ACTIONS)
    show.add_argument("--outcome", choices=OUTCOMES)
    show.add_argument("--source")
    show.add_argument("--session")
    show.add_argument("--call")
    show.add_argument("--blocked", action="store_const", const="blocked", dest="outcome")
    show.add_argument("--limit", type=int, default=50, help="Maximum displayed events. Use 0 for counts only.")
    show.add_argument("--json", action="store_true")


def normalize(event: object) -> dict:
    if not isinstance(event, dict) or event.keys() - FIELDS:
        raise ValueError("expected a runtime event object with supported metadata fields")
    version = event.get("schema_version", 1)
    if type(version) is not int or version != 1:
        raise ValueError("schema_version must be 1")

    category = event.get("category")
    action = event.get("action")
    outcome = event.get("outcome")
    if not isinstance(category, str) or category not in ACTIONS:
        raise ValueError("unknown event category")
    if not isinstance(action, str) or action not in ACTIONS[category]:
        raise ValueError("unknown action for this category")
    if outcome not in OUTCOMES:
        raise ValueError("unknown outcome")
    ts = event.get("ts")
    if type(ts) not in {int, float} or not 0 <= ts < 253402300800:
        raise ValueError("ts must be a valid Unix timestamp in seconds")
    if outcome == "blocked" and "policy" not in event:
        raise ValueError("blocked events require a policy identifier")

    for field in ("source", "session_id", "call_id", "policy"):
        if field in {"source", "session_id"} or field in event:
            _identifier(event.get(field), field)

    result = {**event, "schema_version": 1}
    if "target" in event:
        if category in {"secret", "file"}:
            raise ValueError("use an opaque resource_id for secret and file events")
        target = event["target"]
        if category == "network":
            result["target"] = _network_host(target)
        else:
            _identifier(target, "target")
    if "resource_id" in event:
        reference = event["resource_id"]
        if not isinstance(reference, str) or not re.fullmatch(r"[0-9a-fA-F-]{32,36}", reference):
            raise ValueError("resource_id must be an opaque UUID")
        result["resource_id"] = str(UUID(reference))
    if "port" in event:
        port = event["port"]
        if category != "network" or "target" not in event or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("port requires a network target and must be between 1 and 65535")
    if "exit_code" in event:
        code = event["exit_code"]
        if (category, action) != ("session", "end") or type(code) is not int or not -255 <= code <= 255:
            raise ValueError("exit_code is only supported on session end events")
    return result


def _identifier(value: object, field: str) -> None:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value) or "://" in value:
        raise ValueError(f"{field} must be a short metadata identifier")


def _network_host(value: object) -> str:
    if not isinstance(value, str) or len(value) > 253 or "%" in value:
        raise ValueError("network target must be a hostname or IP address")
    try:
        return str(ip_address(value))
    except ValueError:
        host = value.removesuffix(".").lower()
        if not all(HOST_LABEL.fullmatch(label) for label in host.split(".")):
            raise ValueError("network target must be a hostname or IP address") from None
        return host


def runtime_path(create: bool = True) -> Path:
    return state_dir(create=create) / "runtime-audit.jsonl"


@contextmanager
def _journal(path: Path, write: bool = False):
    import fcntl
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT if write else os.O_RDONLY
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "ab" if write else "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError("runtime journal must be a private regular file owned by the current user")
        fcntl.flock(handle, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        yield handle


def record(event: object) -> None:
    if not isinstance(event, dict):
        raise ValueError("expected a runtime event object")
    normalized = normalize({"ts": time.time(), **event})
    payload = json.dumps(normalized, sort_keys=True, allow_nan=False).encode() + b"\n"
    with _journal(runtime_path(), write=True) as handle:
        handle.write(payload)


def record_launch(session_id: str | None, action: str, outcome: str, **fields) -> None:
    if session_id is None:
        return
    try:
        record({
            "category": "session", "source": "zen", "session_id": session_id,
            "action": action, "outcome": outcome, **fields,
        })
    except OSError as exc:
        print(f"warning: could not write runtime audit event: {exc}", file=sys.stderr)


def _lines(handle):
    while line := handle.readline(MAX_LINE + 1):
        if len(line) <= MAX_LINE:
            yield line
            continue
        while line and not line.endswith(b"\n"):
            line = handle.readline(MAX_LINE + 1)
        yield None


def _read_input(handle, coverage: dict):
    for line in _lines(handle):
        try:
            if line is None:
                raise ValueError("oversized line")
            event = json.loads(line)
            if not isinstance(event, dict) or "ts" not in event:
                raise ValueError("historical events require ts")
            event = normalize(event)
        except (ValueError, RecursionError):
            coverage["invalid"] += 1
            continue
        coverage["accepted"] += 1
        yield event


@contextmanager
def _producer_file(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise OSError("expected a regular JSONL file")
        yield handle


def build_report(args) -> dict:
    inputs = []
    sources = Counter()
    categories = Counter()
    outcomes = Counter()
    sessions = set()
    filters = {
        "category": args.category, "outcome": args.outcome, "source": args.source,
        "session_id": args.session, "call_id": args.call,
    }
    filters = {key: value for key, value in filters.items() if value is not None}
    local = runtime_path(create=False)

    def matched_events():
        seen_files = set()
        for path, opener in [(local, _journal), *((path, _producer_file) for path in args.input)]:
            coverage = {"input": str(path), "status": "read", "accepted": 0, "invalid": 0}
            inputs.append(coverage)
            try:
                with opener(path) as handle:
                    info = os.fstat(handle.fileno())
                    identity = (info.st_dev, info.st_ino)
                    if identity in seen_files:
                        coverage["status"] = "duplicate"
                        continue
                    seen_files.add(identity)
                    for event in _read_input(handle, coverage):
                        sources[event["source"]] += 1
                        if any(event.get(field) != value for field, value in filters.items()):
                            continue
                        categories[event["category"]] += 1
                        outcomes[event["outcome"]] += 1
                        sessions.add(event["session_id"])
                        yield event
            except FileNotFoundError:
                coverage["status"] = "missing" if opener is _journal else "unreadable"
            except OSError:
                coverage["status"] = "unreadable"

    matches = matched_events()
    if args.limit:
        events = heapq.nlargest(args.limit, matches, key=lambda event: event["ts"])
    else:
        for _ in matches:
            pass
        events = []
    return {
        "schema_version": 1,
        "inputs": inputs,
        "sources": dict(sources),
        "filters": filters,
        "matched": categories.total(),
        "sessions": len(sessions),
        "by_category": dict(categories),
        "by_outcome": dict(outcomes),
        "events": events,
    }


def run_cli(args) -> int:
    if args.audit_cmd == "record":
        try:
            payload = sys.stdin.buffer.read(MAX_LINE + 1)
            if len(payload) > MAX_LINE:
                raise ValueError("event exceeds the 8 KiB input limit")
            event = json.loads(payload)
            if not isinstance(event, dict):
                raise ValueError("expected one event object")
            if SESSION_ENV in os.environ:
                event.setdefault("session_id", os.environ[SESSION_ENV])
            record(event)
        except (ValueError, OSError, RecursionError) as exc:
            print(f"zen runtime-audit: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.limit < 0:
        print("zen runtime-audit: --limit must be nonnegative", file=sys.stderr)
        return 2
    report = build_report(args)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        _print_report(report)
    return int(any(item["status"] == "unreadable" for item in report["inputs"]))


def _print_report(report: dict) -> None:
    print(f"Runtime audit: {report['matched']} matching events across {report['sessions']} sessions")
    print("  Coverage: Zen launch events and metadata reported by integrations.")
    for item in report["inputs"]:
        print(f"  {ascii(item['input'])}: {item['status']}, {item['accepted']} accepted, {item['invalid']} invalid")
    for field in ("sources", "by_category", "by_outcome"):
        if report[field]:
            counts = ", ".join(f"{key}={count}" for key, count in sorted(report[field].items()))
            print(f"  {field.replace('_', ' ')}: {counts}")
    for event in report["events"]:
        timestamp = datetime.fromtimestamp(event["ts"], tz=timezone.utc).isoformat(timespec="seconds")
        detail = " ".join(
            f"{key}={event[key]}"
            for key in ("session_id", "call_id", "target", "port", "resource_id", "policy", "exit_code")
            if key in event
        )
        print(f"  {timestamp} {event['source']} {event['category']}/{event['action']} {event['outcome']} {detail}")
    hidden = report["matched"] - len(report["events"])
    if hidden:
        print(f"  {hidden} matching events omitted by --limit.")
