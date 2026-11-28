"""Setup, entities and polling against the fake Vakooja server."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_HOME, STATE_NOT_HOME, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.vakooja.api import token_expiry
from custom_components.vakooja.const import DOMAIN

from .conftest import (
    EMAIL,
    PASSWORD,
    FakeVakooja,
    device_payload,
    location_payload,
    make_token,
)

TRACKER = "device_tracker.anhanger"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def test_token_expiry() -> None:
    """The exp claim of the JWT is read; garbage gives None."""
    expiry = token_expiry(make_token(timedelta(hours=1)))
    assert expiry is not None
    assert timedelta(minutes=59) < expiry - datetime.now(UTC) <= timedelta(hours=1)
    assert token_expiry("not-a-jwt") is None


async def test_setup_creates_entities(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """One device with tracker, sensors and binary sensors."""
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "A1B2C3D4E5F6")})
    assert device is not None
    assert device.name == "Anhänger"
    assert device.model == "GPS Tracker"
    assert device.sw_version == "1.0.14"
    assert device.serial_number == "A1B2C3D4E5F6"

    tracker = hass.states.get(TRACKER)
    assert tracker is not None
    assert tracker.attributes["latitude"] == pytest.approx(52.520008)
    assert tracker.attributes["longitude"] == pytest.approx(13.404954)
    assert tracker.attributes["source_type"] == "gps"
    assert tracker.attributes["gps_accuracy"] == 0
    assert tracker.attributes["address"] == "Alexanderplatz 1, 10178 Berlin"

    assert hass.states.get("sensor.anhanger_status").state == "active"
    assert hass.states.get("sensor.anhanger_address").state == "Alexanderplatz 1, 10178 Berlin"
    assert hass.states.get("sensor.anhanger_gps_status").state == "location_available"
    assert hass.states.get("sensor.anhanger_last_signal").state not in (None, "unknown")
    assert hass.states.get("binary_sensor.anhanger_online").state == STATE_ON
    assert hass.states.get("binary_sensor.anhanger_gps_fix").state == STATE_ON

    # Diagnostic extras are registered but disabled.
    entry = er.async_get(hass).async_get("sensor.anhanger_lte_signal_strength")
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_tracker_uses_zones(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The tracker is home inside the home zone, not_home elsewhere."""
    hass.config.latitude = 52.520008
    hass.config.longitude = 13.404954
    assert await async_setup_component(hass, "zone", {})
    await _setup(hass, config_entry)
    assert hass.states.get(TRACKER).state == STATE_HOME

    moved_at = datetime.now(UTC)
    fake_vakooja.devices = [device_payload(last_seen=moved_at, last_location_at=moved_at)]
    fake_vakooja.locations = {
        1: [location_payload(latitude=48.137154, longitude=11.576124, timestamp=moved_at)]
    }
    await _poll(hass, freezer)
    assert hass.states.get(TRACKER).state == STATE_NOT_HOME


async def test_location_only_fetched_when_changed(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A poll without a new position costs one request."""
    await _setup(hass, config_entry)
    assert fake_vakooja.calls("/api/locations") == 1

    await _poll(hass, freezer)
    assert fake_vakooja.calls("/api/devices") == 2
    assert fake_vakooja.calls("/api/locations") == 1

    moved_at = datetime.now(UTC)
    fake_vakooja.devices = [device_payload(last_seen=moved_at, last_location_at=moved_at)]
    fake_vakooja.locations = {
        1: [location_payload(latitude=48.137154, longitude=11.576124, timestamp=moved_at)]
    }
    await _poll(hass, freezer)
    assert fake_vakooja.calls("/api/locations") == 2
    assert hass.states.get(TRACKER).attributes["latitude"] == pytest.approx(48.137154)


async def test_offline_and_no_fix(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """Old last signal is offline; a life sign without fix turns GPS fix off."""
    now = datetime.now(UTC)
    fake_vakooja.devices = [
        device_payload(
            last_seen=now - timedelta(hours=3),
            last_location_at=now - timedelta(hours=5),
            summary={
                "lte_status": "seen",
                "clock_status": "synced_or_seen",
                "gnss_status": "no_fix",
                "operator_hint": "Gerät meldet sich, findet aber keinen GPS-Fix",
                "no_fix_since": (now - timedelta(hours=4)).isoformat(),
                "lte_rsrp": -98,
                "via": "lte",
                "backlog_count": 12,
            },
        )
    ]
    await _setup(hass, config_entry)

    assert hass.states.get("binary_sensor.anhanger_online").state == STATE_OFF
    assert hass.states.get("binary_sensor.anhanger_gps_fix").state == STATE_OFF
    assert hass.states.get("sensor.anhanger_gps_status").state == "no_fix"


async def test_new_device_added_later(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A tracker added to the account later gets its entities at the next poll."""
    await _setup(hass, config_entry)
    assert hass.states.get("device_tracker.boot") is None

    fake_vakooja.devices.append(device_payload(2, "F85B1BA2FC88", "Boot", firmware="lite-0.2.0"))
    fake_vakooja.locations[2] = [location_payload(2, 54.3233, 10.1228)]
    await _poll(hass, freezer)

    assert hass.states.get("device_tracker.boot").attributes["latitude"] == pytest.approx(54.3233)
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "F85B1BA2FC88")})
    assert device.model == "GPS Tracker Lite"


async def test_removed_device_unavailable(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A tracker gone from the account becomes unavailable."""
    await _setup(hass, config_entry)
    fake_vakooja.devices = []
    await _poll(hass, freezer)
    assert hass.states.get(TRACKER).state == STATE_UNAVAILABLE


async def test_expired_token_logs_in_again(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A rejected token leads to one new login, the poll still succeeds."""
    await _setup(hass, config_entry)
    assert fake_vakooja.calls("/api/auth/login") == 1

    calls = {"n": 0}
    original = fake_vakooja._devices

    async def reject_once(method, url, data):
        calls["n"] += 1
        if calls["n"] == 1:
            fake_vakooja.devices_status = 403
            try:
                return await original(method, url, data)
            finally:
                fake_vakooja.devices_status = 200
        return await original(method, url, data)

    fake_vakooja.mock.clear_requests()
    fake_vakooja.mock.post(
        "https://vakooja.example.com/api/auth/login", side_effect=fake_vakooja._login
    )
    fake_vakooja.mock.get("https://vakooja.example.com/api/devices", side_effect=reject_once)
    fake_vakooja.mock.get(
        "https://vakooja.example.com/api/locations", side_effect=fake_vakooja._locations
    )

    await _poll(hass, freezer)
    assert fake_vakooja.calls("/api/auth/login") == 1
    assert fake_vakooja.calls("/api/devices") == 2
    assert hass.states.get(TRACKER).state != STATE_UNAVAILABLE


async def test_changed_password_starts_reauth(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """When the new login fails, Home Assistant asks for the password."""
    await _setup(hass, config_entry)
    fake_vakooja.devices_status = 403
    fake_vakooja.login_status = 401
    await _poll(hass, freezer)

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["context"]["source"] == SOURCE_REAUTH


async def test_setup_retries_when_unreachable(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """Server errors at startup retry later instead of failing."""
    fake_vakooja.login_status = 502
    await _setup_without_assert(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_auth_failed(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """Wrong stored password at startup asks for reauth."""
    fake_vakooja.login_status = 401
    await _setup_without_assert(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert any(
        flow["context"]["source"] == SOURCE_REAUTH
        for flow in hass.config_entries.flow.async_progress()
    )


async def _setup_without_assert(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_unload(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """The entry unloads cleanly."""
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics_redacted(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fake_vakooja: FakeVakooja,
    config_entry: MockConfigEntry,
) -> None:
    """Diagnostics contain neither credentials nor coordinates."""
    await _setup(hass, config_entry)
    assert await async_setup_component(hass, "diagnostics", {})
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, config_entry)
    text = str(diagnostics)
    assert PASSWORD not in text
    assert EMAIL not in text
    assert "52.52" not in text
    assert "Alexanderplatz" not in text
    assert diagnostics["devices"][0]["api"]["serial_number"] == "A1B2C3D4E5F6"
