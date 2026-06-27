"""Constants for the Bose SoundTouch player provider."""

from __future__ import annotations

DOMAIN = "soundtouch"

# mDNS service type the SoundTouch devices advertise (REST port 8090).
SOUNDTOUCH_MDNS_TYPE = "_soundtouch._tcp.local."

# native API ports
DEFAULT_REST_PORT = 8090
DEFAULT_WS_PORT = 8080  # native event websocket port (see websocket.py)

# dynamic route on the MA stream server that serves station descriptors
DESCRIPTOR_ROUTE = "/soundtouch/descriptor"

# the dependable native music push channel (DLNA is flaky on some units): a
# self-hosted LOCAL_INTERNET_RADIO station descriptor (see descriptor.py)
RADIO_SOURCE = "LOCAL_INTERNET_RADIO"

# sender attribute used on /key commands (mirrors the SoundTouch app)
KEY_SENDER = "Gabbo"
