from __future__ import annotations

import json
import platform
from dataclasses import asdict
from datetime import date
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from bond_risk.market import RATE_NAMES, MarketHistory
from bond_risk.pricing import PortfolioPricer
from bond_risk.risk import RiskForecaster, RiskSettings, pca_table, summarize_backtest
from bond_risk.scenarios import duration_matched_books, scenario_pnl, stress_shocks


def plot_hedge(
    hedge_key_rates: pd.DataFrame, hedge_pnl: pd.DataFrame, as_of: str, path: Path | None = None,
) -> Figure:
    figure = Figure(figsize=(9.4, 6.2), layout="constrained")
    FigureCanvasAgg(figure)
    rates_ax, stress_ax = figure.subplots(2, 1, height_ratios=(1.0, 1.15))
    colors = ("#214f82", "#d27b39")
    hedge_key_rates.T.plot.bar(ax=rates_ax, color=colors, width=0.72, rot=0)
    rates_ax.set_title(f"Same PV and parallel DV01, different curve exposure ({as_of})", loc="left")
    rates_ax.set_xlabel("Treasury par yield tenor")
    rates_ax.set_ylabel("Key-rate DV01 (USD/bp)")
    subset = hedge_pnl.loc[["Parallel +100 bp", "Bear steepener", "Belly selloff"]]
    (subset / 1e6).plot.barh(ax=stress_ax, color=colors, width=0.7, legend=False)
    stress_ax.invert_yaxis()
    stress_ax.set_xlabel("Full repricing P&L (USD millions)")
    stress_ax.set_ylabel("")
    for axis in (rates_ax, stress_ax):
        axis.spines[["top", "right"]].set_visible(False)
        axis.set_axisbelow(True)
    rates_ax.grid(axis="y", alpha=0.22)
    stress_ax.grid(axis="x", alpha=0.22)
    if path is not None:
        figure.savefig(path, dpi=150, facecolor="white")
    return figure


def duration_matched_comparison(
    rates: np.ndarray, shocks: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return opening PV, key-rate exposures and scenario P&L for the controlled books."""
    hedge_books = duration_matched_books(rates)
    hedge_shocks = shocks.loc[:, list(RATE_NAMES)]
    hedge_shocks = hedge_shocks[(hedge_shocks != 0).any(axis=1)]
    hedge_pnl = pd.DataFrame(
        {name: scenario_pnl(book, rates, hedge_shocks)["full_pnl_usd"] for name, book in hedge_books.items()}
    )
    hedge_key_rates = pd.DataFrame(
        {name: book.sensitivities(rates) for name, book in hedge_books.items()}, index=RATE_NAMES
    ).T
    hedge_summary = pd.DataFrame(
        {
            "pv_usd": {name: book.value(rates) for name, book in hedge_books.items()},
            "parallel_dv01_usd_per_bp": hedge_key_rates.sum(axis=1),
        }
    ).rename_axis("book")
    return hedge_summary, hedge_key_rates, hedge_pnl


def write_study(
    history: MarketHistory,
    pricer: PortfolioPricer,
    settings: RiskSettings,
    output: Path,
    start: date,
    end: date,
    portfolio_name: str,
) -> pd.DataFrame:
    forecasts, pnl, snapshot = RiskForecaster(pricer, settings).backtest(history)
    summary = summarize_backtest(forecasts, settings.confidence)
    complete_quotes = history.quotes.dropna()
    current = complete_quotes.iloc[-1]
    quotes = current.to_numpy()
    as_of = current.name.date().isoformat()
    shocks, unavailable = stress_shocks(history)
    stress = scenario_pnl(pricer, quotes, shocks)

    securities = pd.DataFrame(
        {
            **{
                name: [getattr(bond, name) for bond in pricer.bonds]
                for name in ("bond_id", "maturity_years", "coupon_pct", "face_usd", "spread_factor")
            },
            "pv_usd": pricer.position_values(quotes),
        }
    ).set_index("bond_id")
    security_risk = pd.DataFrame(
        pricer.position_sensitivities(quotes).T,
        index=securities.index,
        columns=[f"{name}_usd_per_bp" for name in pricer.factors],
    )
    market_risk = security_risk.sum().to_numpy()
    variance = market_risk * (snapshot.sample_cov @ market_risk)
    contributions = pd.DataFrame(
        {"dv01_or_cs01_usd_per_bp": market_risk, "sample_variance_contribution_usd2": variance},
        index=pd.Index(pricer.factors, name="factor"),
    )
    if variance.sum() > 0:
        contributions["variance_share"] = variance / variance.sum()
    else:
        contributions["variance_share"] = np.nan

    hedge_summary, hedge_key_rates, hedge_pnl = duration_matched_comparison(
        quotes[:len(RATE_NAMES)], shocks
    )

    tables = {
        "snapshot_risk": snapshot.table,
        "positions": securities.join(security_risk),
        "factor_risk": contributions,
        "sample_covariance_bp2": pd.DataFrame(
            snapshot.sample_cov, index=pricer.factors, columns=pricer.factors
        ),
        "pca_loadings": pca_table(snapshot.pca),
        "stress": stress,
        "stress_shocks_bp": shocks,
        "backtest_summary": summary,
        "hedge_summary": hedge_summary,
        "hedge_key_rates": hedge_key_rates.rename_axis("book"),
        "hedge_stress_pnl": hedge_pnl,
    }

    diagnostics = {
        "portfolio": portfolio_name,
        "requested_start": start.isoformat(),
        "requested_end": end.isoformat(),
        "first_complete_quote": complete_quotes.index[0].date().isoformat(),
        "as_of": as_of,
        "first_backtest_loss_date": forecasts["loss_date"].min().date().isoformat(),
        "last_backtest_loss_date": forecasts["loss_date"].max().date().isoformat(),
        "treasury_sessions": len(history.quotes),
        "unpublished_treasury_rows": history.unpublished_treasury_rows,
        "incomplete_quote_rows": int(history.quotes.isna().any(axis=1).sum()),
        "usable_moves": len(history.changes()),
        "market_panel_sha256": sha256(
            history.quotes.to_csv(float_format="%.12g", lineterminator="\n").encode()
        ).hexdigest(),
        "market_sources": [asdict(source) for source in history.sources],
        "settings": asdict(settings),
        "pca_variance_share": snapshot.pca.explained_share.tolist(),
        "unavailable_historical_episodes": unavailable,
        "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("numpy", "pandas", "scipy", "matplotlib")},
    }
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as staging:
        files = Path(staging)
        for name, table in tables.items():
            table.to_csv(files / f"{name}.csv", float_format="%.12g")
        forecasts.to_csv(files / "forecasts.csv", index=False, float_format="%.12g")
        pnl.to_csv(files / "pnl_attribution.csv", index=False, float_format="%.12g")
        plot_hedge(hedge_key_rates, hedge_pnl, as_of, files / "duration_matched_curve_risk.png")
        manifest = files / "run.json"
        manifest.write_text(json.dumps(diagnostics, indent=2) + "\n", encoding="utf-8")
        (output / manifest.name).unlink(missing_ok=True)
        for path in files.iterdir():
            if path != manifest:
                path.replace(output / path.name)
        manifest.replace(output / manifest.name)
    return summary
