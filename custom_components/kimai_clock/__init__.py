"""Kimai Stempeluhr integration for Home Assistant."""

from __future__ import annotations

import hashlib
import hmac
import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .api import KimaiApi, KimaiError
from .const import (
    CONF_ACTIVITY_ID,
    CONF_DESCRIPTION,
    CONF_PROFILES,
    CONF_PROJECT_ID,
    CONF_TOKEN,
    CONF_URL,
    DOMAIN,
    PANEL_ELEMENT,
    PANEL_STATIC_URL,
    PANEL_URL,
    PIN_LOCK_SECONDS,
    PIN_MAX_ATTEMPTS,
    PLATFORMS,
    SENSOR_ENTITY_ID,
    SERVICE_CLOCK_IN,
    SERVICE_CLOCK_OUT,
)
from .coordinator import KimaiClockCoordinator

_PIN_ITERATIONS = 240_000
_LOGGER = logging.getLogger(__name__)


def _hash_pin(pin: str, salt: str) -> str:
    """Return a slow salted PIN hash."""
    return hashlib.pbkdf2_hmac(
        "sha256", pin.encode(), bytes.fromhex(salt), _PIN_ITERATIONS
    ).hex()


async def _async_verify_pin(hass: HomeAssistant, profile: dict[str, Any], pin: str) -> bool:
    """Verify a profile PIN outside the event loop."""
    if not (pin.isdigit() and len(pin) == 4):
        return False
    candidate = await hass.async_add_executor_job(_hash_pin, pin, profile["pin_salt"])
    return hmac.compare_digest(candidate, profile["pin_hash"])


def _profile_list(entry: ConfigEntry) -> list[dict[str, Any]]:
    """Return configured profiles without modifying stored options."""
    return list(entry.options.get(CONF_PROFILES, []))


def _get_runtime(hass: HomeAssistant) -> tuple[ConfigEntry, KimaiApi, KimaiClockCoordinator]:
    """Return the active integration runtime."""
    entries = hass.data[DOMAIN]["entries"]
    if not entries:
        raise HomeAssistantError("Die Kimai Stempeluhr ist nicht eingerichtet.")
    entry_id = next(iter(entries))
    runtime = entries[entry_id]
    return runtime["entry"], runtime["api"], runtime["coordinator"]


async def _async_check_pin(hass: HomeAssistant, profile: dict[str, Any], pin: str) -> None:
    """Apply a short lockout after repeated incorrect PINs."""
    failure_state = hass.data[DOMAIN]["pin_failures"].setdefault(
        str(profile["user_id"]), {"count": 0, "locked_until": 0.0}
    )
    now = time.monotonic()
    if failure_state["locked_until"] > now:
        remaining = max(1, int(failure_state["locked_until"] - now))
        raise HomeAssistantError(f"Zu viele Fehlversuche. Bitte {remaining} Sekunden warten.")
    if not await _async_verify_pin(hass, profile, pin):
        failure_state["count"] += 1
        if failure_state["count"] >= PIN_MAX_ATTEMPTS:
            failure_state["count"] = 0
            failure_state["locked_until"] = now + PIN_LOCK_SECONDS
        raise HomeAssistantError("Der PIN-Code ist nicht korrekt.")
    failure_state.update(count=0, locked_until=0.0)


async def _async_clock_in(hass: HomeAssistant, call: ServiceCall) -> None:
    """Start a timesheet for the selected mapped profile."""
    entry, api, coordinator = _get_runtime(hass)
    profile_id = str(call.data["profile_id"])
    profile = next((p for p in _profile_list(entry) if str(p["user_id"]) == profile_id), None)
    if profile is None:
        raise HomeAssistantError("Das ausgewählte Mitarbeiterprofil wurde nicht gefunden.")
    lock = hass.data[DOMAIN]["profile_locks"].setdefault(profile_id, asyncio.Lock())
    async with lock:
        await _async_check_pin(hass, profile, call.data["pin"])
        try:
            active = await api.get_active_timesheets(int(profile_id))
            if active:
                raise HomeAssistantError("Für dieses Profil läuft bereits eine Zeiterfassung.")
            time_zone = api.time_zone or dt_util.get_time_zone(hass.config.time_zone)
            begin = dt_util.now().astimezone(time_zone).strftime("%Y-%m-%dT%H:%M:%S")
            await api.start_timesheet(
                user_id=int(profile_id),
                project_id=int(entry.options[CONF_PROJECT_ID]),
                activity_id=int(entry.options[CONF_ACTIVITY_ID]),
                description=call.data.get("description", "")
                or entry.options.get(CONF_DESCRIPTION, ""),
                begin=begin,
            )
        except KimaiError as err:
            raise HomeAssistantError(str(err)) from err
        await coordinator.async_request_refresh()


async def _async_clock_out(hass: HomeAssistant, call: ServiceCall) -> None:
    """Stop all active timesheets for the selected mapped profile."""
    entry, api, coordinator = _get_runtime(hass)
    profile_id = str(call.data["profile_id"])
    profile = next((p for p in _profile_list(entry) if str(p["user_id"]) == profile_id), None)
    if profile is None:
        raise HomeAssistantError("Das ausgewählte Mitarbeiterprofil wurde nicht gefunden.")
    lock = hass.data[DOMAIN]["profile_locks"].setdefault(profile_id, asyncio.Lock())
    async with lock:
        await _async_check_pin(hass, profile, call.data["pin"])
        try:
            active = await api.get_active_timesheets(int(profile_id))
            if not active:
                raise HomeAssistantError("Für dieses Profil läuft derzeit keine Zeiterfassung.")
            for timesheet in active:
                await api.stop_timesheet(int(timesheet["id"]))
        except HomeAssistantError as err:
            if isinstance(err, KimaiError):
                await coordinator.async_request_refresh()
                raise HomeAssistantError(str(err)) from err
            raise
        await coordinator.async_request_refresh()


def _register_services(hass: HomeAssistant) -> None:
    """Register the service actions used by the panel and automations."""
    import voluptuous as vol

    profile_schema = vol.Schema(
        {
            vol.Required("profile_id"): str,
            vol.Required("pin"): str,
            vol.Optional("description", default=""): str,
        }
    )

    async def handle_clock_in(call: ServiceCall) -> None:
        await _async_clock_in(hass, call)

    async def handle_clock_out(call: ServiceCall) -> None:
        await _async_clock_out(hass, call)

    if not hass.services.has_service(DOMAIN, SERVICE_CLOCK_IN):
        hass.services.async_register(
            DOMAIN, SERVICE_CLOCK_IN, handle_clock_in, schema=profile_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_CLOCK_OUT):
        hass.services.async_register(
            DOMAIN, SERVICE_CLOCK_OUT, handle_clock_out, schema=profile_schema
        )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration domain and shared service handlers."""
    hass.data.setdefault(
        DOMAIN,
        {
            "entries": {},
            "panel_registered": False,
            "static_registered": False,
            "pin_failures": {},
            "profile_locks": {},
        },
    )
    _register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a Kimai account from a config entry."""
    api = KimaiApi(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN])
    try:
        await api.get_current_user()
    except KimaiError as err:
        _LOGGER.warning("Kimai-Zeitzone konnte nicht geladen werden: %s", err)
    coordinator = KimaiClockCoordinator(hass, api, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady as err:
        # Keep the kiosk and its diagnostics available while Kimai is offline
        # or its timesheet permissions are being corrected.
        _LOGGER.warning("Kimai-Erstabgleich fehlgeschlagen: %s", err)
    hass.data[DOMAIN]["entries"][entry.entry_id] = {
        "entry": entry,
        "api": api,
        "coordinator": coordinator,
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if not hass.data[DOMAIN]["static_registered"]:
        panel_file = Path(__file__).parent / "www" / "kimai-clock-panel.js"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(PANEL_STATIC_URL, str(panel_file), cache_headers=False)]
        )
        hass.data[DOMAIN]["static_registered"] = True
    if not hass.data[DOMAIN]["panel_registered"]:
        await panel_custom.async_register_panel(
            hass,
            webcomponent_name=PANEL_ELEMENT,
            frontend_url_path=PANEL_URL,
            sidebar_title="Stempeluhr",
            sidebar_icon="mdi:clock-time-four-outline",
            module_url=PANEL_STATIC_URL,
            config={"entity_id": SENSOR_ENTITY_ID},
            require_admin=False,
            embed_iframe=False,
        )
        hass.data[DOMAIN]["panel_registered"] = True

    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload after changes in the integration options."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an entry and its entity platform."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data[DOMAIN]["entries"].pop(entry.entry_id, None)
    frontend.async_remove_panel(hass, PANEL_URL)
    hass.data[DOMAIN]["panel_registered"] = False
    return True
