"""Run the fixed Treasury cohort protocol and write reproducible validation tables."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from bond_risk.curve_challenger import GSW_COLUMNS, SvenssonCurve, load_parameters
from bond_risk.observed import DEFAULT_DATA, ObservedStudy, TreasuryPanel
from bond_risk.pricing import FloatArray
from bond_risk.reconcile import reconcile_marks
from bond_risk.risk import RiskSettings, quantile_loss

ROOT = Path(__file__).resolve().parents[1]
RECENT_DATA = ROOT / "data/treasury_validation"
GSW_DATA = RECENT_DATA / "gsw_parameters.csv"
PARALLEL = "parallel_normal"
HISTORICAL = "historical_full"
RULE = "exposure_rule"
WINGS = ((2, 10), (3, 7))
RATIO_THRESHOLD = 1.10


def paired_block_interval(
    differences: Sequence[FloatArray], *, block: int = 10, replicates: int = 2000, seed: int = 2718,
) -> tuple[float, float, float]:
    """Resample contiguous date blocks within each cohort after aggregating same-date observations."""
    if block < 1 or replicates < 1 or not differences:
        raise ValueError("Paired intervals require nonempty samples and positive resampling settings")
    rng = np.random.default_rng(seed)
    totals = np.zeros(replicates)
    counts = 0
    for values in differences:
        if values.ndim != 1 or not len(values) or not np.isfinite(values).all():
            raise ValueError("Paired score differences must be finite date vectors")
        count = len(values)
        width = min(count, block)
        starts = rng.integers(0, count - width + 1, size=(replicates, (count + width - 1) // width))
        indices = (starts[..., None] + np.arange(width)).reshape(replicates, -1)[:, :count]
        totals += values[indices].sum(axis=1)
        counts += count
    estimate = sum(values.sum() for values in differences) / counts
    low, high = np.quantile(totals / counts, [0.025, 0.975])
    return float(estimate), float(low), float(high)


@dataclass(frozen=True)
class ValidationResults:
    coverage: pd.DataFrame
    scores: pd.DataFrame
    paired: pd.DataFrame
    attribution: pd.DataFrame
    residuals: pd.DataFrame
    decisions: pd.DataFrame
    marks: pd.DataFrame

    def tables(self) -> dict[str, pd.DataFrame]:
        return {
            "treasury_coverage": self.coverage,
            "treasury_forecasts": self.scores,
            "treasury_paired_scores": self.paired,
            "treasury_attribution": self.attribution,
            "treasury_residuals": self.residuals,
            "treasury_decisions": self.decisions,
            "treasury_clean_marks": self.marks,
        }


def _challenger_study(
    panel: TreasuryPanel, study: ObservedStudy, parameters: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    aligned = parameters.reindex(panel.history.quotes.index)
    eligible = aligned.dropna().index
    supplied = study.security_marks.assign(clean_price=study.security_marks.observed_clean)
    supplied = supplied.loc[pd.to_datetime(supplied.mark_date).isin(eligible)]
    gsw_marks, gsw_pnl = reconcile_marks(
        aligned, supplied, panel.notes, curve=SvenssonCurve(), quote_names=GSW_COLUMNS,
    )
    clean_marks = study.security_marks[["cusip", "mark_date", "clean_error"]].merge(
        gsw_marks[["cusip", "mark_date", "clean_error"]], on=["cusip", "mark_date"],
        suffixes=("_par", "_svensson"), validate="one_to_one",
    )
    legs = gsw_pnl.loc[gsw_pnl.treasury_sessions.eq(1)]
    terms = legs.pivot(index=["start_mark", "end_mark"], columns="cusip", values="model_pnl")
    terms = terms.reindex(columns=study.face_usd.columns).dropna()
    portfolio_values = (terms @ (study.face_usd.T / 100)).stack().rename("svensson_pnl_usd").reset_index()
    portfolio_values = portfolio_values.rename(columns={"start_mark": "as_of", "end_mark": "loss_date"})
    matched = study.portfolio_pnl.merge(portfolio_values, on=["portfolio", "as_of", "loss_date"], validate="one_to_one")
    matched["observed_minus_svensson_usd"] = matched.observed_pnl_usd - matched.svensson_pnl_usd
    matched["svensson_minus_par_usd"] = matched.svensson_pnl_usd - matched.full_model_pnl_usd
    matched["par_minus_key_rate_usd"] = matched.full_model_pnl_usd - matched.key_rate_pnl_usd
    matched["key_rate_minus_parallel_usd"] = matched.key_rate_pnl_usd - matched.parallel_pnl_usd
    return matched, clean_marks


def _score_forecasts(
    study: ObservedStudy, settings: RiskSettings,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    keys = ["portfolio", "loss_date"]
    choices = study.portfolio_pnl[keys + ["key_rate_to_parallel_sd", "omitted_pc_variance_share"]].copy()
    choices["selected"] = np.where(choices.key_rate_to_parallel_sd >= RATIO_THRESHOLD, HISTORICAL, PARALLEL)
    scored = study.forecasts.merge(choices[keys + ["selected"]], on=keys, validate="many_to_one")
    rule = scored.loc[scored.model.eq(scored.selected)].assign(model=RULE)
    scored = pd.concat([scored, rule], ignore_index=True)
    scored["quantile_loss_usd"] = quantile_loss(scored.loss_usd.to_numpy(), scored.var_usd.to_numpy(), settings.confidence)
    scored["exception"] = scored.loss_usd.gt(scored.var_usd)
    return scored, choices


def run_validation(historical: TreasuryPanel, later: TreasuryPanel, gsw: pd.DataFrame) -> ValidationResults:
    settings = RiskSettings()
    cohorts = [
        *(("historical", historical, year, 1, 6) for year in range(2012, 2016)),
        ("later", later, 2022, 1, 6),
        ("later", later, 2022, 7, 12),
    ]
    coverage, forecasts, attribution, decisions, marks = [], [], [], [], []
    for period, panel, year, first, last in cohorts:
        end_of_month = date(year, last, 30 if last == 6 else 31)
        sessions = panel.history.quotes.loc[date(year, first, 1).isoformat():end_of_month.isoformat()]
        formation = sessions.dropna().index[0].date()
        end = sessions.index[-1].date()
        cohort = f"{year} H{1 if first == 1 else 2}"
        study = panel.study(formation, end, settings, wings=WINGS)
        matched, clean_marks = _challenger_study(panel, study, gsw)
        scored, choices = _score_forecasts(study, settings)
        coverage.append({
            "period": period, "cohort": cohort, "formation": formation, "end": end,
            "expected_intervals": len(sessions.loc[pd.Timestamp(formation):]) - 1,
            "matched_intervals": study.portfolio_pnl.loss_date.nunique(),
            "challenger_intervals": matched.loss_date.nunique(),
            "formation_cusips": ", ".join(study.face_usd.columns),
        })
        forecasts.append(scored.assign(period=period, cohort=cohort))
        forecast_cutoffs = scored.loc[scored.model.isin([PARALLEL, HISTORICAL])].pivot(
            index=["portfolio", "loss_date"], columns="model", values="var_usd",
        ).rename(columns={PARALLEL: "parallel_var_usd", HISTORICAL: "historical_var_usd"})
        matched = matched.join(forecast_cutoffs, on=["portfolio", "loss_date"], validate="one_to_one")
        matched["parallel_exceedance_usd"] = -matched.observed_pnl_usd - matched.parallel_var_usd
        attribution.append(matched.assign(period=period, cohort=cohort))
        decisions.append(choices.assign(period=period, cohort=cohort))
        marks.append(clean_marks.assign(period=period, cohort=cohort))

    scored = pd.concat(forecasts, ignore_index=True)
    summary = scored.groupby(["period", "portfolio", "model"], sort=True).agg(
        forecasts=("exception", "size"), exceptions=("exception", "sum"),
        mean_quantile_loss_usd=("quantile_loss_usd", "mean"),
    ).reset_index()
    summary["exception_rate"] = summary.exceptions / summary.forecasts
    summary["nominal_exceptions"] = summary.forecasts * (1 - settings.confidence)
    comparison = scored.pivot(index=["period", "portfolio", "cohort", "loss_date"], columns="model", values="quantile_loss_usd")
    intervals = []
    for (period, portfolio), subset in comparison.groupby(level=["period", "portfolio"]):
        for baseline, model in (
            (PARALLEL, "pca3_normal"), (PARALLEL, HISTORICAL), (PARALLEL, RULE),
            (HISTORICAL, RULE),
        ):
            differences = (subset[model] - subset[baseline]).sort_index()
            point, low, high = paired_block_interval(
                [cohort.to_numpy() for _, cohort in differences.groupby(level="cohort")]
            )
            intervals.append({
                "period": period, "portfolio": portfolio, "model": model, "baseline": baseline,
                "difference_usd": point, "low_usd": low, "high_usd": high,
            })

    residuals = pd.concat(attribution, ignore_index=True)
    pnl_columns = ["parallel_pnl_usd", "pca3_pnl_usd", "key_rate_pnl_usd", "full_model_pnl_usd", "svensson_pnl_usd"]
    absolute = residuals[pnl_columns].sub(residuals.observed_pnl_usd, axis=0).abs()
    mean_errors = absolute.assign(period=residuals.period, portfolio=residuals.portfolio).groupby(
        ["period", "portfolio"]
    ).mean().reset_index()
    return ValidationResults(
        pd.DataFrame(coverage), summary, pd.DataFrame(intervals), mean_errors, residuals,
        pd.concat(decisions, ignore_index=True), pd.concat(marks, ignore_index=True),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--later", type=Path, default=RECENT_DATA)
    parser.add_argument("--gsw", type=Path, default=GSW_DATA)
    parser.add_argument("--out", type=Path, default=ROOT / "scratch/runs/validation")
    args = parser.parse_args()
    result = run_validation(TreasuryPanel.load(args.historical), TreasuryPanel.load(args.later), load_parameters(args.gsw))
    args.out.mkdir(parents=True, exist_ok=True)
    for name, table in result.tables().items():
        table.to_csv(args.out / f"{name}.csv", index=False)
    print(result.coverage.to_string(index=False))
    print(result.scores.loc[result.scores.period.eq("later")].to_string(index=False))


if __name__ == "__main__":
    main()
