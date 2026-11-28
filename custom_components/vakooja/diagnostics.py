"""Diagnostics download, without credentials and positions."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import VakoojaConfigEntry

TO_REDACT = {
    CONF_EMAIL,
    CONF_PASSWORD,
    "token",
    "latitude",
    "longitude",
    "address",
    "formatted_address",
    "street",
    "house_number",
    "postcode",
    "city",
    "user_id",
    "pairing_code",
    "ingest_key_id",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VakoojaConfigEntry
) -> dict[str, Any]:
    """Entry settings and what the API returned for each tracker."""
    coordinator = entry.runtime_data
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "last_update_success": coordinator.last_update_success,
        "devices": [
            {
                "api": async_redact_data(device.raw, TO_REDACT),
                "location": async_redact_data(asdict(device.location), TO_REDACT)
                if device.location
                else None,
            }
            for device in coordinator.data.values()
        ],
    }
