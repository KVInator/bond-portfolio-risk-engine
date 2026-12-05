"""Issuer holdout study of corporate bond spread returns from OSBAP prices."""

from __future__ import annotations

import argparse
from datetime import date
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from bond_risk.market import load_history
from bond_risk.validation import paired_block_interval

OSBAP_REVISION = "a287eef0d09d12bd37d9d176fb9e39d6389b6e8a"
OSBAP_URL = (
    "https://huggingface.co/datasets/OpenBondAssetPricing/CorporateBonds/resolve/"
    f"{OSBAP_REVISION}/daily/daily_panel/stage1_daily_panel_2026.parquet"
)
START = "2023-07-01"
END = "2024-12-31"
HOLDOUT_START = "2024-01-01"
COLUMNS = ("cusip", "trade_date", "industry", "years_to_maturity", "duration_years", "spread_decimal", "trade_count")
ROOT = Path(__file__).resolve().parents[1]
CREDIT_DATA = ROOT / "data/credit_validation"


def read_osbap(source: str) -> pd.DataFrame:
    """Read just the required columns from the public Parquet or a normalized CSV."""
    if source.endswith(".csv") or source.endswith(".csv.gz"):
        return pd.read_csv(source, usecols=list(COLUMNS), dtype={"cusip": str})
    import duckdb

    with duckdb.connect(config={"threads": 4}) as database:
        if source.startswith("https://"):
            database.execute("LOAD httpfs")
        names = database.execute("SELECT * FROM read_parquet(?) LIMIT 0", [source]).description
        if COLUMNS[0] in {field[0] for field in names}:
            return database.execute(
                """SELECT cusip, trade_date, industry, years_to_maturity, duration_years,
                          spread_decimal, trade_count
                   FROM read_parquet(?) WHERE trade_date BETWEEN ?::DATE AND ?::DATE""",
                [source, START, END],
            ).df()
        return database.execute(
            """SELECT cusip_id AS cusip, trd_exctn_dt::DATE AS trade_date, ff12num AS industry,
                      bond_maturity AS years_to_maturity, mod_dur AS duration_years,
                      credit_spread AS spread_decimal, trade_count
               FROM read_parquet(?)
               WHERE trd_exctn_dt >= ?::DATE AND trd_exctn_dt < (?::DATE + 1)""",
            [source, START, END],
        ).df()


def prepare_pairs(raw: pd.DataFrame, calendar: pd.DatetimeIndex) -> tuple[pd.DataFrame, dict[str, int]]:
    """Use the prior observed term values and keep consecutive marked sessions."""
    frame = raw.loc[:, list(COLUMNS)].copy()
    frame["trade_date"] = pd.to_datetime(frame.trade_date)
    frame = frame.loc[frame.trade_date.between(START, END)].sort_values(["cusip", "trade_date"])
    if frame.duplicated(["cusip", "trade_date"]).any():
        raise ValueError("Expected one daily OSBAP row per CUSIP")
    eligible = frame.loc[
        frame.cusip.astype("string").str.fullmatch(r"[0-9A-Z]{9}", na=False)
        & frame.trade_date.isin(calendar)
        & frame.industry.isin(range(1, 13))
        & frame.spread_decimal.between(0.0005, 0.15)
        & frame.duration_years.between(0.25, 25)
        & frame.years_to_maturity.between(0.5, 30)
        & frame.trade_count.ge(2)
    ].copy()
    eligible["session"] = calendar.get_indexer(eligible.trade_date)
    previous = eligible.groupby("cusip", sort=False)[
        ["session", "spread_decimal", "duration_years", "years_to_maturity", "industry"]
    ].shift()
    paired = eligible.session.sub(previous.session).eq(1)
    pairs = eligible.loc[paired, ["cusip", "trade_date"]].copy()
    prior = previous.loc[paired]
    pairs["spread_change"] = eligible.loc[paired, "spread_decimal"] - prior.spread_decimal
    pairs["prior_spread"] = prior.spread_decimal
    pairs["prior_duration"] = prior.duration_years
    pairs["maturity_bucket"] = np.digitize(prior.years_to_maturity, [3, 7])
    pairs["industry"] = prior.industry.astype(int)
    pairs["issuer"] = pairs.cusip.str[:6]
    heldout = {issuer: sha256(issuer.encode("ascii")).digest()[0] < 64 for issuer in pairs.issuer.unique()}
    pairs["heldout"] = pairs.issuer.map(heldout)
    return pairs, {"raw_rows": len(frame), "eligible_rows": len(eligible), "consecutive_pairs": len(pairs)}


def _features(day: pd.DataFrame) -> np.ndarray:
    return np.column_stack((
        np.ones(len(day)),
        np.eye(12)[day.industry.to_numpy() - 1],
        np.eye(3)[day.maturity_bucket.to_numpy()],
    ))


def credit_validation(
    pairs: pd.DataFrame, filters: dict[str, int],
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    """Fit daily effects on fit issuers and evaluate only the fixed held-out issuers."""
    penalty = np.diag([0, *([25] * 15)])
    daily_rows = []
    effective = []
    for day, group in pairs.groupby("trade_date", sort=True):
        fit = group.loc[~group.heldout]
        heldout = group.loc[group.heldout]
        if len(fit) < 60 or len(heldout) < 15:
            continue
        features, targets = _features(fit), _features(heldout)
        observed = -heldout.prior_duration.to_numpy() * heldout.spread_change.to_numpy() * 10_000
        regress = np.linalg.solve(features.T @ features + penalty, features.T)
        row = {"trade_date": day, "period": "2024 holdout" if day >= pd.Timestamp(HOLDOUT_START) else "2023 reference",
               "fit_pairs": len(fit), "heldout_pairs": len(heldout)}
        for scale in ("absolute", "relative"):
            input_scale = fit.prior_spread.to_numpy() if scale == "relative" else np.ones(len(fit))
            output_scale = heldout.prior_spread.to_numpy() if scale == "relative" else np.ones(len(heldout))
            returns_bp = -heldout.prior_duration.to_numpy() * output_scale * 10_000
            response = fit.spread_change.to_numpy() / input_scale
            market = returns_bp * response.mean()
            sector_maturity = returns_bp * (targets @ (regress @ response))
            row[f"{scale}_market"] = np.abs(observed - market).mean()
            row[f"{scale}_sector_maturity"] = np.abs(observed - sector_maturity).mean()
        daily_rows.append(row)
        effective.append(heldout[["cusip", "issuer", "trade_date"]])

    if not daily_rows:
        raise ValueError("No sessions met the fit and issuer-holdout coverage requirements")
    daily = pd.DataFrame(daily_rows)
    heldout = pd.concat(effective, ignore_index=True)
    holdout = heldout.loc[heldout.trade_date.ge(HOLDOUT_START)]
    counts = {
        **filters, "scored_sessions": len(daily), "holdout_sessions": holdout.trade_date.nunique(),
        "holdout_pairs": len(holdout), "holdout_cusips": holdout.cusip.nunique(),
        "holdout_issuer_prefixes": holdout.issuer.nunique(),
    }
    metrics = []
    for period, rows in daily.groupby("period", sort=True):
        for scale in ("absolute", "relative"):
            base = rows[f"{scale}_market"]
            expanded = rows[f"{scale}_sector_maturity"]
            delta, low, high = paired_block_interval([(expanded - base).to_numpy()])
            metrics.append({
                "period": period, "normalization": scale, "sessions": len(rows),
                "market_mae_bp": base.mean(), "sector_maturity_mae_bp": expanded.mean(),
                "difference_bp": delta, "low_bp": low, "high_bp": high,
            })
    return daily, pd.DataFrame(metrics), counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=OSBAP_URL)
    parser.add_argument("--treasury-csv", type=Path, help="Override the retained Treasury session calendar")
    parser.add_argument("--out", type=Path, default=ROOT / "scratch/runs/credit")
    args = parser.parse_args()
    if args.treasury_csv:
        calendar = load_history(
            date.fromisoformat(START), date.fromisoformat(END), args.out, treasury_csv=args.treasury_csv,
        ).quotes.index
    else:
        calendar = pd.DatetimeIndex(pd.read_csv(CREDIT_DATA / "treasury_sessions.csv", parse_dates=["date"]).date)
    pairs, filters = prepare_pairs(read_osbap(args.source), calendar)
    daily, summary, counts = credit_validation(pairs, filters)
    args.out.mkdir(parents=True, exist_ok=True)
    daily.to_csv(args.out / "credit_daily_errors.csv", index=False, float_format="%.10g")
    summary.to_csv(args.out / "credit_summary.csv", index=False, float_format="%.10g")
    pd.Series(counts, name="count").rename_axis("measure").to_csv(args.out / "credit_coverage.csv")
    print(summary.to_string(index=False))
    print(pd.Series(counts).to_string())


if __name__ == "__main__":
    main()
