import hashlib
import json
from dataclasses import dataclass, field
from dataclasses import fields as dataclass_fields
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from threading import Thread

import pytest
import requests

from meridian_provider_fii import identity
from server.fii_scraper import FIIData, scrape_fii
from tests.support import fakes
from tests.support.contract_schema import errors
from tests.support.fakes import FakeTransport, FrozenClock, Reply
from tests.support.host_model import DECIMAL_FIELDS, plugin_outcome, reference_outcome
from tests.support.pages import br_number, fund_url, page, seeded_values
from tests.support.plugin_server import running

TICKER = "SYNT11.SA"
HOST_FALLBACK_ATTEMPTED_AT = "2000-01-01T00:00:00+00:00"
URL = fund_url(TICKER)


def ok(**overrides) -> Reply:
    return Reply(status=200, url=URL, html=page(TICKER, **overrides))


@dataclass(frozen=True)
class Step:
    reply: Reply
    advance: timedelta = timedelta(0)
    problem: str | None = None


@dataclass(frozen=True)
class Case:
    name: str
    steps: tuple[Step, ...]
    ticker: str = TICKER
    seed: bytes | None = None
    by_url: dict = field(default_factory=dict)


def _provenance_without_time(payload: dict) -> dict:
    return {key: value for key, value in payload["provenance"].items() if key != "retrieved_at"}


def _expected_provenance(payload: dict) -> dict:
    data = {key: value for key, value in payload.items() if key not in {"provenance", "observations"}}
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return {
        "provider_plugin": identity.PROVIDER_PLUGIN,
        "source": "fundsexplorer",
        "identity": payload["source_url"],
        "source_fetched_at": payload["fetched_at"] if payload["error"] is None else None,
        "sha256": hashlib.sha256(canonical).hexdigest(),
    }


def _cache_files(root: Path) -> dict[str, bytes]:
    folder = root / "cache" / "fii"
    return {path.name: path.read_bytes() for path in sorted(folder.glob("*"))} if folder.exists() else {}


class Parity:
    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.transport = FakeTransport()
        self.clock = FrozenClock(fakes.START)
        fakes.install(monkeypatch, self.transport, self.clock)
        self.reference_dir = tmp_path / "reference"
        self.plugin_dir = tmp_path / "plugin"
        self.reference_dir.mkdir()
        self.plugin_dir.mkdir()

    def seed(self, ticker: str, content: bytes) -> None:
        name = ticker.upper().removesuffix(".SA") + ".json"
        for root in (self.reference_dir, self.plugin_dir):
            (root / "cache" / "fii").mkdir(parents=True, exist_ok=True)
            (root / "cache" / "fii" / name).write_bytes(content)

    def compare(self, client, ticker: str, problem: str | None = None) -> tuple[FIIData | None, int, dict]:
        host_attempted_at = HOST_FALLBACK_ATTEMPTED_AT
        captured: list[FIIData] = []

        def call() -> FIIData:
            captured.append(scrape_fii(ticker, str(self.reference_dir)))
            return captured[0]

        before = len(self.transport.calls)
        expected = reference_outcome(call, host_attempted_at)
        reference_calls = len(self.transport.calls) - before
        status, payload = client.fund(ticker)
        plugin_calls = len(self.transport.calls) - before - reference_calls

        assert plugin_outcome(status, payload, ticker, host_attempted_at) == expected
        assert plugin_calls == reference_calls
        assert _cache_files(self.plugin_dir) == _cache_files(self.reference_dir)
        if status == 200:
            assert set(payload) == {item.name for item in dataclass_fields(FIIData)} | {"provenance", "observations"}
            assert errors("market-data", "FundResponse", payload) == []
            assert _provenance_without_time(payload) == _expected_provenance(payload)
            reference = captured[0]
            for name in DECIMAL_FIELDS:
                value = getattr(reference, name)
                finite = isinstance(value, float) and value == value and abs(value) != float("inf")
                assert payload[name] == (format(Decimal(repr(value)), "f") if finite else None)
        else:
            assert errors("plugin-runtime", "Problem", payload) == []
            assert payload["code"] == problem
        if problem is not None:
            assert status != 200 and expected.status == "unavailable"
        return (captured[0] if captured else None), status, payload

    def run(self, case: Case) -> None:
        if case.seed is not None:
            self.seed(case.ticker, case.seed)
        self.transport.by_url = case.by_url
        with running(str(self.plugin_dir)) as client:
            for step in case.steps:
                self.clock.advance(step.advance)
                self.transport.reply = step.reply
                self.compare(client, case.ticker, step.problem)


def _one(name: str, reply: Reply, problem: str | None = None, ticker: str = TICKER) -> Case:
    return Case(name, (Step(reply, problem=problem),), ticker=ticker)


def _cached(**fields) -> bytes:
    record = {
        "ticker": TICKER,
        "source_url": URL,
        "response_url": URL,
        "provider_ticker": "SYNT11",
        "valor_patrimonial": 98.76,
        "p_vp": 1.02,
        "segmento": "Lajes Corporativas",
        "gestor": "Gestora Sintética Ltda",
        "dy_12m": 0.0915,
        "patrimonio_liquido": 1500000000.0,
        "attempted_at": "2026-11-02T11:00:00+00:00",
        "fetched_at": "2026-11-02T11:00:00+00:00",
        "error": None,
        "warnings": [],
    }
    record.update(fields)
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"


CASES = [
    _one("full page", ok()),
    _one("bare ticker", Reply(url=fund_url("SYNT11"), html=page("SYNT11")), ticker="SYNT11"),
    _one("million suffix and thousands", ok(valor_patrimonial="R$ 1.234,56", patrimonio_liquido="850,3 M")),
    _one("plain integers", ok(valor_patrimonial="100", p_vp="1", patrimonio_liquido="2 B", dividend_yield="12%")),
    _one("tiny and huge decimals", ok(valor_patrimonial="10.000.000.000.000.000", dividend_yield="0,001%")),
    _one("missing dividend yield", ok(dividend_yield=None)),
    _one("zero dividend yield", ok(dividend_yield="0,00%")),
    _one("dividend yield over 100 percent", ok(dividend_yield="150,00%")),
    _one("missing book value", ok(valor_patrimonial=None)),
    _one("zero book value", ok(valor_patrimonial="0,00")),
    _one("negative book value", ok(valor_patrimonial="-3,50")),
    _one("infinite book value", ok(valor_patrimonial="inf")),
    _one("nan book value", ok(valor_patrimonial="nan")),
    _one("negative price to book", ok(p_vp="-1,00")),
    _one("nan price to book", ok(p_vp="nan")),
    _one("missing net assets", ok(patrimonio_liquido=None)),
    _one("negative net assets", ok(patrimonio_liquido="-5")),
    _one("unparsable numbers", ok(p_vp="n/d", patrimonio_liquido="--", dividend_yield="x%")),
    _one("manager without link", ok(gestor_link=False)),
    _one("no segment and no manager", ok(segmento=None, gestor=None)),
    _one("empty segment", ok(segmento="")),
    _one("segment with a line break", ok(segmento="Lajes\nCorporativas"), problem="source_invalid"),
    _one("manager longer than 200 characters", ok(gestor="G" * 201), problem="source_invalid"),
    _one("http 403", Reply(status=403, url=URL)),
    _one("http 404", Reply(status=404, url=URL)),
    _one("http 500", Reply(status=500, url=URL)),
    _one("missing canonical link", ok(canonical=None)),
    _one("canonical link of another fund", ok(canonical=fund_url("OTHR11"))),
    _one("final url of another fund", Reply(url=fund_url("OTHR11"), html=page(TICKER))),
    _one("final url with a query", Reply(url=URL + "?ref=1", html=page(TICKER))),
    _one("connection error", Reply(raises=requests.ConnectionError)),
    _one("timeout", Reply(raises=requests.Timeout)),
    _one("parse fault", Reply(raises=RuntimeError)),
    _one("ticker that the cache path rejects", Reply(), problem="invalid_ticker", ticker="SYNT11.SA.SA"),
    Case(
        "cache hit, then expiry after 24 hours",
        (
            Step(ok()),
            Step(ok(valor_patrimonial="R$ 50,00"), advance=timedelta(hours=1)),
            Step(ok(valor_patrimonial="R$ 50,00"), advance=timedelta(hours=23, seconds=1)),
            Step(ok(valor_patrimonial="R$ 60,00"), advance=timedelta(seconds=1)),
        ),
    ),
    Case("error is not cached", (Step(Reply(status=500, url=URL)), Step(ok(), advance=timedelta(minutes=1)))),
    Case("fresh cache entry", (Step(Reply(status=500, url=URL)),), seed=_cached()),
    Case("stale cache entry", (Step(ok()),), seed=_cached(fetched_at="2026-11-01T11:59:59+00:00")),
    Case("future cache entry", (Step(ok()),), seed=_cached(fetched_at="2026-11-02T12:04:00+00:00")),
    Case("corrupt cache entry", (Step(ok()),), seed=b"not json{{"),
    Case("cache entry of another fund", (Step(ok()),), seed=_cached(ticker="OTHR11.SA")),
    Case("boolean in a cache entry", (Step(ok()),), seed=_cached(p_vp=True)),
]


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_plugin_over_http_equals_the_in_tree_path(case, tmp_path, monkeypatch):
    Parity(tmp_path, monkeypatch).run(case)


@pytest.mark.parametrize("field", ["valor_patrimonial", "p_vp", "patrimonio_liquido"])
def test_seeded_numbers_round_trip_exactly(field, tmp_path, monkeypatch):
    parity = Parity(tmp_path, monkeypatch)
    with running(str(parity.plugin_dir)) as client:
        for value in seeded_values(200):
            parity.transport.reply = ok(**{field: value})
            parity.clock.advance(timedelta(hours=25))
            parity.compare(client, TICKER)


def test_seeded_dividend_yields_round_trip_exactly(tmp_path, monkeypatch):
    parity = Parity(tmp_path, monkeypatch)
    with running(str(parity.plugin_dir)) as client:
        for value in seeded_values(200, seed=7):
            parity.transport.reply = ok(dividend_yield=f"{value.split(' ')[0]}%")
            parity.clock.advance(timedelta(hours=25))
            parity.compare(client, TICKER)


def test_parallel_calls_equal_the_in_tree_path(tmp_path, monkeypatch):
    parity = Parity(tmp_path, monkeypatch)
    tickers = [f"PAR{index}11.SA" for index in range(8)]
    parity.transport.by_url = {
        fund_url(ticker): Reply(url=fund_url(ticker), html=page(ticker, valor_patrimonial=br_number(index + 10, "25")))
        for index, ticker in enumerate(tickers)
    }
    host_attempted_at = HOST_FALLBACK_ATTEMPTED_AT
    expected = {
        ticker: reference_outcome(
            lambda ticker=ticker: scrape_fii(ticker, str(parity.reference_dir)), host_attempted_at
        )
        for ticker in tickers
    }
    replies: dict = {}
    with running(str(parity.plugin_dir)) as client:
        threads = [Thread(target=lambda t=ticker: replies.__setitem__(t, client.fund(t))) for ticker in tickers]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    for ticker in tickers:
        status, payload = replies[ticker]
        assert plugin_outcome(status, payload, ticker, host_attempted_at) == expected[ticker]
    assert _cache_files(parity.plugin_dir) == _cache_files(parity.reference_dir)


@pytest.mark.parametrize(
    "fields",
    [
        {"valor_patrimonial": 100},
        {"fetched_at": "2026-11-02T11:00:00.500000+00:00"},
        {"fetched_at": "2026-11-02T08:00:00-03:00"},
        {"attempted_at": "2026-11-02T11:00:00.500000+00:00"},
    ],
    ids=["integer value", "fractional seconds", "other offset", "fractional attempted_at"],
)
def test_a_cache_entry_that_the_scraper_never_writes_fails_closed(fields, tmp_path, monkeypatch):
    parity = Parity(tmp_path, monkeypatch)
    parity.seed(TICKER, _cached(**fields))
    reference = scrape_fii(TICKER, str(parity.reference_dir))
    assert reference.error is None and all(getattr(reference, key) == value for key, value in fields.items())
    with running(str(parity.plugin_dir)) as client:
        status, payload = client.fund(TICKER)
    assert (status, payload["code"]) == (502, "source_invalid")
    assert parity.transport.calls == []


def test_a_lower_case_ticker_fails_closed(tmp_path, monkeypatch):
    parity = Parity(tmp_path, monkeypatch)
    parity.transport.reply = ok()
    assert scrape_fii("synt11.sa", str(parity.reference_dir)).error is None
    with running(str(parity.plugin_dir)) as client:
        status, payload = client.fund("synt11.sa")
    assert (status, payload["code"]) == (422, "invalid_request")
    assert len(parity.transport.calls) == 1
