"""The house assistant: Home Assistant's conversation agent, answered by Claude.

Home Assistant's webhook_conversation integration POSTs each turn to
/conversation. The payload holds the new message, the conversation so far,
the person's name and the entities exposed to Assist. Claude answers through
the Agent SDK, with the user's Claude subscription. Its only tools are Home
Assistant's MCP server for Assist (/api/mcp/assist), which reaches only the
exposed entities, the film and show tools in media.py, which use Seerr, and
house.py's tools, which read any sensor, manage Claude's own automations,
add calendar events, create to-do lists and keep the family's notes
(memories). The only built-in tool is WebSearch. Search results and calendar
events can come from strangers. So after a search the turn may only read, and
after it reads a calendar it may only read or add an event (after_strangers).
WebFetch stays off: a fetched URL could carry the house's data out. Each
turn's prompt lists the notes.

Some entities carry a note for Claude in voice/house.yaml, such as which
speaker plays music by default. compose.yaml mounts voice/ read-only at
/config, and each turn lists the notes of the exposed entities. The same file
gives the Spanish name of the room that the person speaks from: the area of
the device that Home Assistant names in the payload. A phone has none.

Each turn runs in its own Claude Code process. One process always waits,
started in advance (Spare), so a turn doesn't wait the 0.7 s that a start
takes on the NAS.

After each turn, the app posts the question, the answer, the tokens used and
the subscription's limits to an HA webhook, for the dashboard's Assistant tab
(homeassistant/packages/assistant.yaml).

The reply is {"output": "..."}, or, when the payload asks for streaming, one
JSON object per line: {"type": "item", "content": "..."} and then
{"type": "end"}. docs/assistant.md describes the setup.
"""

import asyncio
import base64
import hmac
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
import yaml
from aiohttp import web
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    RateLimitEvent,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

import house
import media

# Haiku answered read-only questions in a median 2.9 s, Sonnet 5.5 in 3.9 s,
# with answers as good (2026-12-14). Sonnet is the fallback if Haiku errs.
HOUSE_FILE = Path("/config/house.yaml")  # voice/house.yaml
MODEL = "claude-haiku-5-5"
EFFORT = "low"  # house commands need little reasoning; low keeps replies fast
MAX_TURNS = 10
TIMEOUT_S = 100  # below the 120 s that HA's agent waits
CONCURRENT = 2  # each query runs a CLI process of a few hundred MB
# A waiting Claude Code process is replaced after this long, so its list of
# Home Assistant's tools stays current.
SPARE_MAX_AGE_S = 3600
SILENCE = "SILENCIO"  # Claude's answer when an action needs no reply: HA then says nothing
# The tools that change nothing. After a WebSearch, a turn may use only these.
READ_ONLY = {
    "WebSearch",
    "mcp__ha__homeassistant__GetLiveContext",
    "mcp__ha__llm__GetDateTime",
    "mcp__ha__calendar__get_events",
    "mcp__ha__todo__get_items",
    "mcp__media__search_media",
    "mcp__media__media_status",
    "mcp__media__podcasts_in_progress",
    "mcp__house__find_sensors",
    "mcp__house__list_automations",
    "mcp__house__find_events",
}
# After one of these, a turn may use only READ_ONLY and CREATE_EVENT: an
# invitation can put a stranger's text in a calendar.
CALENDARS = {"mcp__ha__calendar__get_events", "mcp__house__find_events"}
CREATE_EVENT = "mcp__house__create_event"
WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

log = logging.getLogger("assistant")


def exposed(payload: dict) -> list[dict]:
    return json.loads(payload.get("exposed_entities") or "[]")


def media_line(attributes: dict) -> str:
    """What a media player plays, as Claude reads it in the entity list."""
    title = attributes.get("media_title")
    by = attributes.get("media_artist") or attributes.get("media_series_title")
    return " — ".join(x for x in (title, by) if x)


def house_file(path: Path = HOUSE_FILE) -> dict:
    """voice/house.yaml, or nothing when it can't be read."""
    try:
        return yaml.safe_load(path.read_text("utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:  # answer without it, rather than not at all
        log.warning("could not read %s: %s", path, e)
        return {}


def entity_notes(data: dict) -> dict[str, str]:
    """The note for Claude of each entity in voice/house.yaml that has one."""
    return {
        entity_id: str(e["note"])
        for entity_id, e in (data.get("entities") or {}).items()
        if isinstance(e, dict) and e.get("note")
    }


def room(payload: dict, data: dict) -> str | None:
    """The room of the device that heard the person: its Spanish name, and
    the English one that the entity list uses. None: a phone, or no area."""
    area_id = (payload.get("device_info") or {}).get("area_id")
    if not area_id:
        return None
    area = (data.get("areas") or {}).get(area_id) or {}
    name = area.get("name") or area_id
    return f"{area['aliases'][0]} ({name})" if area.get("aliases") else name


def build_prompt(
    payload: dict,
    now: datetime,
    memories: list[dict],
    media: dict[str, str] | None = None,
    notes: dict[str, str] | None = None,
    room: str | None = None,
) -> str:
    """The turn as Claude reads it: time, speaker and their room, the family's
    notes, entities and their notes, history, message. `media` maps a media
    player to what it plays."""
    entities = exposed(payload)
    media = media or {}
    lines = [
        f"Fecha y hora: {WEEKDAYS[now.weekday()]} {now:%Y-%m-%d %H:%M}",
        f"Habla: {payload.get('user_name') or 'desconocido'}",
        f"Habla desde: {room or 'desconocida'}",
    ]
    if memories:
        lines += ["", "Notas que la familia te pidió guardar (id | nota):"]
        lines += [f"{m['id']} | {m['text']}" for m in memories]
    lines += [
        "",
        "Entidades expuestas (entity_id | nombre | alias | área | estado):",
    ]
    for e in entities:
        aliases = ", ".join(a for a in e.get("aliases", []) if a != e["name"]) or "-"
        state = e["state"]
        if playing := media.get(e["entity_id"]):
            state += f" ({playing})"
        lines.append(
            f"{e['entity_id']} | {e['name']} | {aliases} | {e.get('area_name') or '-'} | {state}"
        )
    listed = {e["entity_id"] for e in entities}
    if noted := [(k, v) for k, v in (notes or {}).items() if k in listed]:
        lines += ["", "Notas sobre entidades (entity_id: nota):"]
        lines += [f"{k}: {v}" for k, v in noted]
    history = [
        m for m in payload.get("messages", []) if m["role"] in ("user", "assistant") and m["content"]
    ]
    if history:
        lines += ["", "Conversación hasta ahora:"]
        lines += [
            f"{'Persona' if m['role'] == 'user' else 'Asistente'}: {m['content']}" for m in history
        ]
    lines += ["", "Mensaje nuevo:", payload["query"]]
    return "\n".join(lines)


class Spare:
    """A Claude Code process that starts before the next turn. Starting the
    CLI and its MCP connections takes about 0.7 s on the NAS. Each turn uses
    its own process and closes it, so no turn sees another's context. The
    next process starts after the turn, so its start doesn't slow the turn.
    A second turn at the same time starts its own process."""

    def __init__(self, options: ClaudeAgentOptions) -> None:
        self.options = options
        self.task: asyncio.Task | None = None
        self.born = 0.0

    def start(self) -> None:
        if self.task is None:
            self.born = time.monotonic()
            self.task = asyncio.create_task(self.connect())

    async def connect(self) -> ClaudeSDKClient:
        client = ClaudeSDKClient(self.options)
        await client.connect()
        return client

    async def take(self) -> ClaudeSDKClient:
        task, self.task = self.task, None
        if task is not None:
            try:
                return await task
            except Exception as e:
                log.warning("the waiting Claude Code process failed: %s", e)
        return await self.connect()

    async def retire(self, client: ClaudeSDKClient) -> None:
        """Close a turn's process, then start the next one."""
        try:
            await client.disconnect()
        except Exception as e:
            log.warning("could not close a Claude Code process: %s", e)
        self.start()

    async def close(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            try:
                await (await task).disconnect()
            except Exception as e:
                log.warning("could not close the waiting Claude Code process: %s", e)

    async def refresh(self) -> None:
        """Replace the waiting process when it is too old. Runs forever."""
        while True:
            await asyncio.sleep(60)
            if self.task and self.task.done() and time.monotonic() - self.born > SPARE_MAX_AGE_S:
                await self.close()
                self.start()


class Assistant:
    def __init__(self) -> None:
        self.password = os.environ["WEBHOOK_PASSWORD"]
        self.tz = ZoneInfo(os.environ["TZ"])
        self.slots = asyncio.Semaphore(CONCURRENT)
        self.webhook = f"{os.environ['HA_URL']}/api/webhook/{os.environ['HA_WEBHOOK_ID']}"
        self.reports: set[asyncio.Task] = set()
        ha = house.HA()
        self.ha = ha
        self.memories = house.Memories(ha, self.webhook)
        self.options = ClaudeAgentOptions(
            model=MODEL,
            effort=EFFORT,
            system_prompt=(Path(__file__).parent / "prompt.md").read_text(),
            tools=["WebSearch"],  # no other built-in tool
            mcp_servers={
                "ha": {
                    "type": "http",
                    "url": f"{os.environ['HA_URL']}/api/mcp/assist",
                    "headers": {"Authorization": f"Bearer {os.environ['HA_TOKEN']}"},
                },
                "media": media.build_server(media.Seerr(), media.MusicAssistant()),
                "house": house.build_server(ha, self.memories),
            },
            strict_mcp_config=True,
            allowed_tools=["WebSearch", "mcp__ha__*", "mcp__media__*", "mcp__house__*"],
            hooks={"PreToolUse": [HookMatcher(hooks=[self.after_strangers], on_failure="block")]},
            permission_mode="dontAsk",  # deny anything not allowed above
            setting_sources=[],  # no settings, CLAUDE.md or skills from disk
            max_turns=MAX_TURNS,
            cwd="/tmp",
        )
        self.spare = Spare(self.options)
        self.searched: set[str] = set()  # sessions whose turn used WebSearch
        self.calendars: set[str] = set()  # sessions whose turn read a calendar

    async def after_strangers(self, data: dict, _tool_use_id, _context) -> dict:
        """Refuse a tool that changes something once the turn searched the web or
        read a calendar, so that text from a stranger can't act on the house."""
        tool, session = data["tool_name"], data["session_id"]
        if tool == "WebSearch":
            self.searched.add(session)
        elif tool in CALENDARS:
            self.calendars.add(session)
        if tool in READ_ONLY:
            return {}
        if session in self.searched:
            after, limit = "a web search", "can't change anything"
        elif session in self.calendars and tool != CREATE_EVENT:
            after, limit = "reading a calendar", "can only add an event"
        else:
            return {}
        log.warning("refused %s after %s", tool, after)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"After {after}, this turn {limit}. "
                "Tell the person to ask for the change again.",
            }
        }

    async def media(self, payload: dict) -> dict[str, str]:
        """What each exposed media player that plays or is paused plays. The
        entity list has only the state, so Claude couldn't tell what to move."""
        ids = [
            e["entity_id"]
            for e in exposed(payload)
            if e["entity_id"].startswith("media_player.") and e["state"] in ("playing", "paused")
        ]
        found = {}
        for entity_id in ids:
            try:
                state = await self.ha.call("GET", f"/api/states/{entity_id}")
            except Exception as e:  # answer without it, rather than not at all
                log.warning("could not read %s: %s", entity_id, e)
                continue
            if line := media_line(state.get("attributes") or {}):
                found[entity_id] = line
        return found

    def authorized(self, request: web.Request) -> bool:
        token = base64.b64encode(f"homeassistant:{self.password}".encode()).decode()
        given = request.headers.get("Authorization", "")
        return hmac.compare_digest(given.encode(), f"Basic {token}".encode())

    async def answer(self, payload: dict, turn: dict) -> str:
        """Claude's answer to the turn: its text after the last tool call.
        Text before a tool call is narration ("let me check"), not the
        answer. An answer of SILENCE becomes no answer, and HA says nothing. Adds the turn's tokens and the subscription's limits to
        `turn`."""
        try:
            memories = await self.memories.load()
        except Exception as e:  # answer without the notes, rather than not at all
            log.warning("could not read the notes: %s", e)
            memories = []
        data = house_file()
        prompt = build_prompt(
            payload,
            datetime.now(self.tz),
            memories,
            await self.media(payload),
            entity_notes(data),
            room(payload, data),
        )
        texts, before = [], []
        async with self.slots, asyncio.timeout(TIMEOUT_S):
            client = await self.spare.take()
            try:
                await client.query(prompt)
                async for message in client.receive_response():
                    if isinstance(message, AssistantMessage):
                        if any(isinstance(b, ToolUseBlock) for b in message.content):
                            texts, before = [], before + texts
                        texts += [
                            b.text.strip()
                            for b in message.content
                            if isinstance(b, TextBlock) and b.text.strip()
                        ]
                    elif isinstance(message, RateLimitEvent):
                        # The use of each window of the whole subscription, so
                        # it counts the account's other Claude use too.
                        windows = message.rate_limit_info.raw.get("unifiedWindows") or {}
                        for name in ("five_hour", "seven_day"):
                            if w := windows.get(name):
                                turn[name] = round(100 * w["utilization"], 1)
                                turn[f"{name}_resets"] = datetime.fromtimestamp(
                                    w["resetsAt"], self.tz
                                ).isoformat()
                    elif isinstance(message, ResultMessage):
                        self.searched.discard(message.session_id)
                        self.calendars.discard(message.session_id)
                        usage = message.usage or {}
                        turn["tokens"] = sum(
                            usage.get(k) or 0
                            for k in (
                                "input_tokens",
                                "cache_creation_input_tokens",
                                "cache_read_input_tokens",
                                "output_tokens",
                            )
                        )
                        # What the turn would cost on the API. The subscription
                        # doesn't charge it.
                        turn["cost_usd"] = message.total_cost_usd or 0
                        log.info(
                            "done: %s, %d turns, %d ms, $%.4f",
                            message.subtype,
                            message.num_turns,
                            message.duration_ms,
                            message.total_cost_usd or 0,
                        )
                        if message.is_error:
                            raise RuntimeError(message.result or message.subtype)
            finally:
                await self.spare.retire(client)
        if any(t.strip(" .").upper() == SILENCE for t in texts):
            return ""
        # Rarely, Claude says everything before its last tool call.
        return "\n".join(texts or before)

    async def conversation(self, request: web.Request) -> web.StreamResponse:
        if not self.authorized(request):
            raise web.HTTPUnauthorized()
        payload = await request.json()
        log.info("%s: %s", payload.get("user_name"), payload["query"])
        started = time.monotonic()
        turn = {"person": payload.get("user_name") or "?", "question": payload["query"]}
        try:
            output = await self.answer(payload, turn)
            log.info("reply after %.1f s: %s", time.monotonic() - started, output)
        except Exception:
            log.exception("query failed after %.1f s", time.monotonic() - started)
            output = "Lo siento, no he podido responder. Mira el registro del asistente."
            turn["error"] = True
        turn |= {"answer": output, "seconds": round(time.monotonic() - started, 1)}
        # Report in the background: the reply doesn't wait for it.
        task = asyncio.create_task(self.report(turn))
        self.reports.add(task)
        task.add_done_callback(self.reports.discard)

        # HA's agent asks for a stream when its "Enable response streaming"
        # option is on. The answer is complete by now, so it is one item.
        if not payload.get("stream"):
            return web.json_response({"output": output})
        response = web.StreamResponse(headers={"Content-Type": "application/x-ndjson"})
        await response.prepare(request)
        for item in ({"type": "item", "content": output}, {"type": "end"}):
            await response.write(json.dumps(item).encode() + b"\n")
        await response.write_eof()
        return response

    async def keep_spare(self, _: web.Application):
        """Keep a Claude Code process waiting while the app runs."""
        self.spare.start()
        refresher = asyncio.create_task(self.spare.refresh())
        yield
        refresher.cancel()
        await self.spare.close()

    async def report(self, turn: dict) -> None:
        """Post the turn to HA's webhook, for the Assistant tab."""
        try:
            async with (
                aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s,
                s.post(self.webhook, json=turn) as r,
            ):
                r.raise_for_status()
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("could not report the turn to HA: %s", e)


async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    assistant = Assistant()
    app = web.Application()
    app.router.add_post("/conversation", assistant.conversation)
    app.router.add_get("/health", health)
    app.cleanup_ctx.append(assistant.keep_spare)
    web.run_app(app, port=8095, access_log=None)


if __name__ == "__main__":
    main()
