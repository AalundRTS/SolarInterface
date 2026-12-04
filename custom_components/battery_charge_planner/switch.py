"""Switch enabling automatic inverter control."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import PlannerConfigEntry
from .entity import PlannerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlannerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([AutomaticControlSwitch(entry.runtime_data, "automatic_control")])


class AutomaticControlSwitch(PlannerEntity, SwitchEntity, RestoreEntity):
    """When on, the planner programs the inverter's Battery First time slot."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state == STATE_ON:
            # Restore without touching the inverter when restored as off.
            self.coordinator.control_enabled = True
            await self.coordinator.async_request_refresh()

    @property
    def is_on(self) -> bool:
        return self.coordinator.control_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(False)
        self.async_write_ha_state()
