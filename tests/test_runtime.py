import http.client
import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import requests

from meridian_provider_fii import identity
from tests.support import network_guard
from tests.support.contract_schema import errors
from tests.support.pages import fund_url
from tests.support.plugin_server import running
from tests.support.process import handshake, launcher_command, start

TICKER = "SYNT11.SA"


def _seed(cache_dir, ticker: str = TICKER) -> None:
    observed = (datetime.now(UTC) - timedelta(minutes=5)).isoformat(timespec="seconds")
    url = fund_url(ticker)
    record = {
        "ticker": ticker,
        "source_url": url,
        "response_url": url,
        "provider_ticker": ticker.removesuffix(".SA"),
        "valor_patrimonial": 98.76,
        "p_vp": 1.02,
        "segmento": "Lajes Corporativas",
        "gestor": "Gestora Sintética Ltda",
        "dy_12m": 0.0915,
        "patrimonio_liquido": 1500000000.0,
        "attempted_at": observed,
        "fetched_at": observed,
        "error": None,
        "warnings": [],
    }
    folder = cache_dir / "cache" / "fii"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{ticker.removesuffix('.SA')}.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def plugin(tmp_path):
    started = start(launcher_command(), handshake(tmp_path))
    assert set(started.ready) == {"port"}, started.process.stderr.read() if not started.ready else started.ready
    yield started
    if started.process.poll() is None:
        started.process.stdin.close()
        started.process.wait(timeout=10)


def test_ready_line_manifest_and_health_follow_the_runtime_contract(plugin):
    assert errors("plugin-runtime", "ReadyLine", plugin.ready) == []
    status, manifest, media_type = plugin.client().request("GET", "/v1/manifest")
    assert (status, media_type) == (200, "application/json")
    assert errors("plugin-runtime", "Manifest", manifest) == []
    assert manifest == identity.manifest()
    status, health, _ = plugin.client().request("GET", "/v1/health")
    assert status == 200 and health == {"status": "ok", "tools": []}
    assert errors("plugin-runtime", "Health", health) == []


def test_fund_fundamentals_reads_the_granted_cache(plugin, tmp_path):
    _seed(tmp_path / "cache")
    status, payload = plugin.client().fund(TICKER)
    assert status == 200 and payload["error"] is None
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


def test_parallel_calls_are_served(plugin, tmp_path):
    tickers = [f"PAR{index}11.SA" for index in range(identity.MAX_CONCURRENCY)]
    for ticker in tickers:
        _seed(tmp_path / "cache", ticker)
    with ThreadPoolExecutor(max_workers=len(tickers)) as pool:
        results = list(pool.map(plugin.client().fund, tickers))
    assert [(status, payload["ticker"]) for status, payload in results] == [(200, ticker) for ticker in tickers]


def test_stdout_holds_only_the_ready_line_and_eof_stops_the_plugin(plugin):
    plugin.client().request("GET", "/v1/manifest")
    plugin.client().request("POST", "/v1/fund_fundamentals", {"ticker": "SYNT11.SA.SA"})
    plugin.process.stdin.close()
    plugin.process.wait(timeout=10)
    assert plugin.process.returncode == 0
    assert plugin.process.stdout.read() == b""


def test_a_second_process_on_the_same_lock_reports_lock_held(plugin, tmp_path):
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
        {"protocol_version": 1.0},
        {"token": "short"},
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
def test_an_invalid_handshake_exits_with_code_2_and_writes_no_stdout(tmp_path, overrides):
    started = start(launcher_command(), handshake(tmp_path, **overrides))
    returncode, stdout, stderr = started.stop()
    assert (started.ready, returncode, stdout) == ({}, 2, b"")
    assert b"meridian-provider-fii:" in stderr


def test_a_handshake_that_is_not_json_exits_with_code_2(tmp_path):
    started = start(launcher_command(), b"not json\n")
    assert (started.ready, started.stop()[0]) == ({}, 2)


def test_the_network_guard_refuses_a_lookup_before_dns(monkeypatch):
    def resolver_reached(*args, **kwargs):
        raise AssertionError("the guard let a lookup reach the resolver")

    monkeypatch.setattr(network_guard, "_real_getaddrinfo", resolver_reached)
    with pytest.raises(network_guard.NetworkBlocked, match="network guard"):
        socket.getaddrinfo("fund-site.invalid", 443)
    with pytest.raises(OSError, match="network guard"):
        requests.get("https://fund-site.invalid/funds/synt11", timeout=5)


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
    assert head.startswith(f"HTTP/1.0 {status}".encode()) and json.loads(body)["code"] == code


def test_the_plugin_holds_active_scrapes_at_its_declared_limit(tmp_path, monkeypatch):
    active = 0
    peak = 0
    lock = threading.Lock()

    def slow_send(adapter, request, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.3)
        with lock:
            active -= 1
        raise requests.ConnectionError("synthetic transport failure")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", slow_send)
    tickers = [f"LIM{index}11.SA" for index in range(identity.MAX_CONCURRENCY + 1)]
    with running(str(tmp_path)) as client, ThreadPoolExecutor(max_workers=len(tickers)) as pool:
        results = list(pool.map(client.fund, tickers))
    assert [status for status, _ in results] == [200] * len(tickers)
    assert peak == identity.MAX_CONCURRENCY


def test_another_method_gets_a_problem(plugin):
    status, problem, media_type = plugin.client().request("PUT", "/v1/fund_fundamentals", {"ticker": TICKER})
    assert (status, problem["code"], media_type) == (501, "unsupported_method", "application/problem+json")
    assert errors("plugin-runtime", "Problem", problem) == []


def test_a_request_that_the_host_abandons_leaves_no_traceback(tmp_path, monkeypatch, capfd, caplog):
    def slow_send(adapter, request, **kwargs):
        time.sleep(0.5)
        raise requests.ConnectionError("synthetic transport failure")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", slow_send)
    with running(str(tmp_path)) as client:
        body = json.dumps({"ticker": TICKER}).encode()
        connection = socket.create_connection(("127.0.0.1", client.port), timeout=10)
        connection.sendall(
            f"POST /v1/fund_fundamentals HTTP/1.1\r\nHost: 127.0.0.1:{client.port}\r\n"
            f"Authorization: Bearer {client.token}\r\nContent-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        connection.shutdown(socket.SHUT_RDWR)
        connection.close()
        time.sleep(1.0)
        status, manifest, _ = client.request("GET", "/v1/manifest")
    assert (status, manifest) == (200, identity.manifest())
    assert "Traceback" not in capfd.readouterr().err
    assert any(record.getMessage().startswith("request handling failed") for record in caplog.records)


def test_a_malformed_request_line_gets_a_problem_with_a_status_line(plugin):
    with socket.create_connection(("127.0.0.1", plugin.ready["port"]), timeout=10) as connection:
        connection.sendall(b"GET /v1/manifest?secret=synthetic HTTP/9.x\r\n\r\n")
        response = b""
        while chunk := connection.recv(65536):
            response += chunk
    head, _, body = response.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.0 400") and b"application/problem+json" in head
    assert json.loads(body)["code"] == "bad_request"


def test_stderr_holds_no_request_text_and_no_path(tmp_path):
    started = start(launcher_command(), handshake(tmp_path))
    client = started.client()
    client.request("GET", "/v1/unknown?secret=synthetic-value")
    client.request("POST", "/v1/fund_fundamentals", {"ticker": "SYNT11.SA.SA"})
    returncode, stdout, stderr = started.stop()
    assert returncode == 0 and stdout == b""
    assert b"synthetic-value" not in stderr and b"/v1/" not in stderr and str(tmp_path).encode() not in stderr
    assert b"GET status 404" in stderr and b"POST status 422" in stderr


def test_a_lock_path_that_cannot_be_opened_exits_with_code_3_and_no_path(tmp_path):
    started = start(launcher_command(), handshake(tmp_path, lock_path=str(tmp_path / "missing" / "plugin.lock")))
    returncode, stdout, stderr = started.stop()
    assert (started.ready, returncode, stdout) == ({}, 3, b"")
    assert str(tmp_path).encode() not in stderr and b"Traceback" not in stderr
