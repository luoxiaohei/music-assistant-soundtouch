"""Bose SoundTouch Player implementation."""

from __future__ import annotations

import base64
import time
from html import escape
from typing import TYPE_CHECKING
from urllib.parse import quote

from music_assistant_models.config_entries import ConfigEntry
from music_assistant_models.enums import IdentifierType, PlaybackState, PlayerFeature

from music_assistant.constants import (
    CONF_ENTRY_FLOW_MODE_SAMPLE_RATE,
    FLOW_MODE_SAMPLE_RATE_48000,
)
from music_assistant.helpers.util import is_valid_mac_address
from music_assistant.models.player import DeviceInfo, Player, PlayerMedia

from .api import SoundTouchApi
from .const import DESCRIPTOR_ROUTE, RADIO_SOURCE
from .websocket import SoundTouchWebSocket

if TYPE_CHECKING:
    from music_assistant_models.config_entries import ConfigValueType

    from .provider import SoundTouchPlayerProvider

# states the device reports that we treat as "actively playing"
_PLAYING_STATES = ("PLAY_STATE", "BUFFERING_STATE")
# sources that mean the speaker is idle / not under our control
_IDLE_SOURCES = ("", "STANDBY", "INVALID_SOURCE")


class SoundTouchPlayer(Player):
    """Holds the details of a (discovered) Bose SoundTouch speaker."""

    def __init__(
        self,
        provider: SoundTouchPlayerProvider,
        player_id: str,
        name: str,
        model: str,
        ip_address: str,
        port: int,
    ) -> None:
        """Initialize the SoundTouch Player."""
        super().__init__(provider, player_id)
        self.ip_address = ip_address
        self.port = port
        self.api = SoundTouchApi(self.mass, ip_address, port)
        self.ws_connected = False
        self._ws = SoundTouchWebSocket(self)
        self._attr_name = name
        self._attr_supported_features = {
            PlayerFeature.PLAY_MEDIA,
            PlayerFeature.PAUSE,
            PlayerFeature.VOLUME_SET,
            PlayerFeature.VOLUME_MUTE,
            PlayerFeature.POWER,
        }
        self._attr_device_info = DeviceInfo(model=model or "SoundTouch", manufacturer="Bose")
        self._attr_device_info.add_identifier(IdentifierType.IP_ADDRESS, ip_address)
        # the SoundTouch deviceID is the device MAC (without separators)
        mac = ":".join(player_id[i : i + 2] for i in range(0, len(player_id), 2))
        if is_valid_mac_address(mac):
            self._attr_device_info.add_identifier(IdentifierType.MAC_ADDRESS, mac)
        self._attr_available = True
        self._attr_needs_poll = True
        # SoundTouch speakers are 16-bit and play the LOCAL_INTERNET_RADIO stream at
        # up to 48kHz (not a hi-res line); declare the ceiling so MA transcodes down
        # to the device limit instead of upsampling.
        self._attr_supported_sample_rates = [(44100, 16), (48000, 16)]

    @property
    def poll_interval(self) -> int:
        """Return the poll interval in seconds (the websocket drives realtime updates)."""
        # the 8080 websocket gives us realtime state; poll is only a reconciliation /
        # availability net, so a relaxed interval is fine.
        return 30

    @property
    def requires_flow_mode(self) -> bool:
        """Return if the player requires flow mode (no native enqueue/gapless)."""
        return True

    async def get_config_entries(
        self,
        action: str | None = None,
        values: dict[str, ConfigValueType] | None = None,
    ) -> list[ConfigEntry]:
        """
        Return player-specific config entries.

        Pin the flow-mode sample rate to a fixed 48kHz by default. The
        LOCAL_INTERNET_RADIO push channel cannot survive a mid-stream flow restart,
        and the "smart" default restarts the flow whenever a track's sample rate
        differs from the first track's - which stops playback mid-queue. A fixed rate
        keeps a single continuous stream; users can still change it in advanced settings.

        :param action: Optional action key called from the config entries UI.
        :param values: The (intermediate) raw values for config entries sent with the action.
        """
        return [
            ConfigEntry.from_dict(
                {
                    **CONF_ENTRY_FLOW_MODE_SAMPLE_RATE.to_dict(),
                    "default_value": FLOW_MODE_SAMPLE_RATE_48000,
                }
            )
        ]

    async def setup(self) -> None:
        """Set up the player, register it, and start the event websocket."""
        await self._update_now_playing()
        await self._update_volume()
        await self.mass.players.register_or_update(self)
        self._ws.start()

    async def play_media(self, media: PlayerMedia) -> None:
        """Handle PLAY_MEDIA command: push the (flow) stream as a radio station."""
        url = await self.mass.streams.resolve_stream_url(self.player_id, media)
        await self._select_radio(url, media.title or "Music Assistant")
        # optimistically set state; the websocket/poll will confirm from the device
        self._attr_current_media = media
        self._attr_playback_state = PlaybackState.PLAYING
        self._attr_elapsed_time = 0
        self._attr_elapsed_time_last_updated = time.time()
        self.update_state()

    async def play(self) -> None:
        """Handle PLAY/resume command."""
        await self.api.key("PLAY")

    async def pause(self) -> None:
        """Handle PAUSE command."""
        await self.api.key("PAUSE")

    async def stop(self) -> None:
        """Handle STOP command."""
        await self.api.key("STOP")

    async def volume_set(self, volume_level: int) -> None:
        """Handle VOLUME_SET command (absolute 0-100)."""
        await self.api.set_volume(volume_level)
        self._attr_volume_level = int(volume_level)
        self.update_state()

    async def volume_mute(self, muted: bool) -> None:
        """Handle VOLUME_MUTE command (MUTE key is a toggle, so flip only if needed)."""
        current = self._attr_volume_muted
        if current is None:
            _, current = await self.api.volume()
        if bool(current) != bool(muted):
            await self.api.key("MUTE")
        self._attr_volume_muted = muted
        self.update_state()

    async def power(self, powered: bool) -> None:
        """Handle POWER command (POWER key is a toggle, so flip only if needed)."""
        _, source = await self.api.now_playing()
        is_on = source not in _IDLE_SOURCES
        if is_on != powered:
            await self.api.key("POWER")
        self._attr_powered = powered
        self.update_state()

    async def poll(self) -> None:
        """Reconcile state via REST and track availability (websocket-independent)."""
        try:
            await self._update_now_playing()
            await self._update_volume()
        except Exception as err:
            if self._attr_available:
                self.logger.debug("SoundTouch %s unreachable: %s", self.ip_address, err)
            self._attr_available = False
            self.update_state()
            return
        self._attr_available = True
        self.update_state()

    async def on_unload(self) -> None:
        """Stop the websocket when the player is unloaded."""
        await self._ws.stop()

    def apply_now_playing(self, status: str, source: str) -> None:
        """
        Apply a now_playing snapshot (from poll or a websocket event).

        Implements source-occupancy detection: when the active source is not our
        radio push (e.g. the user switched to Bluetooth/AUX or another station),
        we report the player as idle so Music Assistant releases control.

        :param status: The device playStatus (e.g. PLAY_STATE, PAUSE_STATE).
        :param source: The active source (e.g. LOCAL_INTERNET_RADIO, BLUETOOTH, STANDBY).
        """
        if source in _IDLE_SOURCES:
            self._attr_active_source = None
            self._attr_powered = source != "STANDBY"
            self._attr_playback_state = PlaybackState.IDLE
            return
        self._attr_powered = True
        if source == RADIO_SOURCE:
            # our own radio push delivers MASS content: we ARE the active player,
            # so do NOT report an external source (that would make MA drop control)
            self._attr_active_source = None
            if status in _PLAYING_STATES:
                self._attr_playback_state = PlaybackState.PLAYING
            elif status == "PAUSE_STATE":
                self._attr_playback_state = PlaybackState.PAUSED
            else:
                self._attr_playback_state = PlaybackState.IDLE
            return
        # a genuinely different native source (Bluetooth/AUX/another station):
        # surface it as the active source and report idle so MA releases control
        self._attr_active_source = source
        self._attr_playback_state = PlaybackState.IDLE

    def apply_volume(self, actual: int, muted: bool) -> None:
        """Apply a volume snapshot (from poll or a websocket event)."""
        self._attr_volume_level = actual
        self._attr_volume_muted = muted

    async def _select_radio(self, url: str, title: str) -> None:
        """Point the device at our self-hosted station descriptor for the given stream."""
        b64 = base64.urlsafe_b64encode(url.encode()).decode()
        descriptor_url = f"{self.mass.streams.base_url}{DESCRIPTOR_ROUTE}?u={b64}&n={quote(title)}"
        content_item = (
            f'<ContentItem source="{RADIO_SOURCE}" type="stationurl" '
            f'location="{escape(descriptor_url)}" sourceAccount="" isPresetable="true">'
            f"<itemName>{escape(title)}</itemName></ContentItem>"
        )
        await self.api.post("/select", content_item)

    async def _update_now_playing(self) -> None:
        """Refresh playback_state / powered / active_source from /now_playing."""
        status, source = await self.api.now_playing()
        self.apply_now_playing(status, source)

    async def _update_volume(self) -> None:
        """Refresh volume_level / volume_muted from /volume."""
        actual, muted = await self.api.volume()
        self.apply_volume(actual, muted)
