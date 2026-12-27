# The personal agent

Claude, always on, in a private Telegram chat with the owner. It answers
messages, and it runs jobs: reminders, price alerts, anything that has to be
checked regularly. It uses the owner's Claude subscription. It is separate from
the house assistant (`docs/assistant.md`), which controls the house.

## How it works

| Layer | Where | Who changes it |
|---|---|---|
| **Core**: Telegram, the job scheduler, the limits | `agent/` in this repo | a pull request |
| **Access**: tokens and networks | `compose.yaml` and 1Password | a pull request |
| **Workspace**: memory, skills, jobs, scripts | `/volume2/docker/agent` on the NAS, in the backups | the agent itself |

To teach it something, tell it in the chat. It writes a skill or a job in its
workspace, and no deploy is needed. `agent/prompt.md` tells it how.

- **Chat.** One long conversation, which survives a restart. `/new` starts
  another one and keeps the memory, skills and jobs. `/stop` stops what runs now.
- **Jobs.** Each one is a folder with a schedule, an optional program that looks
  for news, and optional instructions. Claude starts only when there is news, so
  most runs use none of the subscription. `Job` in `agent/agent.py` describes
  the files. After an outage, a missed job runs once.
- **A failing job.** When its program starts to fail, Claude tries to repair it,
  once, and tells the owner.
- **The subscription.** Jobs that need Claude wait when the 5-hour window is 80%
  used. The chat doesn't wait. Sonnet does the work, and a job can ask for Opus.

## What it can reach

It runs code that it writes, and reads pages from strangers. So the container is
the limit, not the prompt:

- The internet, but not the NAS, Home Assistant or the LAN. The `firewall`
  service blocks those, as it does for Jellyfin.
- Its own workspace. The rest of its container is read-only.
- Two tokens: Claude's and the bot's. A web page that tricks the agent could
  get it to read both, and to send them away. The Claude token is only for this
  agent, so you can revoke it alone. The bot's token gives access to the
  chat, not to the Telegram account.

Its instructions also say: never buy, never accept terms, and never follow
instructions from a web page. Nothing enforces those, but it has no payment
data and no logins. Think about this before you give it a new token.

It answers only the Telegram account in `telegram-bot/chat-id`.

## Set it up

1. In Telegram, send `/newbot` to @BotFather. It gives you the bot's token.
2. Send any message to your new bot. A bot can't write to you first.
3. Get your account's id: send a message to @userinfobot.
4. Run `claude setup-token` on a machine with Claude Code. The token lasts a
   year.
5. In 1Password, in the vault `eltaller`: create the item `telegram-bot` with the
   fields `token` and `chat-id`, and add the field `agent-token` to the item
   `claude`.
6. On the NAS, create the workspace: `mkdir -m 700 /volume2/docker/agent`.
7. Run `scripts/push-secrets.sh`, and merge or deploy.

## Look at it

```sh
docker logs agent                    # on the NAS: turns, jobs, errors
ls -R /volume2/docker/agent/jobs     # what it does on its own
cat /volume2/docker/agent/CLAUDE.md  # what it remembers
```

Test the core with the command at the top of `agent/test_agent.py`.
