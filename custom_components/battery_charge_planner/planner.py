"""Pure planning logic for finding the cheapest grid charging window.

This module has no Home Assistant dependencies so it can be unit tested in isolation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, tzinfo
import math
from typing import Any

REASON_NO_SOC = "no_soc"
REASON_NO_PRICES = "no_prices"
REASON_BATTERY_FULL = "battery_full"
REASON_PRICE_TOO_HIGH = "price_too_high"
REASON_SPREAD_TOO_SMALL = "spread_too_small"
REASON_PLANNED = "planned"

_EPSILON = timedelta(seconds=1)


@dataclass(frozen=True)
class PriceSlot:
    """A price interval."""

    start: datetime
    end: datetime
    price: float


@dataclass(frozen=True)
class PlanConfig:
    """Parameters used when planning."""

    capacity_kwh: float
    charge_power_kw: float
    efficiency: float = 0.92
    target_soc: float = 100.0
    max_price: float | None = None
    min_spread: float = 0.0
    min_soc_delta: float = 2.0
    allow_cross_midnight: bool = True


@dataclass(frozen=True)
class ChargePlan:
    """Result of a planning run."""

    should_charge: bool
    reason: str
    start: datetime | None = None
    end: datetime | None = None
    grid_energy_kwh: float = 0.0
    average_price: float | None = None
    estimated_cost: float | None = None
    reference_price: float | None = None
    window_slots: tuple[PriceSlot, ...] = field(default_factory=tuple)

    @property
    def duration(self) -> timedelta:
        if self.start is None or self.end is None:
            return timedelta(0)
        return self.end - self.start

    def is_active(self, now: datetime) -> bool:
        return (
            self.should_charge
            and self.start is not None
            and self.end is not None
            and self.start <= now < self.end
        )


def _to_datetime(value: Any, default_tz: tzinfo | None) -> datetime | None:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if result.tzinfo is None:
        if default_tz is None:
            return None
        result = result.replace(tzinfo=default_tz)
    return result


def parse_price_attributes(
    attributes: Mapping[str, Any], default_tz: tzinfo | None = None
) -> list[PriceSlot]:
    """Parse `raw_today`/`raw_tomorrow` attributes into sorted price slots.

    Supports Energi Data Service (`hour`/`price`) and Nordpool (`start`/`end`/`value`).
    """
    entries: dict[datetime, tuple[datetime | None, float]] = {}
    for key in ("raw_today", "raw_tomorrow"):
        items = attributes.get(key)
        if not isinstance(items, (list, tuple)):
            continue
        for item in items:
            if not isinstance(item, Mapping):
                continue
            start = _to_datetime(item.get("start", item.get("hour")), default_tz)
            raw_price = item.get("value", item.get("price"))
            if start is None or raw_price is None:
                continue
            try:
                price = float(raw_price)
            except (TypeError, ValueError):
                continue
            if math.isnan(price):
                continue
            entries[start] = (_to_datetime(item.get("end"), default_tz), price)

    starts = sorted(entries)
    diffs = [b - a for a, b in zip(starts, starts[1:]) if b > a]
    default_length = min(diffs) if diffs else timedelta(hours=1)

    slots: list[PriceSlot] = []
    for start in starts:
        end, price = entries[start]
        if end is None or end <= start:
            end = start + default_length
        slots.append(PriceSlot(start, end, price))
    return slots


def _hours_from(slot: PriceSlot, now: datetime) -> float:
    return (slot.end - max(slot.start, now)).total_seconds() / 3600


def _weighted_average(parts: Iterable[tuple[float, float]]) -> float | None:
    total_hours = 0.0
    total = 0.0
    for price, hours in parts:
        total += price * hours
        total_hours += hours
    if total_hours <= 0:
        return None
    return total / total_hours


def crosses_midnight(start: datetime, end: datetime, tz: tzinfo | None) -> bool:
    """Return True if [start, end) spans more than one local calendar day."""
    local_start = start.astimezone(tz) if tz else start
    local_last = (end - _EPSILON).astimezone(tz) if tz else end - _EPSILON
    return local_start.date() != local_last.date()


def _find_window(
    slots: Sequence[PriceSlot],
    now: datetime,
    hours_needed: float,
    allow_cross_midnight: bool,
    tz: tzinfo | None,
) -> tuple[datetime, datetime, float, tuple[PriceSlot, ...]] | None:
    """Return the cheapest contiguous window (start, end, avg price, slots)."""
    best: tuple[datetime, datetime, float, tuple[PriceSlot, ...]] | None = None
    for i, first in enumerate(slots):
        start = max(first.start, now)
        remaining = hours_needed
        parts: list[tuple[float, float]] = []
        used: list[PriceSlot] = []
        end = start
        previous_end: datetime | None = None
        for slot in slots[i:]:
            if previous_end is not None and slot.start != previous_end:
                break
            take = min(_hours_from(slot, now), remaining)
            parts.append((slot.price, take))
            used.append(slot)
            remaining -= take
            end = max(slot.start, now) + timedelta(hours=take)
            previous_end = slot.end
            if remaining <= 1e-9:
                break
        if remaining > 1e-9:
            continue
        if not allow_cross_midnight and crosses_midnight(start, end, tz):
            continue
        average = _weighted_average(parts)
        if average is None:
            continue
        if best is None or average < best[2] - 1e-9:
            best = (start, end, average, tuple(used))
    return best


def _longest_contiguous_hours(slots: Sequence[PriceSlot], now: datetime) -> float:
    longest = 0.0
    current = 0.0
    previous_end: datetime | None = None
    for slot in slots:
        hours = _hours_from(slot, now)
        current = current + hours if previous_end == slot.start else hours
        previous_end = slot.end
        longest = max(longest, current)
    return longest


def compute_plan(
    slots: Sequence[PriceSlot],
    now: datetime,
    soc: float | None,
    config: PlanConfig,
    tz: tzinfo | None = None,
) -> ChargePlan:
    """Find the cheapest contiguous window that charges the battery to target."""
    if soc is None:
        return ChargePlan(False, REASON_NO_SOC)

    future = [slot for slot in slots if slot.end > now]
    if not future:
        return ChargePlan(False, REASON_NO_PRICES)

    reference_price = _weighted_average(
        (slot.price, _hours_from(slot, now)) for slot in future
    )

    soc_needed = config.target_soc - soc
    if soc_needed < config.min_soc_delta:
        return ChargePlan(False, REASON_BATTERY_FULL, reference_price=reference_price)

    grid_kwh = soc_needed / 100 * config.capacity_kwh / config.efficiency
    hours_needed = grid_kwh / config.charge_power_kw

    window = _find_window(future, now, hours_needed, config.allow_cross_midnight, tz)
    if window is None:
        # Not enough contiguous price data: charge as much as the available data allows.
        hours_needed = min(hours_needed, _longest_contiguous_hours(future, now))
        if hours_needed <= 0:
            return ChargePlan(False, REASON_NO_PRICES, reference_price=reference_price)
        grid_kwh = hours_needed * config.charge_power_kw
        window = _find_window(
            future, now, hours_needed, config.allow_cross_midnight, tz
        ) or _find_window(future, now, hours_needed, True, tz)
        if window is None:
            return ChargePlan(False, REASON_NO_PRICES, reference_price=reference_price)

    start, end, average, used = window

    reason = REASON_PLANNED
    if config.max_price is not None and average > config.max_price:
        reason = REASON_PRICE_TOO_HIGH
    elif reference_price is not None and reference_price - average < config.min_spread:
        reason = REASON_SPREAD_TOO_SMALL

    return ChargePlan(
        should_charge=reason == REASON_PLANNED,
        reason=reason,
        start=start,
        end=end,
        grid_energy_kwh=round(grid_kwh, 3),
        average_price=average,
        estimated_cost=grid_kwh * average,
        reference_price=reference_price,
        window_slots=used,
    )


def parse_time_option(option: str) -> time | None:
    """Parse an inverter time option like '02:30' or '02:30:00'."""
    try:
        return time.fromisoformat(option.strip())
    except (AttributeError, ValueError):
        return None


def pick_time_option(options: Sequence[str], target: time, *, round_up: bool) -> str | None:
    """Pick the select option closest to `target`.

    With round_up=False the latest option <= target is chosen (window start); with
    round_up=True the earliest option >= target (window end). `time.max` means end
    of day and returns the latest option.
    """
    parsed = sorted(
        (value, option)
        for option in options
        if (value := parse_time_option(option)) is not None
    )
    if not parsed:
        return None
    if round_up:
        if target == time.max:
            return parsed[-1][1]
        return next((opt for value, opt in parsed if value >= target), parsed[-1][1])
    candidates = [opt for value, opt in parsed if value <= target]
    return candidates[-1] if candidates else parsed[0][1]
