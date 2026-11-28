"""Position of each Vakooja tracker as a GPS device tracker.

Home Assistant derives the state (home, not_home, zone name) from the zones,
so trackers can be used in zone automations, on the map and for persons.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import VakoojaConfigEntry, VakoojaCoordinator
from .entity import VakoojaEntity, async_add_new_devices

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VakoojaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a device tracker per tracker."""
    coordinator = entry.runtime_data
    async_add_new_devices(
        coordinator,
        entry,
        lambda device_id: [VakoojaTracker(coordinator, device_id)],
        async_add_entities,
    )


class VakoojaTracker(VakoojaEntity, TrackerEntity):
    """The newest stored position of a tracker."""

    _attr_name = None
    _attr_translation_key = "tracker"

    def __init__(self, coordinator: VakoojaCoordinator, device_id: int) -> None:
        """Set up the tracker entity."""
        super().__init__(coordinator, device_id, "tracker")

    @property
    def source_type(self) -> SourceType:
        """Positions come from the tracker's GNSS."""
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        """Latitude of the newest position."""
        location = self.device.location
        return location.latitude if location else None

    @property
    def longitude(self) -> float | None:
        """Longitude of the newest position."""
        location = self.device.location
        return location.longitude if location else None

    @property
    def location_accuracy(self) -> float:
        """Accuracy in meters; the firmware sends 0 when it has none."""
        location = self.device.location
        if location and location.accuracy and location.accuracy > 0:
            return location.accuracy
        return 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Address and fix details of the newest position."""
        device = self.device
        location = device.location
        attributes: dict[str, Any] = {"serial_number": device.serial_number}
        if location is None:
            return attributes
        attributes["last_location_at"] = (
            location.timestamp.isoformat() if location.timestamp else None
        )
        for key in (
            "address",
            "street",
            "house_number",
            "postcode",
            "city",
            "country",
            "altitude",
            "speed",
            "heading",
        ):
            value = getattr(location, key)
            if value is not None:
                attributes[key] = value
        return attributes
