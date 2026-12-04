from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
from urllib.error import URLError

from bond_risk.market import load_history
from bond_risk.pricing import PortfolioPricer, read_portfolio
from bond_risk.report import write_study
from bond_risk.risk import RiskSettings

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the USD fixed-income portfolio risk study")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2018, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2024, 12, 31))
    parser.add_argument("--portfolio", type=Path, default=ROOT / "examples" / "portfolios" / "treasury.csv")
    parser.add_argument("--treasury-csv", type=Path, help="Local U.S. Treasury par yield CSV")
    parser.add_argument("--credit-csv", type=Path, help="Local FRED export of ICE BofA OAS series")
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "scratch" / "data")
    parser.add_argument("--refresh", action="store_true", help="Ignore the cached rate download")
    parser.add_argument("--output", type=Path, default=ROOT / "scratch" / "runs" / "treasury")
    parser.add_argument("--window", type=int, default=250)
    parser.add_argument("--confidence", type=float, default=0.975)
    parser.add_argument("--half-life", type=float, default=60.0)
    parser.add_argument("--shrinkage", type=float, default=0.2)
    args = parser.parse_args()

    try:
        pricer = PortfolioPricer(read_portfolio(args.portfolio))
        settings = RiskSettings(args.window, args.confidence, args.half_life, args.shrinkage)
        history = load_history(
            args.start,
            args.end,
            args.cache_dir,
            pricer.credit_factors,
            args.treasury_csv,
            args.credit_csv,
            args.refresh,
        )
        summary = write_study(
            history, pricer, settings, args.output, args.start, args.end, args.portfolio.name
        )
    except (ValueError, OSError, URLError, FloatingPointError) as error:
        parser.exit(2, f"error: {error}\n")

    print(
        summary[["forecasts", "exceptions", "exception_rate", "var_pinball_usd"]].to_string(
            float_format="{:,.4g}".format
        )
    )
    print(f"\nStudy outputs saved to {args.output}")


if __name__ == "__main__":
    main()
