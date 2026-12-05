"""Compare fixed Treasury portfolios against published security marks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from bond_risk.market import RATE_NAMES, MarketHistory, load_history
from bond_risk.pricing import ParCurve
from bond_risk.reconcile import load_notes, reconcile_marks
from bond_risk.risk import RiskForecaster, RiskSettings
from bond_risk.scenarios import match_pv_and_dv01
from bond_risk.treasury import DatedTreasuryPortfolio, TreasuryNote

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DATA = REPO / "data/treasury_history"
BOOKS = ("5Y bullet", "2Y/10Y barbell")


@dataclass(frozen=True)
class TreasuryPanel:
    history: MarketHistory
    notes: dict[str, TreasuryNote]
    marks: pd.DataFrame

    @classmethod
    def load(cls, folder: Path) -> TreasuryPanel:
        notes = load_notes(folder / "securities.csv")
        marks = pd.read_csv(folder / "marks.csv.gz", dtype={"cusip": str}, parse_dates=["mark_date"])
        if (
            marks.empty or marks[["mark_date", "cusip", "clean_price"]].isna().any().any()
            or marks.duplicated(["cusip", "mark_date"]).any()
            or not np.isfinite(marks.clean_price).all() or (marks.clean_price <= 0).any()
            or not set(marks.cusip).issubset(notes)
        ):
            raise ValueError("Expected unique, positive dated marks with matching Treasury terms")
        first, last = marks.mark_date.min().date(), marks.mark_date.max().date()
        # The data build stores its whole curve window, including leading forecast history.
        dates = pd.read_csv(folder / "par_yields.csv", usecols=["Date"], parse_dates=["Date"]).Date
        if first < dates.min().date() or last > dates.max().date():
            raise ValueError("The curve window does not cover the price panel")
        history = load_history(
            dates.min().date(), dates.max().date(), folder, treasury_csv=folder / "par_yields.csv"
        )
        return cls(history, notes, marks.sort_values(["mark_date", "cusip"], ignore_index=True))

    def daily_coverage(self) -> pd.DataFrame:
        """Count marks and same-CUSIP pairs on adjacent published curve sessions."""
        index = self.history.quotes.index
        current = self.marks.pivot(index="mark_date", columns="cusip", values="clean_price").reindex(index)
        available = current.notna()
        return pd.DataFrame({
            "marks": available.sum(axis=1),
            "consecutive_pairs": (available & current.shift().notna()).sum(axis=1),
            "complete_curve": self.history.quotes.notna().all(axis=1),
        })

    def _match_books(
        self, formation: date, pv_usd: float, curve: ParCurve,
        wings: tuple[tuple[int, int], ...],
    ) -> pd.DataFrame:
        if not np.isfinite(pv_usd) or pv_usd <= 0:
            raise ValueError("The formation PV must be positive and finite")
        day = pd.Timestamp(formation)
        if day not in self.history.quotes.index or self.history.quotes.loc[day].isna().any():
            raise ValueError("Formation requires a published, complete Treasury curve")
        opening = self.marks.loc[self.marks.mark_date.eq(day)].set_index("cusip").clean_price
        if opening.empty:
            raise ValueError("Formation has no published Treasury marks")
        remaining = pd.Series({
            cusip: (self.notes[cusip].maturity - formation).days / 365.25 for cusip in opening.index
        })
        tenors = sorted({5, *(tenor for pair in wings for tenor in pair)})
        selection = [(remaining - target).abs().idxmin() for target in tenors]
        if len(set(selection)) != len(selection) or (abs(remaining[selection] - tenors) > 0.5).any():
            raise ValueError("Formation requires distinct securities within six months of each target tenor")

        quotes = self.history.quotes.loc[day].to_numpy()
        instruments = [
            DatedTreasuryPortfolio((self.notes[cusip],), np.array([100.0]), formation, curve)
            for cusip in selection
        ]
        prices = np.array([instrument.value(quotes) for instrument in instruments])
        key_rates = np.column_stack([instrument.sensitivities(quotes) for instrument in instruments])
        parallel = key_rates.sum(axis=0)
        center = tenors.index(5)
        bullet = np.zeros(len(tenors))
        bullet[center] = pv_usd / prices[center]
        target = np.array([pv_usd, parallel @ bullet])
        books = {BOOKS[0]: bullet}
        for short, long in wings:
            indices = [tenors.index(short), tenors.index(long)]
            sizes = match_pv_and_dv01(np.array([prices[indices], parallel[indices]]), target)
            if (sizes <= 0).any():
                raise ValueError("The 5Y risk per dollar must lie between each barbell's wing risks")
            barbell = np.zeros(len(tenors))
            barbell[indices] = sizes
            books[f"{short}Y/{long}Y barbell"] = barbell
        return pd.DataFrame.from_dict(books, orient="index", columns=selection).rename_axis("portfolio") * 100

    def study(
        self, formation: date, end: date, settings: RiskSettings, pv_usd: float = 100_000_000,
        *, wings: tuple[tuple[int, int], ...] = ((2, 10),),
    ) -> ObservedStudy:
        if end <= formation:
            raise ValueError("The study end must follow the formation date")
        curve = ParCurve()
        if not wings or len(set(wings)) != len(wings) or any(not 0 < low < 5 < high <= 30 for low, high in wings):
            raise ValueError("Use unique barbell pairs on either side of the five-year bullet")
        positions = self._match_books(formation, pv_usd, curve, wings)
        notes = {cusip: self.notes[cusip] for cusip in positions.columns}
        marks = self.marks.loc[
            self.marks.cusip.isin(notes)
            & self.marks.mark_date.between(pd.Timestamp(formation), pd.Timestamp(end))
            & self.marks.mark_date.isin(self.history.quotes.dropna().index)
        ].copy()
        # FedInvest supplies an observation date. Use the same date for accrual and valuation.
        marks["mark_date"] = marks.mark_date.dt.date
        marks["settlement_date"] = marks.mark_date
        dated_marks, bond_pnl = reconcile_marks(self.history.quotes, marks, notes)
        if bond_pnl.empty:
            raise ValueError("No consecutive selected marks were found in the study window")
        bond_pnl = bond_pnl.loc[bond_pnl.treasury_sessions.eq(1)]
        counts = bond_pnl.groupby(["start_mark", "end_mark"]).cusip.nunique()
        matched = counts[counts.eq(len(notes))].index
        moves = self.history.changes()
        forecasts, benchmark = [], []
        for prior, current in matched:
            cutoff = moves.index.searchsorted(pd.Timestamp(prior), side="right")
            if cutoff < settings.window:
                continue
            training = moves.iloc[cutoff - settings.window : cutoff]
            opening = self.history.quotes.loc[pd.Timestamp(prior)].to_numpy()
            change = self.history.quotes.loc[pd.Timestamp(current)].to_numpy() - opening
            one_day = bond_pnl.loc[bond_pnl.end_mark.eq(current)].set_index("cusip").loc[list(notes)]
            for book, holdings in positions.iterrows():
                face = holdings.to_numpy()
                pricer = DatedTreasuryPortfolio(tuple(notes.values()), face, prior, curve)
                exposure = pricer.sensitivities(opening)
                result = RiskForecaster(pricer, settings).forecast(opening, exposure, training.to_numpy())
                observed = float((face / 100) @ one_day.observed_pnl)
                full = float((face / 100) @ one_day.model_pnl)
                carry = float((face / 100) @ one_day.carry)
                roll = float((face / 100) @ one_day.roll_down)
                time_pnl = carry + roll
                residual_exposure = exposure - result.pca.rate_projection(exposure)
                total_variance = float(exposure @ result.sample_cov @ exposure)
                omitted_variance = float(residual_exposure @ result.sample_cov @ residual_exposure)
                parallel_sd = result.table.at["parallel_normal", "sigma_usd"]
                key_rate_sd = result.table.at["key_rate_normal", "sigma_usd"]
                benchmark.append({
                    "portfolio": book, "as_of": prior, "loss_date": current,
                    "observed_pnl_usd": observed, "full_model_pnl_usd": full,
                    "carry_usd": carry, "roll_down_usd": roll,
                    "key_rate_to_parallel_sd": key_rate_sd / parallel_sd if parallel_sd > 0 else np.nan,
                    "omitted_pc_variance_share": omitted_variance / total_variance if total_variance > 0 else np.nan,
                    "parallel_pnl_usd": time_pnl - exposure.sum() * change.mean(),
                    "pca3_pnl_usd": time_pnl - exposure @ result.pca.rate_projection(change),
                    "key_rate_pnl_usd": time_pnl - exposure @ change,
                })
                table = result.table.reset_index()
                table["portfolio"] = book
                table["as_of"] = prior
                table["loss_date"] = current
                table["training_end"] = training.index[-1].date()
                table["loss_usd"] = -observed
                table["var_usd"] -= time_pnl
                table["es_usd"] -= time_pnl
                forecasts.append(table)
        if not forecasts:
            raise ValueError("No matched 1-session portfolio observations after forecast warm-up")

        opening = self.history.quotes.loc[pd.Timestamp(formation)].to_numpy()
        key_rates = []
        opening_pv = []
        for face in positions.to_numpy():
            snapshot = DatedTreasuryPortfolio(tuple(notes.values()), face, formation, curve)
            opening_pv.append(snapshot.value(opening))
            key_rates.append(snapshot.sensitivities(opening))
        key_rates = pd.DataFrame(key_rates, index=positions.index, columns=RATE_NAMES)
        return ObservedStudy(
            positions, pd.Series(opening_pv, index=positions.index, name="model_pv_usd"), key_rates,
            dated_marks, bond_pnl, pd.DataFrame(benchmark), pd.concat(forecasts, ignore_index=True),
        )


@dataclass(frozen=True)
class ObservedStudy:
    face_usd: pd.DataFrame
    opening_pv_usd: pd.Series
    opening_key_rates: pd.DataFrame
    security_marks: pd.DataFrame
    security_pnl: pd.DataFrame
    portfolio_pnl: pd.DataFrame
    forecasts: pd.DataFrame

    def attribution_errors(self) -> pd.DataFrame:
        """Compare matched absolute P&L errors against both reference series."""
        pnl = self.portfolio_pnl.set_index("portfolio")
        candidates = ["parallel_pnl_usd", "pca3_pnl_usd", "key_rate_pnl_usd"]
        fitted = pnl[candidates + ["full_model_pnl_usd"]]
        against_marks = fitted.sub(pnl.observed_pnl_usd, axis=0).abs().groupby(level=0).mean()
        against_model = pnl[candidates].sub(pnl.full_model_pnl_usd, axis=0).abs().groupby(level=0).mean()
        return pd.concat(
            {"published mark P&L": against_marks, "full repricing P&L": against_model},
            names=["reference"],
        )
