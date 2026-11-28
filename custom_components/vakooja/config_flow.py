"""Config flow: server address, email and password of the Vakooja account."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any
from urllib.parse import urlsplit

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_URL,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    VakoojaApiClient,
    VakoojaAuthError,
    VakoojaConnectionError,
    VakoojaError,
    VakoojaNotFoundError,
    VakoojaRateLimitError,
    VakoojaUser,
)
from .const import (
    CONF_ONLINE_THRESHOLD,
    DEFAULT_ONLINE_THRESHOLD,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_ONLINE_THRESHOLD,
    MAX_SCAN_INTERVAL,
    MIN_ONLINE_THRESHOLD,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def normalize_url(url: str) -> str | None:
    """Scheme and host (and path) without trailing slash; None if invalid."""
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")


def _unique_id(url: str, user: VakoojaUser) -> str:
    """One entry per account on a server; user ids repeat across servers."""
    return f"{urlsplit(url).netloc.lower()}_{user.id}"


class VakoojaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a Vakooja account."""

    VERSION = 1

    async def _async_validate(
        self, url: str, email: str, password: str, verify_ssl: bool
    ) -> tuple[VakoojaUser | None, dict[str, str]]:
        """Log in once; return the user or form errors."""
        client = VakoojaApiClient(
            async_get_clientsession(self.hass, verify_ssl=verify_ssl), url, email, password
        )
        try:
            user = await client.async_login()
        except VakoojaAuthError:
            return None, {"base": "invalid_auth"}
        except VakoojaRateLimitError:
            return None, {"base": "rate_limited"}
        except VakoojaNotFoundError:
            return None, {CONF_URL: "not_vakooja"}
        except VakoojaConnectionError:
            return None, {"base": "cannot_connect"}
        except VakoojaError:
            _LOGGER.exception("Unexpected answer from %s", url)
            return None, {"base": "unknown"}
        return user, {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for server, email and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            if url is None:
                errors[CONF_URL] = "invalid_url"
            else:
                user, errors = await self._async_validate(
                    url,
                    user_input[CONF_EMAIL],
                    user_input[CONF_PASSWORD],
                    user_input[CONF_VERIFY_SSL],
                )
                if user is not None:
                    await self.async_set_unique_id(_unique_id(url, user))
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=user.email,
                        data={**user_input, CONF_URL: url},
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_URL): TextSelector(
                            TextSelectorConfig(type=TextSelectorType.URL)
                        ),
                        vol.Required(CONF_EMAIL): TextSelector(
                            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
                        ),
                        vol.Required(CONF_PASSWORD): TextSelector(
                            TextSelectorConfig(
                                type=TextSelectorType.PASSWORD,
                                autocomplete="current-password",
                            )
                        ),
                        vol.Required(CONF_VERIFY_SSL, default=True): bool,
                    }
                ),
                user_input,
            ),
            # hassfest forbids URLs inside translation strings.
            description_placeholders={"example_url": "https://vakooja.example.com"},
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The stored password stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user, errors = await self._async_validate(
                entry.data[CONF_URL],
                entry.data[CONF_EMAIL],
                user_input[CONF_PASSWORD],
                entry.data.get(CONF_VERIFY_SSL, True),
            )
            if user is not None:
                await self.async_set_unique_id(_unique_id(entry.data[CONF_URL], user))
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="current-password",
                        )
                    )
                }
            ),
            description_placeholders={
                "email": entry.data[CONF_EMAIL],
                "url": entry.data[CONF_URL],
            },
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the server address or the certificate check."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            if url is None:
                errors[CONF_URL] = "invalid_url"
            else:
                user, errors = await self._async_validate(
                    url,
                    entry.data[CONF_EMAIL],
                    entry.data[CONF_PASSWORD],
                    user_input[CONF_VERIFY_SSL],
                )
                if user is not None:
                    old_user_id = (entry.unique_id or "").rsplit("_", 1)[-1]
                    if old_user_id != str(user.id):
                        return self.async_abort(reason="wrong_account")
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=_unique_id(url, user),
                        data_updates={
                            CONF_URL: url,
                            CONF_VERIFY_SSL: user_input[CONF_VERIFY_SSL],
                        },
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_URL): TextSelector(
                            TextSelectorConfig(type=TextSelectorType.URL)
                        ),
                        vol.Required(CONF_VERIFY_SSL): bool,
                    }
                ),
                user_input
                or {
                    CONF_URL: entry.data[CONF_URL],
                    CONF_VERIFY_SSL: entry.data.get(CONF_VERIFY_SSL, True),
                },
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> VakoojaOptionsFlow:
        """Polling interval and online threshold."""
        return VakoojaOptionsFlow()


class VakoojaOptionsFlow(OptionsFlowWithReload):
    """Polling interval and online threshold."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show and store the options."""
        if user_input is not None:
            return self.async_create_entry(
                data={key: int(value) for key, value in user_input.items()}
            )

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=1,
                            unit_of_measurement="s",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Required(
                        CONF_ONLINE_THRESHOLD,
                        default=options.get(CONF_ONLINE_THRESHOLD, DEFAULT_ONLINE_THRESHOLD),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_ONLINE_THRESHOLD,
                            max=MAX_ONLINE_THRESHOLD,
                            step=1,
                            unit_of_measurement="min",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
        )
