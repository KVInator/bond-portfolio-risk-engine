"""Build a daily Treasury mark panel from FedInvest prices and auction terms."""

from __future__ import annotations

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd

from bond_risk.fedinvest import NOMINAL_TYPES, SOURCE
from bond_risk.market import TREASURY_RATES, load_history, save_download
from bond_risk.treasury import TreasuryNote

AUCTION_URL = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
)
AUCTION_FIELDS = (
    "cusip", "security_type", "dated_date", "issue_date", "maturity_date",
    "int_rate", "first_int_period", "int_payment_frequency",
)
ARCHIVE_URL = (
    "https://raw.githubusercontent.com/grfiv/ustreasuries/"
    "9047d4f3f23df7191b2a91f6186ffff93d8baa90/R/sysdata.rda"
)
ROOT = Path(__file__).resolve().parents[1]


def auction_records(start: date, end: date, cache: Path) -> tuple[pd.DataFrame, str]:
    query = urlencode({
        "filter": f"security_type:in:(Note,Bond),reopening:eq:No,issue_date:lte:{end},maturity_date:gte:{start}",
        "fields": ",".join(AUCTION_FIELDS),
        "sort": "cusip",
        "page[size]": 5000,
    })
    path = cache / f"auctions-{start}-{end}.json"
    url = f"{AUCTION_URL}?{query}"
    if path.is_file():
        raw = path.read_bytes()
    else:
        with urlopen(url, timeout=35) as response:
            raw = response.read()
        save_download(path, raw)
    payload = json.loads(raw)
    if len(payload["data"]) != payload["meta"]["total-count"]:
        raise ValueError("The auction query did not return all requested rows")
    return pd.DataFrame(payload["data"]), url


def read_archived_prices(path: Path) -> pd.DataFrame:
    """Read the historical FedInvest table from the pinned archive."""
    import pyreadr

    raw = pyreadr.read_r(path)["FedInvest_historical_data"]
    eligible = raw["SECURITY.TYPE"].isin(NOMINAL_TYPES) & raw["CALL.DATE"].isna()
    prices = raw.loc[eligible, ["Date", "CUSIP", "SECURITY.TYPE", "RATE", "MATURITY.DATE", "END.OF.DAY"]].copy()
    prices.columns = ["mark_date", "cusip", "security_type", "coupon_pct", "maturity_date", "clean_price"]
    prices["coupon_pct"] = prices.coupon_pct.str.rstrip("%")
    prices["security_type"] = prices.security_type.str.removeprefix("MARKET BASED ").str.title()
    return prices


def assemble_prices(
    raw: pd.DataFrame, auctions: pd.DataFrame, sessions: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    prices = raw.copy()
    prices["mark_date"] = pd.to_datetime(prices.mark_date)
    prices["maturity_date"] = pd.to_datetime(prices.maturity_date)
    prices["clean_price"] = pd.to_numeric(prices.clean_price)
    prices["coupon_pct"] = pd.to_numeric(prices.coupon_pct)
    if prices.duplicated(["mark_date", "cusip"]).any():
        raise ValueError("FedInvest input contains more than one price per security and date")

    terms = auctions.copy().rename(columns={"int_rate": "coupon_pct"})
    for name in ("dated_date", "maturity_date", "issue_date"):
        terms[name] = pd.to_datetime(terms[name], errors="coerce")
    terms["coupon_pct"] = pd.to_numeric(terms.coupon_pct, errors="coerce")
    if terms.cusip.duplicated().any():
        raise ValueError("Auction terms must contain one original issue per security")
    terms = terms.loc[
        terms.int_payment_frequency.eq("Semi-Annual") & terms.first_int_period.eq("Normal"),
        ["cusip", "security_type", "dated_date", "issue_date", "maturity_date", "coupon_pct"],
    ].dropna()
    supported = []
    for row in terms.itertuples(index=False):
        try:
            TreasuryNote(row.cusip, row.dated_date.date(), row.maturity_date.date(), row.coupon_pct)
        except ValueError:
            continue
        supported.append(row.cusip)
    terms = terms[terms.cusip.isin(supported)]
    within_period = prices.mark_date.between(sessions[0], sessions[-1])
    on_session = within_period & prices.mark_date.isin(sessions)
    valid_price = on_session & prices.clean_price.gt(0) & prices.clean_price.lt(float("inf"))
    linked = prices.loc[valid_price].merge(
        terms, on=["cusip", "security_type", "maturity_date", "coupon_pct"], how="inner", validate="many_to_one"
    )
    live = linked.mark_date.ge(linked.issue_date) & linked.mark_date.lt(linked.maturity_date)
    marks = linked.loc[live, ["mark_date", "cusip", "clean_price"]].sort_values(["mark_date", "cusip"])
    if marks.empty:
        raise ValueError("No regular nominal Treasury marks matched eligible auction terms")
    terms = terms[terms.cusip.isin(marks.cusip)].sort_values("cusip")
    counts = {
        "nominal_price_rows_in_period": int(within_period.sum()),
        "price_rows_outside_curve_sessions": int((within_period & ~on_session).sum()),
        "invalid_eod_price_rows": int((on_session & ~valid_price).sum()),
        "unmatched_or_unsupported_terms_rows": int(valid_price.sum() - len(linked)),
        "outside_security_life_rows": int((~live).sum()),
        "retained_marks": len(marks),
        "unique_cusips": len(terms),
        "curve_sessions": len(sessions),
        "sessions_with_marks": marks.mark_date.nunique(),
    }
    return marks, terms, counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshots", type=Path, help="Directory of date-specific FedInvest CSVs")
    source.add_argument("--historical-archive", action="store_true", help="Use the pinned 2010–2016 archive")
    parser.add_argument("--treasury-csv", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cache = ROOT / "scratch/data"
    try:
        history = load_history(args.start, args.end, cache, treasury_csv=args.treasury_csv)
        if args.historical_archive:
            archived_file = cache / "fedinvest-sysdata.rda"
            if not archived_file.is_file():
                with urlopen(ARCHIVE_URL, timeout=50) as response:
                    save_download(archived_file, response.read())
            raw = read_archived_prices(archived_file)
            price_source = ARCHIVE_URL
        else:
            files = sorted(args.snapshots.glob("????-??-??.csv"))
            if not files:
                raise ValueError("No date-specific FedInvest CSVs found")
            raw = pd.concat((pd.read_csv(path, dtype={"cusip": str}) for path in files), ignore_index=True)
            price_source = SOURCE
        auctions, auction_url = auction_records(args.start, args.end, cache)
        marks, terms, counts = assemble_prices(raw, auctions, history.quotes.index)
        quotes = history.quotes.div(100).set_axis(TREASURY_RATES, axis=1).rename_axis("Date")
        args.output.mkdir(parents=True, exist_ok=True)
        marks.to_csv(args.output / "marks.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
        terms.to_csv(args.output / "securities.csv", index=False)
        quotes.to_csv(args.output / "par_yields.csv", float_format="%.8g")
        manifest = {
            "requested_start": args.start.isoformat(),
            "requested_end": args.end.isoformat(),
            "mark_start": marks.mark_date.min().date().isoformat(),
            "mark_end": marks.mark_date.max().date().isoformat(),
            "price_source": price_source,
            "auction_query": auction_url,
            "par_yield_source": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/",
            "files": {
                name: sha256((args.output / name).read_bytes()).hexdigest()
                for name in ("marks.csv.gz", "securities.csv", "par_yields.csv")
            },
            **counts,
        }
        (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(counts, indent=2))
    except (ImportError, OSError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    main()
