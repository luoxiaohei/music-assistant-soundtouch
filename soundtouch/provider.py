"""Bose SoundTouch Player Provider implementation."""

from __future__ import annotations

import asyncio
import base64
from contextlib import suppress
from typing import TYPE_CHECKING

from aiohttp import web
from zeroconf import ServiceStateChange

from music_assistant.helpers.util import (
    get_port_from_zeroconf,
    get_primary_ip_address_from_zeroconf,
)
from music_assistant.models.player_provider import PlayerProvider

from .api import SoundTouchApi
from .const import DEFAULT_REST_PORT, DESCRIPTOR_ROUTE
from .descriptor import radio_descriptor
from .player import SoundTouchPlayer

if TYPE_CHECKING:
    from zeroconf.asyncio import AsyncServiceInfo


class SoundTouchPlayerProvider(PlayerProvider):
    """Player provider for Bose SoundTouch speakers."""

    async def handle_async_init(self) -> None:
        """Handle async initialization of the provider."""
        self._lock = asyncio.Lock()
        # map of ip_address -> player_id for devices we have already discovered
        self._discovered: dict[str, str] = {}
        # shared route that serves the station descriptor the device fetches
        self.mass.streams.register_dynamic_route(
            DESCRIPTOR_ROUTE, self._serve_descriptor, method="GET"
        )

    async def unload(self, is_removed: bool = False) -> None:
        """Handle unload/close of the provider."""
        with suppress(RuntimeError, KeyError):
            self.mass.streams.unregister_dynamic_route(DESCRIPTOR_ROUTE, "GET")

    async def on_mdns_service_state_change(
        self, name: str, state_change: ServiceStateChange, info: AsyncServiceInfo | None
    ) -> None:
        """Handle MDNS service state callback for SoundTouch devices."""
        if state_change == ServiceStateChange.Removed or info is None:
            # offline detection is handled by polling failing; mirror sonos/bluesound
            return
        ip_address = get_primary_ip_address_from_zeroconf(info)
        if not ip_address:
            return
        port = get_port_from_zeroconf(info) or DEFAULT_REST_PORT

        # already known device at this address -> mark available and refresh
        if (player_id := self._discovered.get(ip_address)) and (
            existing := self.mass.players.get_player(player_id)
        ):
            existing._attr_available = True
            existing.update_state()
            return

        async with self._lock:
            if ip_address in self._discovered:
                return
            try:
                device = await SoundTouchApi(self.mass, ip_address, port).info()
            except Exception as err:
                self.logger.debug("Failed to query SoundTouch at %s: %s", ip_address, err)
                return
            device_id = device["device_id"]
            if not device_id:
                return
            self._discovered[ip_address] = device_id

        if self.mass.players.get_player(device_id):
            return
        player = SoundTouchPlayer(self, device_id, device["name"], device["type"], ip_address, port)
        await player.setup()
        self.logger.info("Discovered Bose SoundTouch '%s' at %s", device["name"], ip_address)

    async def _serve_descriptor(self, request: web.Request) -> web.Response:
        """Serve the LOCAL_INTERNET_RADIO station descriptor fetched by the device."""
        b64 = request.query.get("u", "")
        name = request.query.get("n", "Music Assistant")
        try:
            stream_url = base64.urlsafe_b64decode(b64).decode()
        except (ValueError, UnicodeDecodeError):
            return web.Response(status=400, text="invalid stream url")
        return web.json_response(radio_descriptor(stream_url, name))
