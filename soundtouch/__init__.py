"""
Bose SoundTouch Player Provider for Music Assistant.

Streams audio to Bose SoundTouch speakers via their native REST API (port 8090).
Where DLNA is unreliable (the device is discoverable over DLNA but errors out when
Music Assistant pushes to it), the dependable native push channel is the
LOCAL_INTERNET_RADIO source fed with a self-hosted JSON station descriptor that this
provider serves itself.

Speakers are discovered over mDNS. Realtime state (now-playing, volume) is driven by
the device's native 8080 event websocket, with REST polling as a reconciliation net.
Transport/volume/power map to native /key and /volume calls.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .provider import SoundTouchPlayerProvider

if TYPE_CHECKING:
    from music_assistant_models.config_entries import ConfigEntry, ConfigValueType, ProviderConfig
    from music_assistant_models.enums import ProviderFeature
    from music_assistant_models.provider import ProviderManifest

    from music_assistant.mass import MusicAssistant
    from music_assistant.models import ProviderInstanceType

SUPPORTED_FEATURES: set[ProviderFeature] = set()


async def setup(
    mass: MusicAssistant, manifest: ProviderManifest, config: ProviderConfig
) -> ProviderInstanceType:
    """Initialize provider(instance) with given configuration."""
    return SoundTouchPlayerProvider(mass, manifest, config, SUPPORTED_FEATURES)


async def get_config_entries(
    mass: MusicAssistant,
    instance_id: str | None = None,
    action: str | None = None,
    values: dict[str, ConfigValueType] | None = None,
) -> tuple[ConfigEntry, ...]:
    """
    Return Config entries to setup this provider.

    Devices are discovered automatically over mDNS, so no configuration is required.

    :param mass: The MusicAssistant instance.
    :param instance_id: Id of an existing provider instance (None if new instance setup).
    :param action: Optional action key called from the config entries UI.
    :param values: The (intermediate) raw values for config entries sent with the action.
    """
    # ruff: noqa: ARG001
    return ()
