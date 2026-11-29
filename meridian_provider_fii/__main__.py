import fcntl
import json
import os
import re
import sys
import threading
from pathlib import Path

from meridian_provider_fii.runtime import PluginServer

HANDSHAKE_KEYS = frozenset({"protocol_version", "token", "grants", "secrets", "locale", "lock_path"})
TOKEN = re.compile(r"[0-9a-f]{64}", re.ASCII)
LOCALES = frozenset({"en", "pt-BR"})
MAX_HANDSHAKE_BYTES = 64 * 1024


class HandshakeError(ValueError):
    pass


def _absolute_path(value: object) -> bool:
    return isinstance(value, str) and "\x00" not in value and Path(value).is_absolute()


def parse_handshake(line: bytes) -> dict:
    try:
        handshake = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise HandshakeError("the handshake line is not JSON") from None
    if not isinstance(handshake, dict) or set(handshake) != HANDSHAKE_KEYS:
        raise HandshakeError("the handshake keys differ from the plugin-runtime contract")
    if type(handshake["protocol_version"]) is not int or handshake["protocol_version"] != 1:
        raise HandshakeError("unsupported protocol_version")
    if not isinstance(handshake["token"], str) or TOKEN.fullmatch(handshake["token"]) is None:
        raise HandshakeError("invalid token")
    grants = handshake["grants"]
    if not isinstance(grants, dict) or set(grants) != {"plugin_cache"}:
        raise HandshakeError("the grants must be exactly plugin_cache")
    if not _absolute_path(grants["plugin_cache"]):
        raise HandshakeError("plugin_cache must be an absolute path")
    if handshake["secrets"] != {}:
        raise HandshakeError("this plug-in takes no secret")
    if not isinstance(handshake["locale"], str) or handshake["locale"] not in LOCALES:
        raise HandshakeError("unsupported locale")
    if not _absolute_path(handshake["lock_path"]):
        raise HandshakeError("lock_path must be an absolute path")
    return handshake


def _take_lock(lock_path: str) -> int | None:
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    return descriptor


def _stop_on_eof(server: PluginServer) -> None:
    while sys.stdin.buffer.read(65536):
        pass
    server.shutdown()


def main() -> int:
    try:
        handshake = parse_handshake(sys.stdin.buffer.readline(MAX_HANDSHAKE_BYTES))
    except HandshakeError as exc:
        print(f"meridian-provider-fii: {exc}", file=sys.stderr)
        return 2
    try:
        lock = _take_lock(handshake["lock_path"])
        if lock is None:
            print(json.dumps({"error": "lock_held"}), flush=True)
            return 0
        server = PluginServer(handshake["token"], handshake["grants"]["plugin_cache"])
    except OSError as exc:
        print(f"meridian-provider-fii: the plug-in cannot start ({type(exc).__name__})", file=sys.stderr)
        return 3
    print(json.dumps({"port": server.port}), flush=True)
    threading.Thread(target=_stop_on_eof, args=(server,), daemon=True).start()
    server.serve_forever()
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
