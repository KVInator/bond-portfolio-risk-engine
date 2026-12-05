"""Reconcile dated Treasury marks with Treasury par-curve repricing."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from bond_risk.market import RATE_NAMES, load_history
from bond_risk.pricing import ParCurve
from bond_risk.treasury import BondMark, DatedTreasuryPricer, DiscountCurve, TreasuryNote

ROOT = Path(__file__).resolve().parents[1]
MARK_COLUMNS = ("cusip", "mark_date", "settlement_date", "clean_price")
TERM_COLUMNS = ("cusip", "dated_date", "maturity_date", "coupon_pct")


def _read_input(path: Path, columns: tuple[str, ...], dates: tuple[str, ...]) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype={"cusip": "string"})
    if not set(columns).issubset(frame.columns):
        raise ValueError(f"{path.name}: expected columns {', '.join(columns)}")
    frame = frame.loc[:, list(columns)]
    if frame.empty or frame.isna().any().any() or frame.cusip.str.strip().eq("").any():
        raise ValueError(f"{path.name}: missing observations or identifiers")
    for field in dates:
        frame[field] = frame[field].map(date.fromisoformat)
    return frame


def load_notes(path: Path) -> dict[str, TreasuryNote]:
    terms = _read_input(path, TERM_COLUMNS, ("dated_date", "maturity_date"))
    if terms.cusip.duplicated().any():
        raise ValueError("Expected a single term record per security")
    return {
        row.cusip: TreasuryNote(row.cusip, row.dated_date, row.maturity_date, row.coupon_pct)
        for row in terms.itertuples(index=False)
    }


def reconcile_marks(
    quotes: pd.DataFrame, marks: pd.DataFrame, notes: dict[str, TreasuryNote],
    *, curve: DiscountCurve | None = None, quote_names: tuple[str, ...] = RATE_NAMES,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return marks and successive within-CUSIP P&L in USD per $100 face."""
    if marks.duplicated(["cusip", "mark_date"]).any():
        raise ValueError("Expected a single observation per security and mark date")
    if not np.isfinite(marks.clean_price).all() or (marks.clean_price <= 0).any():
        raise ValueError("Clean prices must be positive and finite")
    if (marks.settlement_date < marks.mark_date).any():
        raise ValueError("Settlement cannot precede the mark date")

    curve = ParCurve() if curve is None else curve
    rows, pnl = [], []
    dates = pd.DatetimeIndex(marks["mark_date"].unique()).sort_values()
    rate_quotes = quotes.reindex(dates).loc[:, list(quote_names)]
    if rate_quotes.isna().any().any():
        missing = rate_quotes.index[rate_quotes.isna().any(axis=1)].strftime("%Y-%m-%d")
        raise ValueError(f"Missing complete Treasury curve on {', '.join(missing)}")
    discounts = dict(zip(dates.date, curve.discount_factors(rate_quotes.to_numpy()), strict=True))
    sessions = {day: position for position, day in enumerate(quotes.index.date)}

    for cusip, observations in marks.sort_values("mark_date").groupby("cusip", sort=True):
        if cusip not in notes:
            raise ValueError(f"No security terms for {cusip}")
        pricer = DatedTreasuryPricer(notes[cusip], curve)
        previous = None
        for row in observations.itertuples(index=False):
            settlement, day = row.settlement_date, row.mark_date
            model = pricer.mark(settlement, discounts[day])
            observed = BondMark(row.clean_price, model.accrued)
            rows.append(
                {
                    "cusip": cusip,
                    "mark_date": day,
                    "settlement_date": settlement,
                    "observed_clean": observed.clean,
                    "accrued": model.accrued,
                    "observed_dirty": observed.dirty,
                    "model_clean": model.clean,
                    "model_dirty": model.dirty,
                    "clean_error": model.clean - observed.clean,
                }
            )
            if previous is not None:
                prior_day, prior_settlement, prior_model, prior_observed = previous
                if settlement <= prior_settlement:
                    raise ValueError(f"{cusip}: settlement dates must strictly increase")
                cash, carry, roll, curve_pnl = pricer.attribute(
                    prior_settlement, settlement, prior_model, model, discounts[prior_day]
                )
                model_pnl = model.dirty - prior_model.dirty + cash
                observed_pnl = observed.dirty - prior_observed.dirty + cash
                pnl.append(
                    {
                        "cusip": cusip,
                        "start_mark": prior_day,
                        "end_mark": day,
                        "treasury_sessions": sessions[day] - sessions[prior_day],
                        "coupon_cash": cash,
                        "carry": carry,
                        "roll_down": roll,
                        "curve_pnl": curve_pnl,
                        "model_pnl": model_pnl,
                        "observed_pnl": observed_pnl,
                        "observed_minus_model": observed_pnl - model_pnl,
                        "reconciliation_error": model_pnl - (carry + roll + curve_pnl),
                    }
                )
            previous = day, settlement, model, observed
    return pd.DataFrame(rows), pd.DataFrame(pnl)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--marks",
        type=Path,
        required=True,
        help="Observed clean prices per $100 and settlements",
    )
    parser.add_argument(
        "--terms",
        type=Path,
        required=True,
        help="Regular fixed-rate Treasury security terms",
    )
    parser.add_argument("--treasury-csv", type=Path, help="Local U.S. Treasury par yield CSV")
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "scratch" / "data")
    parser.add_argument("--output", type=Path, default=ROOT / "scratch" / "runs" / "reconciliation")
    args = parser.parse_args()
    try:
        notes = load_notes(args.terms)
        marks = _read_input(args.marks, MARK_COLUMNS, ("mark_date", "settlement_date"))
        marks["clean_price"] = pd.to_numeric(marks["clean_price"])
        history = load_history(
            marks.mark_date.min(), marks.mark_date.max(), args.cache_dir, treasury_csv=args.treasury_csv
        )
        marked, pnl = reconcile_marks(history.quotes, marks, notes)
        if pnl.empty:
            raise ValueError("Provide at least two marks for one security to reconcile P&L")
        args.output.mkdir(parents=True, exist_ok=True)
        marked.to_csv(args.output / "treasury_marks.csv", index=False, float_format="%.12g")
        pnl.to_csv(args.output / "treasury_pnl.csv", index=False, float_format="%.12g")
    except (ValueError, OSError, FloatingPointError) as error:
        parser.exit(2, f"error: {error}\n")
    print(f"Clean-price MAE: {marked.clean_error.abs().mean():.6f} USD per $100 across {len(marked)} marks")
    print(f"P&L MAE: {pnl.observed_minus_model.abs().mean():.6f} USD per $100 across {len(pnl)} intervals")
    print(f"Maximum attribution error: {pnl.reconciliation_error.abs().max():.3g} USD per $100")


if __name__ == "__main__":
    main()
