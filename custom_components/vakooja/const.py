"""Constants for the Vakooja integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "vakooja"
MANUFACTURER: Final = "Vakooja"

CONF_ONLINE_THRESHOLD: Final = "online_threshold"

# Options: how often Home Assistant asks the Vakooja API (seconds) and how
# long after its last signal a tracker still counts as online (minutes).
DEFAULT_SCAN_INTERVAL: Final = 60
MIN_SCAN_INTERVAL: Final = 30
MAX_SCAN_INTERVAL: Final = 3600

# The LTE tracker sends every 5 min by default, the LoRaWAN Lite tracker every
# 15 min; both can be set to up to 24 h.
DEFAULT_ONLINE_THRESHOLD: Final = 60
MIN_ONLINE_THRESHOLD: Final = 5
MAX_ONLINE_THRESHOLD: Final = 1440

# Renew the login this long before the token expires (the server default is
# 12 h), so a poll never runs into an expired token.
TOKEN_REFRESH_MARGIN: Final = timedelta(minutes=5)

REQUEST_TIMEOUT: Final = 20

# Device statuses the webapp knows (devices.status).
DEVICE_STATUSES: Final = [
    "active",
    "deactivated",
    "orphan",
    "warning",
    "stale",
    "no_signal",
    "unknown",
]

# diagnostic_summary.gnss_status from the webapp.
GNSS_STATUSES: Final = [
    "location_available",
    "gps_unavailable",
    "no_fix",
    "no_clock",
    "unknown",
]

# diagnostic_summary.via: how the last life sign arrived.
CONNECTION_TYPES: Final = ["lte", "wifi", "lorawan"]
