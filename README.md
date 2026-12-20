# Daikin One Local

Home Assistant integration for Daikin One+ and One Touch thermostats using Daikin's official **Local API v1**. Control and status stay on your LAN, with no cloud account.

This is a maintained fork of [saxonthebeach908/ha-daikin-one-local](https://github.com/saxonthebeach908/ha-daikin-one-local). See [Changes from upstream](#changes-from-upstream).

## Requirements

- Home Assistant 2026.11 or newer. Tested on 2026.12.2.
- A Daikin One+ or One Touch thermostat. Tested on a One Touch with firmware 4.1.6.
- Local API enabled on the thermostat at **Settings > Wi-Fi > Local API**.
- A DHCP reservation for the thermostat is still a good idea. When it's discovered over zeroconf, the integration follows IP changes by MAC address.

## Installation (HACS)

1. In HACS, open the menu, choose **Custom repositories**, and add `https://github.com/saulgaray0131/ha-daikin-one-local` as type **Integration**.
2. Install **Daikin One Local** and restart Home Assistant.
3. Go to **Settings > Devices & services**. Accept the discovered thermostat, or choose **Add integration > Daikin One Local** and enter its IP address. The port is 80.

If you used the upstream repository before, remove it from HACS custom repositories and add this one. Existing config entries keep working.

To change the thermostat's address later, open the integration entry and choose **Reconfigure**.

## What you get

| Entity | Notes |
|---|---|
| Climate | Off, Heat, Cool and Auto (heat/cool range), depending on the modes the thermostat reports. Fan modes are Auto, On and Circulate. Emergency heat appears as a preset where it is supported. |
| Indoor temperature | The thermostat's reported space temperature, which includes the average of any remote sensors. |
| Indoor humidity | Created only when the thermostat reports humidity. |
| Equipment state | Cooling, overcool for dehumidification, heating, fan, idle, waiting, or auxiliary heat. Unknown codes show as unknown. |

Setpoints are sent in Celsius as the API requires. When the thermostat is set to Fahrenheit, values are rounded to whole degrees so that 77°F does not land as 76.9°F.

### Setpoint rules

1. Each setpoint is checked against the thermostat's own limits for that setpoint (`heatSetpointMin/Max`, `coolSetpointMin/Max`). Out of range values are rejected with a clear error instead of being sent.
2. In Fahrenheit the limits are whole degrees chosen so the value sent stays inside the device limit. A cool range of 12.8 to 32.2 °C becomes 55 to 90 °F, and a heat range of 10 to 29.4 °C becomes 50 to 85 °F.
3. In Auto, cool must stay at least `setpointDelta` above heat. When a change would close the gap, the other setpoint moves outward to keep it, like on the thermostat. If that would push it past its own limit, the change is rejected. The gap is checked on the °C values sent to the thermostat, so in Fahrenheit a 5 °F gap can need 6 °F after rounding (62/67 °F is sent as 62/68 °F).
4. The slider range follows the mode: heat limits in Heat, cool limits in Cool, and heat minimum to cool maximum in Auto.

## Limitations of the Local API

- The API has no access to schedules, dehumidification targets, individual remote sensors or dealer settings. Manage those on the thermostat or in the Daikin One Home app.
- The API has no authentication. Anyone on your network can control the thermostat. Keep it on a trusted network or VLAN.
- Polling only. The default interval is 30 seconds and can be changed in the integration's options. Up to two failed polls in a row keep the last known state before the entities go unavailable.

## API reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Model, brand, firmware, API version |
| GET | `/query/info` | Current state |
| POST | `/control` | `mode`, `fan`, `heatSetpoint`, `coolSetpoint` (°C), form-encoded. Returns 200 with an empty body on success. |
| POST | `/settings` | `tempUnits`, `setpointDelta`. Not used by this integration. |

Enums: mode 0 off, 1 heat, 2 cool, 3 auto, 4 emergency heat, 5 fan, 6 dry. Fan 0 auto, 1 on, 2 scheduled. State 1 cool, 2 overcool for dehumidification, 3 heat, 4 fan, 5 idle, 6 waiting to cool, 7 waiting to heat, 8 aux heat.

## Changes from upstream

Version 0.2.0 changes these things compared with upstream 0.1.2:

1. Setpoints are validated against their own heat or cool limits, and the Auto gap (`setpointDelta`) is kept by moving the other setpoint.
2. Choosing the "none" preset only leaves emergency heat. It no longer switches other modes to Heat.
3. A thermostat found by zeroconf is identified by MAC address. Adding the same thermostat by IP and by discovery no longer creates two entries, and older IP-based entries move to the MAC when it's discovered. A **Reconfigure** step changes the address.
4. Errors from the thermostat keep its response body. Up to two failed polls in a row are tolerated.
5. Reboot placeholder values (255) are ignored for setpoints and limits too, not only temperature and humidity.
6. The device shows the thermostat's name and its real manufacturer (DK shows as Daikin), with its MAC when known. Entity names, states and errors come from translations.
7. Uses the Home Assistant 2026.11 climate API directly and passes the config entry to the coordinator.
8. Adds GitHub Actions for hassfest, HACS validation, pytest and ruff.

Version 0.2.1 checks the Auto gap on the °C values the thermostat receives. Pairs like 62/67 °F that round to less than `setpointDelta` now push the other setpoint one more degree instead of being refused by the thermostat.

## Development

Tests use [pytest-homeassistant](https://pypi.org/project/pytest-homeassistant/), pinned to the Home Assistant release they target. It needs Python 3.14.2 or newer.

```
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/pytest
.venv/bin/ruff check .
```

## Credits

1. [saxonthebeach908/ha-daikin-one-local](https://github.com/saxonthebeach908/ha-daikin-one-local) (MIT), the integration this fork is based on.
2. [dcramps/daikin-local](https://github.com/dcramps/daikin-local) (MIT), whose hassfest and HACS validation workflow was adapted here.

Not affiliated with or endorsed by Daikin.
