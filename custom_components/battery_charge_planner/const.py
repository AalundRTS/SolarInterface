"""Constants for Battery Charge Planner."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "battery_charge_planner"
PLATFORMS = ["binary_sensor", "sensor", "switch"]

UPDATE_INTERVAL = timedelta(minutes=5)

CONF_PRICE_SENSOR = "price_sensor"
CONF_SOC_SENSOR = "soc_sensor"
CONF_CAPACITY = "battery_capacity"
CONF_CHARGE_POWER = "charge_power"
CONF_EFFICIENCY = "efficiency"
CONF_TARGET_SOC = "target_soc"
CONF_MAX_PRICE = "max_price"
CONF_MIN_SPREAD = "min_spread"

CONF_SLOT1_START = "slot1_start"
CONF_SLOT1_END = "slot1_end"
CONF_SLOT1_ENABLE = "slot1_enable"
CONF_SLOT2_START = "slot2_start"
CONF_SLOT2_END = "slot2_end"
CONF_SLOT2_ENABLE = "slot2_enable"
CONF_STOP_SOC_NUMBER = "stop_soc_number"
CONF_CHARGE_RATE_NUMBER = "charge_rate_number"
CONF_CHARGE_RATE = "charge_rate"
CONF_AC_CHARGE_SWITCH = "ac_charge_switch"

DEFAULT_NAME = "Batteriladning"
DEFAULT_SOC_SENSOR = "sensor.growatt_sph_battery_state_of_charge"
DEFAULT_CAPACITY = 6.0
# Growatt SPH 3600 battery charge power is limited to roughly 3 kW.
DEFAULT_CHARGE_POWER = 3.0
DEFAULT_EFFICIENCY = 92
DEFAULT_TARGET_SOC = 100
DEFAULT_MIN_SPREAD = 0.0
DEFAULT_CHARGE_RATE = 100

DEFAULT_SLOT1_START = "select.growatt_sph_battery_first_slot_1_start"
DEFAULT_SLOT1_END = "select.growatt_sph_battery_first_slot_1_end"
DEFAULT_SLOT1_ENABLE = "switch.growatt_sph_battery_first_slot_1_enabled"
DEFAULT_STOP_SOC_NUMBER = "number.growatt_sph_battery_first_stop_charge"
DEFAULT_CHARGE_RATE_NUMBER = "number.growatt_sph_battery_first_charge_rate"

STATUS_WAITING = "waiting"
STATUS_SCHEDULED = "scheduled"
STATUS_CHARGING = "charging"
STATUS_ERROR = "error"
