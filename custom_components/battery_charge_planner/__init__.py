"""Battery Charge Planner: charge the house battery from the grid when power is cheapest."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import PLATFORMS
from .coordinator import PlannerCoordinator

type PlannerConfigEntry = ConfigEntry[PlannerCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: PlannerConfigEntry) -> bool:
    coordinator = PlannerCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # The control switch restores its state and then triggers inverter control.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_setup_listeners()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PlannerConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: PlannerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
