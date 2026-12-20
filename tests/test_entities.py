"""Device info, sensor names and translations."""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.translation import async_get_translations
import pytest

from custom_components.daikin_one_local.const import DOMAIN
from custom_components.daikin_one_local.entity import brand_name

from .conftest import MAC, climate_entity, setup_entry

COMPONENT = Path(__file__).parents[1] / "custom_components" / DOMAIN


async def test_device_info_from_live_payload(hass, aioclient_mock):
    entry = await setup_entry(hass, aioclient_mock, unique_id=MAC)
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert device.name == "Main Room"
    assert device.manufacturer == "Daikin"
    assert device.model == "ONETOUCH"
    assert device.sw_version == "4.1.6"
    assert device.connections == {(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff")}


async def test_device_without_mac_has_no_connections(hass, aioclient_mock):
    entry = await setup_entry(hass, aioclient_mock, unique_id="192.168.1.60")
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert device.connections == set()


@pytest.mark.parametrize(
    ("code", "name"),
    [("DK", "Daikin"), ("dk", "Daikin"), ("AM", "Amana"), ("GO", "Goodman"), ("GM", "Goodman"),
     ("ACME", "Acme"), (None, "Daikin")],
)
def test_brand_names(code, name):
    assert brand_name(code) == name


async def test_sensor_names_unchanged(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    expected = {
        "sensor.main_room_indoor_temperature": "Main Room Indoor temperature",
        "sensor.main_room_indoor_humidity": "Main Room Indoor humidity",
        "sensor.main_room_equipment_state": "Main Room Equipment state",
    }
    for entity_id, friendly in expected.items():
        assert hass.states.get(entity_id).attributes["friendly_name"] == friendly
    assert float(hass.states.get("sensor.main_room_indoor_temperature").state) == pytest.approx(68.54)
    assert hass.states.get("sensor.main_room_indoor_humidity").state == "43"
    state = hass.states.get("sensor.main_room_equipment_state")
    assert state.state == "idle"
    assert "unknown" not in state.attributes["options"]
    assert er.async_get(hass).async_get("sensor.main_room_equipment_state").translation_key == "equipment_state"


@pytest.mark.parametrize("raw_state", [0, 99, None])
async def test_equipment_state_unmapped_is_none(hass, aioclient_mock, raw_state):
    entry = await setup_entry(hass, aioclient_mock, {"state": raw_state})
    assert hass.states.get("sensor.main_room_equipment_state").state == "unknown"
    sensor = hass.data["sensor"].get_entity("sensor.main_room_equipment_state")
    assert sensor.native_value is None
    assert entry.runtime_data.data["state"] == raw_state


async def test_translations_load(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    prefix = f"component.{DOMAIN}"
    entity = await async_get_translations(hass, "en", "entity", {DOMAIN})
    assert entity[f"{prefix}.entity.climate.thermostat.state_attributes.fan_mode.state.circulate"] == "Circulate"
    assert entity[f"{prefix}.entity.sensor.equipment_state.state.overcool_dehumidify"] == "Overcool to dehumidify"
    assert entity[f"{prefix}.entity.sensor.indoor_humidity.name"] == "Indoor humidity"
    exceptions = await async_get_translations(hass, "en", "exceptions", {DOMAIN})
    assert f"{prefix}.exceptions.setpoint_gap_above_max.message" in exceptions
    config = await async_get_translations(hass, "en", "config", {DOMAIN})
    assert f"{prefix}.config.step.reconfigure.data.host" in config
    assert f"{prefix}.config.error.wrong_device" in config


def test_strings_match_english_translation():
    strings = json.loads((COMPONENT / "strings.json").read_text())
    english = json.loads((COMPONENT / "translations" / "en.json").read_text())
    assert strings == english


async def test_every_equipment_state_option_is_translated(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    english = json.loads((COMPONENT / "translations" / "en.json").read_text())
    translated = set(english["entity"]["sensor"]["equipment_state"]["state"])
    sensor = hass.data["sensor"].get_entity("sensor.main_room_equipment_state")
    assert set(sensor.options) == translated


async def test_climate_fan_modes(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)
    entity = climate_entity(hass)
    assert entity.fan_modes == ["auto", "on", "circulate"]
    assert entity.translation_key == "thermostat"
