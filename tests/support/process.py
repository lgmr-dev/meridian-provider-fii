import json
import os
import secrets
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from tests.support.plugin_server import Client

LAUNCHER = Path(__file__).with_name("guarded_main.py")
ENVIRONMENT_ALLOWLIST = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR")


def handshake(home: Path, token: str | None = None, **overrides) -> dict:
    (home / "cache").mkdir(parents=True, exist_ok=True)
    line = {
        "protocol_version": 1,
        "token": token or secrets.token_hex(32),
        "grants": {"plugin_cache": str(home / "cache")},
        "secrets": {},
        "locale": "en",
        "lock_path": str(home / "plugin.lock"),
    }
    line.update(overrides)
    return line


@dataclass
class Started:
    process: subprocess.Popen
    ready: dict
    token: str

    def client(self) -> Client:
        return Client(self.ready["port"], self.token)

    def stop(self, timeout: float = 10) -> tuple[int, bytes, bytes]:
        stdout, stderr = self.process.communicate(timeout=timeout)
        return self.process.returncode, stdout, stderr


def start(command: list[str], line: dict | bytes, timeout: float = 30) -> Started:
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={key: os.environ[key] for key in ENVIRONMENT_ALLOWLIST if key in os.environ},
    )
    data = line if isinstance(line, bytes) else json.dumps(line).encode("utf-8") + b"\n"
    process.stdin.write(data)
    process.stdin.flush()
    lines: list[bytes] = []
    reader = threading.Thread(target=lambda: lines.append(process.stdout.readline()), daemon=True)
    reader.start()
    reader.join(timeout)
    if reader.is_alive():
        process.kill()
        raise TimeoutError("the plug-in wrote no ready line in time")
    ready = json.loads(lines[0]) if lines[0] else {}
    return Started(process, ready, line["token"] if isinstance(line, dict) else "")


def launcher_command() -> list[str]:
    return [sys.executable, str(LAUNCHER)]
