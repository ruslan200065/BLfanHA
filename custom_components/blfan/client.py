"""Client for the authenticated version 1 BLfanHA host API."""

import asyncio

from aiohttp import ClientError, ClientTimeout


class BackendError(Exception):
    """The host backend could not complete the request."""


class BackendAuthError(BackendError):
    """The host backend rejected its bearer token."""


class BackendClient:
    def __init__(self, session, url, token):
        self.session = session
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"}

    async def request(self, path="/v1/status", payload=None):
        try:
            async with self.session.request(
                "GET" if payload is None else "POST",
                self.url + path,
                headers=self.headers,
                json=payload,
                timeout=ClientTimeout(total=8),
                allow_redirects=False,
            ) as response:
                if response.status == 401:
                    raise BackendAuthError("Invalid host API token")
                data = await response.json()
                if not isinstance(data, dict):
                    raise BackendError("Invalid host API response")
                if response.status != 200:
                    raise BackendError(str(data.get("error", "Host request failed")))
                if (
                    data.get("api_version") != 1
                    or not isinstance(data.get("id"), str)
                    or not isinstance(data.get("settings"), dict)
                    or not isinstance(data.get("stress"), dict)
                ):
                    raise BackendError("Incompatible host API")
                return data
        except (ClientError, asyncio.TimeoutError, ValueError) as err:
            raise BackendError("Cannot communicate with the fan backend") from err
