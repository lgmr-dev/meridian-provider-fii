import hmac
import json
import logging
import math
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from meridian_provider_fii import identity
from meridian_provider_fii.fund_fundamentals import fund_fundamentals
from meridian_provider_fii.problems import Problem

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 4096
MAX_LENGTH_DIGITS = 10
HTTP_ERROR_CODES = {400: "bad_request", 414: "uri_too_long", 431: "headers_too_large", 501: "unsupported_method"}
OPERATION_PREFIX = "/v1/"
LOGGED_METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"})


def _reject_constant(value: str) -> None:
    raise ValueError(value)


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(value)
    return number


def _loads(data: bytes) -> object:
    return json.loads(data.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float)


class PluginServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, token: str, cache_dir: str) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.token = token
        self.cache_dir = cache_dir
        self.scrapes = threading.BoundedSemaphore(identity.MAX_CONCURRENCY)
        self.allowed_hosts = frozenset({f"127.0.0.1:{self.port}", f"localhost:{self.port}"})

    @property
    def port(self) -> int:
        return self.server_address[1]

    def handle_error(self, request, client_address) -> None:
        logger.warning("request handling failed (exception_type=%s)", type(sys.exc_info()[1]).__name__)


class Handler(BaseHTTPRequestHandler):
    server: PluginServer
    default_request_version = "HTTP/1.0"

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        method = self.command if self.command in LOGGED_METHODS else "other"
        sys.stderr.write(f"meridian-provider-fii: {method} status {int(code)}\n")

    def log_error(self, format: str, *args) -> None:
        sys.stderr.write("meridian-provider-fii: the request was not valid HTTP\n")

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if status == 200 else "application/problem+json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        self.close_connection = True
        self._problem(Problem(code, HTTP_ERROR_CODES.get(code, "http_error")))

    def _problem(self, problem: Problem) -> None:
        self._send(problem.status, problem.body())

    def _authorized(self) -> bool:
        if self.headers.get("Origin") is not None:
            self._problem(Problem(403, "origin_rejected"))
            return False
        if self.headers.get("Host") not in self.server.allowed_hosts:
            self._problem(Problem(421, "host_rejected"))
            return False
        expected = f"Bearer {self.server.token}".encode()
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
            self._problem(Problem(401, "token_rejected"))
            return False
        return True

    def do_GET(self) -> None:
        if not self._authorized():
            return
        if self.path == "/v1/manifest":
            self._send(200, identity.manifest())
        elif self.path == "/v1/health":
            self._send(200, {"status": "ok", "tools": []})
        else:
            self._problem(Problem(404, "not_found"))

    def _body(self) -> object:
        declared = self.headers.get("Content-Length")
        if declared is None:
            raise Problem(411, "length_required")
        if not declared.isascii() or not declared.isdigit():
            raise Problem(400, "invalid_request")
        if len(declared) > MAX_LENGTH_DIGITS or int(declared) > MAX_BODY_BYTES:
            raise Problem(413, "request_too_large")
        length = int(declared)
        try:
            return _loads(self.rfile.read(length))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise Problem(400, "invalid_json") from None

    def do_POST(self) -> None:
        if not self._authorized():
            return
        try:
            if not self.path.startswith(OPERATION_PREFIX):
                raise Problem(404, "not_found")
            if self.path[len(OPERATION_PREFIX) :] not in identity.OPERATIONS:
                raise Problem(404, "unsupported_operation")
            body = self._body()
            with self.server.scrapes:
                payload = fund_fundamentals(body, self.server.cache_dir)
        except Problem as problem:
            self._problem(problem)
            return
        except Exception as exc:
            logger.warning("fund_fundamentals failed (exception_type=%s)", type(exc).__name__)
            self._problem(Problem(500, "internal_error"))
            return
        self._send(200, payload)
