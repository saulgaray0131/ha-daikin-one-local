"""Polling, error bodies and reboot sentinels."""
from __future__ import annotations

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.daikin_one_local.const import DOMAIN

from .conftest import BASE, HOST, LIVE_INFO, climate_entity, climate_id, posts, setup_entry


def _fail_polls(aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/query/info", exc=ClientError("boom"))


async def test_two_failed_polls_keep_last_data(hass, aioclient_mock):
    entry = await setup_entry(hass, aioclient_mock)
    coordinator = entry.runtime_data
    eid = climate_id(hass)
    _fail_polls(aioclient_mock)

    for _ in range(2):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert coordinator.last_update_success
        assert hass.states.get(eid).state == "heat_cool"

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not coordinator.last_update_success
    assert hass.states.get(eid).state == "unavailable"

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/query/info", json=LIVE_INFO)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "heat_cool"

    # A success resets the count: two more failures are tolerated again.
    _fail_polls(aioclient_mock)
    for _ in range(2):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(eid).state == "heat_cool"


async def test_first_poll_failure_is_not_tolerated(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/", json={"model": "ONETOUCH"})
    aioclient_mock.get(f"{BASE}/query/info", exc=ClientError("boom"))
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_PORT: 80})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('{"error":true,"reason":"coolSetpoint out of range"}', "HTTP 400: coolSetpoint out of range"),
        ("bad request: coolSetpoint", "HTTP 400: bad request: coolSetpoint"),
        ("", "HTTP 400"),
    ],
)
async def test_non_2xx_keeps_error_body(hass, aioclient_mock, body, expected):
    await setup_entry(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{BASE}/control", status=400, text=body)
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "climate", "set_fan_mode", {"entity_id": climate_id(hass), "fan_mode": "on"}, blocking=True
        )
    assert str(err.value) == f"POST /control failed: {expected}"


async def test_error_true_in_200_body_raises(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{BASE}/control", text='{"error":true,"reason":"busy"}')
    with pytest.raises(HomeAssistantError, match="busy"):
        await hass.services.async_call(
            "climate", "set_fan_mode", {"entity_id": climate_id(hass), "fan_mode": "on"}, blocking=True
        )


async def test_setpoint_and_limit_sentinels_ignored(hass, aioclient_mock):
    await setup_entry(
        hass,
        aioclient_mock,
        {
            "spaceTemp": 255, "spaceHum": 255, "heatSetpoint": 255, "coolSetpoint": 255,
            "heatSetpointMin": 255, "heatSetpointMax": 255, "coolSetpointMin": 255,
            "coolSetpointMax": 255, "setpointDelta": 255,
        },
    )
    entity = climate_entity(hass)
    s = hass.states.get(entity.entity_id)
    assert s.attributes["current_temperature"] is None
    assert s.attributes["target_temp_low"] is None
    assert s.attributes["target_temp_high"] is None
    # Fallback range when the thermostat reports no limits: 10..32 C.
    assert (s.attributes["min_temp"], s.attributes["max_temp"]) == (50, 89)
    data = entity.coordinator.data
    for key in ("heatSetpoint", "coolSetpoint", "heatSetpointMin", "coolSetpointMax", "setpointDelta"):
        assert data[key] is None, key
    assert data["spaceHum"] is None

    # Only the setpoint that was asked for is sent, never a 255 placeholder.
    await entity.async_set_temperature(target_temp_high=75)
    assert posts(aioclient_mock)[-1] == {"coolSetpoint": "23.9"}


async def test_sentinel_heat_setpoint_not_sent_back(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"heatSetpoint": 255})
    await climate_entity(hass).async_set_temperature(target_temp_high=66)
    assert posts(aioclient_mock)[-1] == {"coolSetpoint": "18.9"}
