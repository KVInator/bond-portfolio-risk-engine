from __future__ import annotations

import numpy as np
import pandas as pd

from bond_risk.market import BPS_PER_PERCENT, RATE_NAMES, RATE_TENORS, MarketHistory
from bond_risk.pricing import Bond, FloatArray, PortfolioPricer
from bond_risk.risk import N_RATE

HISTORICAL_EPISODES = {
    "March 2020 Treasury selloff": ("2020-03-09", "2020-03-18"),
    "June 2022 inflation repricing": ("2022-06-09", "2022-06-14"),
    "March 2023 banking stress": ("2023-03-08", "2023-03-13"),
    "April 2025 tariff repricing": ("2025-04-02", "2025-04-11"),
}


def stress_shocks(history: MarketHistory) -> tuple[pd.DataFrame, list[str]]:
    """Return market-quote shock vectors in bp and unavailable historical episodes."""
    factors = tuple(history.quotes.columns)
    n_credit = len(factors) - N_RATE
    shocks = {
        "Parallel +100 bp": np.full(len(factors), 100.0),
        "Parallel -100 bp": np.full(len(factors), -100.0),
        "Bear steepener": np.r_[
            np.interp(RATE_TENORS, (0.5, 2, 10, 30), (0, 0, 50, 100)), np.zeros(n_credit)
        ],
        "Belly selloff": np.r_[
            np.interp(RATE_TENORS, (0.5, 2, 5, 10, 30), (0, 0, 75, 0, 0)), np.zeros(n_credit)
        ],
    }
    for name in ("Parallel +100 bp", "Parallel -100 bp"):
        shocks[name][N_RATE:] = 0
    if n_credit:
        widened = [{"BBB": 50.0, "HY": 150.0}[name] for name in factors[N_RATE:]]
        shocks["Credit widening"] = np.r_[np.zeros(N_RATE), widened]
        shocks["Rates up and credit wider"] = np.r_[np.full(N_RATE, 100.0), widened]

    unavailable = []
    for episode, (start, end) in HISTORICAL_EPISODES.items():
        endpoints = history.quotes.reindex(pd.to_datetime([start, end]))
        if endpoints.isna().any().any():
            unavailable.append(episode)
        else:
            shocks[episode] = endpoints.iloc[1].to_numpy() - endpoints.iloc[0].to_numpy()
    frame = pd.DataFrame.from_dict(shocks, orient="index", columns=factors)
    return frame.rename_axis("scenario"), unavailable


def scenario_pnl(pricer: PortfolioPricer, current: FloatArray, shocks: pd.DataFrame) -> pd.DataFrame:
    """Attribute full stress P&L to rate and spread moves using both change orders."""
    if tuple(shocks.columns) != pricer.factors:
        raise ValueError("Scenario columns must match the pricing factors in order")
    moves = shocks.to_numpy()
    base = pricer.value(current)
    total = pricer.value(current + moves) - base
    linear = -(moves @ pricer.sensitivities(current))

    if pricer.credit_factors:
        rates = moves.copy()
        rates[:, N_RATE:] = 0
        rate_alone = pricer.value(current + rates) - base
        spread_alone = pricer.value(current + moves - rates) - base
        rate_pnl = 0.5 * (rate_alone + total - spread_alone)
    else:
        rate_pnl = total
    return pd.DataFrame(
        {
            "rates_pnl_usd": rate_pnl,
            "spread_pnl_usd": total - rate_pnl,
            "linear_pnl_usd": linear,
            "full_pnl_usd": total,
            "full_minus_linear_usd": total - linear,
        },
        index=shocks.index,
    )


def duration_matched_books(rates_bp: FloatArray) -> dict[str, PortfolioPricer]:
    """Match a two-leg barbell to a five-year bullet by PV and parallel DV01."""
    instruments = {
        years: Bond(
            f"UST-{years}Y",
            float(years),
            max(0.0, rates_bp[RATE_NAMES.index(f"{years}y")] / BPS_PER_PERCENT),
            100_000_000.0,
        )
        for years in (2, 5, 10)
    }
    bullet = PortfolioPricer((instruments[5],))
    wings = PortfolioPricer((instruments[2], instruments[10]))
    target = np.array([bullet.value(rates_bp), bullet.sensitivities(rates_bp).sum()])
    constraints = np.vstack(
        (wings.position_values(rates_bp), wings.position_sensitivities(rates_bp).sum(axis=0))
    )
    weights = match_pv_and_dv01(constraints, target)
    barbell = PortfolioPricer(
        tuple(
            Bond(bond.bond_id, bond.maturity_years, bond.coupon_pct, bond.face_usd * weight)
            for bond, weight in zip(wings.bonds, weights, strict=True)
        )
    )
    return {"5Y bullet": bullet, "2Y/10Y barbell": barbell}


def match_pv_and_dv01(legs: FloatArray, target: FloatArray) -> FloatArray:
    """Solve for quantities from two legs' PV and parallel DV01 in their native units."""
    scale = np.where(legs[:, 0] != 0, legs[:, 0], np.max(np.abs(legs), axis=1))
    if (scale == 0).any():
        raise ValueError("Each matching constraint requires exposure on at least one leg")
    try:
        return np.linalg.solve(legs / scale[:, None], target / scale)
    except np.linalg.LinAlgError as error:
        raise ValueError("The two legs cannot independently match both PV and DV01") from error
