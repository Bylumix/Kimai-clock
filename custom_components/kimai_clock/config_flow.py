"""Config and options flows for the Kimai clock."""

from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import selector

from .api import KimaiApi, KimaiApiError, KimaiCannotConnect, KimaiError, KimaiInvalidAuth
from .const import (
    CONF_ACTIVITY_ID,
    CONF_DESCRIPTION,
    CONF_PROFILES,
    CONF_PROJECT_ID,
    CONF_TOKEN,
    CONF_URL,
    DOMAIN,
    PIN_LENGTH,
)

_PIN_ITERATIONS = 240_000
_LOGGER = logging.getLogger(__name__)


def _record_name(record: dict[str, Any]) -> str:
    """Return a readable name for a Kimai record."""
    name = record.get("name") or record.get("username") or ""
    first = record.get("firstName") or record.get("first_name")
    last = record.get("lastName") or record.get("last_name")
    if first or last:
        name = f"{first or ''} {last or ''}".strip()
    return str(name or f"ID {record.get('id', '?')}")


def _as_choices(records: list[dict[str, Any]]) -> dict[str, str]:
    """Create stable select choices, with IDs shown in the label."""
    return {
        str(row["id"]): f"{_record_name(row)} (#{row['id']})"
        for row in records
        if row.get("id") is not None
    }


def _initials(name: str) -> str:
    """Derive two initials from a profile label."""
    words = name.split()
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


def _store_pin(pin: str) -> tuple[str, str]:
    """Create a random salt and PBKDF2 hash for a kiosk PIN."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode(), bytes.fromhex(salt), _PIN_ITERATIONS
    ).hex()
    return salt, digest


def _client(hass: HomeAssistant, url: str, token: str) -> KimaiApi:
    """Create an API client using HA's shared aiohttp session."""
    return KimaiApi(async_get_clientsession(hass), url, token)


def _connection_error(err: Exception) -> str:
    """Map API failures to config flow translation keys."""
    if isinstance(err, KimaiInvalidAuth):
        return "invalid_auth"
    if isinstance(err, KimaiCannotConnect):
        return "cannot_connect"
    if isinstance(err, KimaiApiError):
        return "invalid_api_response"
    return "unknown"


class KimaiClockConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the Kimai server and kiosk defaults."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._project_choices: dict[str, str] = {}
        self._activity_choices: dict[str, str] = {}
        self._selected_project_id: int | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Ask for a Kimai base URL and API token."""
        errors: dict[str, str] = {}
        error_details = ""
        if user_input is not None:
            url = str(user_input[CONF_URL]).strip().rstrip("/")
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                errors["base"] = "invalid_url"
            else:
                try:
                    api = _client(self.hass, url, user_input[CONF_TOKEN])
                    stage = "Benutzerliste (GET /api/users)"
                    await api.get_users()
                    stage = "Projektliste (GET /api/projects)"
                    projects = await api.get_projects()
                    self._project_choices = _as_choices(projects)
                    if not self._project_choices:
                        errors["base"] = "no_projects"
                    else:
                        self._data = {CONF_URL: url, CONF_TOKEN: user_input[CONF_TOKEN]}
                        await self.async_set_unique_id(DOMAIN)
                        self._abort_if_unique_id_configured()
                        return await self.async_step_defaults()
                except KimaiError as err:
                    errors["base"] = _connection_error(err)
                    error_details = f"Fehler bei {stage}: {err}"
                    _LOGGER.warning("Kimai-Einrichtung fehlgeschlagen: %s", error_details)

        data_schema = vol.Schema(
            {
                vol.Required(CONF_URL): str,
                vol.Required(CONF_TOKEN): selector({"text": {"type": "password"}}),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"error_details": error_details},
        )

    async def async_step_defaults(self, user_input: dict[str, Any] | None = None):
        """Choose the default project for clock-ins."""
        if user_input is not None:
            self._selected_project_id = int(user_input[CONF_PROJECT_ID])
            return await self.async_step_defaults_activity()
        schema = vol.Schema(
            {
                vol.Required(CONF_PROJECT_ID): vol.In(self._project_choices),
            }
        )
        return self.async_show_form(step_id="defaults", data_schema=schema)

    async def async_step_defaults_activity(self, user_input: dict[str, Any] | None = None):
        """Choose a project-compatible default activity."""
        if self._selected_project_id is None:
            return await self.async_step_defaults()
        api = _client(self.hass, self._data[CONF_URL], self._data[CONF_TOKEN])
        try:
            activities = await api.get_activities(self._selected_project_id)
        except KimaiError:
            return self.async_abort(reason="cannot_sync_options")
        self._activity_choices = _as_choices(activities)
        if not self._activity_choices:
            return self.async_abort(reason="no_activities_for_project")
        if user_input is not None:
            options = {
                CONF_PROJECT_ID: self._selected_project_id,
                CONF_ACTIVITY_ID: int(user_input[CONF_ACTIVITY_ID]),
                CONF_DESCRIPTION: user_input.get(CONF_DESCRIPTION, ""),
                CONF_PROFILES: [],
            }
            return self.async_create_entry(
                title="Kimai Stempeluhr", data=self._data, options=options
            )
        schema = vol.Schema(
            {
                vol.Required(CONF_ACTIVITY_ID): vol.In(self._activity_choices),
                vol.Optional(CONF_DESCRIPTION, default=""): str,
            }
        )
        return self.async_show_form(step_id="defaults_activity", data_schema=schema)

    @staticmethod
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Return the profile and defaults options flow."""
        return KimaiClockOptionsFlow()


class KimaiClockOptionsFlow(config_entries.OptionsFlow):
    """Manage employee mappings, PINs, and clock-in defaults."""

    def __init__(self) -> None:
        self._selected_project_id: int | None = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Show the admin menu."""
        return self.async_show_menu(
            step_id="init", menu_options=["add_profile", "remove_profile", "defaults"]
        )

    async def async_step_add_profile(self, user_input: dict[str, Any] | None = None):
        """Map a Kimai user to a kiosk profile and PIN."""
        entry = self.config_entry
        api = _client(self.hass, entry.data[CONF_URL], entry.data[CONF_TOKEN])
        try:
            users = await api.get_users()
        except KimaiError:
            return self.async_abort(reason="cannot_sync_users")
        existing_ids = {str(item["user_id"]) for item in entry.options.get(CONF_PROFILES, [])}
        choices = {
            key: label for key, label in _as_choices(users).items() if key not in existing_ids
        }
        if not choices:
            return self.async_abort(reason="no_unassigned_users")

        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input["pin"]
            if not pin.isdigit() or len(pin) != PIN_LENGTH:
                errors["pin"] = "invalid_pin"
            else:
                selected_id = str(user_input["kimai_user_id"])
                record = next((row for row in users if str(row.get("id")) == selected_id), None)
                if record is None:
                    errors["base"] = "user_not_found"
                else:
                    name = user_input.get("display_name", "").strip() or _record_name(record)
                    salt, digest = await self.hass.async_add_executor_job(_store_pin, pin)
                    profiles = list(entry.options.get(CONF_PROFILES, []))
                    profiles.append(
                        {
                            "user_id": selected_id,
                            "name": name,
                            "initials": _initials(name),
                            "pin_salt": salt,
                            "pin_hash": digest,
                        }
                    )
                    return self.async_create_entry(
                        title="",
                        data={**entry.options, CONF_PROFILES: profiles},
                    )

        schema = vol.Schema(
            {
                vol.Required("kimai_user_id"): vol.In(choices),
                vol.Optional("display_name", default=""): str,
                vol.Required("pin"): selector({"text": {"type": "password"}}),
            }
        )
        return self.async_show_form(
            step_id="add_profile", data_schema=schema, errors=errors
        )

    async def async_step_remove_profile(self, user_input: dict[str, Any] | None = None):
        """Remove a kiosk profile mapping."""
        entry = self.config_entry
        profiles = list(entry.options.get(CONF_PROFILES, []))
        choices = {str(item["user_id"]): item["name"] for item in profiles}
        if not choices:
            return self.async_abort(reason="no_profiles")
        if user_input is not None:
            remaining = [
                item for item in profiles if str(item["user_id"]) != user_input["profile_id"]
            ]
            return self.async_create_entry(
                title="", data={**entry.options, CONF_PROFILES: remaining}
            )
        schema = vol.Schema({vol.Required("profile_id"): vol.In(choices)})
        return self.async_show_form(step_id="remove_profile", data_schema=schema)

    async def async_step_defaults(self, user_input: dict[str, Any] | None = None):
        """Change the default project, activity, and description."""
        entry = self.config_entry
        api = _client(self.hass, entry.data[CONF_URL], entry.data[CONF_TOKEN])
        try:
            projects = await api.get_projects()
        except KimaiError:
            return self.async_abort(reason="cannot_sync_options")
        project_choices = _as_choices(projects)
        if not project_choices:
            return self.async_abort(reason="no_projects")
        current_project = str(entry.options.get(CONF_PROJECT_ID, ""))
        if current_project not in project_choices:
            current_project = next(iter(project_choices), "")
        if user_input is not None:
            self._selected_project_id = int(user_input[CONF_PROJECT_ID])
            return await self.async_step_defaults_activity()
        schema = vol.Schema(
            {
                vol.Required(CONF_PROJECT_ID, default=current_project): vol.In(project_choices),
            }
        )
        return self.async_show_form(step_id="defaults", data_schema=schema)

    async def async_step_defaults_activity(self, user_input: dict[str, Any] | None = None):
        """Choose an activity that belongs to the selected project."""
        entry = self.config_entry
        if self._selected_project_id is None:
            return await self.async_step_defaults()
        api = _client(self.hass, entry.data[CONF_URL], entry.data[CONF_TOKEN])
        try:
            activities = await api.get_activities(self._selected_project_id)
        except KimaiError:
            return self.async_abort(reason="cannot_sync_options")
        activity_choices = _as_choices(activities)
        current_activity = str(entry.options.get(CONF_ACTIVITY_ID, ""))
        if current_activity not in activity_choices:
            current_activity = next(iter(activity_choices), "")
        if not activity_choices:
            return self.async_abort(reason="no_activities_for_project")
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    **entry.options,
                    CONF_PROJECT_ID: self._selected_project_id,
                    CONF_ACTIVITY_ID: int(user_input[CONF_ACTIVITY_ID]),
                    CONF_DESCRIPTION: user_input.get(CONF_DESCRIPTION, ""),
                },
            )
        schema = vol.Schema(
            {
                vol.Required(CONF_ACTIVITY_ID, default=current_activity): vol.In(activity_choices),
                vol.Optional(
                    CONF_DESCRIPTION,
                    default=entry.options.get(CONF_DESCRIPTION, ""),
                ): str,
            }
        )
        return self.async_show_form(step_id="defaults_activity", data_schema=schema)
