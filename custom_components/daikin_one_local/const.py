"""Constants for the Daikin One Local integration."""
from __future__ import annotations

DOMAIN = "daikin_one_local"
DEFAULT_PORT = 80
DEFAULT_SCAN_INTERVAL = 30  # seconds
CONF_SCAN_INTERVAL = "scan_interval"

# Enumerations from Daikin One Local API v1.0
MODE_OFF = 0
MODE_HEAT = 1
MODE_COOL = 2
MODE_AUTO = 3
MODE_EMERGENCY_HEAT = 4
MODE_FAN = 5
MODE_DRY = 6

FAN_AUTO = 0  # API calls this "off": fan runs only with equipment
FAN_ON = 1
FAN_SCHEDULED = 2  # circulate per thermostat schedule

STATE_NAMES = {
    1: "cool",
    2: "overcool_dehumidify",
    3: "heat",
    4: "fan",
    5: "idle",
    6: "waiting_to_cool",
    7: "waiting_to_heat",
    8: "aux_heat",
}

# Brand codes reported by GET / (brand) and the zeroconf TXT record.
BRANDS = {
    "DK": "Daikin",
    "AM": "Amana",
    "GO": "Goodman",
    "GM": "Goodman",
}

CONF_MODEL = "model"


def normalize_mac(value: str | None) -> str | None:
    """Return a MAC as 12 lowercase hex digits, or None if it is not one."""
    if not value:
        return None
    mac = "".join(ch for ch in value.lower() if ch not in ":-.")
    if len(mac) != 12 or any(ch not in "0123456789abcdef" for ch in mac):
        return None
    return mac


def mac_from_unique_id(unique_id: str | None) -> str | None:
    """Return the colon form of a MAC-based unique_id, or None for host-based ids."""
    mac = normalize_mac(unique_id) if unique_id and len(unique_id) == 12 else None
    return ":".join(mac[i : i + 2] for i in range(0, 12, 2)) if mac else None
