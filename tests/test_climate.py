"""Setpoint limits, setpoint gap and presets on the live ONE Touch payload."""
from __future__ import annotations

from homeassistant.exceptions import ServiceValidationError
import pytest

from .conftest import climate_entity, climate_id, posts, setup_entry


async def _set(hass, **data):
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": climate_id(hass), **data}, blocking=True
    )


async def test_live_auto_state(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    s = hass.states.get(climate_id(hass))
    assert s.state == "heat_cool"
    assert s.attributes["target_temp_low"] == 64
    assert s.attributes["target_temp_high"] == 72
    assert s.attributes["current_temperature"] == 69
    assert s.attributes["hvac_action"] == "idle"
    # Auto spans the heat minimum to the cool maximum, rounded inward.
    assert s.attributes["min_temp"] == 50
    assert s.attributes["max_temp"] == 90


@pytest.mark.parametrize(
    ("mode", "low", "high"),
    [(2, 55, 90), (1, 50, 85)],
)
async def test_per_mode_limits_fahrenheit(hass, aioclient_mock, mode, low, high):
    await setup_entry(hass, aioclient_mock, {"mode": mode})
    s = hass.states.get(climate_id(hass))
    assert (s.attributes["min_temp"], s.attributes["max_temp"]) == (low, high)


async def test_cool_limits_accept_edges_fahrenheit(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"mode": 2})
    await _set(hass, temperature=55)
    assert posts(aioclient_mock)[-1] == {"coolSetpoint": "12.8"}
    await _set(hass, temperature=90)
    assert posts(aioclient_mock)[-1] == {"coolSetpoint": "32.2"}


async def test_heat_limits_accept_edges_fahrenheit(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"mode": 1})
    await _set(hass, temperature=85)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "29.4"}
    await _set(hass, temperature=50)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "10.0"}


async def test_heat_above_its_own_max_rejected_in_auto(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    with pytest.raises(ServiceValidationError) as err:
        await _set(hass, target_temp_low=86, target_temp_high=90)
    assert err.value.translation_key == "setpoint_above_max"
    assert err.value.translation_placeholders == {"setpoint": "heat", "value": "86 °F", "limit": "85 °F"}
    assert "heat setpoint 86 °F is above the thermostat's heat maximum of 85 °F" in str(err.value)
    assert posts(aioclient_mock) == []


async def test_cool_below_its_own_min_rejected_in_auto(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    with pytest.raises(ServiceValidationError) as err:
        await _set(hass, target_temp_low=50, target_temp_high=54)
    assert err.value.translation_key == "setpoint_below_min"
    assert err.value.translation_placeholders["limit"] == "55 °F"
    assert posts(aioclient_mock) == []


async def test_per_mode_limits_celsius(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"tempUnits": 1, "mode": 2}, metric=True)
    s = hass.states.get(climate_id(hass))
    assert (s.attributes["min_temp"], s.attributes["max_temp"]) == (13.0, 32.0)
    assert s.attributes["target_temp_step"] == 0.5
    await _set(hass, temperature=13)
    assert posts(aioclient_mock)[-1] == {"coolSetpoint": "13.0"}


async def test_heat_above_max_rejected_celsius(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"tempUnits": 1}, metric=True)
    with pytest.raises(ServiceValidationError) as err:
        await _set(hass, target_temp_low=29.5, target_temp_high=32)
    assert err.value.translation_placeholders == {"setpoint": "heat", "value": "29.5 °C", "limit": "29 °C"}
    await _set(hass, target_temp_low=29, target_temp_high=32)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "29.0", "coolSetpoint": "32.0"}


@pytest.mark.parametrize(
    ("low", "high", "body"),
    [
        (68, 73, {"heatSetpoint": "20.0", "coolSetpoint": "22.8"}),
        (64, 69, {"heatSetpoint": "17.8", "coolSetpoint": "20.6"}),
    ],
)
async def test_sent_celsius_gap_accepted(hass, aioclient_mock, low, high, body):
    await setup_entry(hass, aioclient_mock)
    await _set(hass, target_temp_low=low, target_temp_high=high)
    assert posts(aioclient_mock)[-1] == body


@pytest.mark.parametrize(
    ("low", "high", "body"),
    [
        (62, 67, {"heatSetpoint": "16.7", "coolSetpoint": "20.0"}),  # 62/68 F
        (69, 74, {"heatSetpoint": "20.6", "coolSetpoint": "23.9"}),  # 69/75 F
        (71, 76, {"heatSetpoint": "21.7", "coolSetpoint": "25.0"}),  # 71/77 F
        (65, 67, {"heatSetpoint": "18.3", "coolSetpoint": "21.1"}),  # 65/70 F
    ],
)
async def test_gap_short_after_rounding_pushes_cool(hass, aioclient_mock, low, high, body):
    await setup_entry(hass, aioclient_mock)
    await _set(hass, target_temp_low=low, target_temp_high=high)
    assert posts(aioclient_mock)[-1] == body


async def test_lowering_cool_pushes_heat_past_rounding(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"heatSetpoint": 20.6, "coolSetpoint": 25.0})  # 69/77 F
    await _set(hass, target_temp_low=69, target_temp_high=74)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "20.0", "coolSetpoint": "23.3"}  # 68/74 F


async def test_raising_heat_pushes_cool_up(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)  # 64/72 F, delta 5 F
    await _set(hass, target_temp_low=70, target_temp_high=72)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "21.1", "coolSetpoint": "23.9"}  # 70/75 F


async def test_lowering_cool_pushes_heat_down(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    await _set(hass, target_temp_low=64, target_temp_high=66)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "16.1", "coolSetpoint": "18.9"}  # 61/66 F


async def test_both_moved_keeps_heat_and_pushes_cool(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    await _set(hass, target_temp_low=70, target_temp_high=71)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "21.1", "coolSetpoint": "23.9"}


async def test_gap_push_rejected_past_cool_max(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"coolSetpointMax": 29.4})  # cool max 85 F
    with pytest.raises(ServiceValidationError) as err:
        await _set(hass, target_temp_low=82, target_temp_high=72 + 10)
    assert err.value.translation_key == "setpoint_gap_above_max"
    assert err.value.translation_placeholders == {
        "setpoint": "cool", "value": "87 °F", "limit": "85 °F", "gap": "5 °F",
    }
    assert posts(aioclient_mock) == []


async def test_gap_push_rejected_past_heat_min(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"heatSetpointMin": 17.8})  # heat min 64 F
    with pytest.raises(ServiceValidationError) as err:
        await _set(hass, target_temp_low=64, target_temp_high=66)
    assert err.value.translation_key == "setpoint_gap_below_min"
    assert posts(aioclient_mock) == []


async def test_gap_push_celsius(hass, aioclient_mock):
    await setup_entry(
        hass, aioclient_mock, {"tempUnits": 1, "heatSetpoint": 20.0, "coolSetpoint": 23.0}, metric=True
    )
    await _set(hass, target_temp_low=20, target_temp_high=22.5)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "19.5", "coolSetpoint": "22.5"}
    await _set(hass, target_temp_low=20, target_temp_high=22.8)  # rounds to 23.0, gap 3.0
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "20.0", "coolSetpoint": "23.0"}
    await _set(hass, target_temp_low=21, target_temp_high=23)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "21.0", "coolSetpoint": "24.0"}


async def test_gap_equal_to_delta_accepted_celsius(hass, aioclient_mock):
    await setup_entry(
        hass,
        aioclient_mock,
        {"tempUnits": 1, "heatSetpoint": 20.0, "coolSetpoint": 23.0, "setpointDelta": 2.5},
        metric=True,
    )
    await _set(hass, target_temp_low=20.5, target_temp_high=23)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "20.5", "coolSetpoint": "23.0"}


async def test_partial_range_fills_from_current(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    entity = climate_entity(hass)
    await entity.async_set_temperature(target_temp_high=80)
    assert posts(aioclient_mock)[-1] == {"coolSetpoint": "26.7"}
    # The refresh after each write reads 64/72 F back from the mock.
    await entity.async_set_temperature(target_temp_low=70)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "21.1", "coolSetpoint": "23.9"}  # 70/75 F
    await entity.async_set_temperature(target_temp_high=66)
    assert posts(aioclient_mock)[-1] == {"heatSetpoint": "16.1", "coolSetpoint": "18.9"}  # 61/66 F


async def test_partial_range_limits_checked(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    with pytest.raises(ServiceValidationError):
        await climate_entity(hass).async_set_temperature(target_temp_high=91)
    assert posts(aioclient_mock) == []


async def test_preset_none_leaves_emergency_heat(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"mode": 4, "availableModes": [0, 1, 2, 3, 4]})
    eid = climate_id(hass)
    assert hass.states.get(eid).attributes["preset_mode"] == "emergency_heat"
    await hass.services.async_call(
        "climate", "set_preset_mode", {"entity_id": eid, "preset_mode": "none"}, blocking=True
    )
    assert posts(aioclient_mock)[-1] == {"mode": "1"}


async def test_preset_none_outside_emergency_heat_is_a_no_op(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock, {"mode": 2, "availableModes": [0, 1, 2, 3, 4]})
    eid = climate_id(hass)
    await hass.services.async_call(
        "climate", "set_preset_mode", {"entity_id": eid, "preset_mode": "none"}, blocking=True
    )
    assert posts(aioclient_mock) == []
    assert hass.states.get(eid).state == "cool"
    await hass.services.async_call(
        "climate", "set_preset_mode", {"entity_id": eid, "preset_mode": "emergency_heat"}, blocking=True
    )
    assert posts(aioclient_mock)[-1] == {"mode": "4"}
