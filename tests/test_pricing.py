from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fifr.market import RATE_TENORS
from fifr.pricing import Bond, ParCurve, PortfolioPricer
from fifr.scenarios import duration_matched_books, scenario_pnl

_AUCTIONS = pd.read_csv(Path(__file__).with_name("fixtures") / "treasury_auctions.csv")


def test_bootstrap_matches_flat_discounting_and_reprices_market_par_coupons():
    flat = ParCurve().discount_factors(np.full(len(RATE_TENORS), 400.0))
    np.testing.assert_allclose(flat, 1.02 ** -np.arange(1, 61), rtol=1e-13, atol=0)

    par_bp = np.array([450, 440, 420, 410, 405, 415, 430, 460, 455])
    bonds = tuple(
        Bond(f"bond-{years}", years, rate / 100, 100.0)
        for years, rate in zip(RATE_TENORS, par_bp, strict=True)
    )
    np.testing.assert_allclose(PortfolioPricer(bonds).position_values(par_bp), 100, rtol=0, atol=1e-11)


def test_flat_negative_curve_allows_discount_factors_above_one():
    actual = ParCurve().discount_factors(np.full(len(RATE_TENORS), -50.0))
    np.testing.assert_allclose(actual, (1 - 0.005 / 2) ** -np.arange(1, 61))


def test_rate_dv01_and_spread_cs01_have_correct_units_and_support_shorts():
    pricer = PortfolioPricer((Bond("corp", 5, 0, -100_000.0, "BBB"),))
    state = np.r_[np.full(len(RATE_TENORS), 400.0), 125.0]
    expected_pv = -100_000 * 1.02**-10 * np.exp(-0.0125 * 5)
    sens = pricer.sensitivities(state)
    assert pricer.value(state) == pytest.approx(expected_pv, rel=1e-14)
    assert sens[-1] == pytest.approx(expected_pv * 5e-4, rel=5e-8)
    assert sens[:-1].sum() == pytest.approx(expected_pv * 5e-4 / 1.02, rel=2e-7)
    both = pricer.position_values(np.stack([state, state + 1]))
    assert both.shape == (2, 1)


def test_repricing_attribution_and_absolute_spread_shock():
    pricer = PortfolioPricer((Bond("BBB", 4, 0, 1_000_000, "BBB"), Bond("UST", 10, 4, 1_000_000)))
    quotes = np.r_[np.full(len(RATE_TENORS), 400.0), 200.0]
    changes = pd.DataFrame(
        [np.r_[np.zeros(len(RATE_TENORS)), 50], np.r_[np.full(len(RATE_TENORS), 100), 50]],
        columns=pricer.factors,
    )
    result = scenario_pnl(pricer, quotes, changes)
    corporate_pv = 1_000_000 * 1.02**-8 * np.exp(-0.02 * 4)
    assert result.iloc[0]["spread_pnl_usd"] == pytest.approx(corporate_pv * np.expm1(-0.005 * 4))
    assert result.iloc[0]["rates_pnl_usd"] == 0
    assert result.iloc[1]["full_pnl_usd"] < 0
    np.testing.assert_allclose(result.rates_pnl_usd + result.spread_pnl_usd, result.full_pnl_usd, rtol=1e-13)


def test_duration_matched_books_have_different_belly_risk():
    rates = np.array([435, 422, 405, 407, 410, 415, 420, 432, 450], dtype=float)
    bullet, barbell = duration_matched_books(rates).values()
    assert bullet.value(rates) == pytest.approx(barbell.value(rates), abs=1e-6, rel=0)
    assert bullet.sensitivities(rates).sum() == pytest.approx(
        barbell.sensitivities(rates).sum(), abs=1e-6, rel=0
    )
    assert bullet.sensitivities(rates)[4] > 40_000
    assert abs(barbell.sensitivities(rates)[4]) < 500


def test_rejects_invalid_cashflow_terms_and_curve():
    with pytest.raises(ValueError, match="multiple"):
        Bond("bad", 5.2, 4.0, 100)
    with pytest.raises(ValueError, match="discount factor"):
        ParCurve().discount_factors([200] * 8 + [100_000])
    with pytest.raises(ValueError, match="unique"):
        PortfolioPricer((Bond("duplicate", 5, 4, 1.0),) * 2)


@pytest.mark.parametrize("row", _AUCTIONS.to_dict("records"), ids=_AUCTIONS["cusip"].to_list())
def test_reproduces_published_treasury_auction_price(row):
    assert row["issue_date"] == row["dated_date"] and row["first_int_period"] == "Normal"
    assert row["int_payment_frequency"] == "Semi-Annual"
    maturity = int(row["security_term"].split("-")[0])
    pricer = PortfolioPricer((Bond(row["cusip"], maturity, row["int_rate"], 100.0),))
    flat = np.full(len(RATE_TENORS), row["high_yield"] * 100)
    assert abs(pricer.value(flat) - row["price_per100"]) < 5.1e-7
