"""Config, reauth, reconfigure and options flow."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.vakooja.config_flow import normalize_url
from custom_components.vakooja.const import DOMAIN

from .conftest import EMAIL, PASSWORD, URL, USER_ID, FakeVakooja

USER_INPUT = {
    "url": "vakooja.example.com/",
    "email": EMAIL,
    "password": PASSWORD,
    "verify_ssl": True,
}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("vakooja.example.com", "https://vakooja.example.com"),
        ("https://vakooja.example.com/", "https://vakooja.example.com"),
        ("http://10.0.0.5:3000", "http://10.0.0.5:3000"),
        ("https://example.com/vakooja/", "https://example.com/vakooja"),
        ("ftp://example.com", None),
        ("https://", None),
    ],
)
def test_normalize_url(raw: str, expected: str | None) -> None:
    """Addresses without scheme get https, trailing slashes go."""
    assert normalize_url(raw) == expected


async def test_user_flow(hass: HomeAssistant, fake_vakooja: FakeVakooja) -> None:
    """Valid credentials create an entry with the normalized address."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == EMAIL
    assert result["data"]["url"] == URL
    assert result["result"].unique_id == f"vakooja.example.com_{USER_ID}"


@pytest.mark.parametrize(
    ("status", "error_field", "error"),
    [(401, "base", "invalid_auth"), (429, "base", "rate_limited"), (404, "url", "not_vakooja")],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    fake_vakooja: FakeVakooja,
    status: int,
    error_field: str,
    error: str,
) -> None:
    """Login failures show a form error and the flow can recover."""
    fake_vakooja.login_status = status
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {error_field: error}

    fake_vakooja.login_status = 200
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_html_page(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A web page instead of the API (wrong address) is not_vakooja."""
    aioclient_mock.post(
        f"{URL}/api/auth/login", text="<html></html>", headers={"Content-Type": "text/html"}
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"url": "not_vakooja"}


async def test_user_flow_cannot_connect(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Network errors are cannot_connect."""
    aioclient_mock.post(f"{URL}/api/auth/login", exc=TimeoutError())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_invalid_url(hass: HomeAssistant) -> None:
    """A malformed address is rejected before any request."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, "url": "ftp://x"}
    )
    assert result["errors"] == {"url": "invalid_url"}


async def test_user_flow_already_configured(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """The same account on the same server is set up only once."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """A new password is stored after a successful login."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data["password"] == PASSWORD


async def test_reconfigure_flow(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A new server address for the same account is stored."""
    config_entry.add_to_hass(hass)
    new_url = "https://tracker.example.org"
    fake = FakeVakooja(aioclient_mock)
    fake.register()
    aioclient_mock.post(f"{new_url}/api/auth/login", side_effect=fake._login)
    aioclient_mock.get(f"{new_url}/api/devices", side_effect=fake._devices)
    aioclient_mock.get(f"{new_url}/api/locations", side_effect=fake._locations)

    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": new_url, "verify_ssl": False}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data["url"] == new_url
    assert config_entry.data["verify_ssl"] is False
    assert config_entry.unique_id == f"tracker.example.org_{USER_ID}"


async def test_options_flow(
    hass: HomeAssistant, fake_vakooja: FakeVakooja, config_entry: MockConfigEntry
) -> None:
    """Polling interval and online threshold are stored as integers."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"scan_interval": 120.0, "online_threshold": 30.0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {"scan_interval": 120, "online_threshold": 30}
    await hass.async_block_till_done()
    assert config_entry.runtime_data.update_interval.total_seconds() == 120
