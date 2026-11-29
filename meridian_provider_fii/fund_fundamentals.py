import hashlib
import json
import math
import re
from dataclasses import fields
from datetime import UTC, datetime
from decimal import Decimal

from meridian_provider_fii.identity import PROVIDER_PLUGIN
from meridian_provider_fii.problems import Problem, source_invalid
from server.fii_scraper import FIIData, _cache_path, scrape_fii

TICKER = re.compile(r"[A-Z0-9.\-^]{1,32}", re.ASCII)
DECIMAL_FIELDS = frozenset({"valor_patrimonial", "p_vp", "dy_12m", "patrimonio_liquido"})
TIMESTAMP_FIELDS = frozenset({"attempted_at", "fetched_at"})
SCRAPER_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", re.ASCII)
SOURCE = "fundsexplorer"


def _decimal(value: object) -> str | None:
    if value is None:
        return None
    if type(value) is not float:
        raise source_invalid()
    if not math.isfinite(value):
        return None
    return format(Decimal(repr(value)), "f")


def _timestamp(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or SCRAPER_TIMESTAMP.fullmatch(value) is None:
        raise source_invalid()
    return value.removesuffix("+00:00") + "Z"


def _text(value: object) -> str | None:
    if value is not None and not isinstance(value, str):
        raise source_invalid()
    return value


def _warnings(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise source_invalid()
    return list(value)


def encode(result: FIIData) -> dict:
    data: dict = {}
    for field in fields(FIIData):
        value = getattr(result, field.name)
        if field.name in DECIMAL_FIELDS:
            data[field.name] = _decimal(value)
        elif field.name in TIMESTAMP_FIELDS:
            data[field.name] = _timestamp(value)
        elif field.name == "warnings":
            data[field.name] = _warnings(value)
        else:
            data[field.name] = _text(value)
    return data


def _canonical_sha256(data: dict) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _ticker(body: object) -> str:
    if not isinstance(body, dict) or set(body) != {"ticker"}:
        raise Problem(422, "invalid_request")
    ticker = body["ticker"]
    if not isinstance(ticker, str) or TICKER.fullmatch(ticker) is None:
        raise Problem(422, "invalid_request")
    return ticker


def fund_fundamentals(body: object, cache_dir: str) -> dict:
    ticker = _ticker(body)
    try:
        _cache_path(cache_dir, ticker)
    except ValueError:
        raise Problem(422, "invalid_ticker") from None
    try:
        result = scrape_fii(ticker, cache_dir)
    except ValueError:
        raise source_invalid() from None
    data = encode(result)
    provenance = {
        "provider_plugin": dict(PROVIDER_PLUGIN),
        "source": SOURCE,
        "identity": data["source_url"],
        "source_fetched_at": data["fetched_at"] if data["error"] is None else None,
        "retrieved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sha256": _canonical_sha256(data),
    }
    return {**data, "provenance": provenance, "observations": []}
