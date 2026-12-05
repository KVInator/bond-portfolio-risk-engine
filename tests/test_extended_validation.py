from datetime import date
from hashlib import sha256
import json

import numpy as np
import pandas as pd
import pytest

from bond_risk.credit import CREDIT_DATA, prepare_pairs
from bond_risk.curve_challenger import SvenssonCurve, load_parameters
from bond_risk.observed import DEFAULT_DATA, TreasuryPanel
from bond_risk.validation import GSW_DATA, RECENT_DATA, paired_block_interval, run_validation


def test_svensson_flat_curve_has_analytic_discounts():
    curve = SvenssonCurve()
    parameters = curve.discount_factors(np.array([4., 0., 0., 0., 2., 4.]))
    maturities = np.array([0., 0.5, 1., 5., 30.])
    np.testing.assert_allclose(curve.discount_at(parameters, maturities), np.exp(-0.04 * maturities))


def test_paired_block_interval_preserves_constant_difference_and_weighting():
    estimate, low, high = paired_block_interval([np.full(3, -8.), np.full(9, -4.)], block=2, replicates=100)
    assert (estimate, low, high) == (-5., -5., -5.)


def test_credit_pairs_break_at_gaps_and_partition_issuer_prefixes():
    frame = pd.DataFrame([
        ("123456AA1", "2024-01-02", 1, 2., 1., .01, 5),
        ("123456AA1", "2024-01-03", 2, 2., 1.5, .011, 7),
        ("123456AA1", "2024-01-05", 2, 2., 1.5, .012, 6),
        ("123456BB2", "2024-01-02", 2, 8., 3., .02, 5),
        ("123456BB2", "2024-01-03", 2, 8., 3., .021, 5),
    ], columns=[
        "cusip", "trade_date", "industry", "years_to_maturity", "duration_years", "spread_decimal", "trade_count",
    ])
    dates = pd.date_range("2024-01-02", "2024-01-05")
    pairs, stats = prepare_pairs(frame, dates)
    assert stats["consecutive_pairs"] == 2
    assert pairs.trade_date.eq(pd.Timestamp("2024-01-03")).all()
    assert pairs.iloc[0].industry == 1
    assert pairs.iloc[0].prior_duration == 1.
    assert pairs.heldout.nunique() == 1


@pytest.mark.parametrize("directory", [RECENT_DATA, CREDIT_DATA])
def test_retained_release_file_hashes(directory):
    manifest = json.loads((directory / "manifest.json").read_text())
    for file, expected in manifest["files"].items():
        assert sha256((directory / file).read_bytes()).hexdigest() == expected


def test_matched_2022_evaluation_and_attribution_identity():
    result = run_validation(TreasuryPanel.load(DEFAULT_DATA), TreasuryPanel.load(RECENT_DATA), load_parameters(GSW_DATA))
    later = result.coverage.loc[result.coverage.period.eq("later")]
    assert later.formation.tolist() == [date(2022, 1, 3), date(2022, 7, 1)]
    assert later.matched_intervals.tolist() == [123, 124]
    assert later.challenger_intervals.tolist() == [123, 124]
    residuals = result.residuals
    parts = [
        "observed_minus_svensson_usd", "svensson_minus_par_usd", "par_minus_key_rate_usd", "key_rate_minus_parallel_usd",
    ]
    np.testing.assert_allclose(
        residuals[parts].sum(axis=1), residuals.observed_pnl_usd - residuals.parallel_pnl_usd, atol=1e-8, rtol=0,
    )
    scored = result.scores.loc[result.scores.period.eq("later")].pivot(index="portfolio", columns="model", values="exceptions")
    assert scored.parallel_normal.tolist() == [29, 32, 35]
    assert scored.historical_full.tolist() == [16, 17, 16]
    assert scored.exposure_rule.equals(scored.historical_full)
