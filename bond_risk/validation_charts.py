"""Publication figures for the Treasury and corporate bond validation studies."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from bond_risk.credit import CREDIT_DATA

INK = "#173451"
BLUE = "#31749b"
GREEN = "#197969"
ORANGE = "#bd633b"
GRAY = "#8090a0"
PALE = "#edf2f7"


def _format(ax, xlabel: str) -> None:
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=PALE, linewidth=0.9)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(PALE)
    ax.tick_params(length=0, colors=INK, labelsize=9)
    ax.set_xlabel(xlabel, color=INK)


def _title(fig, title: str, detail: str) -> None:
    fig.suptitle(title, x=0.02, y=0.98, ha="left", fontsize=17, fontweight="bold", color=INK)
    fig.text(0.02, 0.89, detail, fontsize=10, color=GRAY)


def treasury_forecast_figure(scores: pd.DataFrame, intervals: pd.DataFrame) -> plt.Figure:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), gridspec_kw={"width_ratios": (1, 1.12)})
    fig.subplots_adjust(left=0.14, right=0.97, top=0.73, bottom=0.23, wspace=0.4)
    _title(fig, "Curve-aware forecasts helped all three books in 2022", "247 matched sessions per book  |  97.5% VaR  |  Paired 95% date-block intervals")
    later = scores.loc[scores.period.eq("later")]
    rows = ["5Y bullet", "3Y/7Y barbell", "2Y/10Y barbell"]
    y = np.arange(len(rows))
    panel = later.pivot(index="portfolio", columns="model", values="exceptions").reindex(rows)
    axes[0].barh(y - 0.16, panel.parallel_normal, 0.28, label="Parallel normal", color=GRAY)
    axes[0].barh(y + 0.16, panel.historical_full, 0.28, label="Full historical", color=GREEN)
    axes[0].axvline(later.nominal_exceptions.iloc[0], linestyle="--", color=ORANGE, linewidth=1.1, label="Nominal expectation")
    axes[0].set_yticks(y, rows, color=INK)
    axes[0].set_ylim(len(y) - 0.5, -0.5)
    axes[0].legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.01), ncol=2)
    _format(axes[0], "VaR exceptions")
    table = intervals.loc[intervals.period.eq("later") & intervals.model.eq("historical_full")].set_index("portfolio").loc[rows]
    center = table.difference_usd.to_numpy() / 1e3
    lo, hi = table.low_usd.to_numpy() / 1e3, table.high_usd.to_numpy() / 1e3
    axes[1].errorbar(center, y, xerr=[center - lo, hi - center], fmt="o", color=GREEN, capsize=4)
    axes[1].axvline(0, linestyle="--", color=GRAY, linewidth=1)
    axes[1].set_yticks(y, rows, color=INK)
    axes[1].set_ylim(len(y) - 0.5, -0.5)
    _format(axes[1], "Full historical minus parallel quantile loss (USD k)")
    return fig


def attribution_figure(errors: pd.DataFrame, residuals: pd.DataFrame) -> plt.Figure:
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.7))
    fig.subplots_adjust(left=0.13, right=0.97, top=0.73, bottom=0.23, wspace=0.55)
    _title(fig, "Changing the pricing curve helped some books", "2022  |  Published FedInvest marks  |  Same cash flows for both curves")
    later = errors.loc[errors.period.eq("later")].set_index("portfolio")
    y = np.arange(len(later))
    axes[0].barh(y - 0.16, later.full_model_pnl_usd / 1e3, 0.28, color=BLUE, label="Treasury par bootstrap")
    axes[0].barh(y + 0.16, later.svensson_pnl_usd / 1e3, 0.28, color=GREEN, label="Fed Svensson")
    axes[0].set_yticks(y, later.index, color=INK)
    axes[0].set_ylim(len(y) - 0.5, -0.5)
    axes[0].legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.01), ncol=2)
    _format(axes[0], "Mean absolute P&L error (USD k)")

    later_residuals = residuals.loc[residuals.period.eq("later")].copy()
    subset = later_residuals.loc[later_residuals.parallel_exceedance_usd.gt(0)].nlargest(4, "parallel_exceedance_usd")
    parts = {
        "observed_minus_svensson_usd": ("Observed − Svensson", ORANGE),
        "svensson_minus_par_usd": ("Svensson − par", GRAY),
        "par_minus_key_rate_usd": ("Full par − key rate", BLUE),
        "key_rate_minus_parallel_usd": ("Key rate − parallel", GREEN),
    }
    y = np.arange(len(subset))
    positive = np.zeros(len(subset))
    negative = np.zeros(len(subset))
    for column, (name, color) in parts.items():
        values = subset[column].to_numpy() / 1e3
        start = np.where(values >= 0, positive, negative)
        axes[1].barh(y, values, left=start, label=name, color=color, height=0.58)
        positive += np.maximum(values, 0)
        negative += np.minimum(values, 0)
    axes[1].axvline(0, color=GRAY, linewidth=1)
    axes[1].set_yticks(y, subset.loss_date.astype(str) + "\n" + subset.portfolio, color=INK)
    axes[1].set_ylim(len(y) - 0.5, -0.5)
    axes[1].legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.29), ncol=2)
    _format(axes[1], "P&L error decomposition on largest parallel VaR misses (USD k)")
    return fig


def credit_figure(summary: pd.DataFrame) -> plt.Figure:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    fig.subplots_adjust(left=0.11, right=0.97, top=0.73, bottom=0.24, wspace=0.47)
    _title(fig, "Industry and maturity helped within relative moves", "Corporate spread-return proxy  |  2024 issuer holdout  |  Paired 95% date-block intervals")
    heldout = summary.loc[summary.period.eq("2024 holdout")].set_index("normalization").loc[["absolute", "relative"]]
    y = np.arange(2)
    labels = ["Absolute moves", "Relative moves"]
    axes[0].barh(y - 0.15, heldout.market_mae_bp, 0.26, color=GRAY, label="Market only")
    axes[0].barh(y + 0.15, heldout.sector_maturity_mae_bp, 0.26, color=GREEN, label="Industry + maturity")
    axes[0].set_yticks(y, labels, color=INK)
    axes[0].set_ylim(len(y) - 0.5, -0.5)
    axes[0].legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.01), ncol=2)
    _format(axes[0], "Mean daily absolute error (bp of return)")
    center = heldout.difference_bp.to_numpy()
    axes[1].errorbar(
        center, y, xerr=[center - heldout.low_bp.to_numpy(), heldout.high_bp.to_numpy() - center],
        fmt="o", color=GREEN, capsize=4,
    )
    axes[1].axvline(0, color=GRAY, linestyle="--")
    axes[1].set_yticks(y, labels, color=INK)
    axes[1].set_ylim(len(y) - 0.5, -0.5)
    _format(axes[1], "Industry + maturity minus market-only MAE (bp)")
    return fig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--treasury-results", type=Path, required=True)
    parser.add_argument("--credit-summary", type=Path, default=CREDIT_DATA / "credit_summary.csv")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    def read(table: str) -> pd.DataFrame:
        return pd.read_csv(args.treasury_results / f"treasury_{table}.csv")

    figures = {
        "treasury_forecast_validation": treasury_forecast_figure(read("forecasts"), read("paired_scores")),
        "treasury_curve_attribution": attribution_figure(read("attribution"), read("residuals")),
        "corporate_spread_validation": credit_figure(pd.read_csv(args.credit_summary)),
    }
    for name, figure in figures.items():
        figure.savefig(args.out / f"{name}.png", dpi=150, facecolor="white", bbox_inches="tight", pad_inches=0.18)
        plt.close(figure)


if __name__ == "__main__":
    main()
