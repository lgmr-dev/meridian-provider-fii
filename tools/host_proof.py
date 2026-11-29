"""Install a release archive with the Meridian CLI and call it through the Meridian plug-in host.

Usage: python tools/host_proof.py --meridian <Meridian checkout> --python <Meridian venv python> \
  --archive <file> --sha256 <published digest>

The proof uses a new temporary plug-in home and data directory. A seeded synthetic cache entry answers
fund_fundamentals. The proof adds the proxy variables to the environment allowlist of the host in its own
process only, and points them at a loopback port that the proof holds without a listener. A deliberate cache miss proves that no request
leaves the machine. Meridian code does not change.
"""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meridian_provider_fii import identity  # noqa: E402
from tools.seed_cache import expected_response, seed  # noqa: E402
from tools.smoke_archive import closed_proxy  # noqa: E402

TICKER = "SYNT11.SA"
PROXY_BLOCK_MISSING = 7
INHERITED_PROXY = {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
HOST_CALLS = f"""
import json, sys
from server.plugins import launcher
from server.plugins.client import PluginProblem
from server.plugins.host import PluginHost
from server.plugins.registry import read_registry
launcher.ENVIRONMENT_ALLOWLIST = (*launcher.ENVIRONMENT_ALLOWLIST, "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")
if launcher._plugin_environment(read_registry().entries[sys.argv[2]]).get("HTTPS_PROXY") != sys.argv[4]:
    sys.exit({PROXY_BLOCK_MISSING})
host = PluginHost(data_dir=lambda: sys.argv[1])
result = {{"status_before": host.status()}}
response = host.call(sys.argv[2], "fund_fundamentals", {{"ticker": sys.argv[3]}})
result["fund_fundamentals"] = response
result["cache_miss"] = host.call(sys.argv[2], "fund_fundamentals", {{"ticker": "MISS11.SA"}})["error"]
try:
    host.call(sys.argv[2], "fund_fundamentals", {{"ticker": "SYNT11.SA.SA"}})
except PluginProblem as problem:
    result["invalid_ticker"] = problem.code
result["status_after"] = host.status()
host.stop_all()
print(json.dumps(result))
"""


def prove(args: argparse.Namespace) -> int:
    digest = args.sha256.lower()
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != digest:
        print("Host proof failed: the archive digest differs from --sha256", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as scratch, socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        home = Path(scratch) / "plugins"
        data = Path(scratch) / "data"
        data.mkdir()
        environment = {key: value for key, value in os.environ.items() if key.lower() not in INHERITED_PROXY}
        environment["MERIDIAN_PLUGIN_REGISTRY"] = str(home / "registry.json")
        pty_run = args.meridian / "desktop" / "fixture_plugin" / "pty_run.py"
        install = [
            args.python,
            str(pty_run),
            args.python,
            "-m",
            "server.plugins",
            "install",
            str(args.archive.resolve()),
        ]
        completed = subprocess.run(
            [*install, "--sha256", digest], cwd=args.meridian, env=environment, capture_output=True, text=True
        )
        if completed.returncode != 0:
            print(f"Host proof failed: the install command exited with {completed.returncode}", file=sys.stderr)
            return 1
        registry = json.loads((home / "registry.json").read_text(encoding="utf-8"))
        entry = registry["plugins"][0]
        record = seed(str(home / identity.PLUGIN_ID / "cache"), TICKER)
        proxy = closed_proxy(reserved)
        called = subprocess.run(
            [args.python, "-c", HOST_CALLS, str(data), identity.PLUGIN_ID, TICKER, proxy["HTTPS_PROXY"]],
            cwd=args.meridian,
            env={**environment, **proxy},
            capture_output=True,
            text=True,
        )
        if called.returncode == PROXY_BLOCK_MISSING:
            print("Host proof failed: the proxy block does not reach the plug-in environment", file=sys.stderr)
            return 1
        if called.returncode != 0:
            print(f"Host proof failed: the host calls exited with {called.returncode}", file=sys.stderr)
            return 1
        result = json.loads(called.stdout)
    response = result["fund_fundamentals"]
    summary = {
        "archive_sha256": digest,
        "registry_entry": {
            key: entry[key] for key in ("id", "version", "family", "binding", "contract_revision", "grants")
        },
        "confirmed": entry["confirmed"] is not None,
        "state_before": [item["state"] for item in result["status_before"]],
        "state_after": [item["state"] for item in result["status_after"]],
        "fund_fundamentals": {
            key: response[key]
            for key in ("ticker", "valor_patrimonial", "p_vp", "dy_12m", "patrimonio_liquido", "error")
        },
        "equals_seeded_entry": {
            key: value for key, value in response.items() if key not in {"provenance", "observations"}
        }
        == expected_response(record),
        "provider_plugin": response["provenance"]["provider_plugin"],
        "invalid_ticker": result.get("invalid_ticker"),
        "cache_miss": result["cache_miss"],
    }
    print(json.dumps(summary, indent=2))
    ok = (
        summary["confirmed"]
        and summary["state_after"] == ["ready"]
        and summary["equals_seeded_entry"]
        and entry["binding"] == {"auxiliary": "fii_fundamentals"}
        and (entry["id"], entry["version"], entry["grants"]) == (identity.PLUGIN_ID, identity.VERSION, ["plugin_cache"])
        and summary["invalid_ticker"] == "invalid_ticker"
        and summary["cache_miss"] == "Network provider failure (ProxyError)"
    )
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--meridian", type=Path, required=True)
    parser.add_argument("--python", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="the digest that the release publishes for the archive")
    args = parser.parse_args()
    try:
        return prove(args)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        print(f"Host proof failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
