import math
from collections.abc import Callable
from dataclasses import dataclass, fields

from server.fii_scraper import FIIData, _valid_fii_observation, fii_observation_sha256

DECIMAL_FIELDS = frozenset({"valor_patrimonial", "p_vp", "dy_12m", "patrimonio_liquido"})
TIMESTAMP_FIELDS = frozenset({"attempted_at", "fetched_at"})


@dataclass(frozen=True)
class Outcome:
    status: str
    attempted_at: str | None
    source_fetched_at: str | None
    sha256: str | None
    fields: tuple | None


def decode(payload: dict) -> FIIData:
    values = {}
    for item in fields(FIIData):
        value = payload[item.name]
        if value is not None and item.name in DECIMAL_FIELDS:
            value = float(value)
        elif value is not None and item.name in TIMESTAMP_FIELDS:
            value = value.removesuffix("Z") + "+00:00"
        elif item.name == "warnings":
            value = list(value)
        values[item.name] = value
    return FIIData(**values)


def _comparable(result: FIIData) -> tuple:
    values = []
    for key, value in result.to_dict().items():
        if key in DECIMAL_FIELDS and isinstance(value, float) and not math.isfinite(value):
            value = None
        values.append((key, tuple(value) if isinstance(value, list) else value))
    return tuple(values)


def _from_result(result: FIIData, host_attempted_at: str) -> Outcome:
    if result.error is None:
        return Outcome(
            "observed",
            result.attempted_at or host_attempted_at,
            result.fetched_at,
            fii_observation_sha256(result),
            _comparable(result),
        )
    return Outcome("unavailable", result.attempted_at or host_attempted_at, None, None, _comparable(result))


def reference_outcome(call: Callable[[], FIIData], host_attempted_at: str) -> Outcome:
    try:
        result = call()
    except Exception:
        return Outcome("unavailable", host_attempted_at, None, None, None)
    return _from_result(result, host_attempted_at)


def plugin_outcome(status: int, payload: dict, ticker: str, host_attempted_at: str) -> Outcome:
    if status != 200:
        return Outcome("unavailable", host_attempted_at, None, None, None)
    result = decode(payload)
    if result.error is None and not _valid_fii_observation(result, ticker):
        return Outcome("unavailable", host_attempted_at, None, None, None)
    return _from_result(result, host_attempted_at)
