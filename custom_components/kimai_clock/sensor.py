"""Sensors for Kimai clock integration state."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_PROFILES, DOMAIN
from .coordinator import KimaiClockCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: Any
) -> None:
    """Set up the Kimai status sensor."""
    runtime = hass.data[DOMAIN]["entries"][entry.entry_id]
    async_add_entities([KimaiClockStatusSensor(runtime["coordinator"])])


class KimaiClockStatusSensor(CoordinatorEntity[KimaiClockCoordinator], SensorEntity):
    """Expose kiosk status and employee state for the frontend."""

    _attr_has_entity_name = True
    _attr_name = "Stempeluhr Status"
    _attr_unique_id = f"{DOMAIN}_status"
    _attr_icon = "mdi:clock-check-outline"
    _attr_should_poll = False

    def __init__(self, coordinator: KimaiClockCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = {
            "identifiers": {(DOMAIN, DOMAIN)},
            "name": "Kimai Stempeluhr",
            "manufacturer": "Kimai",
            "model": "Home Assistant Integration",
        }
        self._attr_entity_id = "sensor.kimai_stempeluhr_status"

    @property
    def native_value(self) -> str:
        """Return the service connection state."""
        return "Bereit" if self.coordinator.last_update_success else "Fehler"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose non-secret profile status for the kiosk panel."""
        data = self.coordinator.data or {}
        profiles = data.get("profiles")
        if not profiles:
            profiles = [
                {
                    "user_id": str(profile["user_id"]),
                    "name": profile["name"],
                    "initials": profile.get("initials", ""),
                    "active": False,
                    "active_timesheets": [],
                    "today_seconds": 0,
                }
                for profile in self.coordinator.entry.options.get(CONF_PROFILES, [])
            ]
        last_error = self.coordinator.last_error or str(
            getattr(self.coordinator, "last_exception", "") or ""
        )
        return {
            "profiles": profiles,
            "updated_at": data.get("updated_at"),
            "local_time": dt_util.now().isoformat(timespec="seconds"),
            "last_error": last_error or None,
        }
