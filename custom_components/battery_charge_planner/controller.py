"""Write the charge plan to the Growatt SPH via Solar Assistant entities."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, time, timedelta, tzinfo
import logging
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    CONF_AC_CHARGE_SWITCH,
    CONF_CHARGE_RATE,
    CONF_CHARGE_RATE_NUMBER,
    CONF_SLOT1_ENABLE,
    CONF_SLOT1_END,
    CONF_SLOT1_START,
    CONF_SLOT2_ENABLE,
    CONF_SLOT2_END,
    CONF_SLOT2_START,
    CONF_STOP_SOC_NUMBER,
    CONF_TARGET_SOC,
    DEFAULT_CHARGE_RATE,
    DEFAULT_TARGET_SOC,
    STATUS_CHARGING,
    STATUS_SCHEDULED,
    STATUS_WAITING,
)
from .planner import ChargePlan, crosses_midnight, pick_time_option

_LOGGER = logging.getLogger(__name__)

# Inverter time slots repeat every day and select options are coarse, so a window is
# only written once its next daily occurrence is unambiguous.
_ROUNDING_MARGIN = timedelta(minutes=30)


class ControllerError(HomeAssistantError):
    """Raised when the inverter cannot be controlled."""


def should_schedule(plan: ChargePlan, now: datetime) -> bool:
    """Return True if the plan's window should be programmed into the inverter now."""
    if not plan.should_charge or plan.start is None or plan.end is None:
        return False
    if now >= plan.end:
        return False
    return plan.start - now <= timedelta(hours=24) - plan.duration - _ROUNDING_MARGIN


class InverterController:
    """Programs Growatt 'Battery first' time slots through Home Assistant entities."""

    def __init__(self, hass: HomeAssistant, config: Mapping[str, Any]) -> None:
        self.hass = hass
        self._config = config

    def _entity(self, key: str) -> str | None:
        return self._config.get(key) or None

    @property
    def has_slot2(self) -> bool:
        return all(
            self._entity(key)
            for key in (CONF_SLOT2_START, CONF_SLOT2_END, CONF_SLOT2_ENABLE)
        )

    async def async_apply(self, plan: ChargePlan, now: datetime, tz: tzinfo) -> str:
        if should_schedule(plan, now):
            await self._async_schedule(plan, tz)
            return STATUS_CHARGING if plan.is_active(now) else STATUS_SCHEDULED
        await self.async_disable()
        return STATUS_WAITING

    async def async_disable(self) -> None:
        """Disable the time slots used by the planner."""
        for key in (CONF_SLOT1_ENABLE, CONF_SLOT2_ENABLE):
            if (entity_id := self._entity(key)) and self.hass.states.get(entity_id):
                await self._async_set_switch(entity_id, False)

    async def _async_schedule(self, plan: ChargePlan, tz: tzinfo) -> None:
        assert plan.start is not None and plan.end is not None
        local_start = plan.start.astimezone(tz)
        local_end = plan.end.astimezone(tz)
        end_time = local_end.time().replace(tzinfo=None)
        if end_time == time.min and local_end.date() > local_start.date():
            end_time = time.max
        start_time = local_start.time().replace(tzinfo=None)
        split = crosses_midnight(plan.start, plan.end, tz) and end_time != time.max

        target_soc = self._config.get(CONF_TARGET_SOC, DEFAULT_TARGET_SOC)
        if entity_id := self._entity(CONF_STOP_SOC_NUMBER):
            await self._async_set_number(entity_id, target_soc)
        if entity_id := self._entity(CONF_CHARGE_RATE_NUMBER):
            await self._async_set_number(
                entity_id, self._config.get(CONF_CHARGE_RATE, DEFAULT_CHARGE_RATE)
            )
        if entity_id := self._entity(CONF_AC_CHARGE_SWITCH):
            await self._async_set_switch(entity_id, True)

        slot1_end = time.max if split else end_time
        await self._async_set_time(self._required(CONF_SLOT1_START), start_time, False)
        await self._async_set_time(self._required(CONF_SLOT1_END), slot1_end, True)
        await self._async_set_switch(self._required(CONF_SLOT1_ENABLE), True)

        if self.has_slot2:
            slot2_enable = self._required(CONF_SLOT2_ENABLE)
            if split:
                await self._async_set_time(
                    self._required(CONF_SLOT2_START), time.min, False
                )
                await self._async_set_time(self._required(CONF_SLOT2_END), end_time, True)
                await self._async_set_switch(slot2_enable, True)
            else:
                await self._async_set_switch(slot2_enable, False)
        elif split:
            _LOGGER.warning(
                "Charge window %s-%s crosses midnight but slot 2 is not configured; "
                "charging stops at midnight",
                local_start,
                local_end,
            )

    def _required(self, key: str) -> str:
        entity_id = self._entity(key)
        if entity_id is None:
            raise ControllerError(f"Entity for '{key}' is not configured")
        return entity_id

    def _state(self, entity_id: str):
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            raise ControllerError(f"{entity_id} is unavailable")
        return state

    async def _async_call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        _LOGGER.debug("Calling %s.%s with %s", domain, service, data)
        await self.hass.services.async_call(domain, service, data, blocking=True)

    async def _async_set_switch(self, entity_id: str, on: bool) -> None:
        state = self._state(entity_id)
        if (state.state == STATE_ON) == on:
            return
        domain = entity_id.split(".", 1)[0]
        await self._async_call(
            domain, "turn_on" if on else "turn_off", {"entity_id": entity_id}
        )

    async def _async_set_number(self, entity_id: str, value: float) -> None:
        state = self._state(entity_id)
        try:
            if abs(float(state.state) - float(value)) < 0.5:
                return
        except ValueError:
            pass
        domain = entity_id.split(".", 1)[0]
        await self._async_call(domain, "set_value", {"entity_id": entity_id, "value": value})

    async def _async_set_time(self, entity_id: str, value: time, round_up: bool) -> None:
        state = self._state(entity_id)
        domain = entity_id.split(".", 1)[0]
        if domain in ("select", "input_select"):
            option = pick_time_option(
                state.attributes.get("options", []), value, round_up=round_up
            )
            if option is None:
                raise ControllerError(f"{entity_id} has no time options")
            if state.state != option:
                await self._async_call(
                    domain, "select_option", {"entity_id": entity_id, "option": option}
                )
            return

        if value == time.max:
            value = time(23, 59)
        if domain == "time":
            text = value.strftime("%H:%M:%S")
            if state.state != text:
                await self._async_call(domain, "set_value", {"entity_id": entity_id, "time": text})
        elif domain == "input_datetime":
            text = value.strftime("%H:%M:%S")
            if state.state != text:
                await self._async_call(
                    domain, "set_datetime", {"entity_id": entity_id, "time": text}
                )
        elif domain in ("text", "input_text"):
            text = value.strftime("%H:%M")
            if state.state != text:
                await self._async_call(domain, "set_value", {"entity_id": entity_id, "value": text})
        else:
            raise ControllerError(f"Unsupported time entity {entity_id}")
