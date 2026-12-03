from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np
import pandas as pd

RATE_TENORS = (0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 20.0, 30.0)
RATE_NAMES = ("6m", "1y", "2y", "3y", "5y", "7y", "10y", "20y", "30y")
FRED_RATES = ("DGS6MO", "DGS1", "DGS2", "DGS3", "DGS5", "DGS7", "DGS10", "DGS20", "DGS30")
TREASURY_RATES = ("6 Mo", "1 Yr", "2 Yr", "3 Yr", "5 Yr", "7 Yr", "10 Yr", "20 Yr", "30 Yr")
CREDIT_SERIES = {"BBB": "BAMLC0A4CBBB", "HY": "BAMLH0A0HYM2"}
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BPS_PER_PERCENT = 100.0
BPS_PER_UNIT = 10_000.0


@dataclass(frozen=True)
class Source:
    dataset: str
    location: str
    sha256: str


@dataclass(frozen=True)
class MarketHistory:
    quotes: pd.DataFrame
    sources: tuple[Source, ...]
    unpublished_treasury_rows: int

    def changes(self) -> pd.DataFrame:
        """Close-to-close quote moves in bp, indexed by the ending session."""
        return self.quotes.diff().dropna()


def fred_url(series: tuple[str, ...], start: date, end: date) -> str:
    query = urlencode({"id": ",".join(series), "cosd": start.isoformat(), "coed": end.isoformat()}, safe=",")
    return f"{FRED_CSV}?{query}"


def _load_csv(raw: bytes, date_column: str, series: tuple[str, ...], labels: tuple[str, ...]) -> pd.DataFrame:
    frame = pd.read_csv(BytesIO(raw), encoding="utf-8-sig", na_values=[".", "N/A"])
    missing = set((date_column, *series)).difference(frame.columns)
    if missing:
        raise ValueError(f"Missing market data columns: {', '.join(sorted(missing))}")
    dates = pd.DatetimeIndex(pd.to_datetime(frame[date_column], format="mixed"), name="date")
    if dates.hasnans or dates.has_duplicates or dates.tz is not None or not dates.equals(dates.normalize()):
        raise ValueError("Market inputs require unique dates with no time of day")
    quotes = frame.loc[:, list(series)].apply(pd.to_numeric).astype(float)
    if np.isinf(quotes.to_numpy()).any():
        raise ValueError("Market quotes must be finite when present")
    quotes.index, quotes.columns = dates, labels
    return quotes.sort_index() * BPS_PER_PERCENT


def _save_download(path: Path, raw: bytes) -> None:
    # The temporary file stays on the same filesystem as the cache.
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary_path = Path(pending.name)
    try:
        with pending:
            pending.write(raw)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def load_history(
    start: date,
    end: date,
    cache_dir: Path,
    credit_factors: tuple[str, ...] = (),
    treasury_csv: Path | None = None,
    credit_csv: Path | None = None,
    refresh: bool = False,
) -> MarketHistory:
    """Load Treasury par yields and optional vendor index OAS, all in bp."""
    if start >= end:
        raise ValueError("Start date must be earlier than end date")
    if bool(credit_factors) != (credit_csv is not None):
        raise ValueError("Supply an ICE/FRED CSV with --credit-csv for a book with credit positions")

    if treasury_csv is None:
        sources, rate_parts = [], []
        for series, labels in ((FRED_RATES[:1], RATE_NAMES[:1]), (FRED_RATES[1:], RATE_NAMES[1:])):
            url = fred_url(series, start, end)
            cache_file = cache_dir / f"h15-{series[0]}-{start}-{end}.csv"
            download_needed = refresh or not cache_file.is_file()
            if download_needed:
                with urlopen(url, timeout=30) as response:
                    raw = response.read()
            else:
                raw = cache_file.read_bytes()
            part = _load_csv(raw, "observation_date", series, labels).loc[start.isoformat() : end.isoformat()]
            if part.dropna(how="all").empty:
                raise ValueError(f"FRED returned no {', '.join(series)} quotes in the requested period")
            if download_needed:
                _save_download(cache_file, raw)
            rate_parts.append(part)
            sources.append(Source("Federal Reserve H.15 via FRED", url, sha256(raw).hexdigest()))
        rates = pd.concat(rate_parts, axis=1).sort_index()
    else:
        raw = treasury_csv.read_bytes()
        rates = _load_csv(raw, "Date", TREASURY_RATES, RATE_NAMES)
        sources = [Source("U.S. Treasury par yield CSV", treasury_csv.name, sha256(raw).hexdigest())]

    rates = rates.loc[start.isoformat() : end.isoformat()]
    unpublished = int(rates.isna().all(axis=1).sum())
    quotes = rates.dropna(how="all")
    if quotes.empty:
        raise ValueError("No Treasury quotes in the requested period")

    if credit_csv is not None:
        raw = credit_csv.read_bytes()
        series = tuple(CREDIT_SERIES[name] for name in credit_factors)
        credit = _load_csv(raw, "observation_date", series, credit_factors)
        quotes = quotes.join(credit, how="left")
        sources.append(Source("ICE BofA OAS via FRED, local input", credit_csv.name, sha256(raw).hexdigest()))
    if len(quotes.dropna()) < 2:
        raise ValueError("Need at least two complete market observations in the requested period")
    return MarketHistory(quotes, tuple(sources), unpublished)
