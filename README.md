# Bose SoundTouch player provider for Music Assistant

A third-party **player provider** that lets [Music Assistant](https://music-assistant.io)
stream to Bose SoundTouch speakers through their **native API** — including models (such as
the *Wave SoundTouch IV*) whose DLNA support is unreliable: the speaker is discoverable over
DLNA, but pushing to it from Music Assistant frequently errors out or fails to play.

> This is a *player* provider (a playback **target**), not a *music* provider (a source).
> After install it appears under **Settings → Providers / Players**, and your speaker is
> auto‑discovered over mDNS — no manual configuration needed.

## Why this exists

The Wave SoundTouch IV (and some other SoundTouch models) can be added to Music Assistant
over DLNA, but on these units DLNA is unreliable — it frequently fails to start playback
or drops out mid‑track. This provider sidesteps DLNA entirely and talks to the speaker over
its **own native SoundTouch protocol**, which is stable on these units.

If your SoundTouch model also has *working* DLNA, you don't have to choose: Music Assistant
**merges** this native provider and its built‑in DLNA provider into a single player and lets
you pick the transport per device (see *Choosing the output protocol* below).

## Features

- **Auto‑discovery** of SoundTouch speakers on the LAN over mDNS (`_soundtouch._tcp`).
- **Playback** of anything Music Assistant can play (your library, streaming services,
  radio) — delivered to the speaker as a Music Assistant flow stream.
- **Transport control**: play / pause / stop.
- **Volume & mute**, and **power** (standby) control.
- **Realtime state** via the speaker's native event websocket (now‑playing, volume,
  power), with REST polling as a reconciliation fallback.
- **Source‑occupancy awareness**: if you switch the speaker to Bluetooth/AUX/a preset from
  its remote or the Bose app, Music Assistant notices and releases control instead of
  fighting you for it.

## Requirements

- A running Music Assistant server (the standalone Docker image or the Home Assistant
  add‑on), version with Python 3.14+ (same runtime as Music Assistant itself).
- The SoundTouch speaker and the Music Assistant host on the **same LAN/subnet** so mDNS
  discovery works (host networking, not a bridged Docker network).

## Install

The provider is a folder that must be copied into the Music Assistant container's
`.../site-packages/music_assistant/providers/` directory. The included script does this
for you and works for both the **standalone `ghcr.io/music-assistant/server` image** and
the **Home Assistant add‑on** (it auto‑detects the container by image, then by add‑on name,
then by a plain `music-assistant` name).

From a clone of this repo, on the Docker host:

```sh
sh scripts/install_provider.sh
```

Or, once published, without cloning:

```sh
curl -fsSL https://raw.githubusercontent.com/luoxiaohei/music-assistant-soundtouch/main/scripts/install_provider.sh | sh
```

The script detects the container's Python version, copies `soundtouch/` in, and restarts
the container. Override autodetection with `--ma-id <name>` and/or
`--python-version pythonX.Y`. See `--help` for all options.

> **Home Assistant note:** the script runs `docker` against the add‑on container, so it
> must be run somewhere with Docker access to the HA host (e.g. the *Advanced SSH & Web
> Terminal* add‑on with protection mode off). Pass `--ma-id` if autodetection can't find
> the add‑on container.

### After install

1. Open **Settings → Providers** in Music Assistant. A SoundTouch speaker on the LAN is
   auto‑discovered (mDNS) — accept the suggestion, or **Add Provider → Bose SoundTouch**.
2. Play any track or radio station to your discovered SoundTouch player.

### Updating / uninstalling

Re‑run `install_provider.sh` anytime to upgrade. To remove the code:

```sh
sh scripts/uninstall_provider.sh
```

## Choosing the output protocol (native vs DLNA)

Many SoundTouch speakers can also be reached over DLNA. Music Assistant ships a built‑in
DLNA player provider, and it **automatically merges** a device seen by both this native
provider and the DLNA provider into a *single* player (correlating them by MAC/IP address).
You then get one player with a **Preferred Output Protocol** selector:

- **Bose SoundTouch (native)** — the default. Dependable even where DLNA isn't, and provides
  power (standby) control, source‑occupancy awareness, and the native control surface.
- **DLNA** — streams via the built‑in DLNA provider (native gapless / seek / per‑track
  enqueue), while power and the device identity stay on the native player. Music Assistant
  composes the two: you keep the native controls and gain DLNA's streaming features.

So you don't pick one provider over the other — keep both enabled and switch the protocol
per player. On units where DLNA is unreliable (e.g. the *Wave SoundTouch IV*), leave it on
**native** (the default). The DLNA option only appears when Music Assistant's built‑in DLNA
provider is enabled and the device actually answers over DLNA. This provider does **not**
implement DLNA itself — that's the built‑in provider's job, and the merge is handled by
Music Assistant.

## Known issues & notes

- **Persistence across Music Assistant upgrades.** The provider lives inside the
  container's `site-packages`. A `docker restart` keeps it, but **pulling a new image or
  recreating the container wipes it** — just re‑run `install_provider.sh` afterwards. Your
  provider *configuration* (in the persistent data volume) is untouched, so no
  reconfiguration is needed. For a permanent setup, bake a custom image
  `FROM ghcr.io/music-assistant/server:<tag>` that `COPY`s `soundtouch/` into the
  providers directory.
- **Keep the flow sample rate fixed.** The internet‑radio channel delivers one continuous
  stream and cannot survive a mid‑stream restart. Music Assistant's default "smart" flow
  mode restarts the stream whenever a track's sample rate differs from the first track's,
  which would stop playback partway through a mixed‑rate queue. To avoid that, this
  provider defaults the player's **Flow mode sample rate** to a fixed **48 kHz**. You can
  change it under the player's advanced settings, but if you switch it back to *smart* /
  *highest* you may see playback stop mid‑queue — keep it on a fixed rate.
- **Audio quality.** SoundTouch speakers are 16‑bit and play this stream at up to 48 kHz;
  Music Assistant transcodes down to that ceiling rather than upsampling.
- **Prefer DLNA on some devices?** You don't have to disable this provider. Music Assistant
  merges the native and DLNA views of a device into one player — switch the **Preferred
  Output Protocol** to DLNA for that device (see *Choosing the output protocol* above).

## How it works

SoundTouch speakers expose a native REST API on port `8090` and an event websocket on
`8080`. The dependable native push channel is the `LOCAL_INTERNET_RADIO` source: you point
it at a *station URL*, the speaker fetches a small JSON **station descriptor**, and then
plays the inner stream URL.

This provider:

1. discovers speakers over mDNS and registers each as a Music Assistant player,
2. serves the station descriptor itself from a dynamic route on Music Assistant's stream
   server,
3. on play, resolves the Music Assistant flow stream and `/select`s a descriptor pointing
   the speaker at it,
4. maps transport / volume / power to native `/key` and `/volume` calls,
5. tracks state from the 8080 websocket, falling back to polling `/now_playing` and
   `/volume`.

Because the speaker treats the stream as a single internet‑radio station, the player runs
in **flow mode** — Music Assistant handles next/previous/seek through its own queue.

## Development / local testing

Music Assistant only loads providers from its own package `providers/` directory, so to
test against a source checkout, symlink this folder in:

```sh
ln -s "$(pwd)/soundtouch" /path/to/music-assistant/music_assistant/providers/soundtouch
python -m music_assistant --log-level debug   # UI at http://localhost:8095
```

Requires Python 3.14+ and ffmpeg ≥ 6.1 (same as Music Assistant itself).

## Layout

```
soundtouch/
  manifest.json     provider metadata + mdns_discovery
  __init__.py       setup() / get_config_entries()
  provider.py       discovery, lifecycle, descriptor HTTP route
  player.py         play_media + transport/volume/power + state
  api.py            SoundTouch 8090 REST client
  websocket.py      SoundTouch 8080 event listener
  descriptor.py     LOCAL_INTERNET_RADIO station descriptor
  const.py          constants
scripts/
  install_provider.sh
  uninstall_provider.sh
```

## Acknowledgements

The installer's approach — detecting the Music Assistant container and copying a
third‑party provider into it — is modelled on
[**music-assistant-ytmusic**](https://github.com/sproft/music-assistant-ytmusic) by
[@sproft](https://github.com/sproft). Thanks for a clear pattern to follow. (That project
is a *music* provider; this one is a *player* provider, but the install mechanics are the
same.)

## License

Apache‑2.0 (same as Music Assistant).
