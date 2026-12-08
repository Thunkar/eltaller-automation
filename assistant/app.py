"""The house assistant: Home Assistant's conversation agent, answered by Claude.

Home Assistant's webhook_conversation integration POSTs each turn to
/conversation. The payload holds the new message, the conversation so far,
the person's name and the entities exposed to Assist. Claude answers through
the Agent SDK, with the user's Claude subscription. Its only tools are Home
Assistant's MCP server for Assist (/api/mcp/assist), which reaches only the
exposed entities, and the film and show tools in media.py, which use Seerr.
Every built-in tool (shell, files, web) is off.

voice.py runs a second server in the same process, on port 10201: it routes
HA's text-to-speech to Piper, in the voice of each reply's language.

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

from aiohttp import web
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    query,
)

import media
import voice

MODEL = "claude-sonnet-5-5"
EFFORT = "low"  # house commands need little reasoning; low keeps replies fast
MAX_TURNS = 10
TIMEOUT_S = 100  # below the 120 s that HA's agent waits
CONCURRENT = 2  # each query runs a CLI process of a few hundred MB
WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

log = logging.getLogger("assistant")


def build_prompt(payload: dict, now: datetime) -> str:
    """The turn as Claude reads it: time, speaker, entities, history, message."""
    entities = json.loads(payload.get("exposed_entities") or "[]")
    lines = [
        f"Fecha y hora: {WEEKDAYS[now.weekday()]} {now:%Y-%m-%d %H:%M}",
        f"Habla: {payload.get('user_name') or 'desconocido'}",
        "",
        "Entidades expuestas (entity_id | nombre | alias | área | estado):",
    ]
    for e in entities:
        aliases = ", ".join(a for a in e.get("aliases", []) if a != e["name"]) or "-"
        lines.append(
            f"{e['entity_id']} | {e['name']} | {aliases} | {e.get('area_name') or '-'} | {e['state']}"
        )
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


class Assistant:
    def __init__(self) -> None:
        self.password = os.environ["WEBHOOK_PASSWORD"]
        self.tz = ZoneInfo(os.environ["TZ"])
        self.slots = asyncio.Semaphore(CONCURRENT)
        self.options = ClaudeAgentOptions(
            model=MODEL,
            effort=EFFORT,
            system_prompt=(Path(__file__).parent / "prompt.md").read_text(),
            tools=[],  # no built-in tools at all
            mcp_servers={
                "ha": {
                    "type": "http",
                    "url": f"{os.environ['HA_URL']}/api/mcp/assist",
                    "headers": {"Authorization": f"Bearer {os.environ['HA_TOKEN']}"},
                },
                "media": media.build_server(media.Seerr()),
            },
            strict_mcp_config=True,
            allowed_tools=["mcp__ha__*", "mcp__media__*"],
            permission_mode="dontAsk",  # deny anything not allowed above
            setting_sources=[],  # no settings, CLAUDE.md or skills from disk
            max_turns=MAX_TURNS,
            cwd="/tmp",
        )

    def authorized(self, request: web.Request) -> bool:
        token = base64.b64encode(f"homeassistant:{self.password}".encode()).decode()
        given = request.headers.get("Authorization", "")
        return hmac.compare_digest(given.encode(), f"Basic {token}".encode())

    async def answer(self, payload: dict) -> str:
        """Claude's answer to the turn: the text blocks of its messages."""
        prompt = build_prompt(payload, datetime.now(self.tz))
        texts = []
        async with self.slots, asyncio.timeout(TIMEOUT_S):
            async for message in query(prompt=prompt, options=self.options):
                if isinstance(message, AssistantMessage):
                    texts += [
                        b.text.strip()
                        for b in message.content
                        if isinstance(b, TextBlock) and b.text.strip()
                    ]
                elif isinstance(message, ResultMessage):
                    log.info(
                        "done: %s, %d turns, %d ms, $%.4f",
                        message.subtype,
                        message.num_turns,
                        message.duration_ms,
                        message.total_cost_usd or 0,
                    )
                    if message.is_error:
                        raise RuntimeError(message.result or message.subtype)
        return "\n".join(texts)

    async def conversation(self, request: web.Request) -> web.StreamResponse:
        if not self.authorized(request):
            raise web.HTTPUnauthorized()
        payload = await request.json()
        log.info("%s: %s", payload.get("user_name"), payload["query"])
        started = time.monotonic()
        try:
            output = await self.answer(payload)
            log.info("reply after %.1f s: %s", time.monotonic() - started, output)
        except Exception:
            log.exception("query failed after %.1f s", time.monotonic() - started)
            output = "Lo siento, no he podido responder. Mira el registro del asistente."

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


async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    assistant = Assistant()
    app = web.Application()
    app.router.add_post("/conversation", assistant.conversation)
    app.router.add_get("/health", health)
    app.cleanup_ctx.append(voice.serve)
    web.run_app(app, port=8095, access_log=None)


if __name__ == "__main__":
    main()
