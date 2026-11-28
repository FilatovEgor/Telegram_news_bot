#!/usr/bin/env python3
"""Minimal read-only MCP server exposed over SSH stdio.

The process is started on demand by a forced SSH command. It never accepts
arbitrary commands, paths, service names, or Docker arguments.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
MAX_REQUEST_BYTES = 64 * 1024
MAX_OUTPUT_CHARS = 16_000
DOCKER_HELPER = "/usr/bin/sudo"
DOCKER_HELPER_PATH = "/usr/local/sbin/ops-agent-docker"
ALLOWED_SERVICES = {"docker", "nginx", "ssh", "sshd", "firewalld", "ufw"}
TOOLS = [
    {
        "name": "host_summary",
        "description": "Read hostname, uptime, load, memory and root filesystem usage. No process list or network addresses.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "service_status",
        "description": "Read active/inactive state for a small allowlist of host services.",
        "inputSchema": {
            "type": "object",
            "properties": {"service": {"type": "string", "enum": sorted(ALLOWED_SERVICES)}},
            "required": ["service"],
            "additionalProperties": False,
        },
    },
    {
        "name": "compose_status",
        "description": "Read Docker Compose service status for the fixed Telegram News Bot deployment.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "compose_logs",
        "description": "Read at most 100 recent, redacted log lines for bot, worker or proxy. Database and Redis logs are not exposed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "service": {"type": "string", "enum": ["bot", "worker", "proxy"]},
                "tail": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["service"],
            "additionalProperties": False,
        },
    },
]


def _read_meminfo() -> dict[str, int]:
    values: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            key, raw = line.split(":", 1)
            parts = raw.strip().split()
            if parts and parts[0].isdigit():
                values[key] = int(parts[0]) * (1024 if len(parts) > 1 and parts[1] == "kB" else 1)
    except (OSError, ValueError):
        return {}
    return values


def host_summary() -> dict[str, Any]:
    mem = _read_meminfo()
    disk = shutil.disk_usage("/")
    uptime_seconds = None
    try:
        uptime_seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        pass
    try:
        load = list(os.getloadavg())
    except OSError:
        load = []
    total = mem.get("MemTotal")
    available = mem.get("MemAvailable")
    return {
        "hostname": os.uname().nodename,
        "uptime_seconds": uptime_seconds,
        "load_average_1_5_15": load,
        "memory_bytes": {
            "total": total,
            "available": available,
            "used": max(total - available, 0) if total is not None and available is not None else None,
        },
        "root_filesystem_bytes": {"total": disk.total, "used": disk.used, "free": disk.free},
    }


def service_status(service: str) -> dict[str, str]:
    if not isinstance(service, str) or service not in ALLOWED_SERVICES:
        raise ValueError("Service is not in the read-only allowlist.")
    result = subprocess.run(
        ["systemctl", "is-active", service],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
    )
    state = result.stdout.strip() or result.stderr.strip() or "unknown"
    return {"service": service, "state": state}


def _docker_helper(*args: str) -> str:
    result = subprocess.run(
        [DOCKER_HELPER, "-n", DOCKER_HELPER_PATH, *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
    )
    if result.returncode:
        message = result.stderr.strip() or "The restricted Docker helper failed."
        raise RuntimeError(message[:1000])
    return result.stdout[:MAX_OUTPUT_CHARS]


def compose_status() -> str:
    return _docker_helper("ps")


def compose_logs(service: str, tail: int = 100) -> str:
    if not isinstance(service, str) or service not in {"bot", "worker", "proxy"}:
        raise ValueError("Logs are available only for bot, worker and proxy.")
    if isinstance(tail, bool) or not isinstance(tail, int) or not 1 <= tail <= 100:
        raise ValueError("tail must be an integer from 1 to 100.")
    return _docker_helper("logs", service, str(tail))


def _tool_result(value: Any) -> dict[str, Any]:
    text = value[:MAX_OUTPUT_CHARS] if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, separators=(",", ":")
    )
    return {"content": [{"type": "text", "text": text}]}


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC request; notifications intentionally have no reply."""
    method = message.get("method")
    request_id = message.get("id")
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "telegram-news-vps-readonly", "version": "0.1.0"},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be an object.")
            if name == "host_summary" and not arguments:
                result = host_summary()
            elif name == "service_status" and set(arguments) == {"service"}:
                result = service_status(arguments["service"])
            elif name == "compose_status" and not arguments:
                result = compose_status()
            elif (
                name == "compose_logs"
                and set(arguments).issubset({"service", "tail"})
                and "service" in arguments
            ):
                result = compose_logs(arguments["service"], arguments.get("tail", 100))
            else:
                raise ValueError("Unknown tool or invalid arguments.")
            return {"jsonrpc": "2.0", "id": request_id, "result": _tool_result(result)}
        except (ValueError, RuntimeError, subprocess.TimeoutExpired, TypeError) as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)[:1000]}],
                    "isError": True,
                },
            }
    if request_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": "Method not found."},
    }


def main() -> int:
    for raw in sys.stdin.buffer:
        if len(raw) > MAX_REQUEST_BYTES:
            print(
                json.dumps({
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Request too large."},
                }),
                flush=True,
            )
            continue
        try:
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise ValueError("Request must be a JSON object.")
            response = handle_message(message)
        except (json.JSONDecodeError, ValueError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid JSON-RPC request."},
            }
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
