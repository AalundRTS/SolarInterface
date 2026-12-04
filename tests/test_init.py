"""Integration tests running inside Home Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.battery_charge_planner.const import DOMAIN

TZ = ZoneInfo("Europe/Copenhagen")
PRICE = "sensor.energi_data_service"
SOC = "sensor.growatt_sph_battery_state_of_charge"
START = "select.growatt_sph_battery_first_slot_1_start"
END = "select.growatt_sph_battery_first_slot_1_end"
ENABLE = "input_boolean.slot_1_enabled"
STOP = "number.growatt_sph_battery_first_stop_charge"
OPTIONS = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30)] + ["23:59"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _prices(cheap_hours: set[int]) -> dict:
    today = datetime(2026, 12, 4, tzinfo=TZ)

    def day(offset: int) -> list[dict]:
        base = today + timedelta(days=offset)
        return [
            {
                "hour": (base + timedelta(hours=h)).isoformat(),
                "price": 0.5 if offset == 1 and h in cheap_hours else 2.5,
            }
            for h in range(24)
        ]

    return {"raw_today": day(0), "raw_tomorrow": day(1), "unit_of_measurement": "kr/kWh"}


async def _setup_states(hass: HomeAssistant, cheap_hours: set[int]) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    hass.states.async_set(PRICE, "2.5", _prices(cheap_hours))
    hass.states.async_set(SOC, "20")
    hass.states.async_set(START, "00:00", {"options": OPTIONS})
    hass.states.async_set(END, "00:00", {"options": OPTIONS})
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(STOP, "90")


OPTIONS_DATA = {
    "price_sensor": PRICE,
    "soc_sensor": SOC,
    "battery_capacity": 6,
    "charge_power": 3,
    "efficiency": 80,
    "target_soc": 100,
    "min_spread": 0,
    "slot1_start": START,
    "slot1_end": END,
    "slot1_enable": ENABLE,
    "stop_soc_number": STOP,
    "charge_rate": 100,
}


async def test_config_flow_creates_entry(hass: HomeAssistant) -> None:
    await _setup_states(hass, {2, 3})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**OPTIONS_DATA, "price_sensor": SOC}
    )
    assert result["errors"] == {"price_sensor": "invalid_price_sensor"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**OPTIONS_DATA, "name": "Batteri"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Batteri"
    assert result["options"]["slot1_start"] == START
    await hass.async_block_till_done()


async def test_schedules_cheapest_window_in_inverter(
    hass: HomeAssistant, freezer
) -> None:
    freezer.move_to(datetime(2026, 12, 4, 16, 0, tzinfo=TZ))
    await _setup_states(hass, {2, 3})
    selects = async_mock_service(hass, "select", "select_option")
    booleans_on = async_mock_service(hass, "input_boolean", "turn_on")
    numbers = async_mock_service(hass, "number", "set_value")

    entry = MockConfigEntry(domain=DOMAIN, title="Batteri", options=OPTIONS_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # 80 % of 6 kWh / 0.8 = 6 kWh from grid at 3 kW = 2 h -> 02:00-04:00 tomorrow.
    assert hass.states.get("sensor.batteri_charge_start").state == "2026-12-05T01:00:00+00:00"
    assert hass.states.get("sensor.batteri_charge_end").state == "2026-12-05T03:00:00+00:00"
    status = hass.states.get("sensor.batteri_status")
    assert status.state == "planned"
    assert status.attributes["duration_minutes"] == 120
    assert not selects

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.batteri_automatic_control"}, blocking=True
    )
    await hass.async_block_till_done()

    assert [c.data for c in numbers] == [{"entity_id": STOP, "value": 100}]
    assert [c.data for c in selects] == [
        {"entity_id": START, "option": "02:00"},
        {"entity_id": END, "option": "04:00"},
    ]
    assert [c.data for c in booleans_on] == [{"entity_id": ENABLE}]
    assert hass.states.get("sensor.batteri_status").state == "scheduled"


async def test_waits_when_window_is_too_far_ahead(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(datetime(2026, 12, 4, 13, 0, tzinfo=TZ))
    await _setup_states(hass, {14, 15})
    selects = async_mock_service(hass, "select", "select_option")
    booleans_off = async_mock_service(hass, "input_boolean", "turn_off")
    hass.states.async_set(ENABLE, "on")

    entry = MockConfigEntry(domain=DOMAIN, title="Batteri", options=OPTIONS_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.batteri_automatic_control"}, blocking=True
    )
    await hass.async_block_till_done()

    # Tomorrow 14:00 would repeat today at 14:00, so nothing is written yet.
    assert hass.states.get("sensor.batteri_status").state == "waiting"
    assert not selects
    assert [c.data for c in booleans_off] == [{"entity_id": ENABLE}]


async def test_window_across_midnight_uses_slot_2(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(datetime(2026, 12, 4, 16, 0, tzinfo=TZ))
    await _setup_states(hass, set())
    today = datetime(2026, 12, 4, tzinfo=TZ)
    prices = _prices(set())
    for item in prices["raw_today"] + prices["raw_tomorrow"]:
        start = datetime.fromisoformat(item["hour"])
        if start in (today + timedelta(hours=23), today + timedelta(hours=24)):
            item["price"] = 0.1
    hass.states.async_set(PRICE, "2.5", prices)
    for entity_id in ("select.slot_2_start", "select.slot_2_end"):
        hass.states.async_set(entity_id, "00:00", {"options": OPTIONS})
    hass.states.async_set("input_boolean.slot_2_enabled", "off")
    selects = async_mock_service(hass, "select", "select_option")
    booleans_on = async_mock_service(hass, "input_boolean", "turn_on")
    async_mock_service(hass, "number", "set_value")

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Batteri",
        options={
            **OPTIONS_DATA,
            "slot2_start": "select.slot_2_start",
            "slot2_end": "select.slot_2_end",
            "slot2_enable": "input_boolean.slot_2_enabled",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.batteri_automatic_control"}, blocking=True
    )
    await hass.async_block_till_done()

    # Slot 2 start already is 00:00, so it is not rewritten.
    assert [c.data["option"] for c in selects] == ["23:00", "23:59", "01:00"]
    assert [c.data["entity_id"] for c in booleans_on] == [
        ENABLE,
        "input_boolean.slot_2_enabled",
    ]


async def test_options_flow_updates_settings(hass: HomeAssistant) -> None:
    await _setup_states(hass, {2, 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Batteri", options=OPTIONS_DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**OPTIONS_DATA, "target_soc": 80, "max_price": 1.0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["target_soc"] == 80
    assert entry.options["max_price"] == 1.0
