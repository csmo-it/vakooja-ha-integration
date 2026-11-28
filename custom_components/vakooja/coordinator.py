"""Polls the Vakooja API for all trackers of the account."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    VakoojaApiClient,
    VakoojaAuthError,
    VakoojaDevice,
    VakoojaError,
    VakoojaRateLimitError,
)
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

type VakoojaConfigEntry = ConfigEntry[VakoojaCoordinator]


class VakoojaCoordinator(DataUpdateCoordinator[dict[int, VakoojaDevice]]):
    """Keeps all trackers of one account, keyed by their device id.

    Each poll costs one request for the device list. A tracker's newest
    position is only fetched when its last_location_at changed, so a quiet
    fleet stays far below the API's rate limit (300 requests per 15 min).
    """

    config_entry: VakoojaConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: VakoojaConfigEntry,
        client: VakoojaApiClient,
    ) -> None:
        """Set up polling with the interval from the options."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = client

    async def _async_update_data(self) -> dict[int, VakoojaDevice]:
        try:
            return await self._async_fetch()
        except VakoojaAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except VakoojaRateLimitError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                retry_after=err.retry_after,
            ) from err
        except VakoojaError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _async_fetch(self) -> dict[int, VakoojaDevice]:
        previous = self.data or {}
        devices: dict[int, VakoojaDevice] = {}

        for raw in await self.client.async_get_devices():
            device_id = int(raw["id"])
            known = previous.get(device_id)
            fresh = VakoojaDevice.from_api(raw, None)

            location = known.location if known else None
            if fresh.last_location_at is None:
                location = None
            elif (
                known is None
                or known.location is None
                or known.last_location_at != fresh.last_location_at
            ):
                location = await self.client.async_get_latest_location(device_id)

            devices[device_id] = VakoojaDevice.from_api(raw, location)

        self._async_update_device_registry(previous, devices)
        return devices

    def _async_update_device_registry(
        self,
        previous: dict[int, VakoojaDevice],
        devices: dict[int, VakoojaDevice],
    ) -> None:
        """Carry renames and firmware updates over to the device registry."""
        if not previous:
            return
        registry = dr.async_get(self.hass)
        for device_id, device in devices.items():
            known = previous.get(device_id)
            if known is None or (
                known.firmware_version == device.firmware_version and known.name == device.name
            ):
                continue
            entry = registry.async_get_device(identifiers={(DOMAIN, device.serial_number)})
            if entry is None:
                continue
            registry.async_update_device(
                entry.id,
                sw_version=device.firmware_version,
                name=device.name,
            )
