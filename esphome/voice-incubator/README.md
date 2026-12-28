# Voice Incubator firmware for the Voice PE

These files come from OHF's
[firmware-voice-incubator](https://github.com/OHF-Voice/firmware-voice-incubator),
at the commit in `config/updates.toml`. They are not changed.

| Here | Upstream |
| --- | --- |
| `voice-pe.yaml` | `devices/voice-pe.yaml` |
| `PROTOCOL.md` | `PROTOCOL.md` |
| `LICENSE` | `LICENSE` (Apache 2.0) |
| `../components/voice_incubator/` | `components/voice_incubator/` |
| `../components/loopback/` | `components/loopback/` |

`voice-pe.yaml` loads its components with `path: components`. ESPHome resolves
that path from the main file, `esphome/voice-livingroom.yaml`, so the
components live in `esphome/components/`.

## Update the firmware

1. Clone firmware-voice-incubator at the new commit.
2. Copy the files in the table over the copies here.
3. Put the new commit in `config/updates.toml`.
4. Run `scripts/check-esphome.sh --compile voice-livingroom`.
5. Run `scripts/flash-esphome.sh voice-livingroom`.

The firmware and the `voice-incubator` container in `compose.yaml` speak one
protocol (`PROTOCOL.md`). Update them together when the protocol changes.
