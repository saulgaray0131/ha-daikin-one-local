"""Shared fixtures. The pytest-homeassistant plugin loads automatically."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import DATA_COMPONENT
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.daikin_one_local.const import DOMAIN

HOST = "192.168.1.60"
BASE = f"http://{HOST}"
MAC = "aabbccddeeff"

# Live payloads from the Daikin ONE Touch, firmware 4.1.6, on 2026-12-20.
LIVE_ROOT = {"api_ver": 1, "type": "residential", "model": "ONETOUCH", "brand": "DK", "firmware": "4.1.6"}
LIVE_INFO = {
    "name": "Main Room", "mode": 3, "availableModes": [0, 1, 2, 3], "state": 5, "fan": 0, "fanState": 0,
    "tempUnits": 0, "spaceTemp": 20.3, "heatSetpoint": 17.8, "coolSetpoint": 22.2, "coolSetpointMax": 32.2,
    "coolSetpointMin": 12.8, "heatSetpointMax": 29.4, "heatSetpointMin": 10, "setpointDelta": 2.8, "spaceHum": 43,
}


def mock_device(
    aioclient_mock: AiohttpClientMocker,
    info: dict[str, Any] | None = None,
    root: dict[str, Any] | None = None,
    base: str = BASE,
) -> None:
    aioclient_mock.get(f"{base}/", json=root or LIVE_ROOT)
    aioclient_mock.get(f"{base}/query/info", json=info or LIVE_INFO)
    aioclient_mock.post(f"{base}/control", text="")  # real device: 200, empty body


async def setup_entry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    info: dict[str, Any] | None = None,
    *,
    unique_id: str | None = None,
    metric: bool = False,
) -> MockConfigEntry:
    hass.config.units = METRIC_SYSTEM if metric else US_CUSTOMARY_SYSTEM
    mock_device(aioclient_mock, {**LIVE_INFO, **(info or {})})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_PORT: 80}, unique_id=unique_id)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def climate_id(hass: HomeAssistant) -> str:
    return hass.states.async_entity_ids("climate")[0]


def climate_entity(hass: HomeAssistant):
    return hass.data[DATA_COMPONENT].get_entity(climate_id(hass))


def posts(aioclient_mock: AiohttpClientMocker) -> list[dict[str, str]]:
    return [call[2] for call in aioclient_mock.mock_calls if call[0] == "POST"]
