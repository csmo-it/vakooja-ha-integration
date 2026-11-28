"""Shared fixtures: a fake Vakooja server on top of aioclient_mock."""

from __future__ import annotations

import base64
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
import json
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.vakooja.const import DOMAIN

URL = "https://vakooja.example.com"
EMAIL = "owner@example.com"
PASSWORD = "secret-password"
USER_ID = 7
JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8"}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/vakooja in every test."""


def make_token(expires_in: timedelta = timedelta(hours=12)) -> str:
    """A JWT-shaped token; only its exp is read by the client."""

    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    exp = int((datetime.now(UTC) + expires_in).timestamp())
    return f"{part({'alg': 'HS256'})}.{part({'id': USER_ID, 'exp': exp})}.sig"


def iso(moment: datetime) -> str:
    """Timestamp as the webapp serializes it."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def device_payload(
    device_id: int = 1,
    serial: str = "A1B2C3D4E5F6",
    name: str | None = "Anhänger",
    *,
    last_seen: datetime | None = None,
    last_location_at: datetime | None = None,
    status: str = "active",
    firmware: str | None = "1.0.14",
    summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """An entry of GET /api/devices."""
    now = datetime.now(UTC)
    last_seen = last_seen or now - timedelta(minutes=2)
    last_location_at = last_location_at or last_seen
    return {
        "id": device_id,
        "serial_number": serial,
        "user_id": USER_ID,
        "device_name": name,
        "status": status,
        "firmware_version": firmware,
        "last_seen": iso(last_seen),
        "created_at": iso(now - timedelta(days=30)),
        "activated_at": iso(now - timedelta(days=30)),
        "deactivated_at": None,
        "location_count": "42",
        "last_location_at": iso(last_location_at),
        "firmware_update_requested_at": None,
        "diagnostic_summary": summary
        or {
            "lte_status": "seen",
            "clock_status": "synced_or_seen",
            "gnss_status": "location_available",
            "operator_hint": "Standortdaten verfügbar",
        },
        "lorawan": {"pairing_code_set": False, "status": None, "dev_eui": None},
    }


def location_payload(
    device_id: int = 1,
    latitude: float = 52.520008,
    longitude: float = 13.404954,
    timestamp: datetime | None = None,
) -> dict[str, Any]:
    """A row of GET /api/locations."""
    return {
        "id": 1000 + device_id,
        "device_id": device_id,
        "latitude": latitude,
        "longitude": longitude,
        "altitude": None,
        "speed": None,
        "heading": None,
        "accuracy": 0,
        "street": "Alexanderplatz",
        "house_number": "1",
        "city": "Berlin",
        "postcode": "10178",
        "country": "Deutschland",
        "formatted_address": "Alexanderplatz 1, 10178 Berlin",
        "timestamp": iso(timestamp or datetime.now(UTC) - timedelta(minutes=2)),
        "serial_number": "A1B2C3D4E5F6",
        "device_name": "Anhänger",
        "firmware_version": "1.0.14",
    }


class FakeVakooja:
    """Registers the webapp's endpoints on aioclient_mock."""

    def __init__(self, aioclient_mock: AiohttpClientMocker) -> None:
        self.mock = aioclient_mock
        self.devices: list[dict[str, Any]] = [device_payload()]
        self.locations: dict[int, list[dict[str, Any]]] = {1: [location_payload()]}
        self.login_status = 200
        self.devices_status = 200

    def register(self) -> None:
        """(Re)register all endpoints with the current state."""
        self.mock.clear_requests()
        self.mock.post(f"{URL}/api/auth/login", side_effect=self._login)
        self.mock.get(f"{URL}/api/devices", side_effect=self._devices)
        self.mock.get(f"{URL}/api/locations", side_effect=self._locations)

    def calls(self, path: str) -> int:
        """How often an endpoint was requested."""
        return sum(1 for call in self.mock.mock_calls if call[1].path == path)

    async def _login(self, method: str, url: Any, data: Any) -> Any:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        if self.login_status != 200 or data.get("password") != PASSWORD:
            status = self.login_status if self.login_status != 200 else 401
            return AiohttpClientMockResponse(
                method,
                url,
                status=status,
                json={"error": "Invalid credentials"},
                headers=JSON_HEADERS,
            )
        return AiohttpClientMockResponse(
            method,
            url,
            json={
                "token": make_token(),
                "user": {"id": USER_ID, "email": EMAIL, "name": "Owner", "is_admin": False},
            },
            headers=JSON_HEADERS,
        )

    async def _devices(self, method: str, url: Any, data: Any) -> Any:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        if self.devices_status != 200:
            return AiohttpClientMockResponse(
                method,
                url,
                status=self.devices_status,
                json={"error": "Invalid or expired token"},
                headers=JSON_HEADERS,
            )
        return AiohttpClientMockResponse(
            method, url, json={"devices": self.devices}, headers=JSON_HEADERS
        )

    async def _locations(self, method: str, url: Any, data: Any) -> Any:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        device_id = int(url.query["device_id"])
        rows = self.locations.get(device_id, [])[: int(url.query.get("limit", 100))]
        return AiohttpClientMockResponse(method, url, json=rows, headers=JSON_HEADERS)


@pytest.fixture
def fake_vakooja(aioclient_mock: AiohttpClientMocker) -> Generator[FakeVakooja]:
    """A Vakooja server with one tracker."""
    fake = FakeVakooja(aioclient_mock)
    fake.register()
    yield fake


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A configured Vakooja account."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=EMAIL,
        unique_id=f"vakooja.example.com_{USER_ID}",
        data={
            "url": URL,
            "email": EMAIL,
            "password": PASSWORD,
            "verify_ssl": True,
        },
    )
