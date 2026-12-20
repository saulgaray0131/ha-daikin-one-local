"""Polling coordinator for Daikin One Local."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DaikinOneLocalClient, DaikinOneLocalError
from .const import DOMAIN

if TYPE_CHECKING:
    from . import DaikinConfigEntry

_LOGGER = logging.getLogger(__name__)

# Consecutive failed polls that keep the last good data before entities go unavailable.
MAX_TOLERATED_FAILURES = 2


class DaikinOneLocalCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls /query/info."""

    config_entry: DaikinConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: DaikinConfigEntry,
        client: DaikinOneLocalClient,
        root: dict[str, Any],
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self.root = root  # model, brand, firmware, api_ver, type
        self._failures = 0

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.get_info()
        except DaikinOneLocalError as err:
            self._failures += 1
            if self.data is not None and self._failures <= MAX_TOLERATED_FAILURES:
                _LOGGER.debug("Poll failed (%s in a row), keeping last data: %s", self._failures, err)
                return self.data
            raise UpdateFailed(str(err)) from err
        self._failures = 0
        return _sanitize(data)


# Plausible ranges. Right after a reboot the thermostat reports 255 for values
# it has not read yet (seen 2026-11-08: spaceTemp 255, spaceHum 255).
_SETPOINT_RANGE = (0.0, 50.0)  # deg C
_VALID_RANGES = {
    "spaceTemp": (-40.0, 60.0),  # deg C
    "spaceHum": (0.0, 100.0),  # %
    "heatSetpoint": _SETPOINT_RANGE,
    "coolSetpoint": _SETPOINT_RANGE,
    "heatSetpointMin": _SETPOINT_RANGE,
    "heatSetpointMax": _SETPOINT_RANGE,
    "coolSetpointMin": _SETPOINT_RANGE,
    "coolSetpointMax": _SETPOINT_RANGE,
    "setpointDelta": (0.0, 10.0),  # deg C
}


def _sanitize(data: dict[str, Any]) -> dict[str, Any]:
    """Replace sentinel or out-of-range values with None."""
    for key, (lo, hi) in _VALID_RANGES.items():
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            _LOGGER.debug("Ignoring invalid %s=%r from thermostat", key, value)
            data[key] = None
    return data
