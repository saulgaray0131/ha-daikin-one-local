"""Config flow for Daikin One Local."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    SOURCE_IGNORE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import voluptuous as vol

from .api import DaikinOneLocalClient, DaikinOneLocalError
from .const import (
    CONF_MODEL,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    normalize_mac,
)


class DaikinOneLocalConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port: int = DEFAULT_PORT
        self._name: str | None = None
        self._model: str | None = None

    async def _probe(self, host: str, port: int) -> dict[str, Any]:
        client = DaikinOneLocalClient(async_get_clientsession(self.hass), host, port)
        root = await client.get_root()
        info = await client.get_info()
        return {"root": root, "info": info}

    def _data(self, host: str, port: int, model: str | None) -> dict[str, Any]:
        data: dict[str, Any] = {CONF_HOST: host, CONF_PORT: port}
        if model:
            data[CONF_MODEL] = model
        return data

    def _form_schema(self, host: str | None = None, port: int = DEFAULT_PORT) -> vol.Schema:
        host_key = vol.Required(CONF_HOST, default=host) if host else vol.Required(CONF_HOST)
        return vol.Schema({host_key: str, vol.Optional(CONF_PORT, default=port): int})

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host, port = user_input[CONF_HOST], user_input.get(CONF_PORT, DEFAULT_PORT)
            self._async_abort_entries_match({CONF_HOST: host})
            try:
                probe = await self._probe(host, port)
            except DaikinOneLocalError:
                errors["base"] = "cannot_connect"
            else:
                # The Local API does not report the MAC; zeroconf migrates this id to it later.
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                title = probe["info"].get("name") or probe["root"].get("model") or "Daikin One"
                return self.async_create_entry(
                    title=title, data=self._data(host, port, probe["root"].get("model"))
                )
        return self.async_show_form(step_id="user", data_schema=self._form_schema(), errors=errors)

    async def _probe_with_fallback(self, host: str, port: int) -> tuple[int, dict[str, Any]] | None:
        """Probe the advertised port, then the default port."""
        for candidate in dict.fromkeys((port, DEFAULT_PORT)):
            try:
                return candidate, await self._probe(host, candidate)
            except DaikinOneLocalError:
                continue
        return None

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        props = discovery_info.properties
        host = str(discovery_info.ip_address)
        mac = normalize_mac(props.get("mac"))
        if mac:
            await self.async_set_unique_id(mac)
            entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, mac)
            if entry is not None and (entry.source == SOURCE_IGNORE or entry.data.get(CONF_HOST) == host):
                self._abort_if_unique_id_configured()
            for other in self._async_current_entries(include_ignore=False):
                if other.unique_id != mac and other.data.get(CONF_HOST) == host:
                    if entry is None and normalize_mac(other.unique_id) is None:
                        self.hass.config_entries.async_update_entry(other, unique_id=mac)
                    return self.async_abort(reason="already_configured")
        else:
            self._async_abort_entries_match({CONF_HOST: host})

        found = await self._probe_with_fallback(host, discovery_info.port or DEFAULT_PORT)
        if found is None:
            return self.async_abort(reason="cannot_connect")
        port, probe = found
        if mac:
            self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
        else:
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
        self._host, self._port = host, port
        self._model = probe["root"].get("model")
        self._name = probe["info"].get("name") or props.get("model") or "Daikin One"
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=self._name, data=self._data(self._host, self._port, self._model)
            )
        return self.async_show_form(step_id="confirm", description_placeholders={"name": self._name})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host, port = user_input[CONF_HOST], user_input.get(CONF_PORT, DEFAULT_PORT)
            self._async_abort_entries_match({CONF_HOST: host})
            try:
                probe = await self._probe(host, port)
            except DaikinOneLocalError:
                errors["base"] = "cannot_connect"
            else:
                model = probe["root"].get("model")
                known_model = entry.data.get(CONF_MODEL)
                if known_model is None and (coordinator := getattr(entry, "runtime_data", None)):
                    known_model = coordinator.root.get("model")
                if known_model and model and model != known_model:
                    errors["base"] = "wrong_device"
                else:
                    unique_id = entry.unique_id
                    if unique_id is None or normalize_mac(unique_id) is None:
                        unique_id = host
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=unique_id,
                        data_updates=self._data(host, port, model or known_model),
                    )
        current = user_input or entry.data
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._form_schema(current.get(CONF_HOST), current.get(CONF_PORT, DEFAULT_PORT)),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DaikinOneLocalOptionsFlow()


class DaikinOneLocalOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema({
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): vol.All(int, vol.Range(min=5, max=300)),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
