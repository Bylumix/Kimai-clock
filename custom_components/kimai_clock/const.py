"""Constants for the Kimai clock integration."""

from typing import Final
from homeassistant.const import Platform

DOMAIN: Final = "kimai_clock"
PLATFORMS: Final = (Platform.SENSOR,)
CONF_URL: Final = "url"
CONF_TOKEN: Final = "token"
CONF_PROJECT_ID: Final = "project_id"
CONF_ACTIVITY_ID: Final = "activity_id"
CONF_DESCRIPTION: Final = "description"
CONF_PROFILES: Final = "profiles"
SENSOR_ENTITY_ID: Final = "sensor.kimai_stempeluhr_status"
PANEL_URL: Final = "kimai-clock"
PANEL_STATIC_URL: Final = "/api/kimai_clock/kimai-clock-panel.js"
PANEL_ELEMENT: Final = "kimai-clock-panel"
SERVICE_CLOCK_IN: Final = "clock_in"
SERVICE_CLOCK_OUT: Final = "clock_out"
UPDATE_INTERVAL_SECONDS: Final = 60
PIN_LENGTH: Final = 4
PIN_MAX_ATTEMPTS: Final = 5
PIN_LOCK_SECONDS: Final = 60
