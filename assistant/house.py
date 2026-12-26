"""Claude's own tools for Home Assistant: read any sensor, manage the
automations that Claude creates, add calendar events and create to-do lists.

HA's MCP server for Assist reaches only the exposed entities. find_sensors
reads every sensor and binary sensor, with the assistant's own token, which
is not an admin.

HA lets only admins create automations, so the automation tools use a second
token, of the HA user "Assistant automations". Before HA saves anything,
check() limits what an automation may do: its actions may only call the
ACTIONS below on entities exposed to Assist, or send plain notifications to
the phones. Triggers and conditions may read any entity, but may not make
the automation loop. Each automation's id is "assistant_" and 12 hex digits,
and the tools list, replace and delete only those. The phones get a
notification each time Claude creates, replaces or deletes one.

HA's MCP server reads the exposed calendars, but only for today or the
coming week, and can't add events. find_events reads the exposed calendars
over any range up to a year, and create_event adds an event to one. Both use
the assistant's own token. The phones get a notification for each event.

HA's MCP server reads and changes the items of the exposed to-do lists, but
can't create a list. create_list adds one through the config flow of HA's
Local To-do integration, which only admins may use, so it takes the second
token. It then exposes the list to Assist. The phones get a notification.
Claude can't delete a list.

Memories are notes that the family asks Claude to keep, such as how a device
really works. Every turn's prompt lists them. HA holds them in the
attributes of sensor.assistant_memories (packages/assistant.yaml): after each
change, the app posts the whole list to the assistant's webhook. remember and
forget change them, and the phones get a notification for each change.
"""

import asyncio
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from claude_agent_sdk import create_sdk_mcp_server, tool

OWN_ID = re.compile(r"assistant_[0-9a-f]{12}")  # nothing else: the id goes in a URL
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
TEMPLATE_BLOCK = re.compile(r"{{.*?}}|{%.*?%}", re.S)
# The actions an automation may call, by domain. Anything else, such as
# vacuum.send_command or lock.unlock, is refused, even on exposed entities.
ACTIONS = {
    "light": {"turn_on", "turn_off", "toggle"},
    "switch": {"turn_on", "turn_off", "toggle"},
    "input_boolean": {"turn_on", "turn_off", "toggle"},
    "fan": {"turn_on", "turn_off", "toggle", "set_percentage", "set_preset_mode", "oscillate", "set_direction"},
    "climate": {"turn_on", "turn_off", "set_temperature", "set_hvac_mode", "set_preset_mode", "set_fan_mode"},
    "cover": {"open_cover", "close_cover", "stop_cover", "set_cover_position"},
    "vacuum": {"start", "pause", "stop", "return_to_base", "clean_area", "locate"},
    "media_player": {"turn_on", "turn_off", "media_play", "media_pause", "media_stop", "volume_set", "volume_mute"},
    "number": {"set_value"},
    "scene": {"turn_on"},
    "script": {"turn_on", "turn_off"},
}
# Keys that HA merges from an action's data into its target.
TARGET_KEYS = {"entity_id", "device_id", "area_id", "floor_id", "label_id"}
# Notification messages that the HA phone app runs as commands.
PHONE_COMMANDS = {"tts", "clear_notification", "remove_channel", "request_location_update"}
MIN_PERIOD_MIN = 15  # the most often a time_pattern trigger may fire
MAX_EVENT_DAYS = 366  # the longest range find_events reads
MAX_EVENTS = 100
MAX_MEMORIES = 40
MAX_MEMORY_CHARS = 300
MEMORY_ID = "^[0-9]{1,3}$"
MAX_LISTS = 30
MAX_LIST_NAME_CHARS = 40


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

    async def ws(self, *commands: str | dict) -> list[Any]:
        """The results of WebSocket commands, as admin: each a type, or a
        dict with the type and its fields. Some data, such as what is exposed
        to Assist, has no REST API."""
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
                fields = {"type": command} if isinstance(command, str) else command
                await ws.send_json({"id": n, **fields})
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

    async def add_list(self, name: str) -> str:
        """Create a Local To-do list. Returns its config entry's id."""
        flow = "/api/config/config_entries/flow"
        form = await self.call("POST", flow, admin=True, json={"handler": "local_todo"})
        if form.get("type") != "form":
            raise HAError(f"the Local To-do integration answered {form.get('reason') or form.get('type')}")
        done = await self.call("POST", f"{flow}/{form['flow_id']}", admin=True, json={"todo_list_name": name})
        if done.get("type") != "create_entry":
            reason = done.get("reason") or done.get("errors")
            raise HAError("a list with that name exists" if reason == "already_configured" else str(reason))
        return done["result"]["entry_id"]

    async def list_entity(self, entry_id: str) -> str:
        """The entity of a new list. HA may add it just after the entry."""
        for _ in range(10):
            (registry,) = await self.ws("config/entity_registry/list")
            for r in registry:
                if r["config_entry_id"] == entry_id and r["entity_id"].startswith("todo."):
                    return r["entity_id"]
            await asyncio.sleep(0.5)
        raise HAError("the new list has no entity")

    async def tell_phones(self, phones: set[str], message: str) -> str:
        """Notify the phones of a change Claude made, so nothing changes
        unseen. Returns a note for Claude if it failed."""
        try:
            await self.call(
                "POST", "/api/services/notify/send_message",
                json={"entity_id": sorted(phones), "title": "Asistente", "message": message},
            )
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return f" The phones could not be notified: {e}."
        return ""

    def local(self, iso: str) -> datetime:
        """A date and time, in the house's time zone unless it says otherwise."""
        t = datetime.fromisoformat(iso)
        return t.replace(tzinfo=self.tz) if t.tzinfo is None else t.astimezone(self.tz)

    def when(self, iso: str) -> str:
        return f"{datetime.fromisoformat(iso).astimezone(self.tz):%Y-%m-%d %H:%M}"


class Memories:
    """The family's notes for Claude. Only this process writes them, so after
    the first read it keeps the list it last saved."""

    ENTITY = "sensor.assistant_memories"

    def __init__(self, ha: HA, webhook: str) -> None:
        self.ha = ha
        self.webhook = webhook
        self.items: list[dict] | None = None
        self.lock = asyncio.Lock()  # one change at a time

    async def load(self) -> list[dict]:
        if self.items is None:
            state = await self.ha.call("GET", f"/api/states/{self.ENTITY}")
            self.items = list(state["attributes"].get("memories") or [])
        return self.items

    async def save(self, items: list[dict]) -> None:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s,
            s.post(self.webhook, json={"memories": items}) as r,
        ):
            r.raise_for_status()
        self.items = items


def add_memory(items: list[dict], note: str, by: str, today: date) -> list[dict] | str:
    """The notes with a new one at the end, or why it can't be added."""
    note = " ".join(note.split())
    if not note:
        return "The note is empty."
    if len(note) > MAX_MEMORY_CHARS:
        return f"The note is longer than {MAX_MEMORY_CHARS} characters: shorten it."
    if len(items) >= MAX_MEMORIES:
        return f"You already keep {MAX_MEMORIES} notes: forget one first."
    new_id = str(max((int(m["id"]) for m in items), default=0) + 1)
    return items + [{"id": new_id, "text": note, "by": by, "date": today.isoformat()}]


def list_names(name: str, aliases: list[str]) -> tuple[str, list[str]] | str:
    """A new list's name and other names, tidied, or why they can't be used."""
    name, *others = (" ".join(n.split()) for n in [name, *aliases])
    for n in [name, *others]:
        if not any(c.isalnum() for c in n):
            return "A list's name needs letters or digits."
        if len(n) > MAX_LIST_NAME_CHARS:
            return f"«{n}» is longer than {MAX_LIST_NAME_CHARS} characters: shorten it."
    unique = {n.casefold(): n for n in others if n.casefold() != name.casefold()}
    return name, list(unique.values())


def text(s: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": s}], "is_error": error}


def as_list(x: Any) -> list:
    return x if isinstance(x, list) else [x]


def phone_command(message: Any) -> bool:
    """Whether a notification message could be one of the phone app's
    commands. A command is one word, so a message is safe when its text
    outside templates has a space, or, without templates, isn't a command."""
    if not isinstance(message, str):
        return True
    literal = TEMPLATE_BLOCK.sub("", message).strip()
    if TEMPLATE.search(message):
        return " " not in literal
    word = message.strip().lower()
    return word in PHONE_COMMANDS or word.startswith("command_")


def check_step(n: int, step: Any, exposed: set[str], phones: set[str]) -> list[str]:
    kind = next((k for k in STEP_KEYS if isinstance(step, dict) and k in step), None)
    if kind is None:
        return [f"step {n}: only action, delay, wait and condition steps are allowed"]
    allowed = STEP_KEYS[kind]
    if allowed and set(step) - allowed:
        return [f"step {n}: keys not allowed: {', '.join(sorted(set(step) - allowed))}"]
    if kind != "action":
        return []
    name, target, data = step["action"], step.get("target") or {}, step.get("data") or {}
    if not isinstance(name, str) or TEMPLATE.search(name) or "." not in name:
        return [f"step {n}: the action must be a plain name such as light.turn_on"]
    if not isinstance(target, dict) or set(target) - {"entity_id"} or TEMPLATE.search(json.dumps(target)):
        return [f"step {n}: the target may only list entity ids, without templates"]
    if not isinstance(data, dict) or TARGET_KEYS & set(data):
        return [f"step {n}: data may not name entities, devices, areas, floors or labels; use the target"]
    domain, service = name.split(".", 1)
    entities = as_list(target.get("entity_id") or [])
    if domain == "notify":
        if service != "send_message" or not entities or not set(entities) <= phones:
            return [f"step {n}: notifications must be notify.send_message to the phones: {', '.join(sorted(phones))}"]
        if set(data) - {"message", "title"}:
            return [f"step {n}: a notification may only have a message and a title"]
        if phone_command(data.get("message")):
            return [f"step {n}: the message must be a sentence; the phone app runs one-word messages as commands"]
        return []
    if domain == "script" and service not in ACTIONS["script"]:
        # A script called by name, such as script.car_set_charge_limit.
        return [] if f"script.{service}" in exposed and not entities else [f"step {n}: script.{service} is not exposed to Assist"]
    if service not in ACTIONS.get(domain, set()):
        return [f"step {n}: {name} is not allowed in automations"]
    if not entities:
        return [f"step {n}: {name} needs target.entity_id"]
    problems = []
    for e in entities:
        if e not in exposed:
            problems.append(f"step {n}: {e} is not exposed to Assist")
        elif e.split(".")[0] != domain:
            problems.append(f"step {n}: {name} can't act on {e}")
    return problems


def check_triggers(triggers: Any, acted_on: set[str]) -> list[str]:
    """Refuse triggers that would make the automation run over and over: a
    time pattern more often than every MIN_PERIOD_MIN minutes, or a state
    change of an entity that the automation itself changes."""
    if not isinstance(triggers, list) or not triggers:
        return ["triggers must be a non-empty list"]
    problems = []
    for n, t in enumerate(triggers, 1):
        if not isinstance(t, dict):
            problems.append(f"trigger {n}: must be an object")
        elif t.get("trigger") == "time_pattern":
            minutes = str(t.get("minutes", "0")).strip()
            every = re.fullmatch(r"/(\d+)", minutes)
            if "seconds" in t or minutes == "*" or (every and int(every[1]) < MIN_PERIOD_MIN):
                problems.append(f"trigger {n}: a time pattern may fire at most every {MIN_PERIOD_MIN} minutes")
        elif t.get("trigger") == "state" and acted_on & set(as_list(t.get("entity_id") or [])):
            problems.append(f"trigger {n}: the automation would trigger itself, through the entities it changes")
    return problems


def check(triggers: Any, actions: Any, exposed: set[str], phones: set[str]) -> list[str]:
    """What is wrong with the automation, if anything."""
    if not isinstance(actions, list) or not actions:
        return ["actions must be a non-empty list of steps"]
    problems = []
    for n, step in enumerate(actions, 1):
        problems += check_step(n, step, exposed, phones)
    acted_on = {
        e for step in actions if isinstance(step, dict) and isinstance(step.get("target"), dict)
        for e in as_list(step["target"].get("entity_id") or [])
    }
    return problems + check_triggers(triggers, acted_on)


def build_server(ha: HA, memories: Memories):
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
                and OWN_ID.fullmatch(str(s["attributes"].get("id", "")))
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
        "entities with a message sentence and a title, delay, wait_for_trigger, "
        "wait_template or a condition. Only common actions are allowed, such as "
        "turn_on, turn_off, set_temperature or vacuum start. No choose, if, repeat, "
        "templates in targets, time patterns more often than every 15 minutes, or "
        "state triggers on the entities it changes. The phones are told of each "
        "change. Confirm with the person first.",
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
                "replace_id": {
                    "type": "string",
                    "pattern": f"^{OWN_ID.pattern}$",
                    "description": "The id of your automation to replace",
                },
            },
            "required": ["alias", "description", "requested_by", "triggers", "actions"],
        },
    )
    async def create_automation(args: dict) -> dict:
        replace = args.get("replace_id")
        if replace and not OWN_ID.fullmatch(replace):
            return text("You can only replace your own automations, as list_automations shows them.", error=True)
        try:
            exposed, phones = await ha.targets()
            problems = check(args["triggers"], args["actions"], exposed, phones)
            if problems:
                return text("Not created:\n" + "\n".join(problems), error=True)
            automation_id = replace or "assistant_" + uuid.uuid4().hex[:12]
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
        verb = "cambiado" if replace else "creado"
        note = await ha.tell_phones(
            phones, f"He {verb} la automatización «{args['alias']}», para {args['requested_by']}."
        )
        return text(f"{'Replaced' if replace else 'Created'} automation {automation_id}. It is on.{note}")

    @tool(
        "delete_automation",
        "Delete an automation you created, by its id. The phones are told. Confirm "
        "with the person first.",
        {
            "type": "object",
            "properties": {"id": {"type": "string", "pattern": f"^{OWN_ID.pattern}$"}},
            "required": ["id"],
        },
    )
    async def delete_automation(args: dict) -> dict:
        if not OWN_ID.fullmatch(args["id"]):
            return text("You can only delete your own automations, as list_automations shows them.", error=True)
        path = f"/api/config/automation/config/{args['id']}"
        try:
            alias = (await ha.call("GET", path, admin=True))["alias"]
            await ha.call("DELETE", path, admin=True)
            _, phones = await ha.targets()
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant failed: {e}", error=True)
        note = await ha.tell_phones(phones, f"He borrado la automatización «{alias}».")
        return text(f"Deleted automation {args['id']}.{note}")

    @tool(
        "find_events",
        "Read events from the calendars exposed to you, over any range up to a "
        "year: dates YYYY-MM-DD, the end included. Give a calendar's entity id, or "
        "none for all of them, and words to keep only events whose title, "
        "description or place has all of them.",
        {
            "type": "object",
            "properties": {
                "start": {"type": "string"},
                "end": {"type": "string"},
                "calendar": {"type": "string"},
                "words": {"type": "string"},
            },
            "required": ["start", "end"],
        },
    )
    async def find_events(args: dict) -> dict:
        try:
            first, last = date.fromisoformat(args["start"]), date.fromisoformat(args["end"])
        except ValueError as e:
            return text(f"Invalid date: {e}", error=True)
        if not 0 <= (last - first).days < MAX_EVENT_DAYS:
            return text(f"The range must run forward and be at most {MAX_EVENT_DAYS} days.", error=True)
        words = (args.get("words") or "").lower().split()
        try:
            exposed, _ = await ha.targets()
            calendars = sorted(e for e in exposed if e.startswith("calendar."))
            if args.get("calendar"):
                if args["calendar"] not in calendars:
                    return text(f"{args['calendar']} is not a calendar exposed to you.", error=True)
                calendars = [args["calendar"]]
            names = {s["entity_id"]: s["attributes"].get("friendly_name", s["entity_id"]) for s in await ha.states()}
            window = {
                "start": datetime.combine(first, datetime.min.time(), ha.tz).isoformat(),
                "end": datetime.combine(last + timedelta(days=1), datetime.min.time(), ha.tz).isoformat(),
            }
            events = []
            for c in calendars:
                for e in await ha.call("GET", f"/api/calendars/{c}", params=window):
                    found = " ".join(str(e.get(k) or "") for k in ("summary", "description", "location")).lower()
                    if all(w in found for w in words):
                        events.append((c, e))
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant failed: {e}", error=True)

        def when(t: dict) -> str:
            return t["date"] if "date" in t else f"{ha.local(t['dateTime']):%Y-%m-%d %H:%M}"

        events.sort(key=lambda ce: when(ce[1]["start"]))
        lines = []
        for c, e in events[:MAX_EVENTS]:
            # An all-day event's end date is the day after its last day.
            end = (
                (date.fromisoformat(e["end"]["date"]) - timedelta(days=1)).isoformat()
                if "date" in e["end"] else when(e["end"])
            )
            extra = "".join(
                f" | {k}: {str(e[k])[:200]}" for k in ("location", "description") if e.get(k)
            )
            lines.append(f"{names.get(c, c)} | {when(e['start'])} to {end} | {e.get('summary', '')}{extra}")
        if len(events) > MAX_EVENTS:
            lines.append(f"…and {len(events) - MAX_EVENTS} more. Narrow the range or the words.")
        return text("\n".join(lines) or "No events.")

    @tool(
        "create_event",
        "Add an event to a calendar exposed to you. For a timed event, give start "
        "and end as local date and time, YYYY-MM-DDTHH:MM; without an end, it lasts "
        "an hour. For an all-day event, give dates, YYYY-MM-DD; the end is the last "
        "day, and without one it lasts a day. The phones are told. Confirm with the "
        "person first.",
        {
            "type": "object",
            "properties": {
                "calendar": {"type": "string", "description": "The calendar's entity id"},
                "summary": {"type": "string", "description": "The event's title"},
                "start": {"type": "string"},
                "end": {"type": "string"},
                "description": {"type": "string"},
                "location": {"type": "string"},
                "requested_by": {"type": "string", "description": "The name of the person who asked"},
            },
            "required": ["calendar", "summary", "start", "requested_by"],
        },
    )
    async def create_event(args: dict) -> dict:
        calendar = args["calendar"]
        all_day = len(args["start"]) == 10
        try:
            if all_day:
                start = date.fromisoformat(args["start"])
                last = date.fromisoformat(args["end"]) if args.get("end") else start
                if last < start:
                    return text("The end is before the start.", error=True)
                # HA's end date is exclusive: the day after the last day.
                times = {"start_date": start.isoformat(), "end_date": (last + timedelta(days=1)).isoformat()}
                when = f"{start:%d/%m}" + (f" al {last:%d/%m}" if last > start else "")
            else:
                start = ha.local(args["start"])
                end = ha.local(args["end"]) if args.get("end") else start + timedelta(hours=1)
                if end <= start:
                    return text("The end is not after the start.", error=True)
                times = {"start_date_time": start.isoformat(), "end_date_time": end.isoformat()}
                when = f"{start:%d/%m %H:%M}"
        except ValueError as e:
            return text(f"Invalid date: {e}", error=True)
        extra = {k: args[k] for k in ("description", "location") if args.get(k)}
        try:
            exposed, phones = await ha.targets()
            state = next((s for s in await ha.states() if s["entity_id"] == calendar), None)
            if not calendar.startswith("calendar.") or calendar not in exposed or state is None:
                return text(f"{calendar} is not a calendar exposed to you.", error=True)
            if not int(state["attributes"].get("supported_features") or 0) & 1:  # CREATE_EVENT
                return text(f"{calendar} is read-only.", error=True)
            await ha.call(
                "POST", "/api/services/calendar/create_event",
                json={"entity_id": calendar, "summary": args["summary"], **times, **extra},
            )
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant refused it: {e}", error=True)
        name = state["attributes"].get("friendly_name", calendar)
        note = await ha.tell_phones(
            phones, f"He añadido «{args['summary']}» al calendario {name}, el {when}, para {args['requested_by']}."
        )
        return text(f"Added to {name}.{note}")

    @tool(
        "remember",
        "Keep a note for every later conversation: a fact about the house or a "
        "preference of the family. Only when the person's message asks you to "
        "remember something, or when they agree that you keep a correction. One "
        "fact per note, in Spanish. The phones are told.",
        {
            "type": "object",
            "properties": {
                "note": {"type": "string", "description": f"The note, at most {MAX_MEMORY_CHARS} characters"},
                "requested_by": {"type": "string", "description": "The name of the person who asked"},
            },
            "required": ["note", "requested_by"],
        },
    )
    async def remember(args: dict) -> dict:
        async with memories.lock:
            try:
                items = await memories.load()
            except (HAError, aiohttp.ClientError, TimeoutError) as e:
                return text(f"Home Assistant failed: {e}", error=True)
            new = add_memory(items, args["note"], args["requested_by"], datetime.now(ha.tz).date())
            if isinstance(new, str):
                return text(new, error=True)
            try:
                await memories.save(new)
            except (aiohttp.ClientError, TimeoutError) as e:
                return text(f"Home Assistant failed: {e}", error=True)
        note = await ha.tell_phones(
            await phones(), f"He guardado una nota, para {args['requested_by']}: «{new[-1]['text']}»"
        )
        return text(f"Kept as note {new[-1]['id']}.{note}")

    @tool(
        "forget",
        "Delete one of your notes, by its id. To change a note, forget it and "
        "remember the new one. The phones are told.",
        {
            "type": "object",
            "properties": {"id": {"type": "string", "pattern": MEMORY_ID}},
            "required": ["id"],
        },
    )
    async def forget(args: dict) -> dict:
        async with memories.lock:
            try:
                items = await memories.load()
                gone = next((m for m in items if m["id"] == args["id"]), None)
                if gone is None:
                    return text(f"There is no note {args['id']}.", error=True)
                await memories.save([m for m in items if m is not gone])
            except (HAError, aiohttp.ClientError, TimeoutError) as e:
                return text(f"Home Assistant failed: {e}", error=True)
        note = await ha.tell_phones(await phones(), f"He borrado la nota «{gone['text']}»")
        return text(f"Note {args['id']} deleted.{note}")

    @tool(
        "create_list",
        "Create an empty to-do list, such as one for a trip or for presents. Only "
        "when the person asks for a new list. Then add items with the to-do tools, "
        "by the list's name. The phones are told.",
        {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "A short name in the person's language, without 'list': 'Regalos', 'Camping'",
                },
                "aliases": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 5,
                    "description": "Other names people may say, in Spanish, such as 'Lista de regalos'",
                },
                "requested_by": {"type": "string", "description": "The name of the person who asked"},
            },
            "required": ["name", "aliases", "requested_by"],
        },
    )
    async def create_list(args: dict) -> dict:
        names = list_names(args["name"], args.get("aliases") or [])
        if isinstance(names, str):
            return text(names, error=True)
        name, aliases = names
        try:
            lists = {
                s["attributes"].get("friendly_name", "").casefold()
                for s in await ha.states() if s["entity_id"].startswith("todo.")
            }
            if name.casefold() in lists:
                return text(f"There is already a list named {name}.", error=True)
            if len(lists) >= MAX_LISTS:
                return text(f"There are already {MAX_LISTS} lists.", error=True)
            entry_id = await ha.add_list(name)
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Home Assistant refused it: {e}", error=True)
        note = await ha.tell_phones(await phones(), f"He creado la lista «{name}», para {args['requested_by']}.")
        try:
            entity_id = await ha.list_entity(entry_id)
            await ha.ws(
                {
                    "type": "homeassistant/expose_entity",
                    "assistants": ["conversation"],
                    "entity_ids": [entity_id],
                    "should_expose": True,
                },
                # None stands for the entity's own name.
                {"type": "config/entity_registry/update", "entity_id": entity_id, "aliases": [None, *aliases]},
            )
        except (HAError, aiohttp.ClientError, TimeoutError) as e:
            return text(
                f"Created the list {name}, but it could not be set up for voice: {e}. Don't create it again. "
                f"Someone must expose it to Assist in Home Assistant.{note}", error=True,
            )
        return text(f"Created the list {name} ({entity_id}). It is empty, and you can add items now.{note}")

    async def phones() -> set[str]:
        try:
            return (await ha.targets())[1]
        except (HAError, aiohttp.ClientError, TimeoutError):
            return set()

    return create_sdk_mcp_server(
        name="house",
        tools=[
            find_sensors, list_automations, create_automation, delete_automation, find_events, create_event,
            remember, forget, create_list,
        ],
    )
