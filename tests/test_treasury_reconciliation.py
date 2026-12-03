from datetime import date

import numpy as np
import pandas as pd
import pytest

from fifr.market import RATE_NAMES
from fifr.pricing import ParCurve
from fifr.reconcile import reconcile_marks
from fifr.treasury import DatedTreasuryPricer, TreasuryNote


def test_end_of_month_schedule_accrual_and_cash_entitlement():
    note = TreasuryNote("EOM", date(2024, 2, 29), date(2026, 2, 28), 4.0)
    assert note.coupon_dates[:3] == (date(2024, 2, 29), date(2024, 8, 31), date(2025, 2, 28))
    prior, coupon = date(2024, 8, 30), date(2024, 8, 31)
    assert note.accrued(prior) == pytest.approx(2 * 183 / 184)
    assert note.accrued(coupon) == 0
    assert note.coupons_received(prior, coupon) == 2
    assert note.coupons_received(coupon, date(2024, 9, 1)) == 0


def test_dated_pricer_matches_flat_curve_closed_form_between_coupons():
    note = TreasuryNote("MID", date(2024, 2, 15), date(2025, 2, 15), 4.0)
    settlement = date(2024, 5, 16)
    curve = ParCurve()
    mark = DatedTreasuryPricer(note, curve).mark(settlement, curve.discount_factors(np.full(9, 500.0)))
    fraction = 91 / 182
    expected_dirty = 2 / 1.025 ** (1 - fraction) + 102 / 1.025 ** (2 - fraction)
    assert mark.dirty == pytest.approx(expected_dirty)
    assert mark.clean == pytest.approx(expected_dirty - 1)


def test_attribution_reconciles_across_coupon_and_distinguishes_market_basis():
    cusip = "NOTE"
    note = TreasuryNote(cusip, date(2024, 2, 15), date(2025, 2, 15), 4.0)
    first, last = date(2024, 8, 13), date(2024, 8, 16)
    quotes = pd.DataFrame(400.0, index=pd.bdate_range(first, last), columns=RATE_NAMES)
    quotes.loc[pd.Timestamp(last)] = 425
    marks = pd.DataFrame(
        [(cusip, first, date(2024, 8, 14), 100), (cusip, last, date(2024, 8, 19), 99.7)],
        columns=["cusip", "mark_date", "settlement_date", "clean_price"],
    )
    prices, pnl = reconcile_marks(quotes, marks, {cusip: note})
    row = pnl.iloc[0]
    assert row.treasury_sessions == 3
    assert row.coupon_cash == 2
    assert row.observed_pnl == pytest.approx(99.7 - 100 + 2 * (1 + 4 / 184 - 181 / 182))
    assert row.model_pnl == pytest.approx(row.carry + row.roll_down + row.curve_pnl, abs=1e-12)
    assert row.observed_minus_model == pytest.approx(prices.clean_error.iloc[0] - prices.clean_error.iloc[1])
    with pytest.raises(ValueError, match="Missing complete Treasury curve"):
        reconcile_marks(quotes.iloc[1:], marks, {cusip: note})
