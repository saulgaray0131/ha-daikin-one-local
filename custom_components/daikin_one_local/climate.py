"""Climate entity for Daikin One Local.

The Local API speaks Celsius for every temperature. The thermostat itself
works in whole degrees F when set to Fahrenheit, so when tempUnits == 0 we
present the entity in Fahrenheit and round setpoints to whole degrees before
converting, to avoid 77 F turning into 76.9 F on the thermostat.
"""
from __future__ import annotations

import math
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    FAN_AUTO,
    FAN_ON,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DaikinConfigEntry
from .api import DaikinOneLocalError
from .const import (
    DOMAIN,
    FAN_AUTO as API_FAN_AUTO,
    FAN_ON as API_FAN_ON,
    FAN_SCHEDULED,
    MODE_AUTO,
    MODE_COOL,
    MODE_DRY,
    MODE_EMERGENCY_HEAT,
    MODE_FAN,
    MODE_HEAT,
    MODE_OFF,
)
from .entity import DaikinOneLocalEntity

FAN_CIRCULATE = "circulate"
PRESET_EMERGENCY = "emergency_heat"
PRESET_NONE = "none"

API_TO_HVAC = {
    MODE_OFF: HVACMode.OFF,
    MODE_HEAT: HVACMode.HEAT,
    MODE_COOL: HVACMode.COOL,
    MODE_AUTO: HVACMode.HEAT_COOL,
    MODE_EMERGENCY_HEAT: HVACMode.HEAT,
    MODE_FAN: HVACMode.FAN_ONLY,
    MODE_DRY: HVACMode.DRY,
}
HVAC_TO_API = {
    HVACMode.OFF: MODE_OFF,
    HVACMode.HEAT: MODE_HEAT,
    HVACMode.COOL: MODE_COOL,
    HVACMode.HEAT_COOL: MODE_AUTO,
    HVACMode.FAN_ONLY: MODE_FAN,
    HVACMode.DRY: MODE_DRY,
}
API_FAN = {API_FAN_AUTO: FAN_AUTO, API_FAN_ON: FAN_ON, FAN_SCHEDULED: FAN_CIRCULATE}
FAN_API = {v: k for k, v in API_FAN.items()}

STATE_TO_ACTION = {
    1: HVACAction.COOLING,
    2: HVACAction.DRYING,
    3: HVACAction.HEATING,
    4: HVACAction.FAN,
    5: HVACAction.IDLE,
    6: HVACAction.IDLE,
    7: HVACAction.IDLE,
    8: HVACAction.HEATING,
}

HEAT = "heat"
COOL = "cool"
_SETPOINT_KEY = {HEAT: "heatSetpoint", COOL: "coolSetpoint"}
_LIMIT_KEYS = {HEAT: ("heatSetpointMin", "heatSetpointMax"), COOL: ("coolSetpointMin", "coolSetpointMax")}
_HEAT_MODES = (MODE_HEAT, MODE_EMERGENCY_HEAT)

# Used when the thermostat reports no limits at all.
_FALLBACK_MIN_C = 10.0
_FALLBACK_MAX_C = 32.0
# Limits and the setpoint gap are compared on the Celsius values sent.
_LIMIT_EPS = 1e-6


def _c_to_f(c: float) -> float:
    return c * 9 / 5 + 32


def _f_to_c(f: float) -> float:
    return (f - 32) * 5 / 9


async def async_setup_entry(
    hass: HomeAssistant, entry: DaikinConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([DaikinOneLocalClimate(entry.runtime_data, entry.entry_id)])


class DaikinOneLocalClimate(DaikinOneLocalEntity, ClimateEntity):
    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_fan_modes = [FAN_AUTO, FAN_ON, FAN_CIRCULATE]

    def __init__(self, coordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "climate")
        self._last_on_mode = HVACMode.COOL

    # ---- units -------------------------------------------------------
    @property
    def _fahrenheit(self) -> bool:
        return self.coordinator.data.get("tempUnits", 0) == 0

    @property
    def native_temperature_unit(self) -> str:
        return UnitOfTemperature.FAHRENHEIT if self._fahrenheit else UnitOfTemperature.CELSIUS

    @property
    def target_temperature_step(self) -> float:
        return 1.0 if self._fahrenheit else 0.5

    def _round(self, v: float) -> float:
        """Round an entity value to what the thermostat can hold."""
        return float(round(v)) if self._fahrenheit else round(v * 2) / 2

    def _out(self, c: float | None) -> float | None:
        """API (C) -> entity unit."""
        if c is None:
            return None
        return self._round(_c_to_f(c) if self._fahrenheit else c)

    def _in(self, v: float) -> float:
        """Entity unit -> API (C)."""
        v = self._round(v)
        return round(_f_to_c(v), 1) if self._fahrenheit else v

    def _limit_out(self, c: float, lower: bool) -> float:
        """Device limit (C) -> the most extreme entity value that stays inside it."""
        step = self.target_temperature_step
        raw = _c_to_f(c) if self._fahrenheit else c
        if lower:
            v = math.floor(raw / step) * step - step
            while self._in(v) < c - _LIMIT_EPS:
                v += step
        else:
            v = math.ceil(raw / step) * step + step
            while self._in(v) > c + _LIMIT_EPS:
                v -= step
        return float(v)

    def _limits(self, kind: str) -> tuple[float | None, float | None]:
        """Entity-unit limits for one setpoint, None where the device gave none."""
        lo_key, hi_key = _LIMIT_KEYS[kind]
        lo, hi = self._d.get(lo_key), self._d.get(hi_key)
        return (
            None if lo is None else self._limit_out(lo, lower=True),
            None if hi is None else self._limit_out(hi, lower=False),
        )

    # ---- state -------------------------------------------------------
    @property
    def _d(self) -> dict[str, Any]:
        return self.coordinator.data

    @property
    def hvac_modes(self) -> list[HVACMode]:
        modes = []
        for m in self._d.get("availableModes", [MODE_OFF, MODE_HEAT, MODE_COOL, MODE_AUTO]):
            hm = API_TO_HVAC.get(m)
            if hm and hm not in modes:
                modes.append(hm)
        if HVACMode.OFF not in modes:
            modes.insert(0, HVACMode.OFF)
        return modes

    @property
    def hvac_mode(self) -> HVACMode | None:
        return API_TO_HVAC.get(self._d.get("mode"))

    @property
    def preset_modes(self) -> list[str] | None:
        if MODE_EMERGENCY_HEAT in self._d.get("availableModes", []):
            return [PRESET_NONE, PRESET_EMERGENCY]
        return None

    @property
    def preset_mode(self) -> str | None:
        if self.preset_modes is None:
            return None
        return PRESET_EMERGENCY if self._d.get("mode") == MODE_EMERGENCY_HEAT else PRESET_NONE

    @property
    def supported_features(self) -> ClimateEntityFeature:
        f = ClimateEntityFeature.FAN_MODE | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        if self.hvac_mode == HVACMode.HEAT_COOL:
            f |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        elif self.hvac_mode in (HVACMode.HEAT, HVACMode.COOL):
            f |= ClimateEntityFeature.TARGET_TEMPERATURE
        if self.preset_modes:
            f |= ClimateEntityFeature.PRESET_MODE
        return f

    @property
    def hvac_action(self) -> HVACAction | None:
        if self._d.get("mode") == MODE_OFF:
            return HVACAction.OFF
        return STATE_TO_ACTION.get(self._d.get("state"))

    @property
    def native_current_temperature(self) -> float | None:
        c = self._d.get("spaceTemp")
        if c is None:
            return None
        return _c_to_f(c) if self._fahrenheit else c

    @property
    def current_humidity(self) -> float | None:
        return self._d.get("spaceHum")

    @property
    def native_target_temperature(self) -> float | None:
        mode = self._d.get("mode")
        if mode == MODE_COOL:
            return self._out(self._d.get("coolSetpoint"))
        if mode in _HEAT_MODES:
            return self._out(self._d.get("heatSetpoint"))
        return None

    @property
    def native_target_temperature_high(self) -> float | None:
        return self._out(self._d.get("coolSetpoint")) if self._d.get("mode") == MODE_AUTO else None

    @property
    def native_target_temperature_low(self) -> float | None:
        return self._out(self._d.get("heatSetpoint")) if self._d.get("mode") == MODE_AUTO else None

    def _range_kinds(self) -> tuple[str, ...]:
        """Setpoints whose limits bound the current mode's slider."""
        mode = self._d.get("mode")
        if mode in _HEAT_MODES:
            return (HEAT,)
        if mode == MODE_COOL:
            return (COOL,)
        return (HEAT, COOL)

    @property
    def min_temp(self) -> float:
        fallback = self._limit_out(_FALLBACK_MIN_C, lower=True)
        return min(fallback if (lo := self._limits(k)[0]) is None else lo for k in self._range_kinds())

    @property
    def max_temp(self) -> float:
        fallback = self._limit_out(_FALLBACK_MAX_C, lower=False)
        return max(fallback if (hi := self._limits(k)[1]) is None else hi for k in self._range_kinds())

    @property
    def fan_mode(self) -> str | None:
        return API_FAN.get(self._d.get("fan"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "equipment_state": self._d.get("state"),
            # Reads 0 while actively cooling on firmware 4.1.6, so this is not
            # "blower running"; exposed raw until its meaning is confirmed.
            "fan_state": self._d.get("fanState"),
            "setpoint_delta_c": self._d.get("setpointDelta"),
        }

    # ---- commands ----------------------------------------------------
    async def _send(self, **params: Any) -> None:
        try:
            await self.coordinator.client.control(**params)
        except DaikinOneLocalError as err:
            raise HomeAssistantError(str(err)) from err
        # Optimistic local update, then confirm from the thermostat.
        self.coordinator.data.update({k: v for k, v in params.items() if v is not None})
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode != HVACMode.OFF:
            self._last_on_mode = hvac_mode
        await self._send(mode=HVAC_TO_API[hvac_mode])

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(self._last_on_mode)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == PRESET_EMERGENCY:
            await self._send(mode=MODE_EMERGENCY_HEAT)
        elif self._d.get("mode") == MODE_EMERGENCY_HEAT:
            await self._send(mode=MODE_HEAT)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._send(fan=FAN_API[fan_mode])

    async def async_set_temperature(self, **kwargs: Any) -> None:
        params: dict[str, Any] = {}
        if (hm := kwargs.get(ATTR_HVAC_MODE)) is not None:
            params["mode"] = HVAC_TO_API[hm]
        mode = params.get("mode", self._d.get("mode"))

        requested: dict[str, float] = {}
        if (t := kwargs.get(ATTR_TEMPERATURE)) is not None:
            requested[HEAT if mode in _HEAT_MODES else COOL] = self._round(t)
        if (lo := kwargs.get(ATTR_TARGET_TEMP_LOW)) is not None:
            requested[HEAT] = self._round(lo)
        if (hi := kwargs.get(ATTR_TARGET_TEMP_HIGH)) is not None:
            requested[COOL] = self._round(hi)

        for kind, value in requested.items():
            self._check_limits(kind, value)
        if mode == MODE_AUTO and requested:
            requested = self._keep_setpoint_gap(requested)

        for kind, value in requested.items():
            params[_SETPOINT_KEY[kind]] = self._in(value)
        await self._send(**params)

    def _check_limits(self, kind: str, value: float, gap: float | None = None) -> None:
        """Raise when a setpoint (entity unit) is outside its own device limits."""
        lo, hi = self._limits(kind)
        if lo is not None and value < lo:
            key, limit = "below_min", lo
        elif hi is not None and value > hi:
            key, limit = "above_max", hi
        else:
            return
        placeholders = {
            "setpoint": kind,
            "value": self._fmt_temp(value),
            "limit": self._fmt_temp(limit),
        }
        if gap is not None:
            key = f"gap_{key}"
            placeholders["gap"] = self._fmt_temp(gap)
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=f"setpoint_{key}",
            translation_placeholders=placeholders,
        )

    def _fmt_temp(self, value: float) -> str:
        return f"{value:g} {self.native_temperature_unit}"

    def _sent_c(self, value: float) -> float:
        """Entity value -> the Celsius value the thermostat receives (0.1 C)."""
        return round(self._in(value), 1)

    def _gap_ok(self, heat: float, cool: float, delta_c: float) -> bool:
        return self._sent_c(cool) - self._sent_c(heat) >= delta_c - _LIMIT_EPS

    def _keep_setpoint_gap(self, requested: dict[str, float]) -> dict[str, float]:
        """Push the other setpoint outward when the heat/cool gap is below setpointDelta."""
        delta_c = self._d.get("setpointDelta")
        current = {kind: self._out(self._d.get(_SETPOINT_KEY[kind])) for kind in (HEAT, COOL)}
        heat = requested.get(HEAT, current[HEAT])
        cool = requested.get(COOL, current[COOL])
        if not delta_c or heat is None or cool is None or self._gap_ok(heat, cool, delta_c):
            return requested

        gap = float(round(delta_c * 9 / 5)) if self._fahrenheit else delta_c
        cool_moved = COOL in requested and requested[COOL] != current[COOL]
        heat_moved = HEAT in requested and requested[HEAT] != current[HEAT]
        step = self.target_temperature_step
        if cool_moved and not heat_moved:
            while not self._gap_ok(heat, cool, delta_c):
                heat -= step
            self._check_limits(HEAT, heat, gap=gap)
            return {HEAT: heat, COOL: cool}
        while not self._gap_ok(heat, cool, delta_c):
            cool += step
        self._check_limits(COOL, cool, gap=gap)
        return {HEAT: heat, COOL: cool}

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.hvac_mode not in (None, HVACMode.OFF):
            self._last_on_mode = self.hvac_mode
        super()._handle_coordinator_update()
