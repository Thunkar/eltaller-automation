"""Tests for app.py's after_strangers: what a turn may still do after a web search or a calendar.

CI runs it in the assistant's image (.github/workflows/main.yaml):
    docker run --rm -v "$PWD/assistant/test_app.py:/app/test_app.py:ro" assistant python test_app.py
"""

import asyncio

import app

LIGHT, NOTE, EVENT = "mcp__ha__light__turn_on", "mcp__house__remember", app.CREATE_EVENT
FIND, WEEK, SENSORS = "mcp__house__find_events", "mcp__ha__calendar__get_events", "mcp__house__find_sensors"


def refused(*tools: str) -> list[str]:
    """The tools of one turn that the hook refuses. Another turn runs before them."""
    assistant = app.Assistant.__new__(app.Assistant)
    assistant.searched, assistant.calendars = {"other"}, {"other"}

    async def turn() -> list[str]:
        return [t for t in tools if await assistant.after_strangers({"tool_name": t, "session_id": "s"}, None, None)]

    return asyncio.run(turn())


assert refused(SENSORS, LIGHT, NOTE, EVENT) == []
assert refused(LIGHT, "WebSearch", SENSORS, FIND, LIGHT, EVENT) == [LIGHT, EVENT]
for calendar in (FIND, WEEK):
    assert refused(LIGHT, calendar, SENSORS, calendar, EVENT) == []
    assert refused(calendar, LIGHT, NOTE, EVENT) == [LIGHT, NOTE]
    assert refused(calendar, "WebSearch", EVENT) == [EVENT]
assert app.CALENDARS <= app.READ_ONLY and EVENT not in app.READ_ONLY
print("ok")
