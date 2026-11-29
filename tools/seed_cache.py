"""Write one fresh synthetic raw-cache entry, so a frozen plug-in answers without a network call."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.fii_scraper import FIIData, _cache_path, _valid_fii_observation, expected_fii_source_url  # noqa: E402

VALUES = {
    "valor_patrimonial": 98.76,
    "p_vp": 1.02,
    "segmento": "Lajes Corporativas",
    "gestor": "Gestora Sintética Ltda",
    "dy_12m": 0.0915,
    "patrimonio_liquido": 1500000000.0,
}


EXPECTED_DECIMALS = {
    "valor_patrimonial": "98.76",
    "p_vp": "1.02",
    "dy_12m": "0.0915",
    "patrimonio_liquido": "1500000000.0",
}


def expected_response(record: FIIData) -> dict:
    return {
        "ticker": record.ticker,
        "source_url": record.source_url,
        "response_url": record.response_url,
        "provider_ticker": record.provider_ticker,
        "segmento": VALUES["segmento"],
        "gestor": VALUES["gestor"],
        "error": None,
        "warnings": [],
        "attempted_at": record.attempted_at.removesuffix("+00:00") + "Z",
        "fetched_at": record.fetched_at.removesuffix("+00:00") + "Z",
        **EXPECTED_DECIMALS,
    }


def seed(cache_dir: str, ticker: str) -> FIIData:
    observed = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
    url = expected_fii_source_url(ticker)
    record = FIIData(
        ticker=ticker,
        source_url=url,
        response_url=url,
        provider_ticker=ticker.upper().removesuffix(".SA"),
        attempted_at=observed,
        fetched_at=observed,
        **VALUES,
    )
    if not _valid_fii_observation(record, ticker):
        raise SystemExit("the synthetic cache entry is not valid; the plug-in would fetch the live page")
    path = _cache_path(cache_dir, ticker)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record.to_dict(), sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    return record
