"""Client for the Vakooja webapp API.

Kept free of Home Assistant imports: it only needs an aiohttp session.

API used (see csmo-it/vakooja-webapp, routes/*.js):
- POST /api/auth/login            {email, password} -> {token, user}
- GET  /api/devices               -> {devices: [...]}
- GET  /api/locations?device_id=&limit=1 -> [location, ...] newest first

The login token is a JWT that expires (12 h by default). The client logs in
again shortly before it expires and once more when the server rejects it.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
import logging
from typing import Any

import aiohttp

from .const import REQUEST_TIMEOUT, TOKEN_REFRESH_MARGIN

_LOGGER = logging.getLogger(__name__)


class VakoojaError(Exception):
    """Base error of the Vakooja client."""


class VakoojaConnectionError(VakoojaError):
    """The server could not be reached or did not answer in time."""


class VakoojaAuthError(VakoojaError):
    """Email or password were rejected."""


class VakoojaRateLimitError(VakoojaError):
    """The server's rate limit was hit."""

    def __init__(self, retry_after: int | None = None) -> None:
        """Keep the server's Retry-After, if it sent one."""
        super().__init__(
            "Rate limit of the Vakooja API exceeded"
            + (f", retry after {retry_after} s" if retry_after else "")
        )
        self.retry_after = retry_after


class VakoojaApiError(VakoojaError):
    """The server answered with an unexpected status or body."""

    def __init__(self, status: int, message: str) -> None:
        """Keep the HTTP status for callers that tell cases apart."""
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class VakoojaNotFoundError(VakoojaApiError):
    """No Vakooja API at this address (404 or not JSON)."""


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO timestamp from the API; naive values are UTC."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_or_none(value: Any) -> int | None:
    number = _float_or_none(value)
    return None if number is None else int(number)


def token_expiry(token: str) -> datetime | None:
    """Read the expiry of a JWT without checking its signature."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return datetime.fromtimestamp(int(claims["exp"]), UTC)
    except (IndexError, KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class VakoojaUser:
    """The account the integration is logged in with."""

    id: int
    email: str
    name: str | None


@dataclass(frozen=True, slots=True)
class VakoojaLocation:
    """A stored position of a tracker."""

    latitude: float
    longitude: float
    timestamp: datetime | None
    altitude: float | None = None
    speed: float | None = None
    heading: float | None = None
    accuracy: float | None = None
    address: str | None = None
    street: str | None = None
    house_number: str | None = None
    postcode: str | None = None
    city: str | None = None
    country: str | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> VakoojaLocation | None:
        """Build from a row of GET /api/locations; None without coordinates."""
        latitude = _float_or_none(data.get("latitude"))
        longitude = _float_or_none(data.get("longitude"))
        if latitude is None or longitude is None:
            return None
        return cls(
            latitude=latitude,
            longitude=longitude,
            timestamp=parse_timestamp(data.get("timestamp")),
            altitude=_float_or_none(data.get("altitude")),
            speed=_float_or_none(data.get("speed")),
            heading=_float_or_none(data.get("heading")),
            accuracy=_float_or_none(data.get("accuracy")),
            address=data.get("formatted_address") or None,
            street=data.get("street") or None,
            house_number=data.get("house_number") or None,
            postcode=data.get("postcode") or None,
            city=data.get("city") or None,
            country=data.get("country") or None,
        )


@dataclass(frozen=True, slots=True)
class VakoojaDevice:
    """A tracker of the account, with its newest position."""

    id: int
    serial_number: str
    device_name: str | None
    status: str
    firmware_version: str | None
    last_seen: datetime | None
    last_location_at: datetime | None
    activated_at: datetime | None
    location_count: int
    gnss_status: str
    operator_hint: str | None
    no_fix_since: datetime | None
    lte_rsrp: int | None
    connection: str | None
    backlog_count: int | None
    lorawan_dev_eui: str | None
    firmware_update_requested: bool
    location: VakoojaLocation | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def name(self) -> str:
        """Name the owner gave the tracker, else its serial number."""
        return self.device_name or self.serial_number

    @property
    def is_lite(self) -> bool:
        """LoRaWAN Lite tracker (firmware lite-x.y.z or a DevEUI)."""
        return bool(self.lorawan_dev_eui) or (self.firmware_version or "").startswith("lite-")

    @classmethod
    def from_api(cls, data: dict[str, Any], location: VakoojaLocation | None) -> VakoojaDevice:
        """Build from an entry of GET /api/devices."""
        summary = data.get("diagnostic_summary") or {}
        lorawan = data.get("lorawan") or {}
        return cls(
            id=int(data["id"]),
            serial_number=str(data.get("serial_number") or data["id"]),
            device_name=(data.get("device_name") or "").strip() or None,
            status=str(data.get("status") or "unknown").lower(),
            firmware_version=data.get("firmware_version") or None,
            last_seen=parse_timestamp(data.get("last_seen")),
            last_location_at=parse_timestamp(data.get("last_location_at")),
            activated_at=parse_timestamp(data.get("activated_at")),
            location_count=_int_or_none(data.get("location_count")) or 0,
            gnss_status=str(summary.get("gnss_status") or "unknown"),
            operator_hint=summary.get("operator_hint") or None,
            no_fix_since=parse_timestamp(summary.get("no_fix_since")),
            lte_rsrp=_int_or_none(summary.get("lte_rsrp")),
            connection=summary.get("via") or None,
            backlog_count=_int_or_none(summary.get("backlog_count")),
            lorawan_dev_eui=lorawan.get("dev_eui") or None,
            firmware_update_requested=bool(data.get("firmware_update_requested_at")),
            location=location,
            raw=data,
        )


class VakoojaApiClient:
    """Talks to one Vakooja server as one user."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        email: str,
        password: str,
    ) -> None:
        """Set up the client; nothing is sent until the first call."""
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._token: str | None = None
        self._token_expires: datetime | None = None
        self._login_lock = asyncio.Lock()
        self.user: VakoojaUser | None = None

    @property
    def base_url(self) -> str:
        """The server address without trailing slash."""
        return self._base_url

    async def async_login(self) -> VakoojaUser:
        """Log in and keep the token; raises VakoojaAuthError on bad credentials."""
        body = await self._request(
            "POST",
            "/api/auth/login",
            json_body={"email": self._email, "password": self._password},
            authenticated=False,
        )
        token = body.get("token") if isinstance(body, dict) else None
        user = body.get("user") if isinstance(body, dict) else None
        if not token or not isinstance(user, dict) or "id" not in user:
            raise VakoojaApiError(200, "Login answer without token or user")

        self._token = token
        self._token_expires = token_expiry(token)
        self.user = VakoojaUser(
            id=int(user["id"]),
            email=str(user.get("email") or self._email),
            name=user.get("name") or None,
        )
        return self.user

    async def async_get_devices(self) -> list[dict[str, Any]]:
        """All trackers of the account, as the webapp returns them."""
        body = await self._request("GET", "/api/devices")
        devices = body.get("devices") if isinstance(body, dict) else None
        if not isinstance(devices, list):
            raise VakoojaApiError(200, "Device list without 'devices'")
        return [device for device in devices if isinstance(device, dict) and "id" in device]

    async def async_get_latest_location(self, device_id: int) -> VakoojaLocation | None:
        """The newest stored position of one tracker, None if it has none."""
        body = await self._request(
            "GET", "/api/locations", params={"device_id": device_id, "limit": 1}
        )
        if not isinstance(body, list):
            raise VakoojaApiError(200, "Location list is not a list")
        for row in body:
            if isinstance(row, dict):
                location = VakoojaLocation.from_api(row)
                if location is not None:
                    return location
        return None

    async def _async_ensure_token(self) -> None:
        async with self._login_lock:
            if self._token and (
                self._token_expires is None
                or datetime.now(UTC) < self._token_expires - TOKEN_REFRESH_MARGIN
            ):
                return
            _LOGGER.debug("Logging in to %s", self._base_url)
            await self.async_login()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        authenticated: bool = True,
        retry_auth: bool = True,
    ) -> Any:
        headers = {"Accept": "application/json"}
        if authenticated:
            await self._async_ensure_token()
            headers["Authorization"] = f"Bearer {self._token}"

        url = f"{self._base_url}{path}"
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                response = await self._session.request(
                    method, url, params=params, json=json_body, headers=headers
                )
                status = response.status
                retry_after = response.headers.get("Retry-After")
                is_json = "json" in (response.content_type or "")
                payload: Any = None
                if is_json:
                    try:
                        payload = await response.json()
                    except (aiohttp.ContentTypeError, ValueError):
                        is_json = False
                else:
                    await response.read()
        except TimeoutError as err:
            raise VakoojaConnectionError(f"Timeout talking to {url}") from err
        except aiohttp.ClientError as err:
            raise VakoojaConnectionError(f"Cannot reach {url}: {err}") from err

        # A token the server no longer accepts (expired, new JWT secret):
        # log in again once and repeat the request.
        if authenticated and status in (401, 403) and retry_auth:
            _LOGGER.debug("Token rejected with %s, logging in again", status)
            self._token = None
            return await self._request(
                method,
                path,
                params=params,
                json_body=json_body,
                authenticated=True,
                retry_auth=False,
            )

        error = payload.get("error") if isinstance(payload, dict) else None
        if status == 429:
            raise VakoojaRateLimitError(_int_or_none(retry_after))
        if status in (401, 403):
            raise VakoojaAuthError(error or "Invalid credentials")
        if status == 404 or (status < 400 and not is_json):
            raise VakoojaNotFoundError(status, f"No Vakooja API at {url}")
        if status >= 400:
            raise VakoojaApiError(status, error or "Request failed")
        return payload
