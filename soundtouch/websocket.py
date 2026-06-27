"""
Native SoundTouch 8080 websocket event listener.

The SoundTouch devices push real-time XML events over a websocket on port 8080,
using the mandatory ``gabbo`` subprotocol. Events look like::

    <updates deviceID="..."><volumeUpdated><volume>...</volume></volumeUpdated></updates>
    <updates deviceID="..."><nowPlayingUpdated><nowPlaying source="...">...</nowPlaying></nowPlayingUpdated></updates>

This listener keeps the connection alive (auto-reconnect) and pushes parsed state
straight into the player, so we don't have to wait for the next poll.
"""

from __future__ import annotations

import asyncio
import re
from contextlib import suppress
from typing import TYPE_CHECKING

import aiohttp

from .const import DEFAULT_WS_PORT

if TYPE_CHECKING:
    from .player import SoundTouchPlayer

WS_SUBPROTOCOL = "gabbo"
_RECONNECT_DELAY = 10

_RE_VOLUME = re.compile(r"<actualvolume>(\d+)")
_RE_MUTED = re.compile(r"<muteenabled>(\w+)")
_RE_PLAYSTATUS = re.compile(r"<playStatus>([^<]*)</playStatus>")
_RE_SOURCE = re.compile(r'<nowPlaying[^>]*\bsource="([^"]*)"')


class SoundTouchWebSocket:
    """Maintain a SoundTouch notification websocket and push events to the player."""

    def __init__(self, player: SoundTouchPlayer) -> None:
        """Initialize the websocket listener for the given player."""
        self.player = player
        self._task: asyncio.Task[None] | None = None
        self._stopped = False

    def start(self) -> None:
        """Start the background listen task (idempotent)."""
        if self._task is None:
            self._task = self.player.mass.create_task(self._run())

    async def stop(self) -> None:
        """Stop the listener and close the connection."""
        self._stopped = True
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        """Connect, read and dispatch events; reconnect on drop until stopped."""
        url = f"ws://{self.player.ip_address}:{DEFAULT_WS_PORT}"
        while not self._stopped:
            try:
                async with self.player.mass.http_session.ws_connect(
                    url, protocols=(WS_SUBPROTOCOL,), heartbeat=30
                ) as ws:
                    self.player.ws_connected = True
                    self.player.logger.debug("SoundTouch websocket connected: %s", url)
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            self._dispatch(msg.data)
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
            except asyncio.CancelledError:
                raise
            except Exception as err:
                self.player.logger.debug("SoundTouch websocket error (%s): %s", url, err)
            finally:
                self.player.ws_connected = False
            if not self._stopped:
                await asyncio.sleep(_RECONNECT_DELAY)

    def _dispatch(self, data: str) -> None:
        """Parse one event frame and apply it to the player."""
        changed = False
        if "<volumeUpdated" in data and (actual := _RE_VOLUME.search(data)):
            muted = _RE_MUTED.search(data)
            is_muted = bool(muted and muted.group(1) == "true")
            self.player.apply_volume(int(actual.group(1)), is_muted)
            self.player.logger.debug("ws volumeUpdated: %s muted=%s", actual.group(1), is_muted)
            changed = True
        # only act on frames that carry an actual <nowPlaying> element; a bare
        # selection/preset frame without one must not be read as "idle"
        if (
            "<nowPlayingUpdated" in data or "<nowSelectionUpdated" in data
        ) and "<nowPlaying" in data:
            status = _RE_PLAYSTATUS.search(data)
            source = _RE_SOURCE.search(data)
            status_s = status.group(1) if status else ""
            source_s = source.group(1) if source else ""
            self.player.apply_now_playing(status_s, source_s)
            self.player.logger.debug(
                "ws nowPlayingUpdated: source=%s status=%s", source_s, status_s
            )
            changed = True
        if changed:
            self.player.update_state()
