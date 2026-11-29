"""Start the frozen plug-in of a release archive and check it against the plugin-runtime contract.

Usage: python tools/smoke_archive.py [archive]

Without an argument, the smoke uses dist/<id>-<version>-<target>.tar.gz for this version and platform.

A seeded synthetic cache entry answers fund_fundamentals. The plug-in environment points each request at a
loopback port that the smoke holds without a listener, and a deliberate cache miss proves that no request
leaves the machine.
"""

import http.client
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meridian_provider_fii import identity  # noqa: E402
from tools.build_archive import (  # noqa: E402
    COMMAND,
    SUMS_NAME,
    build_sums,
    host_target,
    python_notices,
    runtime_distributions,
)
from tools.seed_cache import expected_response, seed  # noqa: E402

TICKER = "SYNT11.SA"
READY_SECONDS = 30
STOP_SECONDS = 30
ENVIRONMENT_ALLOWLIST = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR")
BLOCKED_ERROR = "Network provider failure (ProxyError)"
GLIBC_LIMIT = (2, 39)
GLIBC_VERSION = re.compile(rb"GLIBC_(\d+)\.(\d+)")


class SmokeError(AssertionError):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeError(message)


def request(port: int, token: str, method: str, path: str, body: object = None) -> tuple[int, dict]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Authorization": f"Bearer {token}"}
    data = None if body is None else json.dumps(body).encode("utf-8")
    try:
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def closed_proxy(reserved: socket.socket) -> dict[str, str]:
    url = f"http://127.0.0.1:{reserved.getsockname()[1]}"
    return {"HTTPS_PROXY": url, "HTTP_PROXY": url, "NO_PROXY": ""}


def start(executable: Path, home: Path, token: str, proxy: dict[str, str]) -> tuple[subprocess.Popen, dict]:
    process = subprocess.Popen(
        [str(executable)],
        cwd=executable.parents[2],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**{key: os.environ[key] for key in ENVIRONMENT_ALLOWLIST if key in os.environ}, **proxy},
    )
    handshake = {
        "protocol_version": 1,
        "token": token,
        "grants": {"plugin_cache": str(home / "cache")},
        "secrets": {},
        "locale": "en",
        "lock_path": str(home / "plugin.lock"),
    }
    try:
        process.stdin.write(json.dumps(handshake).encode("utf-8") + b"\n")
        process.stdin.flush()
        lines: list[bytes] = []
        reader = threading.Thread(target=lambda: lines.append(process.stdout.readline()), daemon=True)
        reader.start()
        reader.join(READY_SECONDS)
        if reader.is_alive():
            raise SmokeError(f"no ready line in {READY_SECONDS} seconds")
        ready = json.loads(lines[0]) if lines[0] else {}
    except (OSError, ValueError, SmokeError):
        process.kill()
        process.wait()
        raise
    return process, ready


def stop(process: subprocess.Popen) -> int | None:
    if process.poll() is None and not process.stdin.closed:
        process.stdin.close()
    try:
        return process.wait(timeout=STOP_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        return None


def kill(process: subprocess.Popen | None) -> None:
    if process is not None and process.poll() is None:
        process.kill()
        process.wait()


def highest_glibc(root: Path) -> tuple[int, int]:
    versions = [(0, 0)]
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if data[:4] == b"\x7fELF":
                versions += [(int(major), int(minor)) for major, minor in GLIBC_VERSION.findall(data)]
    return max(versions)


def read_only(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            path.chmod(stat.S_IMODE(path.stat().st_mode) & ~0o222)


def smoke(archive: Path) -> dict:
    with tempfile.TemporaryDirectory() as scratch, socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        proxy = closed_proxy(reserved)
        root = Path(scratch) / "version"
        home = Path(scratch) / "home"
        (home / "cache").mkdir(parents=True)
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(root, filter="data")
        sums = (root / SUMS_NAME).read_bytes()
        check(build_sums(root) == sums, "the extracted files differ from SHA256SUMS")
        listed = [line.split("  ", 1)[1] for line in sums.decode("utf-8").splitlines()]
        check(any(path.endswith("certifi/cacert.pem") for path in listed), "SHA256SUMS lists no CA bundle")
        check("LICENSE" in listed, "SHA256SUMS lists no plug-in license")
        notices = {path.split("/")[1] for path in listed if path.startswith("licenses/")}
        check(notices == {*runtime_distributions(), "pyinstaller", "python"}, "the bundled notices differ")
        python = {path.split("/", 2)[2] for path in listed if path.startswith("licenses/python/")}
        check(python == {path.name for path in python_notices().iterdir()}, "the Python notices differ")
        plugin = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
        check(plugin["command"] == [COMMAND] and plugin["version"] == identity.VERSION, "plugin.json is wrong")
        glibc = highest_glibc(root)
        check(glibc <= GLIBC_LIMIT, f"the payload needs GLIBC_{glibc[0]}.{glibc[1]}")
        read_only(root)
        record = seed(str(home / "cache"), TICKER)
        token = secrets.token_hex(32)
        process, ready = start(root / COMMAND, home, token, proxy)
        second = None
        try:
            check(isinstance(ready, dict) and set(ready) == {"port"}, "the plug-in wrote no ready line")
            port = ready["port"]
            status, manifest = request(port, token, "GET", "/v1/manifest")
            check((status, manifest) == (200, identity.manifest()), "the manifest differs")
            status, health = request(port, token, "GET", "/v1/health")
            check((status, health) == (200, {"status": "ok", "tools": []}), "health failed")
            status, problem = request(port, "0" * 64, "GET", "/v1/manifest")
            check((status, problem["code"]) == (401, "token_rejected"), "a wrong token was not rejected")
            status, problem = request(port, token, "POST", "/v1/fund_fundamentals", {"ticker": "SYNT11.SA.SA"})
            check((status, problem["code"]) == (422, "invalid_ticker"), "an invalid ticker was not rejected")
            status, fund = request(port, token, "POST", "/v1/fund_fundamentals", {"ticker": TICKER})
            check(status == 200, "fund_fundamentals failed")
            data = {key: value for key, value in fund.items() if key not in {"provenance", "observations"}}
            check(data == expected_response(record), "the response differs from the seeded entry")
            status, miss = request(port, token, "POST", "/v1/fund_fundamentals", {"ticker": "MISS11.SA"})
            check((status, miss["error"]) == (200, BLOCKED_ERROR), "a cache miss did not stop at the closed proxy")
            second, second_ready = start(root / COMMAND, home, secrets.token_hex(32), proxy)
            check(second_ready == {"error": "lock_held"}, "a second process did not report lock_held")
            check(stop(second) == 0, "the second process did not exit with 0")
            returncode = stop(process)
        except BaseException:
            kill(second)
            kill(process)
            raise
        check(returncode == 0, f"the plug-in exited with {returncode} after end of file")
        check(process.stdout.read() == b"", "the plug-in wrote to stdout after its ready line")
        check(build_sums(root) == sums, "the plug-in changed a file in its version directory")
    return {
        "archive": archive.name,
        "files": len(listed),
        "fund_fundamentals": {key: fund[key] for key in ("ticker", "valor_patrimonial", "p_vp", "dy_12m", "error")},
        "cache_miss": miss["error"],
        "highest_glibc": "none" if glibc == (0, 0) else f"{glibc[0]}.{glibc[1]}",
    }


def main() -> int:
    if len(sys.argv) > 2:
        print(__doc__, file=sys.stderr)
        return 2
    default = ROOT / "dist" / f"{identity.PLUGIN_ID}-{identity.VERSION}-{host_target()}.tar.gz"
    try:
        print(json.dumps(smoke(Path(sys.argv[1]) if len(sys.argv) == 2 else default), indent=2))
    except SmokeError as exc:
        print(f"Smoke failed: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(f"Smoke failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
