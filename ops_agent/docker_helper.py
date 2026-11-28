#!/usr/bin/env python3
"""Root-owned, argument-validating Docker Compose read-only helper."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

COMPOSE_DIR = Path("/opt/telegram-news-bot")
MAX_OUTPUT = 16_000
LOG_SERVICES = {"bot", "worker", "proxy"}
SECRET_PATTERNS = [
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:api[_-]?key|token|password|secret)\s*[=:]\s*)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"\b\d{7,12}:[A-Za-z0-9_-]{20,}\b"), "[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[REDACTED]"),
]


def redact(value: str) -> str:
    for pattern, replacement in SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value[:MAX_OUTPUT]


def main(argv: list[str]) -> int:
    if not argv:
        print("Usage: ops-agent-docker ps | logs SERVICE [TAIL]", file=sys.stderr)
        return 2
    try:
        compose_dir = COMPOSE_DIR.resolve(strict=True)
        if not compose_dir.is_dir() or compose_dir != COMPOSE_DIR:
            raise ValueError("The fixed Compose directory is unavailable.")
        if argv == ["ps"]:
            command = ["docker", "compose", "ps", "--format", "json"]
        elif len(argv) in {2, 3} and argv[0] == "logs" and argv[1] in LOG_SERVICES:
            tail = int(argv[2]) if len(argv) == 3 else 100
            if not 1 <= tail <= 100:
                raise ValueError("Tail must be from 1 to 100.")
            command = ["docker", "compose", "logs", "--no-color", f"--tail={tail}", argv[1]]
        else:
            raise ValueError("Operation is not allowed.")
        result = subprocess.run(
            command,
            cwd=compose_dir,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
            env={
                "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "LANG": "C",
            },
        )
        output = redact(result.stdout)
        error = redact(result.stderr)
        if result.returncode:
            print(error or "Docker Compose read-only command failed.", file=sys.stderr)
            return min(result.returncode, 125)
        sys.stdout.write(output)
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(str(exc)[:1000], file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
