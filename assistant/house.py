"""Claude's own tools for Home Assistant: read any sensor, and manage the
automations that Claude creates.

HA's MCP server for Assist reaches only the exposed entities. find_sensors
reads every sensor and binary sensor, with the assistant's own token, which
is not an admin.

HA lets only admins create automations, so the automation tools use a second
token, of the HA user "Assistant automations". Before HA saves anything,
check_actions() limits what an automation may do: its actions may only act
on entities exposed to Assist, or notify the phones. Triggers and conditions
may read any entity. Each automation's id starts with "assistant_", and the
tools list, replace and delete only those.
"""

import json
import os
import re
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from claude_agent_sdk import create_sdk_mcp_server, tool

PREFIX = "assistant_"
SENSOR_DOMAINS = ("sensor", "binary_sensor")
# The keys an action step may have, by the kind of step.
STEP_KEYS = {
    "action": {"action", "target", "data", "alias"},
    "delay": {"delay", "alias"},
    "wait_for_trigger": {"wait_for_trigger", "timeout", "continue_on_timeout", "alias"},
    "wait_template": {"wait_template", "timeout", "continue_on_timeout", "alias"},
    "condition": None,  # a condition step: any condition's keys
}
TEMPLATE = re.compile(r"{{|{%")


class HAError(Exception):
    pass


class HA:
    def __init__(self) -> None:
        self.url = os.environ["HA_URL"]
        self.token = os.environ["HA_TOKEN"]
        self.admin_token = os.environ["HA_ADMIN_TOKEN"]
        self.tz = ZoneInfo(os.environ["TZ"])

    async def call(self, method: str, path: str, admin: bool = False, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.admin_token if admin else self.token}"}
        async with (
            aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as s,
            s.request(method, self.url + path, **kwargs) as r,
        ):
            body = await r.json(content_type=None) if r.content_length != 0 else None
            if r.status >= 400:
                message = body.get("message") if isinstance(body, dict) else None
                raise HAError(message or f"HTTP {r.status}")
            return body

    async def states(self) -> list[dict]:
        return await self.call("GET", "/api/states")

    async def ws(self, *commands: str) -> list[Any]:
        """The results of WebSocket commands, as admin. Some data, such as
        what is exposed to Assist, has no REST API."""
        results = []
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s,
            s.ws_connect(self.url + "/api/websocket") as ws,
        ):
            await ws.receive_json()  # auth_required
            await ws.send_json({"type": "auth", "access_token": self.admin_token})
            if (await ws.receive_json())["type"] != "auth_ok":
                raise HAError("the admin token was refused")
            for n, command in enumerate(commands, 1):
                await ws.send_json({"id": n, "type": command})
                reply = await ws.receive_json()
                if not reply.get("success"):
                    raise HAError(str(reply.get("error")))
                results.append(reply["result"])
        return results

    async def targets(self) -> tuple[set[str], set[str]]:
        """The entities exposed to Assist, and the phones' notify entities."""
        exposed, registry = await self.ws("homeassistant/expose_entity/list", "config/entity_registry/list")
        return (
            {e for e, to in exposed["exposed_entities"].items() if to.get("conversation")},
            {
                r["entity_id"] for r in registry
                if r["platform"] == "mobile_app" and r["entity_id"].startswith("notify.")
            },
        )

    def when(self, iso: str) -> str:
        return f"{datetime.fromisoformat(iso).astimezone(self.tz):%Y-%m-%d %H:%M}"


def text(s: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": s}], "is_error": error}


def as_list(x: Any) -> list:
    return x if isinstance(x, list) else [x]


def check_actions(actions: Any, exposed: set[str], phones: set[str]) -> list[str]:
    """What is wrong with the actions, if anything. A step either calls an
    action on exposed entities or notifies phones, waits, or is a condition.
    No branches, loops or templates that pick a target."""
    if not isinstance(actions, list) or not actions:
        return ["actions must be a non-empty list of steps"]
    problems = []
    for n, step in enumerate(actions, 1):
        kind = next((k for k in STEP_KEYS if isinstance(step, dict) and k in step), None)
        if kind is None:
            problems.append(f"step {n}: only action, delay, wait and condition steps are allowed")
            continue
        allowed = STEP_KEYS[kind]
        if allowed and set(step) - allowed:
            problems.append(f"step {n}: keys not allowed: {', '.join(sorted(set(step) - allowed))}")
        if kind != "action":
            continue
        name, target, data = step["action"], step.get("target") or {}, step.get("data") or {}
        if not isinstance(name, str) or TEMPLATE.search(name) or "." not in name:
            problems.append(f"step {n}: the action must be a plain name such as light.turn_on")
            continue
        if not isinstance(target, dict) or set(target) - {"entity_id"} or TEMPLATE.search(json.dumps(target)):
            problems.append(f"step {n}: the target may only list entity ids, without templates")
            continue
        if not isinstance(data, dict) or "entity_id" in data:
            problems.append(f"step {n}: put entities in the target, not in data")
            continue
        domain, service = name.split(".", 1)
        entities = as_list(target.get("entity_id") or [])
        if domain == "notify":
            # notify.send_message to phone entities, or the legacy notify.mobile_app_<phone>.
            ok = (service == "send_message" and entities and set(entities) <= phones) or (
                service.startswith("mobile_app_") and not entities
            )
            if not ok:
                problems.append(f"step {n}: notifications may only go to the phones: {', '.join(sorted(phones))}")
        elif domain == "script" and service not in ("turn_on", "turn_off", "toggle"):
            if f"script.{service}" not in exposed:
                problems.append(f"step {n}: script.{service} is not exposed to Assist")
        elif not entities:
            problems.append(f"step {n}: {name} needs target.entity_id")
        else:
            for e in entities:
                if e not in exposed:
                    problems.append(f"step {n}: {e} is not exposed to Assist")
                elif e.split(".")[0] != domain:
                    problems.append(f"step {n}: {name} can't act on {e}")
    return problems


def build_server(ha: HA):
    @tool(
        "find_sensors",
        "Read Home Assistant's sensors and binary sensors, including those not "
        "exposed to you: car, vacuum, energy, WiFi, weather and others. Names are "
        "in English. Give English words to search entity ids and names (all words "
        "must match), or no words to list every sensor.",
        {
            "type": "object",
            "properties": {"words": {"type": "string", "description": "English words, such as 'car battery'"}},
        },
    )
    async def find_sensors(args: dict) -> dict:
        try:
            states = await ha.states()
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant failed: {e}", error=True)
        words = (args.get("words") or "").lower().split()
        lines = []
        for s in states:
            e, a = s["entity_id"], s["attributes"]
            name = a.get("friendly_name", "")
            if e.split(".")[0] not in SENSOR_DOMAINS or not all(w in f"{e} {name}".lower() for w in words):
                continue
            kind = f" ({a['device_class']})" if a.get("device_class") else ""
            unit = f" {a['unit_of_measurement']}" if a.get("unit_of_measurement") else ""
            lines.append(f"{e} | {name}{kind} | {s['state']}{unit} | since {ha.when(s['last_changed'])}")
        return text("\n".join(lines) or "No sensor matches. Try other words, or none to list them all.")

    @tool(
        "list_automations",
        "List the automations you created, with their id, state (on or off), last "
        "run and full configuration. Other automations are not listed.",
        {"type": "object", "properties": {}},
    )
    async def list_automations(args: dict) -> dict:
        try:
            mine = [
                s for s in await ha.states()
                if s["entity_id"].startswith("automation.")
                and str(s["attributes"].get("id", "")).startswith(PREFIX)
            ]
            lines = []
            for s in mine:
                config = await ha.call("GET", f"/api/config/automation/config/{s['attributes']['id']}", admin=True)
                last = s["attributes"].get("last_triggered")
                lines.append(
                    f"{s['attributes']['id']} | {s['entity_id']} | {s['state']} | "
                    f"last run {ha.when(last) if last else 'never'} | {json.dumps(config, ensure_ascii=False)}"
                )
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant failed: {e}", error=True)
        return text("\n".join(lines) or "You haven't created any automation.")

    @tool(
        "create_automation",
        "Create a Home Assistant automation, or replace one you created (give its "
        "id). Use HA's automation format: triggers and conditions as in the "
        "automation editor's YAML, as JSON. Triggers and conditions may use any "
        "entity. Actions are a list of simple steps: {action, target: {entity_id}, "
        "data} on entities exposed to you, notify.send_message to the phones' notify "
        "entities, delay, wait_for_trigger, wait_template or a condition. No choose, "
        "if, repeat, or templates in targets. Confirm with the person first.",
        {
            "type": "object",
            "properties": {
                "alias": {"type": "string", "description": "A short name, in the person's language"},
                "description": {"type": "string", "description": "What it does, in plain words"},
                "requested_by": {"type": "string", "description": "The name of the person who asked"},
                "triggers": {"type": "array", "items": {"type": "object"}},
                "conditions": {"type": "array", "items": {"type": "object"}},
                "actions": {"type": "array", "items": {"type": "object"}},
                "mode": {"type": "string", "enum": ["single", "restart", "queued", "parallel"]},
                "replace_id": {"type": "string", "description": "The id of your automation to replace"},
            },
            "required": ["alias", "description", "requested_by", "triggers", "actions"],
        },
    )
    async def create_automation(args: dict) -> dict:
        replace = args.get("replace_id")
        if replace and not replace.startswith(PREFIX):
            return text(f"You can only replace your own automations, whose id starts with {PREFIX}.", error=True)
        try:
            exposed, phones = await ha.targets()
            problems = check_actions(args["actions"], exposed, phones)
            if problems:
                return text("Not created:\n" + "\n".join(problems), error=True)
            automation_id = replace or PREFIX + uuid.uuid4().hex[:12]
            today = datetime.now(ha.tz).strftime("%Y-%m-%d")
            config = {
                "id": automation_id,
                "alias": args["alias"],
                "description": f"{args['description']} (Created by the assistant for "
                f"{args['requested_by']}, {today}.)",
                "triggers": args["triggers"],
                "conditions": args.get("conditions") or [],
                "actions": args["actions"],
                "mode": args.get("mode") or "single",
            }
            await ha.call("POST", f"/api/config/automation/config/{automation_id}", admin=True, json=config)
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant refused it: {e}", error=True)
        return text(f"{'Replaced' if replace else 'Created'} automation {automation_id}. It is on.")

    @tool(
        "delete_automation",
        "Delete an automation you created, by its id. Confirm with the person first.",
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    )
    async def delete_automation(args: dict) -> dict:
        if not args["id"].startswith(PREFIX):
            return text(f"You can only delete your own automations, whose id starts with {PREFIX}.", error=True)
        try:
            await ha.call("DELETE", f"/api/config/automation/config/{args['id']}", admin=True)
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant failed: {e}", error=True)
        return text(f"Deleted automation {args['id']}.")

    return create_sdk_mcp_server(
        name="house",
        tools=[find_sensors, list_automations, create_automation, delete_automation],
    )
