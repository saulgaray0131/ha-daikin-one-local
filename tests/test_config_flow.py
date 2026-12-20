"""Config flow: manual, zeroconf dedupe and migration, reconfigure."""
from __future__ import annotations

from ipaddress import ip_address
import re

from aiohttp import ClientError
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant.common import MockConfigEntry

from custom_components.daikin_one_local.const import CONF_MODEL, DOMAIN

from .conftest import BASE, HOST, LIVE_ROOT, MAC, mock_device

NEW_HOST = "192.168.1.77"
NEW_BASE = f"http://{NEW_HOST}"


def _zeroconf(host: str = HOST, port: int = 80, mac: str | None = "AA:BB:CC:DD:EE:FF") -> ZeroconfServiceInfo:
    props = {"brand": "dk", "model": "ONETOUCH"}
    if mac:
        props["mac"] = mac
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        hostname="daikin.local.",
        name="Daikin._http._tcp.local.",
        port=port,
        type="_http._tcp.local.",
        properties=props,
    )


async def _discover(hass, info: ZeroconfServiceInfo):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info
    )


def _entry(hass, host: str = HOST, unique_id: str | None = HOST, **data) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=unique_id, data={CONF_HOST: host, CONF_PORT: 80, **data}
    )
    entry.add_to_hass(hass)
    return entry


async def test_user_flow_creates_entry(hass, aioclient_mock):
    mock_device(aioclient_mock)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {CONF_HOST: HOST, CONF_PORT: 80})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "Main Room"
    assert r["data"] == {CONF_HOST: HOST, CONF_PORT: 80, CONF_MODEL: "ONETOUCH"}
    assert r["result"].unique_id == HOST


async def test_user_flow_aborts_when_host_already_added_by_mac(hass, aioclient_mock):
    _entry(hass, unique_id=MAC)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {CONF_HOST: HOST, CONF_PORT: 80})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert aioclient_mock.call_count == 0


async def test_zeroconf_new_device_uses_mac(hass, aioclient_mock):
    mock_device(aioclient_mock)
    r = await _discover(hass, _zeroconf())
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "confirm"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["result"].unique_id == MAC
    assert r["data"] == {CONF_HOST: HOST, CONF_PORT: 80, CONF_MODEL: "ONETOUCH"}


async def test_zeroconf_same_mac_same_host_aborts_without_probe(hass, aioclient_mock):
    _entry(hass, unique_id=MAC)
    r = await _discover(hass, _zeroconf())
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert aioclient_mock.call_count == 0


async def test_zeroconf_same_mac_new_ip_updates_host(hass, aioclient_mock):
    entry = _entry(hass, unique_id=MAC)
    mock_device(aioclient_mock, base=NEW_BASE)
    r = await _discover(hass, _zeroconf(host=NEW_HOST))
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert entry.data[CONF_PORT] == 80


async def test_zeroconf_migrates_host_unique_id_to_mac(hass, aioclient_mock):
    entry = _entry(hass, unique_id=HOST)
    r = await _discover(hass, _zeroconf())
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert entry.unique_id == MAC
    assert aioclient_mock.call_count == 0

    # Once migrated, a later IP change is picked up by MAC.
    mock_device(aioclient_mock, base=NEW_BASE)
    r = await _discover(hass, _zeroconf(host=NEW_HOST))
    assert r["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST


async def test_zeroconf_keeps_existing_mac_unique_id_on_host_match(hass, aioclient_mock):
    entry = _entry(hass, unique_id="112233445566")
    r = await _discover(hass, _zeroconf())
    assert r["reason"] == "already_configured"
    assert entry.unique_id == "112233445566"


async def test_zeroconf_does_not_migrate_onto_an_existing_mac_entry(hass, aioclient_mock):
    by_mac = _entry(hass, host=NEW_HOST, unique_id=MAC)
    by_host = _entry(hass, unique_id=HOST)
    r = await _discover(hass, _zeroconf())
    assert r["reason"] == "already_configured"
    assert by_host.unique_id == HOST
    assert by_mac.unique_id == MAC


async def test_zeroconf_without_mac_dedupes_by_host(hass, aioclient_mock):
    _entry(hass, unique_id=MAC)
    r = await _discover(hass, _zeroconf(mac=None))
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"


async def test_zeroconf_without_mac_new_device(hass, aioclient_mock):
    mock_device(aioclient_mock)
    r = await _discover(hass, _zeroconf(mac=None))
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["result"].unique_id == HOST


async def test_zeroconf_falls_back_to_port_80(hass, aioclient_mock):
    # The mocker ignores ports, so match the advertised one by regex first.
    aioclient_mock.get(re.compile(r":8080/"), exc=ClientError("refused"))
    mock_device(aioclient_mock)
    r = await _discover(hass, _zeroconf(port=8080))
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["data"][CONF_PORT] == 80
    assert [str(call[1]) for call in aioclient_mock.mock_calls][:3] == [
        f"{BASE}:8080/", f"{BASE}/", f"{BASE}/query/info",
    ]


async def test_zeroconf_prefers_advertised_port(hass, aioclient_mock):
    mock_device(aioclient_mock, base=f"{BASE}:8080")
    r = await _discover(hass, _zeroconf(port=8080))
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["data"][CONF_PORT] == 8080
    assert {call[1].port for call in aioclient_mock.mock_calls} == {8080}


async def test_zeroconf_unreachable_aborts(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/", exc=ClientError("refused"))
    r = await _discover(hass, _zeroconf())
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "cannot_connect"


async def _reconfigure(hass, entry, host: str, port: int = 80):
    r = await entry.start_reconfigure_flow(hass)
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "reconfigure"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {CONF_HOST: host, CONF_PORT: port})
    await hass.async_block_till_done()
    return r


async def test_reconfigure_changes_host(hass, aioclient_mock):
    entry = _entry(hass, unique_id=HOST, model="ONETOUCH")
    mock_device(aioclient_mock, base=NEW_BASE)
    r = await _reconfigure(hass, entry, NEW_HOST)
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_HOST: NEW_HOST, CONF_PORT: 80, CONF_MODEL: "ONETOUCH"}
    assert entry.unique_id == NEW_HOST


async def test_reconfigure_keeps_mac_unique_id(hass, aioclient_mock):
    entry = _entry(hass, unique_id=MAC)
    mock_device(aioclient_mock, base=NEW_BASE)
    r = await _reconfigure(hass, entry, NEW_HOST)
    assert r["reason"] == "reconfigure_successful"
    assert entry.unique_id == MAC
    assert entry.data[CONF_HOST] == NEW_HOST


async def test_reconfigure_rejects_other_model(hass, aioclient_mock):
    entry = _entry(hass, unique_id=HOST, model="ONETOUCH")
    mock_device(aioclient_mock, root={**LIVE_ROOT, "model": "ONEPLUS"}, base=NEW_BASE)
    r = await _reconfigure(hass, entry, NEW_HOST)
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "wrong_device"}
    assert entry.data[CONF_HOST] == HOST


async def test_reconfigure_uses_loaded_model_for_old_entries(hass, aioclient_mock):
    mock_device(aioclient_mock)
    entry = _entry(hass, unique_id=HOST)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    mock_device(aioclient_mock, root={**LIVE_ROOT, "model": "ONEPLUS"}, base=NEW_BASE)
    r = await _reconfigure(hass, entry, NEW_HOST)
    assert r["errors"] == {"base": "wrong_device"}


async def test_reconfigure_cannot_connect(hass, aioclient_mock):
    entry = _entry(hass, unique_id=HOST)
    aioclient_mock.get(f"{NEW_BASE}/", exc=ClientError("refused"))
    r = await _reconfigure(hass, entry, NEW_HOST)
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_rejects_host_of_another_entry(hass, aioclient_mock):
    _entry(hass, host=NEW_HOST, unique_id=NEW_HOST)
    entry = _entry(hass, unique_id=HOST)
    r = await _reconfigure(hass, entry, NEW_HOST)
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert aioclient_mock.call_count == 0


async def test_options_flow_reloads(hass, aioclient_mock):
    mock_device(aioclient_mock)
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"scan_interval": 60})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval.total_seconds() == 60
