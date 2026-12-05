"""Federal Reserve Svensson zero-curve challenger for dated Treasury marks."""

from pathlib import Path

import numpy as np
import pandas as pd

from bond_risk.pricing import FloatArray

GSW_COLUMNS = ("BETA0", "BETA1", "BETA2", "BETA3", "TAU1", "TAU2")
GSW_SOURCE = "https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv"


def load_parameters(path: Path) -> pd.DataFrame:
    """Read either the Fed release with front matter or the trimmed parameter CSV."""
    with path.open(encoding="utf-8-sig") as source:
        header = next((row for row, line in enumerate(source) if line.startswith("Date,BETA0,")), None)
    if header is None:
        raise ValueError("Expected a Federal Reserve Svensson parameter header")
    frame = pd.read_csv(path, skiprows=header, usecols=["Date", *GSW_COLUMNS], parse_dates=["Date"])
    frame = frame.set_index("Date").loc[:, list(GSW_COLUMNS)].sort_index()
    if frame.index.has_duplicates or not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError("Expected unique dated Svensson parameters")
    return frame.dropna()


class SvenssonCurve:
    """Discount on the fitted continuous-zero curve, with betas in percent."""

    def discount_factors(self, parameters: FloatArray) -> FloatArray:
        state = np.asarray(parameters, dtype=float)
        if state.shape[-1] != 6 or not np.isfinite(state).all() or (state[..., 4:] <= 0).any():
            raise ValueError("Expected four finite betas and two positive decay parameters")
        return state

    def discount_at(self, state: FloatArray, times: FloatArray) -> FloatArray:
        beta0, beta1, beta2, beta3, tau1, tau2 = state
        x = times / tau1
        y = times / tau2
        first = np.divide(-np.expm1(-x), x, out=np.ones_like(x), where=x != 0)
        second = np.divide(-np.expm1(-y), y, out=np.ones_like(y), where=y != 0)
        zero_percent = beta0 + beta1 * first + beta2 * (first - np.exp(-x)) + beta3 * (second - np.exp(-y))
        return np.exp(-zero_percent * times / 100)
