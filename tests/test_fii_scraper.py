"""Tests for FundsExplorer FII scraper — HTML parsing, caching, error recovery.

# TODO(sharadar): Test FII data via Sharadar provider
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from server.fii_scraper import (
    FIIData,
    _cache_path,
    _extract_indicator,
    _parse_br_number,
    _parse_pct,
    _read_cache,
    _scrape_page,
    _write_cache,
    scrape_fii,
)

# ---------------------------------------------------------------------------
# Synthetic HTML fixture
# ---------------------------------------------------------------------------

SAMPLE_HTML = """
<html>
<head>
  <link rel="canonical" href="https://www.fundsexplorer.com.br/funds/test11">
</head>
<body>
  <div class="indicators__box">
    <p>Valor Patrimonial</p>
    <b>R$ 123,45</b>
  </div>
  <div class="indicators__box">
    <p>P/VP</p>
    <b>0,91</b>
  </div>
  <div class="indicators__box">
    <p>Patrimônio Líquido</p>
    <b>2,5 B</b>
  </div>
  <div class="indicators__box">
    <p>Dividend Yield</p>
    <b>7,25%</b>
  </div>
  <div class="basicInformation__grid__box">
    <p>Segmento</p>
    <p>Logística</p>
  </div>
  <div class="informations__adm__name">
    <a href="/managers/gestora-exemplo">Gestora Exemplo</a>
  </div>
</body>
</html>
"""


def _bound_provider_fields(ticker: str) -> dict:
    bare = ticker.upper().removesuffix(".SA")
    return {
        "response_url": f"https://www.fundsexplorer.com.br/funds/{bare.lower()}",
        "provider_ticker": bare,
        "attempted_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# TestParseBrNumber
# ---------------------------------------------------------------------------


class TestParseBrNumber:
    def test_simple_decimal(self):
        assert _parse_br_number("123,45") == 123.45

    def test_thousands(self):
        assert _parse_br_number("1.234,56") == 1234.56

    def test_millions_suffix(self):
        assert _parse_br_number("7,1 M") == 7_100_000.0

    def test_billions_suffix(self):
        assert _parse_br_number("7,1 B") == 7_100_000_000.0

    def test_reais_prefix(self):
        assert _parse_br_number("R$ 123,45") == 123.45

    def test_empty_string(self):
        assert _parse_br_number("") is None

    def test_none(self):
        assert _parse_br_number(None) is None

    def test_invalid(self):
        assert _parse_br_number("abc") is None


# ---------------------------------------------------------------------------
# TestParsePct
# ---------------------------------------------------------------------------


class TestParsePct:
    def test_simple_pct(self):
        result = _parse_pct("7,25%")
        assert result is not None
        assert abs(result - 0.0725) < 1e-6

    def test_spaces(self):
        result = _parse_pct("  7,25 % ")
        assert result is not None
        assert abs(result - 0.0725) < 1e-6

    def test_empty(self):
        assert _parse_pct("") is None


# ---------------------------------------------------------------------------
# TestExtractIndicator
# ---------------------------------------------------------------------------


class TestExtractIndicator:
    def _make_soup(self, html: str):
        from bs4 import BeautifulSoup

        return BeautifulSoup(html, "html.parser")

    def test_finds_matching_label(self):
        soup = self._make_soup(SAMPLE_HTML)
        assert _extract_indicator(soup, "Valor Patrimonial") == "R$ 123,45"

    def test_case_insensitive(self):
        soup = self._make_soup(SAMPLE_HTML)
        assert _extract_indicator(soup, "valor patrimonial") == "R$ 123,45"

    def test_missing_label(self):
        soup = self._make_soup(SAMPLE_HTML)
        assert _extract_indicator(soup, "Nonexistent") is None


# ---------------------------------------------------------------------------
# TestScrapePage
# ---------------------------------------------------------------------------


class TestScrapePage:
    @patch("server.fii_scraper.requests.get")
    def test_full_html_parse(self, mock_get):
        resp = MagicMock()
        resp.status_code = 200
        resp.url = "https://www.fundsexplorer.com.br/funds/test11"
        resp.text = SAMPLE_HTML
        mock_get.return_value = resp

        data = _scrape_page("TEST11.SA")

        assert data.ticker == "TEST11.SA"
        assert data.source_url == "https://www.fundsexplorer.com.br/funds/test11"
        assert data.response_url == data.source_url
        assert data.provider_ticker == "TEST11"
        assert data.attempted_at is not None
        assert data.valor_patrimonial == 123.45
        assert data.p_vp == 0.91
        assert data.patrimonio_liquido == 2_500_000_000.0
        assert data.dy_12m is not None
        assert abs(data.dy_12m - 0.0725) < 1e-6
        assert data.segmento == "Logística"
        assert data.gestor == "Gestora Exemplo"
        assert data.error is None

    @pytest.mark.parametrize("dividend_yield", [None, "0,00%"])
    @patch("server.fii_scraper.requests.get")
    def test_preserves_ranking_value_when_display_yield_is_unavailable(self, mock_get, dividend_yield):
        resp = MagicMock()
        resp.status_code = 200
        resp.url = "https://www.fundsexplorer.com.br/funds/test11"
        yield_box = "" if dividend_yield is None else f"<b>{dividend_yield}</b>"
        resp.text = SAMPLE_HTML.replace("<b>7,25%</b>", yield_box)
        mock_get.return_value = resp

        data = _scrape_page("TEST11.SA")

        assert data.error is None
        assert data.valor_patrimonial == 123.45
        assert data.dy_12m is None
        assert "FundsExplorer 12-month dividend yield is unavailable" in data.warnings

    @pytest.mark.parametrize(
        ("response_url", "canonical_url"),
        [
            (
                "https://www.fundsexplorer.com.br/funds/samp11",
                "https://www.fundsexplorer.com.br/funds/samp11",
            ),
            (
                "https://www.fundsexplorer.com.br/funds/test11",
                "https://www.fundsexplorer.com.br/funds/samp11",
            ),
            (
                "https://www.fundsexplorer.com.br/funds/samp11",
                "https://www.fundsexplorer.com.br/funds/test11",
            ),
        ],
    )
    @patch("server.fii_scraper.requests.get")
    def test_rejects_mismatched_returned_fund_identity(self, mock_get, response_url, canonical_url):
        resp = MagicMock(status_code=200, url=response_url)
        resp.text = SAMPLE_HTML.replace(
            "https://www.fundsexplorer.com.br/funds/test11",
            canonical_url,
        )
        mock_get.return_value = resp

        data = _scrape_page("TEST11.SA")

        assert data.error == "Provider page identity is unavailable or mismatched"
        assert data.valor_patrimonial is None
        assert data.fetched_at is None

    @patch("server.fii_scraper.requests.get")
    def test_rejects_generic_indicator_page_without_returned_identity(self, mock_get):
        resp = MagicMock(status_code=200, url="https://www.fundsexplorer.com.br/funds/test11")
        resp.text = SAMPLE_HTML.replace(
            '<link rel="canonical" href="https://www.fundsexplorer.com.br/funds/test11">',
            "",
        )
        mock_get.return_value = resp

        data = _scrape_page("TEST11.SA")

        assert data.error == "Provider page identity is unavailable or mismatched"
        assert data.valor_patrimonial is None
        assert data.fetched_at is None

    @patch("server.fii_scraper.requests.get")
    def test_http_error(self, mock_get):
        resp = MagicMock()
        resp.status_code = 404
        mock_get.return_value = resp

        data = _scrape_page("FAKE11.SA")
        assert data.error == "HTTP 404"

    @patch("server.fii_scraper.requests.get")
    def test_network_exception(self, mock_get):
        import requests

        mock_get.side_effect = requests.RequestException("timeout")

        data = _scrape_page("TEST11.SA")
        assert data.error is not None
        assert "Network provider failure" in data.error
        assert data.attempted_at is not None
        assert data.fetched_at is None

    @patch("server.fii_scraper.requests.get")
    def test_sa_suffix_stripped_from_url(self, mock_get):
        resp = MagicMock()
        resp.status_code = 200
        resp.text = "<html></html>"
        mock_get.return_value = resp

        _scrape_page("TEST11.SA")

        call_url = mock_get.call_args[0][0]
        assert ".SA" not in call_url
        assert "test11" in call_url


# ---------------------------------------------------------------------------
# TestCache
# ---------------------------------------------------------------------------


class TestCache:
    @pytest.mark.parametrize("field", ["segmento", "gestor"])
    def test_rejects_unsafe_provider_display_metadata(self, tmp_path, field):
        result = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=123.45,
            dy_12m=0.0725,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **_bound_provider_fields("TEST11.SA"),
            **{field: "Provider\nInjected"},
        )

        with pytest.raises(ValueError, match="invalid FII provider observation"):
            _write_cache(str(tmp_path), result)

    def test_write_read_cycle(self, tmp_path):
        data_dir = str(tmp_path)
        result = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=123.45,
            dy_12m=0.0725,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **_bound_provider_fields("TEST11.SA"),
        )
        _write_cache(data_dir, result)
        cached = _read_cache(data_dir, "TEST11.SA")
        assert cached is not None
        assert cached.valor_patrimonial == 123.45
        assert list((_cache_path(data_dir, "TEST11.SA").parent).glob("*.tmp")) == []

    def test_write_read_cycle_preserves_value_without_display_yield(self, tmp_path):
        data_dir = str(tmp_path)
        result = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=123.45,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            warnings=["FundsExplorer 12-month dividend yield is unavailable"],
            **_bound_provider_fields("TEST11.SA"),
        )

        _write_cache(data_dir, result)
        cached = _read_cache(data_dir, "TEST11.SA")

        assert cached is not None
        assert cached.valor_patrimonial == 123.45
        assert cached.dy_12m is None
        assert cached.warnings == result.warnings

    def test_legacy_cache_without_returned_identity_is_rejected(self, tmp_path):
        path = _cache_path(str(tmp_path), "TEST11.SA")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "ticker": "TEST11.SA",
                    "source_url": "https://www.fundsexplorer.com.br/funds/test11",
                    "valor_patrimonial": 123.45,
                    "dy_12m": 0.0725,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "error": None,
                }
            )
        )

        cached = _read_cache(str(tmp_path), "TEST11.SA")

        assert cached is None

    def test_expired_returns_none(self, tmp_path):
        data_dir = str(tmp_path)
        expired_time = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        result = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=100.0,
            dy_12m=0.08,
            fetched_at=expired_time,
            **_bound_provider_fields("TEST11.SA"),
        )
        path = _cache_path(data_dir, "TEST11.SA")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result.to_dict()))
        assert _read_cache(data_dir, "TEST11.SA") is None

    def test_missing_returns_none(self, tmp_path):
        assert _read_cache(str(tmp_path), "MISSING11") is None

    def test_corrupted_json_returns_none(self, tmp_path):
        data_dir = str(tmp_path)
        path = _cache_path(data_dir, "BAD11")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not valid json{{{")
        assert _read_cache(data_dir, "BAD11") is None

    def test_cache_path_rejects_traversal_ticker(self, tmp_path):
        """F-R1-1: FII cache path has defense-in-depth allowlisting."""
        with pytest.raises(ValueError, match="FII ticker"):
            _cache_path(str(tmp_path), "../../etc/passwd")

    def test_cache_path_rejects_repeated_exchange_suffix(self, tmp_path):
        with pytest.raises(ValueError, match="uppercase letters/digits"):
            _cache_path(str(tmp_path), "TEST11.SA.SA")


# ---------------------------------------------------------------------------
# TestScrapeFii (integration of cache + scrape)
# ---------------------------------------------------------------------------


class TestScrapeFii:
    @patch("server.fii_scraper.requests.get")
    def test_wrong_fund_http_200_is_not_cached(self, mock_get, tmp_path):
        resp = MagicMock(
            status_code=200,
            url="https://www.fundsexplorer.com.br/funds/samp11",
        )
        resp.text = SAMPLE_HTML.replace(
            "https://www.fundsexplorer.com.br/funds/test11",
            "https://www.fundsexplorer.com.br/funds/samp11",
        )
        mock_get.return_value = resp

        result = scrape_fii("TEST11.SA", str(tmp_path))

        assert result.error == "Provider page identity is unavailable or mismatched"
        assert _read_cache(str(tmp_path), "TEST11.SA") is None

    def test_uses_cache_if_fresh(self, tmp_path):
        data_dir = str(tmp_path)
        result = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=123.45,
            dy_12m=0.0725,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **_bound_provider_fields("TEST11.SA"),
        )
        _write_cache(data_dir, result)

        # Should return cache without calling _scrape_page
        with patch("server.fii_scraper._scrape_page") as mock_scrape:
            cached = scrape_fii("TEST11.SA", data_dir)
            mock_scrape.assert_not_called()
            assert cached.valor_patrimonial == 123.45

    @pytest.mark.parametrize(
        "poisoned_field",
        ["fetched_at", "valor_patrimonial", "p_vp", "dy_12m", "patrimonio_liquido"],
    )
    @patch("server.fii_scraper._scrape_page")
    def test_replaces_future_or_boolean_cached_observation(self, mock_scrape, tmp_path, poisoned_field):
        data_dir = str(tmp_path)
        cached = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=123.45,
            p_vp=0.91,
            dy_12m=0.0725,
            patrimonio_liquido=2_500_000_000.0,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **_bound_provider_fields("TEST11.SA"),
        )
        if poisoned_field == "fetched_at":
            cached.fetched_at = (datetime.now(timezone.utc) + timedelta(minutes=4)).isoformat()
        else:
            setattr(cached, poisoned_field, True)
        path = _cache_path(data_dir, cached.ticker)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cached.to_dict()))
        replacement = FIIData(
            ticker="TEST11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/test11",
            valor_patrimonial=200.0,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **_bound_provider_fields("TEST11.SA"),
        )
        mock_scrape.return_value = replacement

        result = scrape_fii("TEST11.SA", data_dir)

        mock_scrape.assert_called_once_with("TEST11.SA")
        assert result.valor_patrimonial == 200.0
        assert _read_cache(data_dir, "TEST11.SA").valor_patrimonial == 200.0

    @patch("server.fii_scraper._scrape_page")
    def test_fetches_on_cache_miss(self, mock_scrape, tmp_path):
        data_dir = str(tmp_path)
        mock_scrape.return_value = FIIData(
            ticker="NEW11.SA",
            source_url="https://www.fundsexplorer.com.br/funds/new11",
            valor_patrimonial=200.0,
            dy_12m=0.08,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **_bound_provider_fields("NEW11.SA"),
        )

        result = scrape_fii("NEW11.SA", data_dir)
        mock_scrape.assert_called_once()
        assert result.valor_patrimonial == 200.0
        # Should have written to cache
        assert _read_cache(data_dir, "NEW11.SA") is not None

    @patch("server.fii_scraper._scrape_page")
    def test_no_cache_on_error(self, mock_scrape, tmp_path):
        data_dir = str(tmp_path)
        mock_scrape.return_value = FIIData(
            ticker="ERR11.SA",
            error="HTTP 500",
        )

        result = scrape_fii("ERR11.SA", data_dir)
        assert result.error == "HTTP 500"
        # Should NOT have written to cache
        assert _read_cache(data_dir, "ERR11.SA") is None

    def test_rejects_cache_with_mismatched_ticker_or_nonfinite_values(self, tmp_path):
        path = _cache_path(str(tmp_path), "TEST11.SA")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            '{"ticker":"OTHER11.SA","source_url":"https://www.fundsexplorer.com.br/funds/test11",'
            '"valor_patrimonial":NaN,"dy_12m":0.08,"fetched_at":"2099-01-01T00:00:00+00:00"}'
        )

        assert _read_cache(str(tmp_path), "TEST11.SA") is None
