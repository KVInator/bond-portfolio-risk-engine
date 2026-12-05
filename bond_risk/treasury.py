from __future__ import annotations

from bisect import bisect_right
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import numpy as np

from bond_risk.market import RATE_NAMES
from bond_risk.pricing import SEMIANNUAL, FloatArray, ParCurve


def _coupon_date(maturity: date, months_back: int) -> date:
    year, month_index = divmod(maturity.year * 12 + maturity.month - 1 - months_back, 12)
    month = month_index + 1
    last = monthrange(year, month)[1]
    end_of_month = maturity.day == monthrange(maturity.year, maturity.month)[1]
    return date(year, month, last if end_of_month else min(maturity.day, last))


@dataclass(frozen=True)
class TreasuryNote:
    """Regular semiannual, fixed-principal US Treasury security, per $100 face."""

    cusip: str
    dated_date: date
    maturity: date
    coupon_pct: float
    coupon_dates: tuple[date, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.cusip or not np.isfinite(self.coupon_pct) or self.coupon_pct < 0:
            raise ValueError("Expected a security identifier and a nonnegative fixed coupon")
        if self.dated_date >= self.maturity or self.maturity.year - self.dated_date.year > 31:
            raise ValueError(f"{self.cusip}: invalid dated date or maturity")
        dates = []
        months = 0
        while (payment := _coupon_date(self.maturity, months)) > self.dated_date:
            dates.append(payment)
            months += 6
        if payment != self.dated_date:
            raise ValueError(f"{self.cusip}: irregular coupon periods are outside this model")
        object.__setattr__(self, "coupon_dates", (self.dated_date, *reversed(dates)))

    @property
    def coupon(self) -> float:
        return self.coupon_pct / SEMIANNUAL

    def _remaining_period(self, settlement: date) -> tuple[int, float]:
        if not self.dated_date <= settlement < self.maturity:
            raise ValueError(f"{self.cusip}: settlement must be within the life of the note")
        index = bisect_right(self.coupon_dates, settlement)
        elapsed = (settlement - self.coupon_dates[index - 1]).days
        length = (self.coupon_dates[index] - self.coupon_dates[index - 1]).days
        return index, elapsed / length

    def accrued(self, settlement: date) -> float:
        _, fraction = self._remaining_period(settlement)
        return self.coupon * fraction

    def cash_flows(self, settlement: date) -> tuple[FloatArray, FloatArray]:
        """Return ACT/ACT coupon-period times and future cash flows per $100."""
        index, fraction = self._remaining_period(settlement)
        count = len(self.coupon_dates) - index
        times = (np.arange(1, count + 1) - fraction) / SEMIANNUAL
        cash = np.full(count, self.coupon)
        cash[-1] += 100
        return times, cash

    def coupons_received(self, start: date, end: date) -> float:
        return self.coupon * sum(start < payment <= end for payment in self.coupon_dates[1:])


@dataclass(frozen=True)
class BondMark:
    clean: float
    accrued: float

    @property
    def dirty(self) -> float:
        return self.clean + self.accrued


class DiscountCurve(Protocol):
    def discount_factors(self, quotes: FloatArray) -> FloatArray: ...

    def discount_at(self, state: FloatArray, times: FloatArray) -> FloatArray: ...


class DatedTreasuryPricer:
    def __init__(self, note: TreasuryNote, curve: DiscountCurve) -> None:
        self.note = note
        self.curve = curve

    def mark(self, settlement: date, discounts: FloatArray) -> BondMark:
        times, cash = self.note.cash_flows(settlement)
        dirty = float(cash @ self.curve.discount_at(discounts, times))
        accrued = self.note.accrued(settlement)
        return BondMark(dirty - accrued, accrued)

    def attribute(
        self, start: date, end: date, prior: BondMark, current: BondMark, prior_discounts: FloatArray
    ) -> tuple[float, float, float, float]:
        """Return coupon cash, carry, roll-down and curve P&L per $100."""
        if end <= start:
            raise ValueError(f"{self.note.cusip}: ending settlement must follow opening settlement")
        frozen = self.mark(end, prior_discounts)
        paid = self.note.coupons_received(start, end)
        return (
            paid,
            paid + current.accrued - prior.accrued,
            frozen.clean - prior.clean,
            current.clean - frozen.clean,
        )


class DatedTreasuryPortfolio:
    """Price signed Treasury positions at a fixed settlement under many curve scenarios."""

    def __init__(
        self, notes: tuple[TreasuryNote, ...], face_usd: FloatArray, settlement: date, curve: ParCurve
    ) -> None:
        if len(notes) == 0 or face_usd.shape != (len(notes),) or not np.isfinite(face_usd).all():
            raise ValueError("Each Treasury position requires one finite face amount")
        self.factors = RATE_NAMES
        self.curve = curve
        cash_flows = [note.cash_flows(settlement) for note in notes]
        self._times = np.concatenate([times for times, _ in cash_flows])
        self._cash_usd = np.concatenate([cash * face / 100 for (_, cash), face in zip(cash_flows, face_usd, strict=True)])

    def value(self, quotes_bp: FloatArray) -> FloatArray | np.float64:
        discounts = self.curve.discount_factors(quotes_bp)
        return self.curve.discount_at(discounts, self._times) @ self._cash_usd

    def sensitivities(self, quotes_bp: FloatArray) -> FloatArray:
        shifted = np.asarray(quotes_bp)[..., None, :]
        bumps = np.eye(len(self.factors))
        return (self.value(shifted - bumps) - self.value(shifted + bumps)) / 2
