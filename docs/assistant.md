# The house assistant

The family talks to the house through Assist in the Home Assistant app, by
text, and later by voice. HA answers simple commands itself. Claude answers
everything else.

## How a request flows

1. A person writes to Assist in the HA app. The pipeline's language is
   Spanish, and English works too.
2. HA tries its own sentences first ("prefer handling commands locally").
   "Apaga las luces del salón" never leaves the NAS.
3. Anything else goes to the conversation agent *Claude*, from the
   `webhook_conversation` integration. It POSTs the turn to the `assistant`
   container on `127.0.0.1:8095`. The turn holds the message, the
   conversation so far, the person's name, and the exposed entities with
   their states.
4. The container asks Claude, with the Claude subscription. Claude answers
   from the entity list, or acts through HA's MCP server for Assist
   (`/api/mcp/assist`).
5. The reply goes back to the app.

## What Claude can reach

- Only the entities exposed to Assist (*Settings → Voice assistants →
  Expose*). The MCP server for Assist reaches nothing else, and the
  container's HA user is not an admin.
- No shell, files or web: the container turns off every built-in tool of
  the Claude Code CLI. Its only tools are HA's.
- What Claude receives goes to Anthropic: the messages, the names and
  states of the exposed entities, and the person's name. This is an
  exception to the local-only rule (README, Rule 1).

Expose an entity only if Claude may switch it. Car doors and windows, for
example, stay unexposed.

## Settings

- `assistant/prompt.md`: Claude's instructions. The repo is public, so it
  names no person and no private detail.
- `assistant/app.py`: the model (`claude-sonnet-5-5`), its effort, and the
  limits: 10 turns, 100 s, 2 requests at a time.
- `homeassistant/packages/assistant.yaml`: scripts for actions that
  Assist has no intent for, such as the car's charge limit. Expose each
  script to Assist: HA turns it into a tool for Claude.
- Spanish names: each area and each exposed entity has its Spanish names
  as aliases (*Settings → Areas*, and the entity's *Voice assistants*
  settings). Assist matches them without Claude, and Claude names things
  by them. Keep the entity's own name in its alias list: HA stores it as
  an empty entry, and without it Assist no longer matches the name.
- HA keeps the agent's settings, the pipeline, the exposed entities and the
  aliases in `.storage`. HA's backups cover them, not git.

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
1.12.1 (commit a895e40), the release's zip. One local change: the manifest
pins its requirement as `voluptuous-openapi==0.4.1`. HA 2026.11 no longer
ships that package, so HA installs it from PyPI once, into `deps/`. To
update the integration, copy a newer release over it, and keep the pin.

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
   digits as field `webhook-password`.
4. Run `claude setup-token`. Save the token as field `api-token` of a new
   item `claude`.
5. Run `scripts/deploy.sh`. It builds the container on the NAS.
6. In HA, turn on the MCP server: *Settings → System → AI → Model Context
   Protocol → Enable*. Keep its defaults.
7. Add the integration: *Settings → Devices & services → Add integration →
   Webhook Conversation*. Add a conversation agent named `Claude`:
   - Webhook URL: `http://127.0.0.1:8095/conversation`
   - Timeout: 120 s
   - Authentication: basic, username `homeassistant`, the
     `webhook-password` from 1Password
   - Streaming: off
8. In *Settings → Voice assistants*, edit the pipeline. Set the
   conversation agent to `Claude`, and turn on *Prefer handling commands
   locally*.
9. Choose the exposed entities, and give each area its Spanish names.
10. On each phone, log in to the HA app with the person's own account.
    Open Assist from the app's top bar.

## Checking it

- `docker logs assistant` shows each message, the reply, the time it took
  and its cost in API terms. The subscription pays, not that figure.
- A test from the NAS:

  ```sh
  curl -u homeassistant:<webhook-password> -H 'Content-Type: application/json' \
    -d '{"query": "¿Qué temperatura hace en el estudio?", "messages": [], "stream": false}' \
    http://127.0.0.1:8095/conversation
  ```
