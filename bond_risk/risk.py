from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np
import pandas as pd
from scipy.special import xlogy
from scipy.stats import chi2, norm

from bond_risk.market import CREDIT_SERIES, RATE_NAMES, RATE_TENORS, MarketHistory
from bond_risk.pricing import FloatArray

NORMAL_METHODS = ("parallel_normal", "pca3_normal", "key_rate_normal", "key_rate_ewma", "key_rate_shrinkage")
METHODS = (*NORMAL_METHODS, "historical_full")
N_RATE = len(RATE_NAMES)
N_PC = 3


@dataclass(frozen=True)
class RiskSettings:
    window: int = 250
    confidence: float = 0.975
    half_life: float = 60.0
    shrinkage: float = 0.2

    def __post_init__(self) -> None:
        minimum_window = len(RATE_NAMES) + len(CREDIT_SERIES) + 1
        if self.window < minimum_window:
            raise ValueError(f"Use at least {minimum_window} prior market moves per forecast")
        if not 0.5 < self.confidence < 1:
            raise ValueError("Confidence must be between 0.5 and 1")
        if not np.isfinite(self.half_life) or self.half_life <= 0:
            raise ValueError("EWMA half-life must be positive and finite")
        if not 0 <= self.shrinkage <= 1:
            raise ValueError("Diagonal shrinkage must be between 0 and 1")


def covariance(moves_bp: FloatArray, weights: FloatArray | None = None) -> FloatArray:
    """Estimate quote-change covariance in bp squared, with rows as observations."""
    if moves_bp.ndim != 2 or moves_bp.shape[0] < 2 or moves_bp.shape[1] == 0:
        raise ValueError("Covariance requires at least two observations and one quote factor")
    if not np.isfinite(moves_bp).all():
        raise ValueError("Quote changes must be finite")
    samples = len(moves_bp)
    if weights is None:
        weights = np.full(samples, 1 / samples)
    else:
        if weights.shape != (samples,) or not np.isfinite(weights).all() or (weights < 0).any():
            raise ValueError("Each quote change requires a nonnegative finite weight")
        maximum = weights.max()
        if maximum == 0:
            raise ValueError("Covariance weights must include positive mass")
        weights = weights / maximum
        weights /= weights.sum()
    correction = 1 - weights @ weights
    if correction <= 0:
        raise ValueError("Covariance requires at least two effective observations")
    centered = moves_bp - weights @ moves_bp
    return ((centered * weights[:, None]).T @ centered) / correction


@dataclass(frozen=True)
class CurvePCA:
    """Covariance principal components of changes in Treasury par yields."""

    loadings: FloatArray
    explained_share: FloatArray

    @classmethod
    def from_covariance(cls, rate_cov: FloatArray) -> CurvePCA:
        values, vectors = np.linalg.eigh(rate_cov)
        values = np.maximum(values[::-1], 0.0)
        loadings = vectors[:, ::-1].copy()
        for index in range(loadings.shape[1]):
            loading = loadings[:, index]
            if loading[np.argmax(np.abs(loading))] < 0:
                loading *= -1
        total = values.sum()
        return cls(loadings, values / total if total > 0 else np.zeros_like(values))

    def rate_projection(self, shock: FloatArray, components: int = N_PC) -> FloatArray:
        basis = self.loadings[:, :components]
        return (shock @ basis) @ basis.T


def historical_tail(losses_usd: FloatArray, confidence: float) -> tuple[float, float]:
    """Empirical quantile and integral of the empirical upper-tail quantile."""
    if losses_usd.ndim != 1 or losses_usd.size == 0 or not np.isfinite(losses_usd).all():
        raise ValueError("The empirical tail requires a finite, nonempty vector of losses")
    if not 0 < confidence < 1:
        raise ValueError("Confidence must be between 0 and 1")
    ordered = np.sort(losses_usd)
    n = len(ordered)
    probability = confidence * n
    index = int(np.ceil(probability)) - 1
    boundary_mass = (index + 1) - probability
    es = (ordered[index + 1 :].sum() + boundary_mass * ordered[index]) / (n - probability)
    return float(ordered[index]), float(es)


@dataclass(frozen=True)
class RiskForecast:
    table: pd.DataFrame
    sample_cov: FloatArray
    pca: CurvePCA


class RiskPricer(Protocol):
    @property
    def factors(self) -> tuple[str, ...]: ...

    def value(self, quotes_bp: FloatArray) -> FloatArray | np.float64: ...

    def sensitivities(self, quotes_bp: FloatArray) -> FloatArray: ...


class RiskForecaster:
    def __init__(self, pricer: RiskPricer, settings: RiskSettings) -> None:
        self.pricer = pricer
        self.settings = settings
        ages = np.arange(settings.window - 1, -1, -1)
        self._time_weights = np.exp2(-ages / settings.half_life)
        if 1 - (self._time_weights @ self._time_weights) / self._time_weights.sum() ** 2 <= 0:
            raise ValueError("EWMA half-life leaves fewer than two effective observations")
        normal_quantile = norm.ppf(settings.confidence)
        self._normal_vars = normal_quantile, norm.pdf(normal_quantile) / (1 - settings.confidence)

    def forecast(
        self, quotes_bp: FloatArray, sensitivity_usd_per_bp: FloatArray, moves_bp: FloatArray
    ) -> RiskForecast:
        """Forecast the next close from quote changes through the valuation close."""
        quote_count = len(self.pricer.factors)
        if quotes_bp.shape != (quote_count,) or not np.isfinite(quotes_bp).all():
            raise ValueError("Forecast requires one finite valuation quote per factor")
        if moves_bp.shape != (self.settings.window, quote_count):
            raise ValueError("Forecast inputs do not match the configured window and quote factors")
        if sensitivity_usd_per_bp.shape != (quote_count,) or not np.isfinite(sensitivity_usd_per_bp).all():
            raise ValueError("Forecast requires one finite sensitivity per quote factor")
        sample = covariance(moves_bp)
        pca = CurvePCA.from_covariance(sample[:N_RATE, :N_RATE])
        ewma = covariance(moves_bp, self._time_weights)
        blend = self.settings.shrinkage
        shrink = (1 - blend) * sample + blend * np.diag(sample.diagonal())

        parallel = sensitivity_usd_per_bp.copy()
        parallel[:N_RATE] = sensitivity_usd_per_bp[:N_RATE].mean()
        reduced = sensitivity_usd_per_bp.copy()
        reduced[:N_RATE] = pca.rate_projection(sensitivity_usd_per_bp[:N_RATE])

        normal_inputs = (
            (parallel, sample),
            (reduced, sample),
            (sensitivity_usd_per_bp, sample),
            (sensitivity_usd_per_bp, ewma),
            (sensitivity_usd_per_bp, shrink),
        )
        rows: list[tuple[float, float, float]] = []
        for exposure, cov in normal_inputs:
            sigma = np.sqrt(max(float(exposure @ cov @ exposure), 0.0))
            rows.append((sigma, sigma * self._normal_vars[0], sigma * self._normal_vars[1]))
        losses = self.pricer.value(quotes_bp) - self.pricer.value(quotes_bp + moves_bp)
        var, es = historical_tail(losses, self.settings.confidence)
        rows.append((float(losses.std(ddof=1)), var, es))
        table = pd.DataFrame(
            rows, columns=["sigma_usd", "var_usd", "es_usd"], index=pd.Index(METHODS, name="model")
        )
        return RiskForecast(table, sample, pca)

    def backtest(self, history: MarketHistory) -> tuple[pd.DataFrame, pd.DataFrame, RiskForecast]:
        if tuple(history.quotes.columns) != self.pricer.factors:
            raise ValueError("History columns must match the pricing factors in order")
        changes = history.changes()
        window = self.settings.window
        if len(changes) <= window:
            raise ValueError(f"Need more than {window} usable one-session moves for the backtest")

        targets = changes.index[window:]
        observation_dates = history.quotes.index.to_series().shift(1).loc[targets]
        previous = history.quotes.shift(1).loc[targets].to_numpy()
        current = history.quotes.loc[targets].to_numpy()
        realized_pnl = self.pricer.value(current) - self.pricer.value(previous)
        exposures = self.pricer.sensitivities(previous)
        moves = changes.to_numpy()
        forecasts, pnl_rows = [], []
        for i, end in enumerate(targets):
            estimation = moves[i : i + window]
            result = self.forecast(previous[i], exposures[i], estimation)
            frame = result.table.reset_index()
            frame["as_of"] = observation_dates.iloc[i]
            frame["loss_date"] = end
            frame["training_end"] = changes.index[i + window - 1]
            frame["loss_usd"] = -realized_pnl[i]
            forecasts.append(frame)

            realized_move, exposure = moves[i + window], exposures[i]
            rate_moves = realized_move[:N_RATE]
            rates = exposure[:N_RATE]
            linear_rates = -float(rates @ rate_moves)
            linear_spread = -float(exposure[N_RATE:] @ realized_move[N_RATE:])
            pnl_rows.append(
                {
                    "loss_date": end,
                    "full_pnl_usd": realized_pnl[i],
                    "parallel_pnl_usd": -rates.sum() * rate_moves.mean() + linear_spread,
                    "pca3_pnl_usd": -rates @ result.pca.rate_projection(rate_moves) + linear_spread,
                    "key_rate_pnl_usd": linear_rates + linear_spread,
                    "rate_linear_usd": linear_rates,
                    "spread_linear_usd": linear_spread,
                    "nonlinear_residual_usd": realized_pnl[i] - (linear_rates + linear_spread),
                }
            )

        latest = history.quotes.dropna().iloc[-1].to_numpy()
        snapshot = self.forecast(latest, self.pricer.sensitivities(latest), moves[-window:])
        return pd.concat(forecasts, ignore_index=True), pd.DataFrame(pnl_rows), snapshot


def _bernoulli_log_likelihood(nonhits: int, hits: int, probability: float) -> float:
    return float(xlogy(nonhits, 1 - probability) + xlogy(hits, probability))


def coverage_tests(hits: np.ndarray, adjacent: np.ndarray, tail_probability: float) -> dict[str, float]:
    """Test coverage and first-order dependence on adjacent forecast sessions."""
    if hits.ndim != 1 or hits.size == 0 or hits.dtype != bool:
        raise ValueError("Coverage requires a nonempty vector of Boolean exceptions")
    if adjacent.shape != (hits.size - 1,) or adjacent.dtype != bool:
        raise ValueError("Adjacency must identify each pair of successive forecasts")
    if not 0 < tail_probability < 1:
        raise ValueError("The null exception probability must be between 0 and 1")
    n = hits.size
    breached = int(hits.sum())
    ll_null = _bernoulli_log_likelihood(n - breached, breached, tail_probability)
    ll_alternative = _bernoulli_log_likelihood(n - breached, breached, breached / n)
    lr_coverage = max(0.0, 2 * (ll_alternative - ll_null))

    transitions = np.bincount((2 * hits[:-1].astype(int) + hits[1:])[adjacent], minlength=4).reshape(2, 2)
    previous_counts = transitions.sum(axis=1)
    lr_independence = np.nan
    lr_conditional = np.nan
    if (previous_counts > 0).all():
        next_counts = transitions.sum(axis=0)
        pooled = _bernoulli_log_likelihood(*next_counts, next_counts[1] / next_counts.sum())
        by_state = sum(_bernoulli_log_likelihood(*row, row[1] / row.sum()) for row in transitions)
        lr_independence = max(0.0, 2 * (by_state - pooled))
        if adjacent.all():
            # Both likelihoods condition on the first exception indicator.
            transition_null = _bernoulli_log_likelihood(*next_counts, tail_probability)
            lr_conditional = max(0.0, 2 * (by_state - transition_null))
    return {
        "kupiec_p": float(chi2.sf(lr_coverage, 1)),
        "christoffersen_independence_p": float(chi2.sf(lr_independence, 1)),
        "christoffersen_conditional_p": float(chi2.sf(lr_conditional, 2)),
    }


def quantile_loss(loss: FloatArray, var: FloatArray, confidence: float) -> FloatArray:
    error = loss - var
    return np.maximum(confidence * error, (confidence - 1) * error)


def summarize_backtest(forecasts: pd.DataFrame, confidence: float) -> pd.DataFrame:
    rows = []
    for model, frame in forecasts.groupby("model", sort=False):
        error = (frame["loss_usd"] - frame["var_usd"]).to_numpy()
        hits = error > 0
        adjacent = frame["loss_date"].to_numpy()[:-1] == frame["as_of"].to_numpy()[1:]
        es_error = frame.loc[hits, "loss_usd"] - frame.loc[hits, "es_usd"]
        rows.append(
            {
                "model": model,
                "forecasts": len(hits),
                "exceptions": int(hits.sum()),
                "exception_rate": hits.mean(),
                "var_pinball_usd": quantile_loss(frame.loss_usd.to_numpy(), frame.var_usd.to_numpy(), confidence).mean(),
                "mean_loss_minus_es_on_hits_usd": es_error.mean(),
                **coverage_tests(hits, adjacent, 1 - confidence),
            }
        )
    return pd.DataFrame(rows).set_index("model")


def pca_table(pca: CurvePCA) -> pd.DataFrame:
    return pd.DataFrame(
        pca.loadings[:, :N_PC],
        index=pd.Index(RATE_TENORS, name="tenor_years"),
        columns=[f"PC{i + 1}" for i in range(N_PC)],
    )
