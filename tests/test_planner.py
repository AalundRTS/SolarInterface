"""Tests for the pure planning logic."""

from __future__ import annotations

from datetime import datetime, time, timedelta
import importlib.util
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest

# Load planner.py directly so the tests don't need Home Assistant installed.
_PATH = Path(__file__).parents[1] / "custom_components" / "battery_charge_planner" / "planner.py"
_spec = importlib.util.spec_from_file_location("bcp_planner", _PATH)
planner = importlib.util.module_from_spec(_spec)
sys.modules["bcp_planner"] = planner
_spec.loader.exec_module(planner)

TZ = ZoneInfo("Europe/Copenhagen")
DAY = datetime(2026, 12, 4, tzinfo=TZ)


def hourly(prices: list[float], start: datetime = DAY) -> list:
    return [
        planner.PriceSlot(start + timedelta(hours=i), start + timedelta(hours=i + 1), p)
        for i, p in enumerate(prices)
    ]


CONFIG = planner.PlanConfig(capacity_kwh=6, charge_power_kw=3, efficiency=1.0)


def test_parse_energi_data_service_format() -> None:
    attrs = {
        "raw_today": [
            {"hour": "2026-12-04T00:00:00+01:00", "price": 1.5},
            {"hour": "2026-12-04T00:15:00+01:00", "price": 1.2},
        ],
        "raw_tomorrow": [],
    }
    slots = planner.parse_price_attributes(attrs)
    assert [s.price for s in slots] == [1.5, 1.2]
    assert slots[0].end == datetime(2026, 12, 4, 0, 15, tzinfo=TZ)
    assert slots[1].end - slots[1].start == timedelta(minutes=15)


def test_parse_nordpool_format_with_datetimes_and_missing_prices() -> None:
    attrs = {
        "raw_today": [
            {"start": DAY, "end": DAY + timedelta(hours=1), "value": 0.9},
            {"start": DAY + timedelta(hours=1), "end": DAY + timedelta(hours=2), "value": None},
        ],
        "raw_tomorrow": [
            {"start": "2026-12-05T00:00:00", "end": "2026-12-05T01:00:00", "value": "0.5"},
        ],
    }
    slots = planner.parse_price_attributes(attrs, default_tz=TZ)
    assert [s.price for s in slots] == [0.9, 0.5]
    assert slots[1].start.tzinfo is TZ


def test_finds_cheapest_contiguous_window() -> None:
    prices = [3, 3, 1, 2, 0.5, 0.6, 3, 3]
    plan = planner.compute_plan(hourly(prices), DAY, soc=0, config=CONFIG, tz=TZ)
    # 6 kWh at 3 kW = 2 hours; hours 4-5 average 0.55.
    assert plan.should_charge
    assert plan.start == DAY + timedelta(hours=4)
    assert plan.end == DAY + timedelta(hours=6)
    assert plan.average_price == pytest.approx(0.55)
    assert plan.grid_energy_kwh == pytest.approx(6)
    assert plan.estimated_cost == pytest.approx(3.3)


def test_partial_duration_and_efficiency() -> None:
    config = planner.PlanConfig(capacity_kwh=6, charge_power_kw=3, efficiency=0.8)
    plan = planner.compute_plan(hourly([5, 1, 1, 5]), DAY, soc=60, config=config, tz=TZ)
    # 2.4 kWh to battery / 0.8 = 3 kWh from grid = 1 hour.
    assert plan.start == DAY + timedelta(hours=1)
    assert plan.end == DAY + timedelta(hours=2)
    assert plan.grid_energy_kwh == pytest.approx(3)


def test_ignores_past_slots_and_starts_now_in_current_slot() -> None:
    now = DAY + timedelta(hours=2, minutes=30)
    plan = planner.compute_plan(hourly([0, 0, 1, 5, 5]), now, soc=75, config=CONFIG, tz=TZ)
    assert plan.start == now
    assert plan.end == now + timedelta(minutes=30)


def test_battery_full() -> None:
    plan = planner.compute_plan(hourly([1, 2]), DAY, soc=99, config=CONFIG, tz=TZ)
    assert not plan.should_charge
    assert plan.reason == planner.REASON_BATTERY_FULL


def test_no_soc_and_no_prices() -> None:
    assert planner.compute_plan(hourly([1]), DAY, None, CONFIG).reason == planner.REASON_NO_SOC
    later = DAY + timedelta(days=1)
    assert planner.compute_plan(hourly([1]), later, 10, CONFIG).reason == planner.REASON_NO_PRICES


def test_max_price_and_min_spread() -> None:
    slots = hourly([2, 2, 2, 2])
    high = planner.PlanConfig(capacity_kwh=6, charge_power_kw=3, efficiency=1, max_price=1.5)
    assert planner.compute_plan(slots, DAY, 0, high).reason == planner.REASON_PRICE_TOO_HIGH
    spread = planner.PlanConfig(capacity_kwh=6, charge_power_kw=3, efficiency=1, min_spread=0.1)
    assert planner.compute_plan(slots, DAY, 0, spread).reason == planner.REASON_SPREAD_TOO_SMALL


def test_avoids_crossing_midnight_when_not_allowed() -> None:
    start = DAY + timedelta(hours=20)
    slots = hourly([5, 5, 5, 1, 1, 2, 2, 5], start=start)  # 20:00 .. 03:00
    allowed = planner.compute_plan(slots, start, 0, CONFIG, tz=TZ)
    assert allowed.start == DAY + timedelta(hours=23)
    config = planner.PlanConfig(
        capacity_kwh=6, charge_power_kw=3, efficiency=1, allow_cross_midnight=False
    )
    blocked = planner.compute_plan(slots, start, 0, config, tz=TZ)
    assert blocked.start == DAY + timedelta(days=1)
    assert blocked.end == DAY + timedelta(days=1, hours=2)


def test_window_ending_at_midnight_does_not_cross() -> None:
    assert not planner.crosses_midnight(
        DAY + timedelta(hours=22), DAY + timedelta(days=1), TZ
    )


def test_short_horizon_charges_what_is_possible() -> None:
    plan = planner.compute_plan(hourly([1]), DAY, soc=0, config=CONFIG, tz=TZ)
    assert plan.should_charge
    assert plan.duration == timedelta(hours=1)
    assert plan.grid_energy_kwh == pytest.approx(3)


def test_gap_in_prices_breaks_window() -> None:
    slots = hourly([1]) + hourly([1, 4], start=DAY + timedelta(hours=3))
    plan = planner.compute_plan(slots, DAY, soc=0, config=CONFIG, tz=TZ)
    assert plan.start == DAY + timedelta(hours=3)


def test_pick_time_option() -> None:
    options = ["00:00", "00:30", "01:00", "23:30", "23:59"]
    assert planner.pick_time_option(options, time(0, 45), round_up=False) == "00:30"
    assert planner.pick_time_option(options, time(0, 45), round_up=True) == "01:00"
    assert planner.pick_time_option(options, time.max, round_up=True) == "23:59"
    assert planner.pick_time_option(["bad"], time(1), round_up=False) is None
