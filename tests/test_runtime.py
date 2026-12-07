import http.client
import io
import json
import logging
import re
import runpy
import socket
import struct
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import requests

from meridian_provider_fii import identity
from meridian_provider_fii.runtime import PluginServer
from server.fii_scraper import _cache_path
from tests.support import network_guard
from tests.support.contract_schema import errors
from tests.support.fakes import FakeTransport, Reply
from tests.support.pages import br_number, fund_url, page
from tests.support.plugin_server import running
from tests.support.process import handshake, launcher_command, start
from tools.seed_cache import seed

TICKER = "SYNT11.SA"


def _plugin_process(home):
    started = start(launcher_command(), handshake(home))
    assert set(started.ready) == {"port"}, started.process.stderr.read() if not started.ready else started.ready
    threading.Thread(target=started.process.stderr.read, daemon=True).start()
    yield started
    if started.process.poll() is None:
        started.process.stdin.close()
    try:
        assert started.process.wait(timeout=10) == 0, "the plug-in process exited with an error"
    finally:
        if started.process.poll() is None:
            started.process.kill()
    assert started.process.stdout.read() == b"", "the plug-in process wrote stdout after its ready line"


@pytest.fixture(scope="module")
def plugin(tmp_path_factory):
    yield from _plugin_process(tmp_path_factory.mktemp("shared"))


@pytest.fixture
def own_plugin(tmp_path):
    yield from _plugin_process(tmp_path)


def test_ready_line_manifest_and_health_follow_the_runtime_contract(plugin):
    assert errors("plugin-runtime", "ReadyLine", plugin.ready) == []
    status, manifest, media_type = plugin.client().request("GET", "/v1/manifest")
    assert (status, media_type) == (200, "application/json")
    assert errors("plugin-runtime", "Manifest", manifest) == []
    assert manifest == identity.manifest()
    status, health, _ = plugin.client().request("GET", "/v1/health")
    assert status == 200 and health == {"status": "ok", "tools": []}
    assert errors("plugin-runtime", "Health", health) == []


def test_fund_fundamentals_reads_the_granted_cache(own_plugin, tmp_path):
    client = own_plugin.client()
    status, problem, _ = client.request("GET", "/v1/manifest", headers={"Host": "example.invalid"})
    assert (status, problem["code"]) == (421, "host_rejected")
    status, problem, _ = client.request("GET", "/v1/manifest", headers={"Authorization": "Bearer " + "0" * 64})
    assert (status, problem["code"]) == (401, "token_rejected")
    tickers = [TICKER, "OTHR11.SA", "THRD11.SA", "FRTH11.SA"]
    for ticker in tickers:
        seed(str(tmp_path / "cache"), ticker)
    with ThreadPoolExecutor(max_workers=len(tickers)) as pool:
        replies = list(pool.map(client.fund, tickers))
    for ticker, (status, payload) in zip(tickers, replies):
        assert status == 200 and payload["error"] is None and payload["ticker"] == ticker
        assert payload["valor_patrimonial"] == "98.76" and payload["patrimonio_liquido"] == "1500000000.0"
        assert errors("market-data", "FundResponse", payload) == []


@pytest.mark.parametrize(
    ("headers", "status", "code"),
    [
        ({"Authorization": "Bearer " + "0" * 64}, 401, "token_rejected"),
        ({"Authorization": ""}, 401, "token_rejected"),
        ({"Origin": "http://127.0.0.1:5173"}, 403, "origin_rejected"),
        ({"Host": "example.invalid"}, 421, "host_rejected"),
    ],
)
def test_requests_without_token_with_origin_or_foreign_host_are_rejected(plugin, headers, status, code):
    for method, path in (("GET", "/v1/manifest"), ("POST", "/v1/fund_fundamentals")):
        got, problem, media_type = plugin.client().request(method, path, {"ticker": TICKER}, headers=headers)
        assert (got, problem["code"], media_type) == (status, code, "application/problem+json")
        assert errors("plugin-runtime", "Problem", problem) == []


def test_responses_carry_no_cors_header(plugin):
    connection = http.client.HTTPConnection("127.0.0.1", plugin.ready["port"], timeout=10)
    connection.request("GET", "/v1/manifest", headers={"Authorization": f"Bearer {plugin.token}"})
    response = connection.getresponse()
    response.read()
    connection.close()
    assert not [name for name, _ in response.getheaders() if name.lower().startswith("access-control-")]


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        (b'{"ticker": NaN}', 400, "invalid_json"),
        (b'{"ticker": 1e999}', 400, "invalid_json"),
        (b"not json", 400, "invalid_json"),
        ({"ticker": "synt11"}, 422, "invalid_request"),
        ({"ticker": "SYNT11\n"}, 422, "invalid_request"),
        ({"ticker": TICKER, "extra": 1}, 422, "invalid_request"),
        ({}, 422, "invalid_request"),
        ({"ticker": "A" * 33}, 422, "invalid_request"),
        ({"ticker": "SYNT11.SA.SA"}, 422, "invalid_ticker"),
        (b"{" + b" " * 5000 + b"}", 413, "request_too_large"),
    ],
)
def test_invalid_requests_get_a_problem(plugin, body, status, code):
    got, problem, _ = plugin.client().request("POST", "/v1/fund_fundamentals", body)
    assert (got, problem["code"]) == (status, code)


def test_an_operation_outside_the_manifest_is_unsupported(plugin):
    for operation in ("prices", "statements", "info", "validate", "dividends", "validateCredentials"):
        status, problem, _ = plugin.client().request("POST", f"/v1/{operation}", {"ticker": TICKER})
        assert (status, problem["code"]) == (404, "unsupported_operation")


def test_a_second_process_on_the_same_lock_reports_lock_held(own_plugin, tmp_path):
    second = start(launcher_command(), handshake(tmp_path))
    assert second.ready == {"error": "lock_held"}
    assert errors("plugin-runtime", "ReadyLine", second.ready) == []
    second.process.stdin.close()
    assert second.process.wait(timeout=10) == 0
    assert second.process.stdout.read() == b""


@pytest.mark.parametrize(
    "overrides",
    [
        {"protocol_version": 2},
        {"protocol_version": True},
        {"token": "a" * 63},
        {"grants": {}},
        {"grants": {"plugin_cache": "relative/cache"}},
        {"grants": {"plugin_cache": "/abs", "tax_dir": "/abs"}},
        {"secrets": {"api_key": "x"}},
        {"locale": "de"},
        {"locale": []},
        {"lock_path": "relative.lock"},
        {"lock_path": "/synthetic/plugin\x00.lock"},
        {"grants": {"plugin_cache": "/synthetic/\x00cache"}},
        {"unknown": 1},
    ],
)
def test_an_invalid_handshake_exits_with_code_2_and_writes_no_stdout(tmp_path, overrides, monkeypatch, capfd):
    def accepted(*args):
        raise AssertionError("the plug-in accepted the handshake")

    line = json.dumps(handshake(tmp_path, **overrides)).encode() + b"\n"
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(line)))
    monkeypatch.setattr(PluginServer, "__init__", accepted)
    with pytest.raises(SystemExit) as exited:
        runpy.run_module("meridian_provider_fii", run_name="__main__")
    assert exited.value.code == 2
    stdout, stderr = capfd.readouterr()
    assert stdout == "" and stderr.strip() and "Traceback" not in stderr and str(tmp_path) not in stderr


def test_a_handshake_that_is_not_json_exits_with_code_2():
    started = start(launcher_command(), b"not json\n")
    assert (started.ready, started.stop()[0]) == ({}, 2)


def test_the_network_guard_refuses_a_lookup_before_dns(monkeypatch):
    def resolver_reached(*args, **kwargs):
        raise AssertionError("the guard let a lookup reach the resolver")

    monkeypatch.setattr(network_guard, "_real_getaddrinfo", resolver_reached)
    session = requests.Session()
    session.trust_env = False
    with pytest.raises(OSError, match="network guard"):
        session.get("https://fund-site.invalid/funds/synt11", timeout=5)


@pytest.mark.parametrize(
    ("length_header", "status", "code"),
    [
        ("", 411, "length_required"),
        ("Content-Length: abc\r\n", 400, "invalid_request"),
        ("Content-Length: -1\r\n", 400, "invalid_request"),
        ("Content-Length: " + "9" * 5000 + "\r\n", 413, "request_too_large"),
    ],
)
def test_a_post_with_a_missing_or_invalid_content_length_gets_a_problem(plugin, length_header, status, code):
    port = plugin.ready["port"]
    with socket.create_connection(("127.0.0.1", port), timeout=10) as connection:
        connection.sendall(
            f"POST /v1/fund_fundamentals HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Authorization: Bearer {plugin.token}\r\n{length_header}Connection: close\r\n\r\n".encode()
        )
        response = b""
        while chunk := connection.recv(65536):
            response += chunk
    head, _, body = response.partition(b"\r\n\r\n")
    assert re.match(rb"HTTP/1\.[01] " + str(status).encode() + rb" ", head)
    assert json.loads(body)["code"] == code


@pytest.mark.parametrize("cached", [False, True], ids=["fetch", "cache hit"])
def test_the_plugin_holds_active_scrapes_at_its_declared_limit(tmp_path, monkeypatch, cached):
    entered = threading.Semaphore(0)
    release = threading.Event()
    tickers = [f"LIM{index}11.SA" for index in range(identity.MAX_CONCURRENCY + 1)]
    values = {ticker: f"{index + 10}.25" for index, ticker in enumerate(tickers)}
    transport = FakeTransport(
        by_url={
            fund_url(ticker): Reply(html=page(ticker, valor_patrimonial=br_number(index + 10, "25")))
            for index, ticker in enumerate(tickers)
        }
    )
    read_text = Path.read_text

    def hold():
        entered.release()
        release.wait()

    def held_send(adapter, request, **kwargs):
        hold()
        return transport.send(adapter, request, **kwargs)

    def held_read_text(path, *args, **kwargs):
        if path.parent.name == "fii":
            hold()
        return read_text(path, *args, **kwargs)

    if cached:
        for ticker in tickers:
            seed(str(tmp_path), ticker)
            path = _cache_path(str(tmp_path), ticker)
            record = json.loads(path.read_text(encoding="utf-8"))
            record["valor_patrimonial"] = float(values[ticker])
            path.write_text(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
        monkeypatch.setattr(Path, "read_text", held_read_text)
    else:
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", held_send)
    with running(str(tmp_path)) as client, ThreadPoolExecutor(max_workers=len(tickers)) as pool:
        calls = []
        try:
            for ticker in tickers[:-1]:
                calls.append(pool.submit(client.fund, ticker))
                assert entered.acquire(timeout=10)
            calls.append(pool.submit(client.fund, tickers[-1]))
            over_limit = entered.acquire(timeout=0.3)
        finally:
            release.set()
        replies = [call.result() for call in calls]
    assert not over_limit
    for ticker, (status, payload) in zip(tickers, replies):
        assert status == 200, payload
        assert (payload["error"], payload["ticker"], payload["valor_patrimonial"]) == (None, ticker, values[ticker])


def test_another_method_gets_a_problem(own_plugin):
    status, problem, media_type = own_plugin.client().request("PUT", "/v1/fund_fundamentals", {"ticker": TICKER})
    assert (status, problem["code"], media_type) == (501, "unsupported_method", "application/problem+json")
    assert errors("plugin-runtime", "Problem", problem) == []


def test_a_request_that_the_host_abandons_leaves_no_traceback(tmp_path, monkeypatch, capfd):
    scraping = threading.Event()
    abandoned = threading.Event()
    finished = threading.Event()
    workers = []
    records = []
    process_request_thread = PluginServer.process_request_thread
    runtime_logger = logging.getLogger("meridian_provider_fii.runtime")
    handler = logging.Handler()
    handler.emit = records.append

    def observed_process_request_thread(server, request, client_address):
        workers.append(threading.get_ident())
        try:
            process_request_thread(server, request, client_address)
        finally:
            if workers[0] == threading.get_ident():
                finished.set()

    def held_send(adapter, request, **kwargs):
        scraping.set()
        abandoned.wait(timeout=10)
        raise requests.ConnectionError("synthetic transport failure")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", held_send)
    monkeypatch.setattr(runtime_logger, "handlers", [*runtime_logger.handlers, handler])
    monkeypatch.setattr(PluginServer, "process_request_thread", observed_process_request_thread)
    with running(str(tmp_path)) as client:
        body = json.dumps({"ticker": TICKER}).encode()
        connection = socket.create_connection(("127.0.0.1", client.port), timeout=10)
        connection.sendall(
            f"POST /v1/fund_fundamentals HTTP/1.1\r\nHost: 127.0.0.1:{client.port}\r\n"
            f"Authorization: Bearer {client.token}\r\nContent-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        assert scraping.wait(timeout=10)
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        connection.close()
        abandoned.set()
        assert finished.wait(timeout=10)
        disconnect_errors = ("BrokenPipeError", "ConnectionResetError", "ConnectionAbortedError")
        abandoned_messages = [record.getMessage() for record in records if record.thread == workers[0]]
        assert any(name in message for message in abandoned_messages for name in disconnect_errors)
        status, manifest, _ = client.request("GET", "/v1/manifest")
    assert (status, manifest) == (200, identity.manifest())
    assert "Traceback" not in capfd.readouterr().err
    assert all(record.exc_info is None for record in records)


def test_a_malformed_request_line_gets_a_problem_with_a_status_line(plugin):
    with socket.create_connection(("127.0.0.1", plugin.ready["port"]), timeout=10) as connection:
        connection.sendall(b"GET /v1/manifest HTTP/9.x\r\n\r\n")
        response = b""
        while chunk := connection.recv(65536):
            response += chunk
    head, _, body = response.partition(b"\r\n\r\n")
    assert re.match(rb"HTTP/1\.[01] 400 ", head) and b"application/problem+json" in head
    assert json.loads(body)["code"] == "bad_request"


def test_stderr_holds_no_request_text_and_no_path(tmp_path):
    started = start(launcher_command(), handshake(tmp_path))
    client = started.client()
    client.request("GET", "/v1/unknown?secret=synthetic-value")
    client.request("POST", "/v1/fund_fundamentals", {"ticker": "SYNT11.SA.SA"})
    returncode, stdout, stderr = started.stop()
    assert returncode == 0 and stdout == b""
    assert b"synthetic-value" not in stderr and b"/v1/" not in stderr and str(tmp_path).encode() not in stderr
    assert re.search(rb"\b404\b", stderr) and re.search(rb"\b422\b", stderr)


def test_a_lock_path_that_cannot_be_opened_exits_with_code_3_and_no_path(tmp_path):
    started = start(launcher_command(), handshake(tmp_path, lock_path=str(tmp_path / "missing" / "plugin.lock")))
    returncode, stdout, stderr = started.stop()
    assert (started.ready, returncode, stdout) == ({}, 3, b"")
    assert str(tmp_path).encode() not in stderr and b"Traceback" not in stderr
