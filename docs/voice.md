# Voice settings

Voice control depends on settings in four systems: Home Assistant, Voice
Incubator, Soniox and Music Assistant. `voice/house.yaml` holds all of them,
and `scripts/voice-sync.sh` makes the live systems match the file. Edit the
file, not the UIs. `docs/assistant.md` explains how a voice request flows,
and why each setting is what it is.

## What the file holds

- **HA's areas:** each area's name and Spanish aliases.
- **HA's entities:** every entity that Assist sees, with its name, Spanish
  aliases, device name and area. `--apply` unexposes any entity that the
  file doesn't list. HA exposes new entities by default, and an exposed
  Echo light ring once came on with "enciende las luces del salón".
- **Notes for Claude:** an entity's `note` goes to Claude with each turn,
  such as which speaker plays music by default. Only the assistant reads
  it: compose.yaml mounts `voice/` into the assistant's container.
- **Voice Incubator:** its settings (speech engines, the agent, the home's
  weather and shopping list), each area's settings (`music_player`,
  `climate`), and its commands. Each command lists only its differences
  from the app's built-in library: `{}` means as built in, and `key+` adds
  to a built-in list. A command missing from the file is removed. An app
  update keeps its own improvements to the built-in parts.
- **Soniox:** the options of HA's Soniox entry, with the context that goes
  to Soniox with each request.
- **Music Assistant:** the players whose *Expose to Home Assistant* setting
  isn't the default, such as the PC's web player.

The UIs keep what the file doesn't hold: Voice Incubator's satellites, wake
words and Piper voices, the HA pipeline, and Music Assistant's other player
settings.

The Echo's *Finished speaking detection* is *default*: HA ends a turn after
about 0.7 s of silence. *Relaxed* (1.25 s) added 0.55 s to every request.

The Echo's *Wake word in request* (its settings page, Voice → Requests) is
on. The Echo then sends "Alexa" to HA with the command. Without it, the Echo
cut the audio where it guessed the wake word ended. When the person spoke
straight on, it often cut off the start of the command, and Soniox heard
nothing. Commands from the Echo now start with "Alexa". Keyword commands
match with it in front. A command matched by its whole example sentence,
such as "para", needs an example with "alexa" in front.

The Echo's wake word is *Alexa (es-ES)*, Amazon's model trained on Spanish
speakers, since 2026-12-18. The model in the firmware was trained on English
and missed many wake words. The Echo's settings page (Models → Download from
Amazon) got the model once, with a sign-in to Amazon. HA's *Wake word* select
on the Echo picks it. *Wake word events* and *Wake clips* are on, so Amazon's
near misses are visible.

The Echo's timers are HA's own, on its `timer_list` entity. Voice Incubator's
timer commands match the request, and Voice Incubator hands the sentence to
HA's own agent, which sets the timer. HA's sentences don't match with "Alexa"
in front, so `voice/incubator-patch.py` removes it first. Alarms aren't on:
Voice Incubator rings them only on its own satellites.

## Run the sync

```sh
scripts/voice-sync.sh              # show the differences, change nothing
scripts/voice-sync.sh --apply      # make the live settings match the file, then test
scripts/voice-sync.sh --pull       # write the live settings into the file
scripts/voice-sync.sh --test       # run the tests only
```

`scripts/deploy.sh` runs the sync as its last step. When a setting changed
in a UI since the last apply or pull, the deploy stops and shows the
change. Run `--pull`, review the diff, and commit. To undo the UI change
instead, deploy with `--force`.

The NAS keeps what was last applied in
`/volume2/docker/voice-sync/applied.json`. The sync compares the live
settings with it to tell a UI edit from a change in the file.

## Tests

`voice/tests.yaml` lists sentences with the command each must match, or
`claude` when the sentence must go to Claude. The sync runs them after each
apply. They are Voice Incubator's test runs: nothing acts, but the play
commands search Music Assistant.

The tests run from the studio's Voice PE. The Echo can't run them, because
its calls carry no area in a test. A salón device therefore needs "del
salón" in a test sentence.

When a fix changes what a sentence does, add the sentence. The exclude
lists especially need tests: a word added to one command often sends
another sentence somewhere new. "Podcast" in the play commands' excludes
made "pon el podcast en el ordenador" turn the PC on.

## Add a device

1. In HA, give the device an English name and an area.
2. Run `scripts/voice-sync.sh`. HA exposes the new entities by default, so
   they show up as differences.
3. In `voice/house.yaml`, add the entities that voice should control.
   Give each one Spanish aliases, with a bare name ("lámpara", "Echo"), so
   that Voice Incubator can pair it with a room ("del salón"). Add
   `own_name_alias: true` for a media player: Claude's media tools find
   players by name.
4. Add a `note` when Claude needs to know how to use the device.
5. Add a Soniox term only for a word that Soniox mishears, such as a name
   ("Jeffrey"). Every term goes to Soniox with each request.
6. Add test sentences for the new device to `voice/tests.yaml`.
7. Run `scripts/voice-sync.sh --apply`. The entities that the file doesn't
   list are unexposed. Commit and deploy.
