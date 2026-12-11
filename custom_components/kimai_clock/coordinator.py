"""Coordinator for Kimai users' current shift status."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import KimaiApi, KimaiError
from .const import CONF_PROFILES, UPDATE_INTERVAL_SECONDS


def _record_user_id(record: dict[str, Any]) -> int | None:
    """Extract a user ID from Kimai's expanded or compact representation."""
    value = record.get("userId", record.get("user"))
    if isinstance(value, dict):
        value = value.get("id")
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _start_time(record: dict[str, Any]) -> datetime | None:
    """Parse a Kimai ISO timestamp."""
    value = record.get("begin")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_util.now().tzinfo)
        return dt_util.as_local(parsed)
    except ValueError:
        return None


def _end_time(record: dict[str, Any]) -> datetime | None:
    """Parse an optional Kimai end timestamp."""
    end = record.get("end")
    if not isinstance(end, str):
        return None
    return _start_time({"begin": end})


class KimaiClockCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch today's records and produce compact profile status data."""

    def __init__(self, hass: HomeAssistant, api: KimaiApi, entry: Any) -> None:
        self.api = api
        self.entry = entry
        self.last_error: str | None = None
        super().__init__(
            hass,
            logger=logging.getLogger(__name__),
            name="Kimai Stempeluhr",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch timesheets and group them by Kimai user."""
        profiles = self.entry.options.get(CONF_PROFILES, [])
        if not profiles:
            return {"profiles": [], "updated_at": dt_util.now().isoformat()}

        user_ids = [int(profile["user_id"]) for profile in profiles]
        local_now = dt_util.now()
        midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        query_start = midnight - timedelta(days=1)
        query_start_for_kimai = query_start.astimezone(
            self.api.time_zone or local_now.tzinfo
        ).strftime("%Y-%m-%dT%H:%M:%S")
        try:
            entries, active_entries = await asyncio.gather(
                self.api.get_timesheets(
                    user_ids=user_ids,
                    begin=query_start_for_kimai,
                ),
                self.api.get_timesheets(
                    user_ids=user_ids,
                    begin=None,
                    active=True,
                ),
            )
        except KimaiError as err:
            self.last_error = str(err)
            raise UpdateFailed(self.last_error) from err

        self.last_error = None

        grouped: dict[int, list[dict[str, Any]]] = {user_id: [] for user_id in user_ids}
        active_grouped: dict[int, list[dict[str, Any]]] = {user_id: [] for user_id in user_ids}
        for item in entries:
            user_id = _record_user_id(item)
            if user_id in grouped:
                grouped[user_id].append(item)
        for item in active_entries:
            user_id = _record_user_id(item)
            if user_id in active_grouped:
                active_grouped[user_id].append(item)

        profile_status: list[dict[str, Any]] = []
        for profile in profiles:
            user_id = int(profile["user_id"])
            rows = grouped[user_id]
            active = active_grouped[user_id]
            active.sort(key=lambda row: str(row.get("begin") or ""))
            total_seconds = 0
            active_items: list[dict[str, Any]] = []
            for row in rows:
                begin = _start_time(row)
                if row.get("end"):
                    end = _end_time(row)
                    if begin and end:
                        if begin >= midnight:
                            try:
                                duration = int(float(row.get("duration", 0)))
                            except (TypeError, ValueError):
                                duration = 0
                            total_seconds += duration or max(
                                0,
                                int(
                                    (min(end, local_now) - max(begin, midnight)).total_seconds()
                                ),
                            )
                        else:
                            total_seconds += max(
                                0,
                                int(
                                    (min(end, local_now) - max(begin, midnight)).total_seconds()
                                ),
                            )
                    elif begin:
                        total_seconds += max(0, int(float(row.get("duration", 0))))
            for row in active:
                begin = _start_time(row)
                if begin:
                    total_seconds += max(
                        0, int((local_now - max(begin, midnight)).total_seconds())
                    )

            for row in active:
                begin = _start_time(row)
                active_items.append(
                    {
                        "id": row.get("id"),
                        "begin": begin.isoformat(timespec="minutes") if begin else None,
                        "description": row.get("description", ""),
                    }
                )
            profile_status.append(
                {
                    "user_id": str(user_id),
                    "name": profile["name"],
                    "initials": profile.get("initials", ""),
                    "active": bool(active),
                    "active_timesheets": active_items,
                    "today_seconds": total_seconds,
                }
            )

        return {"profiles": profile_status, "updated_at": local_now.isoformat()}
