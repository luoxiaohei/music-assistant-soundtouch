"""Minimal async client for the Bose SoundTouch native REST API (port 8090)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from aiohttp import ClientTimeout

from .const import DEFAULT_REST_PORT, KEY_SENDER

if TYPE_CHECKING:
    from music_assistant.mass import MusicAssistant

_TIMEOUT = ClientTimeout(total=8)


class SoundTouchApi:
    """Thin wrapper around the SoundTouch 8090 XML REST API."""

    def __init__(
        self, mass: MusicAssistant, ip_address: str, port: int = DEFAULT_REST_PORT
    ) -> None:
        """
        Initialize the API client.

        :param mass: The MusicAssistant instance (provides the shared http session).
        :param ip_address: IP address of the SoundTouch device.
        :param port: REST API port (defaults to 8090).
        """
        self.mass = mass
        self._base = f"http://{ip_address}:{port}"

    async def get(self, path: str) -> str:
        """Perform a GET request and return the raw XML body."""
        async with self.mass.http_session.get(f"{self._base}{path}", timeout=_TIMEOUT) as resp:
            return await resp.text()

    async def post(self, path: str, body: str) -> str:
        """Perform a POST request with an XML body and return the raw response."""
        async with self.mass.http_session.post(
            f"{self._base}{path}",
            data=body.encode(),
            headers={"Content-Type": "application/xml"},
            timeout=_TIMEOUT,
        ) as resp:
            return await resp.text()

    async def key(self, value: str) -> None:
        """Send a remote key as a press+release pair (e.g. PLAY, PAUSE, POWER, MUTE)."""
        for state in ("press", "release"):
            await self.post("/key", f'<key state="{state}" sender="{KEY_SENDER}">{value}</key>')

    async def info(self) -> dict[str, str]:
        """Return parsed device identity (device_id, name, type) from /info."""
        xml = await self.get("/info")
        device_id = re.search(r'deviceID="([^"]+)"', xml)
        name = re.search(r"<name>([^<]*)</name>", xml)
        dev_type = re.search(r"<type>([^<]*)</type>", xml)
        return {
            "device_id": device_id.group(1) if device_id else "",
            "name": name.group(1) if name else "SoundTouch",
            "type": dev_type.group(1) if dev_type else "SoundTouch",
        }

    async def now_playing(self) -> tuple[str, str]:
        """Return (playStatus, source) from /now_playing."""
        xml = await self.get("/now_playing")
        status = re.search(r"<playStatus>([^<]*)</playStatus>", xml)
        # anchor to the <nowPlaying> element so a nested <ContentItem source="..."> is
        # never picked up instead of the active source
        source = re.search(r'<nowPlaying[^>]*\bsource="([^"]*)"', xml)
        return (status.group(1) if status else ""), (source.group(1) if source else "")

    async def volume(self) -> tuple[int, bool]:
        """Return (actual_volume, muted) from /volume."""
        xml = await self.get("/volume")
        actual = re.search(r"<actualvolume>(\d+)", xml)
        muted = re.search(r"<muteenabled>(\w+)", xml)
        return (int(actual.group(1)) if actual else 0), bool(muted and muted.group(1) == "true")

    async def set_volume(self, level: int) -> None:
        """Set the absolute volume (0-100)."""
        await self.post("/volume", f"<volume>{int(level)}</volume>")
