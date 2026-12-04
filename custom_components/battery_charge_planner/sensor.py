"""Sensors for Battery Charge Planner."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PlannerConfigEntry
from .const import STATUS_CHARGING, STATUS_ERROR, STATUS_SCHEDULED, STATUS_WAITING
from .coordinator import PlannerData
from .entity import PlannerEntity
from .planner import (
    REASON_BATTERY_FULL,
    REASON_NO_PRICES,
    REASON_NO_SOC,
    REASON_PLANNED,
    REASON_PRICE_TOO_HIGH,
    REASON_SPREAD_TOO_SMALL,
)

STATUS_OPTIONS = [
    REASON_PLANNED,
    STATUS_WAITING,
    STATUS_SCHEDULED,
    STATUS_CHARGING,
    REASON_BATTERY_FULL,
    REASON_PRICE_TOO_HIGH,
    REASON_SPREAD_TOO_SMALL,
    REASON_NO_PRICES,
    REASON_NO_SOC,
    STATUS_ERROR,
]


@dataclass(frozen=True, kw_only=True)
class PlannerSensorDescription(SensorEntityDescription):
    value_fn: Callable[[PlannerData], Any]
    price_unit: bool = False


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


SENSORS: tuple[PlannerSensorDescription, ...] = (
    PlannerSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUS_OPTIONS,
        value_fn=lambda data: data.status,
    ),
    PlannerSensorDescription(
        key="charge_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.plan.start,
    ),
    PlannerSensorDescription(
        key="charge_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.plan.end,
    ),
    PlannerSensorDescription(
        key="average_price",
        price_unit=True,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: _round(data.plan.average_price),
    ),
    PlannerSensorDescription(
        key="reference_price",
        price_unit=True,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: _round(data.plan.reference_price),
    ),
    PlannerSensorDescription(
        key="estimated_cost",
        suggested_display_precision=2,
        value_fn=lambda data: _round(data.plan.estimated_cost, 2),
    ),
    PlannerSensorDescription(
        key="grid_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda data: data.plan.grid_energy_kwh,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlannerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(PlannerSensor(coordinator, description) for description in SENSORS)


class PlannerSensor(PlannerEntity, SensorEntity):
    """Planner sensor."""

    entity_description: PlannerSensorDescription

    def __init__(self, coordinator, description: PlannerSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.price_unit:
            return self.coordinator.data.price_unit
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key != "status":
            return None
        data = self.coordinator.data
        plan = data.plan
        return {
            "reason": plan.reason,
            "should_charge": plan.should_charge,
            "soc": data.soc,
            "duration_minutes": round(plan.duration.total_seconds() / 60),
            "window": [
                {"start": _iso(slot.start), "end": _iso(slot.end), "price": slot.price}
                for slot in plan.window_slots
            ],
        }


def _iso(value: datetime) -> str:
    return value.isoformat()
