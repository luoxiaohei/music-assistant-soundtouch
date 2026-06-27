"""Self-hosted station descriptor for the SoundTouch LOCAL_INTERNET_RADIO source."""

from __future__ import annotations

from typing import Any


def radio_descriptor(stream_url: str, name: str) -> dict[str, Any]:
    """
    Build the JSON station descriptor the SoundTouch LOCAL_INTERNET_RADIO source expects.

    The device fetches the station URL and expects this descriptor back (not raw audio),
    then plays the inner ``streamUrl``.

    :param stream_url: The real audio stream URL the device should play.
    :param name: Display title for the station.
    """
    clean_url = stream_url.replace('"', "")
    return {
        "artist": {},
        "audio": {
            "hasPlaylist": True,
            "isRealtime": True,
            "streamUrl": clean_url,
            "streams": [{"hasPlaylist": True, "isRealtime": True, "streamUrl": clean_url}],
        },
        "imageUrl": "",
        "name": name.replace('"', ""),
        "streamType": "liveRadio",
    }
