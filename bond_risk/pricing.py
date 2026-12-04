from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike, NDArray

from bond_risk.market import (
    BPS_PER_PERCENT,
    BPS_PER_UNIT,
    CREDIT_SERIES,
    RATE_NAMES,
    RATE_TENORS,
)

SEMIANNUAL = 2
FloatArray = NDArray[np.float64]


@dataclass(frozen=True)
class Bond:
    bond_id: str
    maturity_years: float
    coupon_pct: float
    face_usd: float
    spread_factor: str = "Treasury"

    def __post_init__(self) -> None:
        if not self.bond_id or self.spread_factor not in ("Treasury", *CREDIT_SERIES):
            raise ValueError("Each bond requires an ID and a valid spread factor")
        if not np.isfinite([self.maturity_years, self.coupon_pct, self.face_usd]).all():
            raise ValueError(f"{self.bond_id}: maturity, coupon and face must be finite")
        periods = self.maturity_years * SEMIANNUAL
        if not RATE_TENORS[0] <= self.maturity_years <= RATE_TENORS[-1] or periods != int(periods):
            raise ValueError(f"{self.bond_id}: maturity must be a multiple of 0.5 years from 0.5 to 30")
        if self.coupon_pct < 0 or self.face_usd == 0:
            raise ValueError(f"{self.bond_id}: coupon must be nonnegative and signed face nonzero")


def read_portfolio(path: Path) -> tuple[Bond, ...]:
    fields = ("bond_id", "maturity_years", "coupon_pct", "face_usd", "spread_factor")
    with path.open(newline="", encoding="utf-8-sig") as file:
        rows = csv.DictReader(file)
        if (
            rows.fieldnames is None
            or set(rows.fieldnames) != set(fields)
            or len(rows.fieldnames) != len(fields)
        ):
            raise ValueError(f"Portfolio CSV requires the columns {', '.join(fields)}")
        bonds = []
        for line, row in enumerate(rows, start=2):
            if None in row or any(row[name] is None for name in fields):
                raise ValueError(f"{path.name} line {line}: expected one value per column")
            try:
                bonds.append(
                    Bond(
                        row["bond_id"].strip(),
                        float(row["maturity_years"]),
                        float(row["coupon_pct"]),
                        float(row["face_usd"]),
                        row["spread_factor"].strip(),
                    )
                )
            except ValueError as error:
                raise ValueError(f"{path.name} line {line}: {error}") from error
    return tuple(bonds)


class ParCurve:
    """Sequential discount-factor bootstrap on a semiannual cash-flow grid."""

    def __init__(self) -> None:
        self.times = np.arange(1, int(RATE_TENORS[-1]) * SEMIANNUAL + 1) / SEMIANNUAL
        basis = np.eye(len(RATE_TENORS))
        self._interpolation = np.array([np.interp(self.times, RATE_TENORS, vector) for vector in basis])

    def discount_factors(self, par_bp: ArrayLike) -> FloatArray:
        """Return discount factors with shape (..., 60) for par quotes (..., 9)."""
        rates = np.asarray(par_bp, dtype=float)
        if rates.ndim == 0 or rates.shape[-1] != len(RATE_NAMES) or not np.isfinite(rates).all():
            raise ValueError("A curve requires nine finite par yields in bp")
        coupons = (rates / (BPS_PER_UNIT * SEMIANNUAL)) @ self._interpolation
        denominators = 1 + coupons
        if (denominators <= 0).any():
            raise ValueError("Par coupon implies a nonpositive compounding denominator")
        discounts = np.empty_like(coupons)
        cumulative = np.zeros(rates.shape[:-1])
        for index, coupon in enumerate(np.moveaxis(coupons, -1, 0)):
            discount = (1 - coupon * cumulative) / denominators[..., index]
            discounts[..., index] = discount
            cumulative += discount
        if not np.isfinite(discounts).all() or (discounts <= 0).any():
            raise ValueError("Par inputs produced a nonpositive or nonfinite discount factor")
        return discounts

    def discount_at(self, grid_discounts: FloatArray, times: FloatArray) -> FloatArray:
        """Interpolate discount grids (..., 60) at a shared vector of cash-flow times."""
        if (
            grid_discounts.ndim == 0 or grid_discounts.shape[-1] != len(self.times)
            or not np.isfinite(grid_discounts).all()
            or (grid_discounts <= 0).any()
        ):
            raise ValueError("Interpolation requires complete grids of positive discount factors")
        if not np.isfinite(times).all() or (times < 0).any() or (times > self.times[-1]).any():
            raise ValueError("Cash-flow times must lie within the 30-year discount curve")
        grid = np.r_[0, self.times]
        log_discount = np.concatenate((np.zeros_like(grid_discounts[..., :1]), np.log(grid_discounts)), axis=-1)
        if grid_discounts.ndim == 1:
            return np.exp(np.interp(times, grid, log_discount))
        left = np.searchsorted(grid, times, side="left").clip(1) - 1
        weight = (times - grid[left]) / (grid[left + 1] - grid[left])
        return np.exp(log_discount[..., left] + weight * (log_discount[..., left + 1] - log_discount[..., left]))


class PortfolioPricer:
    """Mark signed, fixed-tenor cash flows against Treasury par rates and OAS proxies."""

    def __init__(self, bonds: tuple[Bond, ...]) -> None:
        if not bonds or len({bond.bond_id for bond in bonds}) != len(bonds):
            raise ValueError("Portfolio requires at least one position and unique bond IDs")
        self.bonds = bonds
        self.credit_factors = tuple(
            name for name in CREDIT_SERIES if any(b.spread_factor == name for b in bonds)
        )
        self.factors = (*RATE_NAMES, *self.credit_factors)
        self.curve = ParCurve()
        self._cash_flows = np.zeros((len(self.curve.times), len(bonds)))
        self._spread_columns = [
            ("Treasury", *self.credit_factors).index(bond.spread_factor) for bond in bonds
        ]
        for column, bond in enumerate(bonds):
            periods = int(bond.maturity_years * SEMIANNUAL)
            coupon = bond.face_usd * (bond.coupon_pct / (BPS_PER_PERCENT * SEMIANNUAL))
            self._cash_flows[:periods, column] = coupon
            self._cash_flows[periods - 1, column] += bond.face_usd

    def position_values(self, quotes_bp: ArrayLike) -> FloatArray:
        """Return USD values with shape (..., positions) for quotes (..., factors)."""
        quotes = np.asarray(quotes_bp, dtype=float)
        if quotes.ndim == 0 or quotes.shape[-1] != len(self.factors) or not np.isfinite(quotes).all():
            raise ValueError(f"Expected finite quotes in bp for {', '.join(self.factors)}")
        discounts = self.curve.discount_factors(quotes[..., : len(RATE_NAMES)])
        if not self.credit_factors:
            return discounts @ self._cash_flows
        spreads = np.concatenate((np.zeros_like(quotes[..., :1]), quotes[..., len(RATE_NAMES) :]), axis=-1)
        spread_decay = -self.curve.times[:, None] * spreads[..., None, self._spread_columns] / BPS_PER_UNIT
        with np.errstate(over="raise"):
            values = np.einsum("...t,...tb,tb->...b", discounts, np.exp(spread_decay), self._cash_flows)
        if not np.isfinite(values).all():
            raise ValueError("Spread discounting produced a nonfinite price")
        return values

    def value(self, quotes_bp: ArrayLike) -> FloatArray | np.float64:
        return self.position_values(quotes_bp).sum(axis=-1)

    def position_sensitivities(self, quotes_bp: ArrayLike, bump_bp: float = 1.0) -> FloatArray:
        """Return signed USD loss per bp with shape (..., factors, positions)."""
        if not np.isfinite(bump_bp) or bump_bp <= 0:
            raise ValueError("Sensitivity bump must be positive and finite")
        quotes = np.asarray(quotes_bp, dtype=float)
        if quotes.ndim == 0 or quotes.shape[-1] != len(self.factors):
            raise ValueError(f"Expected quotes in bp for {', '.join(self.factors)}")
        shifts = np.eye(len(self.factors)) * bump_bp
        shifted = quotes[..., None, :]
        return (self.position_values(shifted - shifts) - self.position_values(shifted + shifts)) / (
            2 * bump_bp
        )

    def sensitivities(self, quotes_bp: ArrayLike, bump_bp: float = 1.0) -> FloatArray:
        return self.position_sensitivities(quotes_bp, bump_bp).sum(axis=-1)
