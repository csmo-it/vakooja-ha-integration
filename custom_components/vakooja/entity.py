"""Base entity for Vakooja trackers."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import VakoojaDevice
from .const import DOMAIN, MANUFACTURER
from .coordinator import VakoojaConfigEntry, VakoojaCoordinator


class VakoojaEntity(CoordinatorEntity[VakoojaCoordinator]):
    """An entity that belongs to one tracker."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: VakoojaCoordinator, device_id: int, key: str) -> None:
        """Tie the entity to the tracker with this device id."""
        super().__init__(coordinator)
        self._device_id = device_id
        device = coordinator.data[device_id]
        self._attr_unique_id = f"{device.serial_number}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.serial_number)},
            name=device.name,
            manufacturer=MANUFACTURER,
            model="GPS Tracker Lite" if device.is_lite else "GPS Tracker",
            serial_number=device.serial_number,
            sw_version=device.firmware_version,
            configuration_url=coordinator.client.base_url,
        )

    @property
    def device(self) -> VakoojaDevice:
        """The tracker's current data."""
        return self.coordinator.data[self._device_id]

    @property
    def available(self) -> bool:
        """Unavailable when the tracker is no longer in the account."""
        return super().available and self._device_id in self.coordinator.data


def async_add_new_devices(
    coordinator: VakoojaCoordinator,
    entry: VakoojaConfigEntry,
    create: Callable[[int], list[Entity]],
    add_entities: Callable[[list[Entity]], None],
) -> None:
    """Add entities now and for every tracker that shows up later."""
    known: set[int] = set()

    @callback
    def _check() -> None:
        new_ids = set(coordinator.data) - known
        if not new_ids:
            return
        known.update(new_ids)
        add_entities([entity for device_id in sorted(new_ids) for entity in create(device_id)])

    _check()
    entry.async_on_unload(coordinator.async_add_listener(_check))
