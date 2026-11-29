"""
FundsExplorer.com.br scraper for Brazilian FII (Fundo de Investimento Imobiliário) data.

Extracts:
  - Valor Patrimonial per cota
  - P/VP
  - Segmento
  - Gestora (fund manager)
  - Dividend Yield (12M)
  - Patrimônio Líquido

Caches results in data/cache/fii/{TICKER}.json with 24h TTL.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from server.stock_selection_contract import is_valid_optional_display_text

logger = logging.getLogger(__name__)

CACHE_DIR = "cache/fii"
CACHE_TTL_HOURS = 24
BASE_URL = "https://www.fundsexplorer.com.br/funds"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_FII_CACHE_TICKER_RE = re.compile(r"^[A-Z0-9]+$")
_MAX_FII_CACHE_TICKER_LENGTH = 20


def expected_fii_source_url(ticker: str) -> str:
    """Return the only FundsExplorer page allowed to identify ``ticker``."""
    return f"{BASE_URL}/{ticker.upper().removesuffix('.SA').lower()}"


def _expected_source_url(ticker: str) -> str:
    """Backward-compatible internal alias for the public identity helper."""
    return expected_fii_source_url(ticker)


def _normalized_fii_page_url(value: object) -> str | None:
    """Normalize one exact FundsExplorer fund URL or reject it."""
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.port is not None:
            return None
    except ValueError:
        return None
    path_parts = [part for part in parsed.path.split("/") if part]
    if (
        parsed.scheme.lower() != "https"
        or parsed.hostname is None
        or parsed.hostname.lower() != "www.fundsexplorer.com.br"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or len(path_parts) != 2
        or path_parts[0].lower() != "funds"
        or _FII_CACHE_TICKER_RE.fullmatch(path_parts[1].upper()) is None
    ):
        return None
    return expected_fii_source_url(path_parts[1])


def _returned_page_identity(soup: BeautifulSoup, response_url: str) -> tuple[str, str] | None:
    """Extract provider-returned fund identity from the canonical page URL."""
    canonical = soup.select_one('link[rel~="canonical"][href]')
    if canonical is None:
        return None
    normalized = _normalized_fii_page_url(urljoin(response_url, str(canonical.get("href", ""))))
    if normalized is None:
        return None
    ticker = normalized.rsplit("/", 1)[-1].upper()
    return normalized, ticker


@dataclass
class FIIData:
    ticker: str
    source_url: str | None = None
    response_url: str | None = None
    provider_ticker: str | None = None
    valor_patrimonial: float | None = None  # VP per cota (R$)
    p_vp: float | None = None
    segmento: str | None = None
    gestor: str | None = None
    dy_12m: float | None = None
    patrimonio_liquido: float | None = None
    attempted_at: str | None = None
    fetched_at: str | None = None
    error: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


def fii_observation_sha256(result: FIIData) -> str:
    """Hash the exact normalized FII observation carried into screening."""
    encoded = json.dumps(
        result.to_dict(),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_br_number(text: str) -> float | None:
    """Parse Brazilian-formatted numbers (e.g., '123,45' → 123.45, '7,1 B' → 7_100_000_000)."""
    if not text:
        return None
    text = text.strip()
    # Remove R$ prefix
    text = re.sub(r"R\$\s*", "", text)
    # Handle suffixes like B (bilhões), M (milhões)
    multiplier = 1
    if text.endswith("B"):
        multiplier = 1_000_000_000
        text = text[:-1].strip()
    elif text.endswith("M"):
        multiplier = 1_000_000
        text = text[:-1].strip()
    # Remove dots (thousand separators) and replace comma with period
    text = text.replace(".", "").replace(",", ".")
    try:
        return float(text) * multiplier
    except (ValueError, TypeError):
        return None


def _parse_pct(text: str) -> float | None:
    """Parse percentage string like '7,25%' → 0.0725."""
    if not text:
        return None
    text = text.strip().rstrip("%").strip()
    val = _parse_br_number(text)
    if val is not None:
        return round(val / 100, 6)
    return None


def _extract_indicator(soup: BeautifulSoup, label: str) -> str | None:
    """Extract value from an indicators__box by its label text.

    FundsExplorer indicator boxes follow the pattern:
      ``<div class="indicators__box"><p>Label</p><b>Value</b></div>``

    Searches all ``.indicators__box`` elements for one whose first ``<p>``
    contains the label (case-insensitive). Returns the ``<b>`` tag text.
    """
    for box in soup.select(".indicators__box"):
        ps = box.find_all("p")
        if ps and label.lower() in ps[0].get_text(strip=True).lower():
            # Value is in the <b> tag
            b = box.find("b")
            if b:
                return b.get_text(strip=True)
    return None


def _scrape_page(ticker: str) -> FIIData:
    """Scrape FII data from FundsExplorer.com.br.

    Expected page structure:
      - ``.indicators__box`` divs for VP, P/VP, Patrimônio Líquido, DY
      - ``.basicInformation__grid__box`` for Segmento
      - ``.informations__adm__name`` for Gestora (fund manager)

    The .SA suffix is stripped before constructing the URL (FundsExplorer
    uses bare ticker codes like ``test11``, not ``TEST11.SA``).
    """
    # Remove .SA suffix if present
    clean_ticker = ticker.upper().removesuffix(".SA")
    url = _expected_source_url(clean_ticker)

    result = FIIData(
        ticker=ticker,
        source_url=url,
        attempted_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )

    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15)
        result.response_url = _normalized_fii_page_url(getattr(resp, "url", None))
        if resp.status_code != 200:
            result.error = f"HTTP {resp.status_code}"
            return result

        soup = BeautifulSoup(resp.text, "html.parser")
        returned_identity = _returned_page_identity(soup, str(getattr(resp, "url", "")))
        if result.response_url != url or returned_identity is None or returned_identity[0] != url:
            result.error = "Provider page identity is unavailable or mismatched"
            return result
        result.provider_ticker = returned_identity[1]

        # --- Indicators boxes (top section) ---
        # Valor Patrimonial
        vp_text = _extract_indicator(soup, "Valor Patrimonial")
        if vp_text:
            result.valor_patrimonial = _parse_br_number(vp_text)

        # P/VP
        pvp_text = _extract_indicator(soup, "P/VP")
        if pvp_text:
            result.p_vp = _parse_br_number(pvp_text)

        # Patrimônio Líquido
        pl_text = _extract_indicator(soup, "Patrimônio Líquido")
        if pl_text:
            result.patrimonio_liquido = _parse_br_number(pl_text)

        # Dividend Yield (12M)
        dy_text = _extract_indicator(soup, "Dividend Yield")
        if dy_text:
            result.dy_12m = _parse_pct(dy_text)

        # --- Basic Information section ---
        for box in soup.select(".basicInformation__grid__box"):
            ps = box.find_all("p")
            if len(ps) >= 2:
                label = ps[0].get_text(strip=True).lower()
                value = ps[1].get_text(strip=True)
                if label == "segmento":
                    result.segmento = value

        # --- Gestora section ---
        gestora_el = soup.select_one(".informations__adm__name a")
        if gestora_el:
            result.gestor = gestora_el.get_text(strip=True)
        else:
            gestora_el = soup.select_one(".informations__adm__name")
            if gestora_el:
                result.gestor = gestora_el.get_text(strip=True)

        result.fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if (
            result.valor_patrimonial is None
            or not math.isfinite(result.valor_patrimonial)
            or result.valor_patrimonial <= 0
        ):
            result.error = "Required FII ranking field is unavailable"
        if result.dy_12m is None or not math.isfinite(result.dy_12m) or not 0 < result.dy_12m <= 1:
            result.dy_12m = None
            result.warnings.append("FundsExplorer 12-month dividend yield is unavailable")
        if result.p_vp is not None and (not math.isfinite(result.p_vp) or result.p_vp <= 0):
            result.p_vp = None
            result.warnings.append("FundsExplorer published P/VP is unavailable")
        if result.patrimonio_liquido is not None and (
            not math.isfinite(result.patrimonio_liquido) or result.patrimonio_liquido <= 0
        ):
            result.patrimonio_liquido = None
            result.warnings.append("FundsExplorer net assets are unavailable")

    except requests.RequestException as exc:
        result.error = f"Network provider failure ({type(exc).__name__})"
    except Exception as exc:
        result.error = f"Provider parse failure ({type(exc).__name__})"
        logger.warning("FII scrape failed for %s (exception_type=%s)", ticker, type(exc).__name__)

    return result


def _cache_path(data_dir: str, ticker: str) -> Path:
    clean = ticker.upper().removesuffix(".SA")
    if not clean or len(clean) > _MAX_FII_CACHE_TICKER_LENGTH or not _FII_CACHE_TICKER_RE.match(clean):
        raise ValueError(f"FII ticker must be 1-{_MAX_FII_CACHE_TICKER_LENGTH} uppercase letters/digits")
    cache_root = (Path(data_dir) / CACHE_DIR).resolve()
    path = (cache_root / f"{clean}.json").resolve()
    if not path.is_relative_to(cache_root):
        raise ValueError(f"FII cache path for ticker {ticker!r} escapes {cache_root}")
    return path


def _read_cache(data_dir: str, ticker: str) -> FIIData | None:
    path = _cache_path(data_dir, ticker)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        result = FIIData(**{k: v for k, v in data.items() if k in FIIData.__dataclass_fields__})
        return result if _valid_fii_observation(result, ticker) else None
    except Exception:
        return None


def _write_cache(data_dir: str, result: FIIData):
    """Atomically publish one successful provider observation."""
    if not _valid_fii_observation(result, result.ticker):
        raise ValueError("Refusing to cache an invalid FII provider observation")
    path = _cache_path(data_dir, result.ticker)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(result.to_dict(), handle, default=str, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def scrape_fii(ticker: str, data_dir: str = "./data") -> FIIData:
    """Scrape FII data from FundsExplorer with 24h cache."""
    cached = _read_cache(data_dir, ticker)
    if cached is not None:
        return cached

    result = _scrape_page(ticker)
    if result.error is None:
        _write_cache(data_dir, result)
    return result


def _valid_fii_observation(result: FIIData, requested_ticker: str) -> bool:
    """Validate cached/provider fields before they can influence a ranking."""
    if (
        result.error is not None
        or result.ticker.upper() != requested_ticker.upper()
        or result.source_url != _expected_source_url(requested_ticker)
        or result.response_url != _expected_source_url(requested_ticker)
        or result.provider_ticker != requested_ticker.upper().removesuffix(".SA")
    ):
        return False
    try:
        attempted_at = datetime.fromisoformat(result.attempted_at or "")
        fetched_at = datetime.fromisoformat(result.fetched_at or "")
    except (TypeError, ValueError):
        return False
    if attempted_at.tzinfo is None or fetched_at.tzinfo is None:
        return False
    now = datetime.now(timezone.utc)
    age = now - fetched_at.astimezone(timezone.utc)
    if attempted_at.astimezone(timezone.utc) > now or age < timedelta(0) or age > timedelta(hours=CACHE_TTL_HOURS):
        return False
    for value in (
        result.valor_patrimonial,
        result.p_vp,
        result.dy_12m,
        result.patrimonio_liquido,
    ):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        ):
            return False
    if result.valor_patrimonial is None or result.valor_patrimonial <= 0:
        return False
    if result.dy_12m is not None and (result.dy_12m <= 0 or result.dy_12m > 1):
        return False
    if result.p_vp is not None and result.p_vp <= 0:
        return False
    if result.patrimonio_liquido is not None and result.patrimonio_liquido <= 0:
        return False
    return (
        isinstance(result.warnings, list)
        and all(is_valid_optional_display_text(value) and value for value in result.warnings)
        and all(is_valid_optional_display_text(value) for value in (result.segmento, result.gestor))
    )
