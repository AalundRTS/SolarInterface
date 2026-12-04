"""Coordinator for Battery Charge Planner."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CAPACITY,
    CONF_CHARGE_POWER,
    CONF_EFFICIENCY,
    CONF_MAX_PRICE,
    CONF_MIN_SPREAD,
    CONF_PRICE_SENSOR,
    CONF_SOC_SENSOR,
    CONF_TARGET_SOC,
    DEFAULT_CAPACITY,
    DEFAULT_CHARGE_POWER,
    DEFAULT_EFFICIENCY,
    DEFAULT_MIN_SPREAD,
    DEFAULT_TARGET_SOC,
    DOMAIN,
    STATUS_ERROR,
    UPDATE_INTERVAL,
)
from .controller import InverterController
from .planner import ChargePlan, PlanConfig, PriceSlot, compute_plan, parse_price_attributes

_LOGGER = logging.getLogger(__name__)


@dataclass
class PlannerData:
    """Data exposed to entities."""

    plan: ChargePlan
    status: str
    soc: float | None
    price_unit: str | None
    slots: list[PriceSlot]


class PlannerCoordinator(DataUpdateCoordinator[PlannerData]):
    """Recalculates the charge plan and keeps the inverter in sync."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.config: Mapping[str, Any] = {**entry.data, **entry.options}
        self.controller = InverterController(hass, self.config)
        self.control_enabled = False
        self._active_plan: ChargePlan | None = None
        self._unsub_boundary: CALLBACK_TYPE | None = None

    @callback
    def async_setup_listeners(self) -> None:
        @callback
        def _price_changed(event: Event[EventStateChangedData]) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        @callback
        def _soc_changed(event: Event[EventStateChangedData]) -> None:
            # SoC updates every few seconds; only react when it was missing.
            if self.data is None or self.data.soc is None:
                self.hass.async_create_task(self.async_request_refresh())

        self.config_entry.async_on_unload(
            async_track_state_change_event(
                self.hass, [self.config[CONF_PRICE_SENSOR]], _price_changed
            )
        )
        self.config_entry.async_on_unload(
            async_track_state_change_event(
                self.hass, [self.config[CONF_SOC_SENSOR]], _soc_changed
            )
        )
        self.config_entry.async_on_unload(self._cancel_boundary)

    @callback
    def _cancel_boundary(self) -> None:
        if self._unsub_boundary is not None:
            self._unsub_boundary()
            self._unsub_boundary = None

    @callback
    def _schedule_boundary(self, plan: ChargePlan, now: datetime) -> None:
        """Refresh exactly when the charge window starts or ends."""
        self._cancel_boundary()
        boundaries = [t for t in (plan.start, plan.end) if t is not None and t > now]
        if not plan.should_charge or not boundaries:
            return

        @callback
        def _at_boundary(_: datetime) -> None:
            self._unsub_boundary = None
            self.hass.async_create_task(self.async_request_refresh())

        self._unsub_boundary = async_track_point_in_time(
            self.hass, _at_boundary, min(boundaries)
        )

    async def async_set_control(self, enabled: bool) -> None:
        self.control_enabled = enabled
        if not enabled:
            self._active_plan = None
            try:
                await self.controller.async_disable()
            except HomeAssistantError as err:
                _LOGGER.warning("Could not disable charge slot: %s", err)
        await self.async_request_refresh()

    def _plan_config(self) -> PlanConfig:
        max_price = self.config.get(CONF_MAX_PRICE)
        return PlanConfig(
            capacity_kwh=float(self.config.get(CONF_CAPACITY, DEFAULT_CAPACITY)),
            charge_power_kw=float(self.config.get(CONF_CHARGE_POWER, DEFAULT_CHARGE_POWER)),
            efficiency=float(self.config.get(CONF_EFFICIENCY, DEFAULT_EFFICIENCY)) / 100,
            target_soc=float(self.config.get(CONF_TARGET_SOC, DEFAULT_TARGET_SOC)),
            max_price=float(max_price) if max_price not in (None, "") else None,
            min_spread=float(self.config.get(CONF_MIN_SPREAD, DEFAULT_MIN_SPREAD)),
            allow_cross_midnight=self.controller.has_slot2,
        )

    def _read_soc(self) -> float | None:
        state = self.hass.states.get(self.config[CONF_SOC_SENSOR])
        if state is None:
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    async def _async_update_data(self) -> PlannerData:
        now = dt_util.now()
        tz = dt_util.get_default_time_zone()

        price_state = self.hass.states.get(self.config[CONF_PRICE_SENSOR])
        slots = (
            parse_price_attributes(price_state.attributes, default_tz=tz)
            if price_state
            else []
        )
        price_unit = price_state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if price_state else None
        soc = self._read_soc()

        # Never move a window while it is running; the inverter stops at target SoC.
        if self._active_plan is not None and self._active_plan.is_active(now):
            plan = self._active_plan
        else:
            plan = compute_plan(slots, now, soc, self._plan_config(), tz)
            self._active_plan = plan if plan.is_active(now) else None

        status = plan.reason
        if self.control_enabled:
            try:
                applied = await self.controller.async_apply(plan, now, tz)
            except HomeAssistantError as err:
                _LOGGER.warning("Could not program the inverter: %s", err)
                status = STATUS_ERROR
            else:
                if plan.should_charge:
                    status = applied

        self._schedule_boundary(plan, now)
        return PlannerData(plan=plan, status=status, soc=soc, price_unit=price_unit, slots=slots)
