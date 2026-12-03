import numpy as np
import pandas as pd
import pytest
from scipy.stats import chi2, norm

from fifr.market import RATE_NAMES, MarketHistory
from fifr.pricing import Bond, PortfolioPricer
from fifr.risk import (
    CurvePCA,
    RiskForecaster,
    RiskSettings,
    covariance,
    coverage_tests,
    historical_tail,
)


def test_covariance_matches_sample_and_weighted_variance():
    moves = np.array([[2.0, 3.0], [4.0, 6.0], [8.0, 12.0]])
    sample = covariance(moves)
    np.testing.assert_allclose(sample, np.cov(moves.T, ddof=1))
    weighted = covariance(moves[:2], np.array([0.1, 0.9]))
    np.testing.assert_allclose(weighted, [[2.0, 3.0], [3.0, 4.5]])
    assert np.linalg.eigvalsh(sample).min() >= -1e-12


def test_pca_recovers_a_rank_one_curve_and_parallel_volatility():
    parallel_move = np.arange(-12, 12, 2.0)
    moves = np.repeat(parallel_move[:, None], len(RATE_NAMES), axis=1)
    pca = CurvePCA.from_covariance(covariance(moves))
    assert pca.explained_share[0] == pytest.approx(1.0)
    np.testing.assert_allclose(pca.rate_projection(moves[0]), moves[0])

    pricer = PortfolioPricer((Bond("UST-5Y", 5, 4, 100_000),))
    rates = np.full(len(RATE_NAMES), 400.0)
    sensitivity = pricer.sensitivities(rates)
    settings = RiskSettings(window=len(moves), confidence=0.95)
    result = RiskForecaster(pricer, settings).forecast(rates, sensitivity, moves).table
    expected_vol = abs(sensitivity.sum()) * parallel_move.std(ddof=1)
    for model in ("parallel_normal", "pca3_normal", "key_rate_normal"):
        assert result.loc[model, "sigma_usd"] == pytest.approx(expected_vol, rel=1e-12)
        assert result.loc[model, "var_usd"] == pytest.approx(norm.ppf(0.95) * expected_vol, rel=1e-12)


def test_historical_es_uses_the_fractional_boundary_observation():
    losses = np.arange(1, 11, dtype=float)
    assert historical_tail(losses, 0.75) == pytest.approx((8, (10 + 9 + 0.5 * 8) / 2.5))
    assert historical_tail(losses, 0.99) == pytest.approx((10, 10))


def test_backtest_conditioning_excludes_realized_shock_and_later_quotes():
    dates = pd.bdate_range("2024-01-01", periods=45)
    rng = np.random.default_rng(48)
    quotes = 400 + rng.normal(0, 5.0, (len(dates), len(RATE_NAMES))).cumsum(axis=0)
    reference = pd.DataFrame(quotes, index=dates, columns=RATE_NAMES)
    forecaster = RiskForecaster(PortfolioPricer((Bond("UST", 5, 4, 100_000.0),)), RiskSettings(window=20))
    original, pnl, _ = forecaster.backtest(MarketHistory(reference, (), 0))
    chosen = dates[26]
    shocked = reference.copy()
    shocked.loc[chosen:] += 80.0
    modified, _, _ = forecaster.backtest(MarketHistory(shocked, (), 0))
    left = original.loc[original["loss_date"].eq(chosen)]
    right = modified.loc[modified["loss_date"].eq(chosen)]
    np.testing.assert_allclose(left["var_usd"], right["var_usd"])
    np.testing.assert_allclose(left["es_usd"], right["es_usd"])
    assert (left["loss_usd"] < right["loss_usd"]).all()
    assert (original["training_end"] <= original["as_of"]).all()
    assert (original["as_of"] < original["loss_date"]).all()
    np.testing.assert_allclose(
        pnl["rate_linear_usd"] + pnl["spread_linear_usd"] + pnl["nonlinear_residual_usd"],
        pnl["full_pnl_usd"],
        atol=1e-9,
    )


def test_coverage_handles_zero_and_clustered_exceptions():
    hits = np.zeros(100, dtype=bool)
    dates_adjacent = np.ones(len(hits) - 1, dtype=bool)
    no_breaches = coverage_tests(hits, dates_adjacent, 0.05)
    assert 0 <= no_breaches["kupiec_p"] < 0.01
    assert np.isnan(no_breaches["christoffersen_independence_p"])
    hits[10:15] = True
    clustered = coverage_tests(hits, dates_adjacent, 0.05)
    assert clustered["kupiec_p"] == 1.0
    assert clustered["christoffersen_independence_p"] < 0.01
    dates_adjacent[23] = False
    assert np.isnan(coverage_tests(hits, dates_adjacent, 0.05)["christoffersen_conditional_p"])


def test_conditional_coverage_conditions_both_likelihoods_on_first_observation():
    # The opening exception contributes to Kupiec but has no incoming transition.
    hits = np.array([True, False, True, True, False, False])
    null_probability = 0.25
    summary = coverage_tests(hits, np.ones(5, dtype=bool), null_probability)
    null_likelihood = null_probability**2 * (1 - null_probability) ** 3
    markov_likelihood = (1 / 2) ** 2 * (1 / 3) * (2 / 3) ** 2
    conditional_statistic = 2 * np.log(markov_likelihood / null_likelihood)
    assert summary["christoffersen_conditional_p"] == pytest.approx(chi2.sf(conditional_statistic, 2))


def test_covariance_rejects_degenerate_weights():
    with pytest.raises(ValueError, match="two effective observations"):
        covariance(np.eye(3), np.array([0.0, 1.0, 0.0]))
