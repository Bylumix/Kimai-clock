"""Small asynchronous client for the Kimai JSON API."""

from __future__ import annotations

import asyncio
import json as json_lib
from collections.abc import Iterable
from datetime import tzinfo
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
from homeassistant.exceptions import HomeAssistantError


class KimaiError(HomeAssistantError):
    """Base exception for Kimai API errors."""


class KimaiCannotConnect(KimaiError):
    """Kimai could not be reached."""


class KimaiInvalidAuth(KimaiError):
    """The API token was rejected."""


class KimaiApiError(KimaiError):
    """Kimai returned an API error."""


class KimaiApi:
    """Client for a single Kimai server."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str, token: str) -> None:
        parts = urlsplit(base_url.strip().rstrip("/"))
        path = parts.path.rstrip("/")
        if path.endswith("/api"):
            path = path[:-4]
        # Kimai redirects front-controller API URLs back to the canonical /api
        # route. Normalize these inputs here so Authorization is not lost on
        # that redirect (which may also downgrade HTTPS behind a proxy).
        if path.lower().endswith("/index.php"):
            path = path[: -len("/index.php")]
        self.base_url = urlunsplit((parts.scheme, parts.netloc, path, "", "")).rstrip("/")
        self._session = session
        self._token = token.strip()
        self.time_zone: tzinfo | None = None

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: Iterable[tuple[str, str]] | dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        """Call one API endpoint and return its decoded response."""
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        timeout = aiohttp.ClientTimeout(total=20)
        try:
            for attempt in range(2):
                url = f"{self.base_url}/api/{endpoint.lstrip('/')}"
                request_path = f"{method} {urlsplit(url).path}"
                async with self._session.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=json,
                    timeout=timeout,
                    allow_redirects=False,
                ) as response:
                    current_path = urlsplit(self.base_url).path.rstrip("/").lower()
                    if (
                        response.status == 404
                        and attempt == 0
                        and not current_path.endswith("/index.php")
                    ):
                        await response.read()
                        self.base_url = f"{self.base_url}/index.php"
                        continue
                    if response.status in (401, 403):
                        message = (
                            f"{request_path} antwortet mit HTTP "
                            f"{response.status}. Prüfe API-Token und Benutzerrechte."
                        )
                        if response.status == 401:
                            raise KimaiInvalidAuth(message)
                        raise KimaiApiError(message)
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.headers.get("Location", "(kein Location-Header)")
                        raise KimaiApiError(
                            f"{request_path} antwortet mit HTTP {response.status} "
                            f"und leitet auf {location} um. Verwende die kanonische "
                            "HTTPS-Basisadresse und prüfe Kimais Proxy-Vertrauen."
                        )
                    if response.status >= 400:
                        body = (await response.text())[:300]
                        if self._token:
                            body = body.replace(self._token, "[geschwärzt]")
                        raise KimaiApiError(
                            f"{request_path} antwortet mit HTTP "
                            f"{response.status}: {body or response.reason}"
                        )
                    if response.status == 204:
                        return None
                    body = await response.text()
                    try:
                        return json_lib.loads(body)
                    except json_lib.JSONDecodeError as err:
                        final_path = urlsplit(str(response.url)).path
                        requested_path = urlsplit(url).path
                        content_type = response.headers.get("Content-Type", "unbekannt")
                        excerpt = body[:180].replace("\r", " ").replace("\n", " ")
                        if self._token:
                            excerpt = excerpt.replace(self._token, "[geschwärzt]")
                        path_detail = (
                            f"Umleitung auf {final_path}"
                            if final_path != requested_path
                            else f"Antwortpfad {final_path}"
                        )
                        raise KimaiApiError(
                            f"{request_path}: {path_detail}, HTTP {response.status} "
                            f"({content_type}) statt JSON. "
                            f"Antwortanfang: {excerpt or '[leer]'}"
                        ) from err
        except (KimaiInvalidAuth, KimaiApiError):
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, TimeoutError) as err:
            raise KimaiCannotConnect("Kimai ist nicht erreichbar.") from err
        except (ValueError, TypeError) as err:
            raise KimaiApiError("Kimai hat eine ungültige API-Antwort zurückgegeben.") from err

    @staticmethod
    def _collection(payload: Any) -> list[dict[str, Any]]:
        """Normalize common Kimai collection response shapes."""
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in ("data", "items", "results"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        raise KimaiApiError("Kimai hat keine gültige Liste zurückgegeben.")

    async def get_users(self) -> list[dict[str, Any]]:
        """Return users visible to the API account, following pagination."""
        return await self._get_collection("users")

    async def get_current_user(self) -> dict[str, Any]:
        """Fetch the API account and its Kimai timezone."""
        payload = await self._request("GET", "users/me")
        if not isinstance(payload, dict):
            raise KimaiApiError("Kimai hat das aktuelle Benutzerprofil nicht zurückgegeben.")
        zone_name = payload.get("timezone")
        if isinstance(zone_name, str) and zone_name:
            try:
                self.time_zone = ZoneInfo(zone_name)
            except ZoneInfoNotFoundError as err:
                raise KimaiApiError("Kimai hat eine unbekannte Zeitzone zurückgegeben.") from err
        return payload

    async def get_projects(self) -> list[dict[str, Any]]:
        """Return projects visible to the API account."""
        return await self._get_collection("projects")

    async def get_activities(self, project_id: int | None = None) -> list[dict[str, Any]]:
        """Return activities visible to the API account."""
        params = {"project": project_id} if project_id is not None else None
        return await self._get_collection("activities", params=params)

    async def _get_collection(
        self, endpoint: str, *, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        page = 1
        while page <= 20:
            page_params = {**(params or {}), "size": 500, "page": page}
            payload = await self._request(
                "GET", endpoint, params=page_params
            )
            rows = self._collection(payload)
            records.extend(rows)
            if len(rows) < 500:
                break
            page += 1
        return records

    async def get_timesheets(
        self,
        *,
        user_ids: list[int],
        begin: str | None,
        active: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Return today's timesheets for the configured Kimai users."""
        params: list[tuple[str, str]] = [("size", "500"), ("full", "1")]
        if begin is not None:
            params.append(("begin", begin))
        if active is not None:
            params.append(("active", "1" if active else "0"))
        params.extend(("users[]", str(user_id)) for user_id in user_ids)
        return self._collection(await self._request("GET", "timesheets", params=params))

    async def get_active_timesheets(self, user_id: int) -> list[dict[str, Any]]:
        """Return running timesheets for one user."""
        params = {"active": 1, "user": user_id, "size": 500, "full": 1}
        return self._collection(await self._request("GET", "timesheets", params=params))

    async def start_timesheet(
        self,
        *,
        user_id: int,
        project_id: int,
        activity_id: int,
        description: str,
        begin: str,
    ) -> dict[str, Any]:
        """Start a running timesheet for a user."""
        payload = {
            "user": user_id,
            "project": project_id,
            "activity": activity_id,
            "begin": begin,
            "description": description,
        }
        result = await self._request("POST", "timesheets", json=payload)
        if not isinstance(result, dict):
            raise KimaiApiError("Kimai hat den Start nicht bestätigt.")
        return result

    async def stop_timesheet(self, timesheet_id: int) -> dict[str, Any] | None:
        """Stop a running timesheet by ID."""
        result = await self._request("PATCH", f"timesheets/{timesheet_id}/stop")
        return result if isinstance(result, dict) else None
