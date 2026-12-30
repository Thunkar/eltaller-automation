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
  Echo light ring once came on with "enciende las luces del salón". To-do
  lists are the exception: the family creates them by voice, so the sync
  leaves a list that the file doesn't name as it is. `--pull` doesn't add
  it to the file either, because the repo is public.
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

The house has four Echos, with the same voice settings: the living room's
(Echo Dot 5th generation, with a clock), the kitchen's (Echo Dot 5th
generation), the main bedroom's (Echo Dot 4th generation) and the attic's
(Echo Pop). "The Echo" below means each of them. They run hassmic on rooted
Fire OS, without Amazon's cloud. When several hear "Alexa", they agree on the
one that answers.

The clock Echo runs our own build of hassmic, from pull request 417 of
echo-dot-assist. A build with `STUBS=1`, which is how the project's CI
builds, leaves the clock blank. Keep *online updates* off on that Echo.

The Echo Pop also runs our own build, from pull request 448, on the unlock
of pull request 25 of gamer-firebreak. No release has the Pop yet. Keep
*online updates* off on it too.

The Echo's *Finished speaking detection*, a select on its device in HA, is
*relaxed* since 2026-12-22: HA ends a turn after 1.25 s of silence. HA's
speech detector often misses high voices, and counts what it misses as
silence. With *default* (0.7 s) it stopped some requests while the person
still spoke. On that day's recordings it knew 27% of the loud speech in one
high voice, and 79% in low voices. More volume made no difference. *Relaxed*
adds 0.55 s to every request.

*Relaxed* was not enough: on 2026-12-27 HA cut three long requests in the
kitchen while the person still spoke. The silence adds up over the whole
sentence, and only 1 s of unbroken speech clears it. HA has no setting for
this. `homeassistant/custom_components/eltaller_voice` changes two values in
HA's code, for every pipeline:

| Value | HA | Here |
|---|---|---|
| Score that counts as speech during a command | 0.5 | 0.35 |
| Unbroken speech that clears the silence so far | 1 s | 0.3 s |

In a simulation on the saved recordings, the three requests get 1 to 1.9 s
more. Requests that end in a true pause take 0.08 s more (median), and 1 s
more at worst. With a score of 0.3 or less, the kitchen's noise counted as
speech, and one request ran on for 12 s.

If an HA update changes that code, the component does not load.
`scripts/check-homeassistant.sh` then fails, and the deploy stops. Check the
two values against the new code.

Keep *End of request*, on the Echo's settings page, off. It can only end a
request sooner than HA does.

The Echo's *Wake word in request* (its settings page, Voice → Requests) is
on. The Echo then sends "Alexa" to HA with the command. Without it, the Echo
cut the audio where it guessed the wake word ended. When the person spoke
straight on, it often cut off the start of the command, and Soniox heard
nothing. Commands from the Echo now start with "Alexa".
`voice/incubator-patch.py` leaves it out before the app matches the command.
With it in front, longer commands matched nothing and went to Claude.

Soniox's context names "¿qué hora es?" since 2026-12-26. In the kitchen's
noise, Soniox heard the phrase as "gracias" when it was said fast. On the
recordings of that day, the hint corrected 4 of 6 such requests, and a real
"gracias" in the same noise stayed "gracias".

For a sentence that matches no command, the app compared its meaning with
every command's, to suggest one. That took about 1 s, and Claude answers
those sentences anyway. The patch skips it, except for sentences with a word
such as "nada" or "déjalo", which may mean "never mind".

The Echo's wake word is *Alexa (es-ES)*, Amazon's model trained on Spanish
speakers, since 2026-12-18. The model in the firmware was trained on English
and missed many wake words. The Echo's settings page (Models → Download from
Amazon) got the model once, with a sign-in to Amazon. HA's *Wake word* select
on the Echo picks it. *Wake word events* and *Wake clips* are on, so Amazon's
near misses are visible.

The Echo's timers are HA's own, on its `timer_list` entity. Voice Incubator's
timer commands match the request, and Voice Incubator hands the sentence to
HA's own agent, which sets the timer. HA's sentences don't match with "Alexa"
in front either, so the patch removes it there too.

Alarms are Voice Incubator's, for the Echo and the Voice PE alike: "pon una
alarma a las 9 y media", "¿qué alarmas tengo?", "cancela la alarma". Each
alarm is an event on HA's *Voice Incubator* calendar, so it survives a
restart and can repeat. It belongs to the room where it was set, and rings on
that room's speakers. The app itself rings only the Voice PE. For the Echo,
`voice/incubator_echo.py` starts a one-second timer on the Echo's
`timer_list` when the alarm is due, and the Echo rings. "Alexa, para" and
"Alexa, para la alarma" stop the ring, and an alarm that repeats stays set.
The Echo rings for as long as its settings page says (*Voice → Timers →
Timers ring for*, 1 minute by default). A phone is in no room, so there the
app answers that it can't set alarms.

## Sessions

Voice Incubator's *Sessions* page shows each request, from the Voice PE, the
Echo and the phones. It keeps the audio of the last 200, on the NAS only.
For the Echo and the phones, a session holds the command's audio, Soniox's
text and timing, the match and the answer. A request in which Soniox heard
nothing is there too. The Echo's wake word isn't: the Echo checks it itself,
and its own page has the wake clips.

## Run the sync

```sh
scripts/voice-sync.sh              # show the differences, change nothing
scripts/voice-sync.sh --apply      # make the live settings match the file, then test
scripts/voice-sync.sh --pull       # write the live settings into the file
scripts/voice-sync.sh --test       # run the tests only
```

`scripts/deploy.sh` runs the sync as its last step. When a setting changed
in a UI since the last apply or pull, the deploy stops and shows the
change. Run `--pull`, review the diff, and merge it. To undo the UI change
instead, run `scripts/deploy.sh --force` from another machine.

A new entity doesn't stop the deploy. HA exposes it by itself, for example the
motion sensor of a new camera, and the deploy unexposes it again if the file
doesn't list it. An entity with an alias does stop it, because someone gave it
that alias.

The NAS keeps what was last applied in
`/volume2/docker/voice-sync/applied.json`. The sync compares the live
settings with it to tell a UI edit from a change in the file.

## Tests

`voice/tests.yaml` lists sentences with the command each must match, or
`claude` when the sentence must go to Claude. The sync runs them after each
apply. They are Voice Incubator's test runs: nothing acts, but the play
commands search Music Assistant.

CI runs them on every pull request, with `scripts/check-voice.sh`: in the
app's image, with our patches and the file's names and commands, but without
HA and the speech models. A wrong match fails the pull request, before the
settings reach the house. It guesses what the file doesn't hold, such as what
a light can do, so the sync's run on the real app stays the last word. A test
with `live: true` runs only there.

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
3. In `voice/house.yaml`, add the entities that voice should control. Give
   each one Spanish aliases, with a bare name ("lámpara", "Echo"), so that
   Voice Incubator can pair it with a room ("del salón"). Add
   `own_name_alias: true` for a media player: Claude's media tools find
   players by name. A child's room also has the child's name as an alias: "la
   persiana de Amelia". Without it, the command ignored the name and moved the
   blind of the speaker's room (2026-12-27).
4. Add a `note` when Claude needs to know how to use the device.
5. Add a Soniox term only for a word that Soniox mishears, such as a name
   ("Jeffrey"). Every term goes to Soniox with each request.
6. Add test sentences for the new device to `voice/tests.yaml`.
7. Run `scripts/voice-sync.sh --apply`. The entities that the file doesn't
   list are unexposed. Commit and deploy.
