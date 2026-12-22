"""Optional, read-only newline JSON-RPC interface for local agents."""
import json
import sqlite3
import sys

from . import __version__, admission, diagnostics, health

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
FIELDS = {
    "mib": {"type": "integer", "minimum": 1, "description": "Peak MiB per worker"},
    "cores": {"type": "number", "minimum": 0.01},
    "workers": {"type": "integer", "minimum": 1},
    "reserve_mib": {"type": "integer", "minimum": 0},
    "reserve_cores": {"type": "number", "minimum": 0},
    "pool_mib": {"type": "integer", "minimum": 1},
}
TOOLS = [
    dict(name=name, description=description, annotations={"readOnlyHint": True},
         inputSchema=dict(type="object", properties=fields, additionalProperties=False,
                          required=["mib"] if "mib" in fields else []))
    for name, description, fields in (
        ("zen_status", "Sample pressure. Optional diagnostics add tree groups and baseline changes without PIDs.",
         {"diagnostics": {"type": "boolean"}}),
        ("zen_check", "Estimate how many new workers fit. Does not reserve or launch.", FIELDS),
    )
]


def call(params):
    name = params.get("name")
    args = params.get("arguments", {})
    if not isinstance(args, dict):
        raise ValueError
    if name == "zen_status" and args.keys() <= {"diagnostics"}:
        if type(args.get("diagnostics", False)) is not bool:
            raise ValueError
        if args.get("diagnostics"):
            return diagnostics.diagnose()[0]
        s = health.sample()
        return dict(s, warnings=health.reasons(s))
    if name == "zen_check" and "mib" in args and args.keys() <= FIELDS.keys() and None not in args.values():
        admission.validate(**args)
        return admission.check(**args)
    raise ValueError


def main():
    initialized = ready = False
    for line in sys.stdin:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError
            method = request.get("method")
            if "id" not in request:
                if initialized and method == "notifications/initialized":
                    ready = True
                continue
            reply["id"] = request["id"]
            params = request.get("params", {})
            if not isinstance(params, dict):
                raise ValueError
            if method == "initialize" and not initialized:
                version = params.get("protocolVersion")
                reply["result"] = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                                       capabilities={"tools": {}},
                                       serverInfo=dict(name="zen", version=__version__))
                initialized = True
            elif method == "ping":
                reply["result"] = {}
            elif ready and method == "tools/list":
                reply["result"] = {"tools": TOOLS}
            elif ready and method == "tools/call":
                reply["result"] = {"content": [{"type": "text", "text": json.dumps(call(params))}]}
            else:
                reply["error"] = dict(code=-32601, message="Unsupported method or not initialized")
        except json.JSONDecodeError:
            reply["error"] = dict(code=-32700, message="Parse error")
        except (TypeError, ValueError, OverflowError):
            reply["error"] = dict(code=-32602, message="Invalid arguments or counters unavailable")
        except (OSError, sqlite3.Error):
            reply["error"] = dict(code=-32603, message="Local state or counters unavailable")
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
