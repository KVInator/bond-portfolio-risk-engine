"""Cache daily nominal coupon prices published by TreasuryDirect FedInvest."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from threading import local
from time import sleep
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

import pandas as pd

from bond_risk.market import save_download, load_history

SOURCE = "https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate"
REPO = Path(__file__).resolve().parents[1]
HEADERS = ("CUSIP", "SECURITY TYPE", "RATE", "MATURITY DATE", "CALL DATE", "BUY", "SELL", "END OF DAY")
NOMINAL_TYPES = ("MARKET BASED NOTE", "MARKET BASED BOND")


class PricePage(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.token = None
        self.headings: list[str] = []
        self.rows: list[tuple[str, ...]] = []
        self._tag = ""
        self._text: list[str] = []
        self._row: list[str] = []
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "input":
            fields = dict(attrs)
            if fields.get("name") == "_csrf":
                self.token = fields.get("value")
        if tag in ("h2", "td", "th"):
            self._tag = tag
            self._text = []
        if tag == "tr":
            self._row = []

    def handle_data(self, data: str) -> None:
        if self._tag:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._tag and tag == self._tag:
            value = "".join(self._text).strip()
            if tag == "h2":
                self.headings.append(value)
            else:
                self._row.append(value)
            self._tag = ""
        if tag == "tr" and self._row:
            self.rows.append(tuple(self._row))

    def prices(self, day: date) -> pd.DataFrame:
        publication_dates = [
            datetime.strptime(title.removeprefix("Prices For: "), "%B %d, %Y").date()
            for title in self.headings
            if title.startswith("Prices For: ")
        ]
        if publication_dates != [day] or HEADERS not in self.rows:
            raise ValueError(f"FedInvest did not publish the requested security table for {day}")
        rows = [
            (row[0], row[1].removeprefix("MARKET BASED ").title(), row[2].rstrip("%"),
             datetime.strptime(row[3], "%m/%d/%Y").date(), row[7])
            for row in self.rows
            if len(row) == len(HEADERS) and row[1] in NOMINAL_TYPES and not row[4]
        ]
        frame = pd.DataFrame(rows, columns=("cusip", "security_type", "coupon_pct", "maturity_date", "clean_price"))
        if frame.empty or frame.cusip.duplicated().any():
            raise ValueError(f"Invalid nominal Treasury rows for {day}")
        frame.insert(0, "mark_date", day)
        return frame


class FedInvestArchive:
    """Fetch dated nominal Treasury marks with one form session per worker."""

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self._session = local()

    def _request_day(self, day: date) -> pd.DataFrame:
        if not hasattr(self._session, "opener"):
            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            with opener.open(SOURCE, timeout=25) as response:
                token = PricePage(response.read().decode("utf-8")).token
            if not token:
                raise ValueError("FedInvest did not return a historical-price form")
            self._session.opener, self._session.token = opener, token
        form = urlencode({"priceDate": day.isoformat(), "submit": "Show Prices", "_csrf": self._session.token})
        request = Request(SOURCE, data=form.encode(), headers={"Referer": SOURCE})
        with self._session.opener.open(request, timeout=25) as response:
            return PricePage(response.read().decode("utf-8")).prices(day)

    def fetch(self, day: date) -> Path:
        target = self.cache / f"{day}.csv"
        if target.is_file():
            return target
        attempt = 0
        while True:
            try:
                sleep(0.35)
                prices = self._request_day(day)
            except (URLError, TimeoutError, ValueError):
                if hasattr(self._session, "opener"):
                    del self._session.opener
                attempt += 1
                if attempt == 3:
                    raise
                sleep(attempt)
            else:
                save_download(target, prices.to_csv(index=False).encode())
                return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--treasury-csv", type=Path, required=True, help="Treasury par-yield session calendar")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--cache-dir", type=Path, default=REPO / "scratch/data/fedinvest")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args()
    try:
        history = load_history(args.start, args.end, args.cache_dir, treasury_csv=args.treasury_csv)
        archive = FedInvestArchive(args.cache_dir)
        sessions = history.quotes.index.date
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for start in range(0, len(sessions), 30):
                batch = sessions[start : start + 30]
                paths = list(pool.map(archive.fetch, batch))
                print(f"{start + len(paths)}/{len(sessions)} sessions through {paths[-1].stem}", flush=True)
    except (OSError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    main()
