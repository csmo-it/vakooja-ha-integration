"""Online and GPS state of Vakooja trackers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import VakoojaDevice
from .const import CONF_ONLINE_THRESHOLD, DEFAULT_ONLINE_THRESHOLD
from .coordinator import VakoojaConfigEntry, VakoojaCoordinator
from .entity import VakoojaEntity, async_add_new_devices

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class VakoojaBinarySensorDescription(BinarySensorEntityDescription):
    """How a binary sensor reads its state; gets the online threshold."""

    value_fn: Callable[[VakoojaDevice, timedelta], bool | None]


def _is_online(device: VakoojaDevice, threshold: timedelta) -> bool:
    """A signal (position or life sign) within the threshold."""
    if device.status == "deactivated" or device.last_seen is None:
        return False
    return dt_util.utcnow() - device.last_seen <= threshold


def _has_fix(device: VakoojaDevice, threshold: timedelta) -> bool | None:
    """The tracker's latest contact came with a position."""
    if device.gnss_status == "location_available":
        return True
    if device.gnss_status in ("no_fix", "no_clock", "gps_unavailable"):
        return False
    return None


BINARY_SENSORS: tuple[VakoojaBinarySensorDescription, ...] = (
    VakoojaBinarySensorDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=_is_online,
    ),
    VakoojaBinarySensorDescription(
        key="gps_fix",
        translation_key="gps_fix",
        value_fn=_has_fix,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VakoojaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors of every tracker."""
    coordinator = entry.runtime_data
    async_add_new_devices(
        coordinator,
        entry,
        lambda device_id: [
            VakoojaBinarySensor(coordinator, device_id, description)
            for description in BINARY_SENSORS
        ],
        async_add_entities,
    )


class VakoojaBinarySensor(VakoojaEntity, BinarySensorEntity):
    """An on/off state of a tracker."""

    entity_description: VakoojaBinarySensorDescription

    def __init__(
        self,
        coordinator: VakoojaCoordinator,
        device_id: int,
        description: VakoojaBinarySensorDescription,
    ) -> None:
        """Set up the binary sensor for one tracker."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Current state; re-evaluated at every poll."""
        threshold = timedelta(
            minutes=self.coordinator.config_entry.options.get(
                CONF_ONLINE_THRESHOLD, DEFAULT_ONLINE_THRESHOLD
            )
        )
        return self.entity_description.value_fn(self.device, threshold)
