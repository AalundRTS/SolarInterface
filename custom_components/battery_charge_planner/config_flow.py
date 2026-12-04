"""Config flow for Battery Charge Planner."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_AC_CHARGE_SWITCH,
    CONF_CAPACITY,
    CONF_CHARGE_POWER,
    CONF_CHARGE_RATE,
    CONF_CHARGE_RATE_NUMBER,
    CONF_EFFICIENCY,
    CONF_MAX_PRICE,
    CONF_MIN_SPREAD,
    CONF_PRICE_SENSOR,
    CONF_SLOT1_ENABLE,
    CONF_SLOT1_END,
    CONF_SLOT1_START,
    CONF_SLOT2_ENABLE,
    CONF_SLOT2_END,
    CONF_SLOT2_START,
    CONF_SOC_SENSOR,
    CONF_STOP_SOC_NUMBER,
    CONF_TARGET_SOC,
    DEFAULT_CAPACITY,
    DEFAULT_CHARGE_POWER,
    DEFAULT_CHARGE_RATE,
    DEFAULT_CHARGE_RATE_NUMBER,
    DEFAULT_EFFICIENCY,
    DEFAULT_MIN_SPREAD,
    DEFAULT_NAME,
    DEFAULT_SLOT1_ENABLE,
    DEFAULT_SLOT1_END,
    DEFAULT_SLOT1_START,
    DEFAULT_SOC_SENSOR,
    DEFAULT_STOP_SOC_NUMBER,
    DEFAULT_TARGET_SOC,
    DOMAIN,
)

_TIME_DOMAINS = ["select", "input_select", "time", "input_datetime", "text", "input_text"]
_SWITCH_DOMAINS = ["switch", "input_boolean"]
_NUMBER_DOMAINS = ["number", "input_number"]

_DEFAULTS: dict[str, Any] = {
    CONF_SOC_SENSOR: DEFAULT_SOC_SENSOR,
    CONF_CAPACITY: DEFAULT_CAPACITY,
    CONF_CHARGE_POWER: DEFAULT_CHARGE_POWER,
    CONF_EFFICIENCY: DEFAULT_EFFICIENCY,
    CONF_TARGET_SOC: DEFAULT_TARGET_SOC,
    CONF_MIN_SPREAD: DEFAULT_MIN_SPREAD,
    CONF_SLOT1_START: DEFAULT_SLOT1_START,
    CONF_SLOT1_END: DEFAULT_SLOT1_END,
    CONF_SLOT1_ENABLE: DEFAULT_SLOT1_ENABLE,
    CONF_STOP_SOC_NUMBER: DEFAULT_STOP_SOC_NUMBER,
    CONF_CHARGE_RATE_NUMBER: DEFAULT_CHARGE_RATE_NUMBER,
    CONF_CHARGE_RATE: DEFAULT_CHARGE_RATE,
}

_OPTIONAL_KEYS = (
    CONF_MAX_PRICE,
    CONF_SLOT2_START,
    CONF_SLOT2_END,
    CONF_SLOT2_ENABLE,
    CONF_STOP_SOC_NUMBER,
    CONF_CHARGE_RATE_NUMBER,
    CONF_AC_CHARGE_SWITCH,
)


def _entity(domains: list[str] | str) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domains))


def _number(minimum: float, maximum: float, step: float, unit: str | None = None):
    config = selector.NumberSelectorConfig(
        min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX
    )
    if unit is not None:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


def _schema(values: Mapping[str, Any]) -> vol.Schema:
    def required(key: str) -> vol.Required:
        default = values.get(key, _DEFAULTS.get(key))
        return vol.Required(key) if default is None else vol.Required(key, default=default)

    def optional(key: str) -> vol.Optional:
        suggested = values.get(key, _DEFAULTS.get(key))
        return vol.Optional(key, description={"suggested_value": suggested})

    return vol.Schema(
        {
            required(CONF_PRICE_SENSOR): _entity("sensor"),
            required(CONF_SOC_SENSOR): _entity("sensor"),
            required(CONF_CAPACITY): _number(0.5, 200, 0.1, "kWh"),
            required(CONF_CHARGE_POWER): _number(0.1, 50, 0.1, "kW"),
            required(CONF_EFFICIENCY): _number(50, 100, 1, "%"),
            required(CONF_TARGET_SOC): _number(10, 100, 1, "%"),
            optional(CONF_MAX_PRICE): _number(-10, 100, 0.01),
            required(CONF_MIN_SPREAD): _number(0, 100, 0.01),
            required(CONF_SLOT1_START): _entity(_TIME_DOMAINS),
            required(CONF_SLOT1_END): _entity(_TIME_DOMAINS),
            required(CONF_SLOT1_ENABLE): _entity(_SWITCH_DOMAINS),
            optional(CONF_SLOT2_START): _entity(_TIME_DOMAINS),
            optional(CONF_SLOT2_END): _entity(_TIME_DOMAINS),
            optional(CONF_SLOT2_ENABLE): _entity(_SWITCH_DOMAINS),
            optional(CONF_STOP_SOC_NUMBER): _entity(_NUMBER_DOMAINS),
            optional(CONF_CHARGE_RATE_NUMBER): _entity(_NUMBER_DOMAINS),
            required(CONF_CHARGE_RATE): _number(1, 100, 1, "%"),
            optional(CONF_AC_CHARGE_SWITCH): _entity(_SWITCH_DOMAINS),
        }
    )


def _validate(hass: HomeAssistant, user_input: Mapping[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    price_state = hass.states.get(user_input[CONF_PRICE_SENSOR])
    if price_state is None or not isinstance(price_state.attributes.get("raw_today"), list):
        errors[CONF_PRICE_SENSOR] = "invalid_price_sensor"
    slot2 = [user_input.get(k) for k in (CONF_SLOT2_START, CONF_SLOT2_END, CONF_SLOT2_ENABLE)]
    if any(slot2) and not all(slot2):
        errors["base"] = "incomplete_slot2"
    return errors


def _clean(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Drop cleared optional fields so they are stored as absent."""
    return {
        key: value
        for key, value in user_input.items()
        if not (key in _OPTIONAL_KEYS and value in (None, ""))
    }


class BatteryChargePlannerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate(self.hass, user_input)
            if not errors:
                data = _clean(user_input)
                name = data.pop(CONF_NAME, DEFAULT_NAME)
                await self.async_set_unique_id(data[CONF_SLOT1_ENABLE])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=name, data={}, options=data)

        schema = vol.Schema({vol.Required(CONF_NAME, default=DEFAULT_NAME): str}).extend(
            _schema(user_input or {}).schema
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BatteryChargePlannerOptionsFlow()


class BatteryChargePlannerOptionsFlow(OptionsFlow):
    """Handle options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate(self.hass, user_input)
            if not errors:
                return self.async_create_entry(data=_clean(user_input))

        values = user_input or self.config_entry.options
        if user_input is None:
            # Show cleared optional fields as empty instead of re-suggesting defaults.
            values = {key: values.get(key) for key in _OPTIONAL_KEYS} | dict(values)
        return self.async_show_form(
            step_id="init", data_schema=_schema(values), errors=errors
        )
