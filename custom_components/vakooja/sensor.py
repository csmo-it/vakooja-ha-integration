"""Status sensors of Vakooja trackers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import VakoojaDevice
from .const import CONNECTION_TYPES, DEVICE_STATUSES, GNSS_STATUSES
from .coordinator import VakoojaConfigEntry, VakoojaCoordinator
from .entity import VakoojaEntity, async_add_new_devices

PARALLEL_UPDATES = 0


def _enum(value: str | None, options: list[str]) -> str | None:
    if value is None:
        return None
    return value if value in options else "unknown" if "unknown" in options else None


@dataclass(frozen=True, kw_only=True)
class VakoojaSensorDescription(SensorEntityDescription):
    """How a sensor reads its value from the tracker."""

    value_fn: Callable[[VakoojaDevice], str | int | float | datetime | None]


SENSORS: tuple[VakoojaSensorDescription, ...] = (
    VakoojaSensorDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=DEVICE_STATUSES,
        value_fn=lambda device: _enum(device.status, DEVICE_STATUSES),
    ),
    VakoojaSensorDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda device: device.last_seen,
    ),
    VakoojaSensorDescription(
        key="last_location",
        translation_key="last_location",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda device: device.last_location_at,
    ),
    VakoojaSensorDescription(
        key="address",
        translation_key="address",
        value_fn=lambda device: (
            device.location.address[:255] if device.location and device.location.address else None
        ),
    ),
    VakoojaSensorDescription(
        key="gnss_status",
        translation_key="gnss_status",
        device_class=SensorDeviceClass.ENUM,
        options=GNSS_STATUSES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: _enum(device.gnss_status, GNSS_STATUSES),
    ),
    VakoojaSensorDescription(
        key="no_fix_since",
        translation_key="no_fix_since",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.no_fix_since,
    ),
    VakoojaSensorDescription(
        key="firmware_version",
        translation_key="firmware_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.firmware_version,
    ),
    # The webapp only reports these with a life sign without GPS fix
    # (firmware 1.0.13+), so they are off by default.
    VakoojaSensorDescription(
        key="signal_strength",
        translation_key="signal_strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.lte_rsrp,
    ),
    VakoojaSensorDescription(
        key="connection",
        translation_key="connection",
        device_class=SensorDeviceClass.ENUM,
        options=CONNECTION_TYPES,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: _enum(device.connection, CONNECTION_TYPES),
    ),
    VakoojaSensorDescription(
        key="backlog",
        translation_key="backlog",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.backlog_count,
    ),
    VakoojaSensorDescription(
        key="location_count",
        translation_key="location_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.location_count,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VakoojaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of every tracker."""
    coordinator = entry.runtime_data
    async_add_new_devices(
        coordinator,
        entry,
        lambda device_id: [
            VakoojaSensor(coordinator, device_id, description) for description in SENSORS
        ],
        async_add_entities,
    )


class VakoojaSensor(VakoojaEntity, SensorEntity):
    """A status value of a tracker."""

    entity_description: VakoojaSensorDescription

    def __init__(
        self,
        coordinator: VakoojaCoordinator,
        device_id: int,
        description: VakoojaSensorDescription,
    ) -> None:
        """Set up the sensor for one tracker."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Current value."""
        return self.entity_description.value_fn(self.device)
