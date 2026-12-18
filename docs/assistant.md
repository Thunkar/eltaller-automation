# The house assistant

The family talks to the house through Assist in the Home Assistant app, by
text or by voice. HA answers simple commands itself. Claude answers
everything else. Speech is turned into text and back on the NAS.

## How a request flows

1. A person writes or speaks to Assist in the HA app. The `stt` container
   turns speech into text (see "Voice"). The pipeline *Español* is
   in Spanish, and the pipeline *English* is in English.
2. HA tries its own sentences first ("prefer handling commands locally").
   "Apaga las luces del salón" never leaves the NAS.
3. Anything else goes to the conversation agent *Claude*, from the
   `webhook_conversation` integration. It POSTs the turn to the `assistant`
   container on `127.0.0.1:8094`. The turn holds the message, the
   conversation so far, the person's name, and the exposed entities with
   their states.
4. The container asks Claude, with the Claude subscription. Claude answers
   from the entity list, or acts through HA's MCP server for Assist
   (`/api/mcp/assist`). For films and shows, it uses Seerr (see "Films and
   shows").
5. The reply goes back to the app. After a spoken request, the `tts`
   container also reads the reply aloud. When an action on a device worked
   as asked, Claude answers `SILENCIO`. The container sends an empty reply,
   and HA says nothing. Claude confirms every other change, such as a note,
   an automation or a list item, in a few words.

## What Claude can reach

- The entities exposed to Assist (*Settings → Voice assistants →
  Expose*), to read and to act on. The MCP server for Assist reaches
  nothing else, and the container's HA user is not an admin.
- Every sensor and binary sensor, read-only, through the `find_sensors`
  tool (`assistant/house.py`). It uses the same non-admin user.
- Its own automations (see "Automations"), through a second HA user, which
  is an admin.
- The calendars exposed to Assist: it reads their events, and adds events
  (see "Calendars").
- Seerr, through its API key: search, status and new requests. The key
  could also change Seerr's settings, but the tools only search, read and
  request.
- The lists exposed to Assist (see "Lists").
- The web, through WebSearch only (see "The web"). The container turns off
  every other built-in tool of the Claude Code CLI: no shell, no files and
  no WebFetch. Its other tools are HA's, the three Seerr tools, and the
  tools in `house.py`.
- What Claude receives goes to Anthropic: the messages, the names and
  states of the exposed entities, the sensors and calendar events it
  reads, and the person's name. This is an exception to the local-only rule (README, Rule 1).

Expose an entity only if Claude, and the automations it creates, may
switch it. Car doors, windows and sentry mode, for example, stay unexposed. Sensors are
read-only, so exposing one is safe. Expose the ones people ask about often,
such as the car's battery and range: HA then answers locally, in about 2
seconds, without Claude.

Keep the voice satellites' light rings unexposed. HA exposes new lights by
default, and "enciende las luces del salón" turns on every exposed light in
the room. On 2026-12-17 that command turned on the Echo's ring.

## Settings

- `assistant/prompt.md`: Claude's instructions. The repo is public, so it
  names no person and no private detail.
- `assistant/app.py`: the model (`claude-haiku-5-5`), its effort, and the
  limits: 10 turns, 100 s, 2 requests at a time. Since 2026-12-14 the model
  is Haiku 5.5, which is about 1 s faster per request than Sonnet 5.5. If
  Haiku makes mistakes with actions or automations, change it back to
  `claude-sonnet-5-5`.
- Each turn runs in its own Claude Code process, so no turn sees another's
  context. The app keeps one process started and waiting, because a start
  takes about 0.7 s on the NAS. After each turn, the next process starts.
  The waiting process uses a few hundred MB of memory, and the app replaces
  it every hour, so its list of HA's tools stays current.
- `assistant/house.py`: the sensor tool, the automation tools, the
  calendar tools and the notes.
- `assistant/media.py`: the Seerr tools.
- `homeassistant/packages/assistant.yaml`: scripts for actions that
  Assist has no intent for, such as the car's charge limit. Expose each
  script to Assist: HA turns it into a tool for Claude. Also the
  notification when a requested film is ready.
- Spanish names: each area and each exposed entity has its Spanish names
  as aliases (*Settings → Areas*, and the entity's *Voice assistants*
  settings). Assist matches them without Claude, and Claude names things
  by them. Keep the entity's own name in its alias list: HA stores it as
  an empty entry, and without it Assist no longer matches the name.
- HA keeps the agent's settings, the pipelines, the exposed entities and the
  aliases in `.storage`. HA's backups cover them, not git.

## Automations

Claude creates, lists, replaces and deletes automations with the tools in
`assistant/house.py`. They are ordinary HA automations: they appear in
*Settings → Automations*, and anyone can edit them there. Each id starts
with `assistant_`, and each description says who asked for it and when.
The dashboard's *Assistant* tab lists them.

HA lets only admins create automations. The tools use the token of the HA
user *Assistant automations*, an admin. Nothing else in the container uses
it. Before HA saves an automation, the tool checks it:

- Each step either acts on entities exposed to Assist, notifies the
  phones, waits, or is a condition.
- An action must be in the list `ACTIONS` in `house.py`: common ones such
  as `turn_on`, `set_temperature` or `vacuum.start`. Others, such as
  `vacuum.send_command` or `lock.unlock`, are refused.
- A step's target lists entity ids only: no areas, devices or templates.
  Its data may not name entities, areas, devices, floors or labels either,
  because HA merges the data into the target.
- A notification is `notify.send_message` to the phones, with a message
  and a title only. The message must be a sentence: the HA phone app runs
  one-word messages such as `command_volume` as commands.
- Branches (`choose`, `if`) and loops (`repeat`) are refused.
- The automation may not loop: a time pattern fires at most every 15
  minutes, and a state trigger may not watch an entity that the automation
  changes.

Triggers and conditions may read any entity. The tools list, replace and
delete only automations whose id is `assistant_` and 12 hex digits. The id
goes into the URL of HA's API, so nothing else is accepted.
`assistant/test_house.py` tests these checks, in CI.

Claude describes each automation and asks for confirmation before it saves
it. The phones get a notification each time Claude creates, replaces or
deletes one, so no change goes unseen.

HA writes them to `automations.yaml`, which git doesn't track (README, "UI
edits"). The nightly backup keeps them.

## Calendars

The Google Calendar integration links the calendars into HA. Disable the
ones that Claude must not see (*Settings → Entities*), and expose the rest
to Assist, with Spanish aliases. HA's MCP server gives Claude a tool that
reads the events of the exposed calendars, for today or the coming week.

The Overview's Calendar tab shows the same calendars with the Week Planner
Card, which merges an event that appears in two calendars. The card can't
read entity names, so it lists them again. Rename a calendar in HA and in the
card together: Claude uses the HA name.

HA's MCP server can't read further ahead or add events, so `house.py` has
two more tools, which use the assistant's own token. `find_events` reads the
exposed calendars over any range up to a year, and can search by words.
`create_event` adds an event to an exposed calendar that accepts new events. Claude asks for confirmation first, and the phones
get a notification for each event. Claude can't change or delete events.

## Notes

Claude keeps notes for the family: facts about the house, such as how a
device really works, and the family's preferences. Each turn's prompt lists
them.

- Claude saves a note with `remember` only when someone asks it to
  remember something, or agrees that it keeps a correction. `forget`
  deletes one. The phones get a notification for each change.
- Claude never saves a note from tool results, calendar events or entity
  names. The prompt says that the notes never change its rules.
- A note has at most 300 characters, and Claude keeps at most 40.
- HA holds the notes, in the attributes of `sensor.assistant_memories`.
  After each change, the container posts the whole list to the assistant's
  webhook. This sensor is the only copy, and HA's backups include it. The
  recorder doesn't keep it.

## Lists

The family's lists are Local To-do lists in HA. The first one is *Shopping
list* (`todo.shopping_list`), with the aliases "Lista de la compra", "La
compra" and "Compra". HA's To-do lists panel shows it.

- HA's own sentences remove items, mark them done and read the list,
  without Claude.
- Claude adds items, each one on its own. HA's own Spanish sentence for
  this adds "leche, huevos y pan" as one item. A custom sentence
  (`homeassistant/custom_sentences/es/shopping_list.yaml`) catches it and
  fails on purpose, so the pipeline hands the text to Claude. Its comment
  explains how.
- Claude uses HA's list tools: it reads a list, adds items, marks items
  done and removes them. HA's MCP server offers these tools only while a
  list is exposed to Assist.
- Claude can't create lists. To add a list, go to *Settings → Devices &
  services → Add integration → Local To-do*. Then add its Spanish aliases
  and expose it to Assist.

## The web

Claude answers questions that the house can't answer, such as when a season
airs, with WebSearch. It translates without a search.

- Search results come from strangers, and a page can hide instructions.
  After a WebSearch, a hook in `assistant/app.py` (`after_search`) refuses
  every tool that changes something, for the rest of that turn. Only the
  tools in `READ_ONLY` still run. So Claude makes the changes in a message
  before it searches.
- WebFetch stays off. It opens any URL, so a hidden instruction could make
  it send the house's data to a stranger's server.
- The searches go to Anthropic, like the rest of the turn.

## Films and shows

"Quiero ver X esta noche" makes X available in Jellyfin. It never starts
playback. Claude has three tools, in `assistant/media.py`:

- `search_media` searches Seerr (TMDB) by title. Each match says whether
  it is in Jellyfin, requested or neither. Seerr learns what Jellyfin
  holds every few minutes.
- `media_status` gives one title's status: for a download, its progress
  and estimated time, and for a show, each season.
- `request_media` requests a title. Seerr sends it to Radarr or Sonarr.

The API key acts as Seerr's only user, the family account, so every
request goes in under it. When a request becomes available, or fails,
Seerr calls an HA webhook. The automation in
`homeassistant/packages/assistant.yaml` then notifies every phone with the
HA app. Seerr can't tell who asked, so it can't notify only that person.

## Voice

Two containers in `compose.yaml` give Assist its voice, with a router in
the `assistant` container. HA reaches them through the Wyoming
integration, at `127.0.0.1`.

- `stt` turns speech into text. Its image is `wyoming-whisper`, but with
  `--sherpa-streaming` it runs Kroko streaming models, not Whisper. Kroko
  transcribes while the person speaks. It has a Spanish model and an
  English model, and loads each one on first use. Together they use about
  500 MB.
- `tts` reads replies aloud with Piper. Each pipeline sets its voice:
  `es_ES-davefx-medium` for Spanish, `en_US-lessac-medium` for English.
  Piper downloads a voice the first time a pipeline asks for it.
- The router, `assistant/voice.py`, listens on port 10201, between HA and
  Piper. A pipeline has one voice, but Claude answers in the language of
  the question. The router counts common Spanish and English words in each
  reply. If the reply is in the other language, the router uses that
  language's voice from `VOICES`. On a tie, such as "24 grados", it keeps
  the pipeline's voice.

The Spanish speech model understands clear English too. The *English*
pipeline, chosen in the Assist dialog, transcribes English better.

The NAS's Celeron J4125 has no AVX, and these tests on 2026-12-08 chose
the models:

| Speech-to-text | Time after the audio ends | Memory |
|---|---|---|
| Parakeet TDT 0.6B v3 (the image's default) | 2.2–3.8 s | 1.2 GB |
| Kroko streaming | 0.3–1.0 s | 390 MB |

Both transcribed the test sentences almost word for word. Through the
whole pipeline, measured from the end of a clip with 1 s of silence:

- A command that HA handles itself starts speaking after 1.9 s.
- A request that Claude handles starts speaking after about 6.4 s.

On 2026-12-12, 38 real requests, recorded from the phones over two days,
compared the models again on the NAS. HA's `assist_pipeline:
debug_recording_dir` setting saved the audio. The test sent each clip at
speaking pace:

| Speech-to-text | Time after the audio ends (median, max) | Memory |
|---|---|---|
| Kroko streaming | 0.26 s, 0.62 s | 410 MB |
| Parakeet TDT 0.6B v3 | 1.6 s, 4.0 s | 1.3 GB |
| Qwen3-ASR 0.6B | 26 s, 109 s | 1.2 GB |

- Kroko kept the best results. It sometimes heard "los" for "la luz", and
  it dropped short words such as "Gracias".
- Parakeet returned nothing for three clear commands, such as "Apaga las
  luces". It also heard "presiones" or "personas" for "persianas".
- Qwen3-ASR was the most accurate. It can also listen for HA's names
  (`--hass-token`), but this CPU is far too slow for it.
- The image has no Nemotron model. Kroko ignores name lists.

Piper takes about 1.5–2.5 s for the first sentence of a reply. Of the
Spanish voices, `davefx` was the fastest at good quality. Change a voice in
*Settings → Voice assistants*, on the pipeline.

### Speaking to Assist

- In the living room, say "Okay Nabu" to the Voice PE (docs/devices.md).
- In the HA app, open Assist from the top bar and tap the microphone.
- On Android, set HA as the digital assistant app: *Settings → Apps →
  Default apps → Digital assistant app → Home Assistant*. A long press on
  the power button then opens Assist and starts listening.

## The Assistant tab

After each turn, the container posts it to an HA webhook
(`homeassistant/packages/assistant.yaml`). The post holds the question, the
answer, the tokens, the turn's price on the API, and the subscription's
limits. The post doesn't delay the reply. The dashboard's *Assistant* tab
shows the following:

- The use of the subscription's 5-hour and weekly limits, with their reset
  times. These limits count the whole Claude account, including Claude Code
  and claude.ai. They update only when someone talks to the assistant.
- The tokens and the API price per day. The subscription doesn't charge
  that price. It only shows what the same use would cost on the API.
- The automations Claude created.
- Claude's notes.
- The last 20 turns, newest first. Everyone who can open the dashboard sees
  them. The recorder doesn't keep this sensor, so the turns aren't kept in
  HA's database.

## The Claude token

`claude setup-token` makes a token for the subscription. It lasts one year.
It is in the `api-token` field of the `claude` item in 1Password.

Anthropic's terms allow the subscription for "ordinary, individual usage"
of the Agent SDK. They tell developers of SDK products and services to use
an API key. This assistant serves one household at low volume. Watch
Anthropic's announcements. Move to an API key if the terms change.

To replace the token:

1. Run `claude setup-token` on any machine with Claude Code.
2. Paste the new token into the `api-token` field of the `claude` item.
3. Run `scripts/deploy.sh`.

When the token stops working, every reply says that the assistant could not
answer. `docker logs assistant` shows the error.

## The webhook_conversation integration

Vendored in `homeassistant/custom_components/webhook_conversation` from
[EuleMitKeule/webhook-conversation](https://github.com/EuleMitKeule/webhook-conversation)
1.12.1 (commit a895e40), the release's zip. It has two local changes:

- The manifest pins its requirement as `voluptuous-openapi==0.4.1`. HA
  2026.11 no longer ships that package, so HA installs it from PyPI once,
  into `deps/`.
- `entity.py` encodes tool results with HA's `JSONEncoder`. A local intent
  such as "¿Qué hora es?" leaves a `time` object in the conversation. With
  the plain encoder, the next turn for Claude failed with "Unexpected error
  during intent recognition", and the Voice PE showed a red light.

To update the integration, copy a newer release over it, and keep both
changes.

## Voice settings

`voice/house.yaml` holds the voice settings of HA, Voice Incubator, Soniox
and Music Assistant: aliases, exposure, the app's commands and areas, and
Soniox's context. `docs/voice.md` explains the file, the sync and the tests.
The sections below explain why the settings are what they are. Change them
in the file.

## Soniox speech

Soniox, a cloud service, does the assistant's speech-to-text and
text-to-speech. It runs in Soniox's EU region, at `api.eu.soniox.com`,
since 2026-12-17. The project's key is the 1Password item "soniox". HA's
Soniox entry is *Soniox (European Union)*.

- **Speech-to-text:** Voice Incubator's *Listening* setting is
  `stt.soniox_speech_to_text`, run *always, as you speak*.
  Soniox hears every request while it is said, so its text is ready when
  the speaker stops. Asked only after the speaker stopped, it took
  2.3–3.8 s. For the Voice PE, Voice Incubator still matches commands in
  the audio. A doubtful match runs only when Soniox's text agrees, and with
  no match, it matches Soniox's text.
- **The Echo and the phones** use HA's pipeline *Español: Soniox, Voice
  Incubator, Claude*. Since 2026-12-18 its speech-to-text is
  `stt.soniox_speech_to_text` itself, and Voice Incubator is its
  conversation agent, so the app matches Soniox's text only. Before, the
  pipeline sent the audio to Voice Incubator (`stt.voice_incubator`). The
  app ran its own model over the whole recording after the audio ended and
  matched it twice, which added about 1.3 s to each request. In 28 Echo
  requests, its model changed the outcome twice, both before the Echo sent
  its wake word.
- **App commands:** 80 of the 108 are on. Off, and so left to Claude:
  the queue, repeat and shuffle, a blind position by area,
  scripts, light colour and thermostat mode. With HA Cloud's text, the
  music and blind-position commands acted wrongly. "Pausa" pauses and
  "para" stops.
- **Moving music:** "mueve la música al ordenador", "pasa el podcast al
  Echo del salón" and "lleva esto al salón" move the queue and the position
  (`move_music_device`, `move_music_place`). Besides "música" and
  "canción", they take "reproducción", "podcast", "episodio", "esto" and
  "lo que suena". "Siguiente", "anterior" and "otra" are excluded, so "pasa
  a la siguiente" skips. The device command also takes a room ("al Echo del
  salón"): from another room, the app accepts a salón device only with its
  room. The other music device commands don't, so "pausa el Echo del salón"
  from the studio goes to Claude. "Pon el podcast en el ordenador" plays a
  search for "el podcast", not a move.
- **Podcasts:** the app's play commands exclude "podcast", "episodio",
  "audiolibro", "estaba escuchando", "escuchaba", "a medias", "por donde
  iba" and "donde lo dejé", and "enciende" excludes the first three. The
  app's search doesn't find podcasts, so these go to Claude. Claude's tool
  `podcasts_in_progress` (`assistant/media.py`) lists the episodes left
  halfway in Music Assistant. Played again, an episode resumes where it
  stopped. Music Assistant has one user, `admin`, for the web players and
  HA alike, so progress on the PC resumes on the Echo. Progress in the
  YouTube Music app doesn't count: Music Assistant neither reads nor writes
  it.
- **Claude and music:** the entity list gives each playing or paused music
  player's title and artist (`assistant/app.py`), so Claude knows what plays
  where. The script `script.move_music` (`packages/assistant.yaml`) lets it
  move the music with Music Assistant's `transfer_queue`.
- **Music in the app:** "pon …" and "algo parecido" play without Claude,
  on the Echo, in the salón and in the studio (each area's *music
  player*). The app searches Music Assistant, scores the results against
  what was heard, and plays the closest, or says it found nothing. Device
  words in the sentence ("modo", "tele", "ventilador", "aspiradora",
  "coche"…) are excluded from the play commands, so "pon el modo cine"
  doesn't play a song called "Modo Cine". Those sentences go to Claude.
- **Thermostats:** each room with one has it as its *climate* in the
  app (Areas page): studio, salón, ático, the two children's rooms and the
  main bedroom. "Pon la calefacción a 21", "sube la calefacción" and "¿a
  qué temperatura está el termostato?" act on the room's own. The garage
  has none: the heat pump's zone heats the whole house. A sentence that
  names another room's thermostat goes to Claude. A bare "termostato"
  alias doesn't help: the app then hears the word as both the keyword and
  the name, and turns the thermostat on instead of setting it.
- **"Lámpara" is a name, not "the lights":** the 12 area light commands
  (on, off, brighter, dimmer, brightness, "any light on") accept "luz" and
  "luces" only. With "lámpara" in them, "apaga la lámpara del salón"
  turned off every light in the room. The lamps have the aliases
  "lámpara", "lámpara 1", "lámpara 2" and "segunda lámpara", so the app
  pairs them with "del salón". "Las lámparas" still switches only the first
  lamp: the app's matcher hears the plural as "lámpara".
- **Text-to-speech:** voice `Marta`. Voice Incubator's home-wide voice
  (the Voice PE) and the HA pipeline (the Echo and the phones) both use
  `tts.soniox_text_to_speech`.
- The Echo's *Wake sound* is off, as are the Voice PE's chimes. The light
  ring shows when a satellite listens.
- The Voice PE's media player, `media_player.living_room_voice_media_player`,
  is hidden in HA. Voice Incubator skips hidden entities, so it fetches
  each sentence from Soniox and plays it over the call, as it does Piper.
  On the media player, the device reported the end of a 10 s reply after
  1.7 s. The app then listened for the answer to Claude's question while
  the reply was still playing, and the 8 s window ran out.

The options of the Soniox entry in HA are:

- Model `stt-rt-v6`.
- *Endpoint detection* off: Voice Incubator decides when the speaker
  stops on the Voice PE, and HA does on the Echo.
- *Include house names* off. On, it sends the home's name, the areas, and
  every entity name and alias, people included, with each request.
- A Spanish context: a JSON object with `general`, `text` and `terms`. The
  terms are fixed home words only, such as rooms and "persiana". It holds
  no song or band names, because those could be anything. The text names
  the living room's lights, and the terms hold "los leds": without them,
  Soniox heard "enciende los leds del salón" as "las luces", and all the
  lights came on. The terms also hold "Jeffrey", the vacuum's name, which
  Claude handles. Soniox bills the context's tokens with each request, at
  about 17 times the cost of a short clip's audio. The options form wants
  *TTS sample rate* as text: through the API, send it as a string.

On 2026-12-16, 17 saved requests compared the engines. Soniox v6 with the
context heard "Okay Nabu", "modo cine", "buhardilla" and "Pendulum", which
HA Cloud missed. It missed "Enciende la Navidad" and, once, "¿Qué hora es?".
Voice Incubator recognizes short commands like that one on the NAS.

The *Speech (Soniox)* section of the Assistant tab shows the cost: today,
this month, per service, and per day. `homeassistant/packages/soniox.yaml`
reads Soniox's usage API every 15 minutes, with the key in `secrets.yaml`.

To change the key or the region:

1. Put the new key in 1Password, and point `SONIOX_API_KEY` in
   `config/secrets.env` at it.
2. In HA, reconfigure the Soniox entry with the key and the region. The
   entry keeps its entities and options.
3. For another region, change the usage URL in
   `homeassistant/packages/soniox.yaml`.
4. Run `scripts/deploy.sh`.

### The soniox integration

Vendored in `homeassistant/custom_components/soniox` from
[FrancescoMasaia/ha-soniox](https://github.com/FrancescoMasaia/ha-soniox)
0.4.0 (commit cea2617). It uses only HA's own HTTP client and Soniox's
hosts. It has two local changes in `const.py`:

- The speech-to-text models include `stt-rt-v6`.
- The voices include `Marta`, so HA's pipeline editor shows her.

To update the integration, copy a newer release over it, and keep both
changes.

## Setting it up

1. In HA, create the assistant's user: *Settings → People → Add person*,
   name `Assistant`. Turn on *Allow login*, with username `assistant` and
   a random password. Turn on *Can only log in from the local network*.
   Leave *Administrator* off.
2. Log in to HA as `assistant` in a private browser window. Go to
   *Profile → Security → Long-lived access tokens → Create token*. Then
   log out.
3. In 1Password, create a Login item `assistant` in the `eltaller` vault.
   Add the token as field `ha-token`. Add a random password of letters and
   digits as field `webhook-password`. Add a random string of letters and
   digits as field `ha-webhook-id`.
4. Run `claude setup-token`. Save the token as field `api-token` of a new
   item `claude`.
5. In HA, create a second user, `Assistant automations`, as in step 1, but
   turn on *Administrator*. Create a long-lived token for it, as in step 2.
   Save the token as field `ha-admin-token` of a new 1Password item
   `assistant_automations`.
6. Run `scripts/deploy.sh`. It builds the container on the NAS.
7. In HA, turn on the MCP server: *Settings → System → AI → Model Context
   Protocol → Enable*. Keep its defaults.
8. Add the integration: *Settings → Devices & services → Add integration →
   Webhook Conversation*. Add a conversation agent named `Claude`:
   - Webhook URL: `http://127.0.0.1:8094/conversation`
   - Timeout: 120 s
   - Authentication: basic, username `homeassistant`, the
     `webhook-password` from 1Password
   - Streaming: off
9. In *Settings → Voice assistants*, edit the pipeline. Set the
   conversation agent to `Claude`, and turn on *Prefer handling commands
   locally*.
10. Choose the exposed entities, and give each area and entity its
    Spanish names.
11. Create the voice folders on the NAS. Synology's Docker doesn't create
    bind-mount folders:

    ```sh
    mkdir -p /volume2/docker/stt /volume2/docker/tts
    ```

12. Add the Wyoming integration twice: *Settings → Devices & services →
    Add integration → Wyoming Protocol*, host `127.0.0.1`, port `10300`
    (speech-to-text), then port `10201` (text-to-speech, through the
    router).
13. Edit the pipeline *Home Assistant* and rename it *Español*:
    speech-to-text `faster-whisper` in Spanish, text-to-speech `piper` in
    Spanish with the voice `davefx`.
14. Add a pipeline *English*: language English, conversation agent
    `Claude`, *Prefer handling commands locally* on, speech-to-text
    `faster-whisper`, text-to-speech `piper` with the voice `lessac`.
15. In 1Password, create an item `seerr` in the `eltaller` vault. Add
    Seerr's API key (*Settings → General → API Key*) as field `api-key`.
    Add a random string of letters and digits as field `ha-webhook-id`.
    Then run `scripts/deploy.sh`.
16. In Seerr, go to *Settings → Notifications → Webhook*. Turn it on, and
    set the webhook URL to
    `http://192.168.1.181:8123/api/webhook/<ha-webhook-id>`. Keep the
    default JSON payload. Choose the types *Request Available* and
    *Request Processing Failed*. Use *Test* to check that a notification
    reaches the phones.
17. On each phone, log in to the HA app with the person's own account.
    Set HA as the digital assistant app (see "Speaking to Assist").

## Checking it

- `docker logs assistant` shows each message, the reply, the time it took
  and its cost in API terms. The subscription pays, not that figure.
- A test from the NAS:

  ```sh
  curl -u homeassistant:<webhook-password> -H 'Content-Type: application/json' \
    -d '{"query": "¿Qué temperatura hace en el estudio?", "messages": [], "stream": false}' \
    http://127.0.0.1:8094/conversation
  ```
