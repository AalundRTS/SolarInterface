"""Binary sensor showing whether the planned charge window is active."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import PlannerConfigEntry
from .entity import PlannerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlannerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([ChargeWindowActiveSensor(entry.runtime_data, "charge_window_active")])


class ChargeWindowActiveSensor(PlannerEntity, BinarySensorEntity):
    """On while the cheapest charge window is running."""

    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.plan.is_active(dt_util.now())
