"""Tests of the core, with no network: a stand-in for Claude and for Telegram.

docker run --rm -v "$PWD/agent/test_agent.py:/app/test_agent.py:ro" agent /app/.venv/bin/python test_agent.py
"""

import asyncio
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ["WORKSPACE"] = tempfile.mkdtemp()
import agent as a  # noqa: E402

TZ = ZoneInfo("Europe/Madrid")
W = a.WORKSPACE


class FakeTelegram(a.Telegram):
    def __init__(self):
        super().__init__("token", 7)
        self.sent, self.updates = [], []

    async def call(self, method, **data):
        if method == "sendMessage":
            self.sent.append(data["text"])
        if method == "getUpdates":
            if not self.updates:
                await asyncio.sleep(3600)
            return [self.updates.pop(0)]


def fresh():
    """An agent with an empty workspace, whose Claude repeats its prompt."""
    for p in sorted(W.rglob("*"), reverse=True):
        p.rmdir() if p.is_dir() else p.unlink()
    agent = a.Agent(FakeTelegram(), TZ)
    agent.prompts = []

    async def claude(prompt, model="sonnet", session=None):
        agent.prompts.append((prompt, model, session))
        if isinstance(agent.answer, Exception):
            raise agent.answer
        return agent.answer, "session-1"

    agent.answer, agent.claude = "answer", claude
    return agent


def job(name, toml, check=None, instructions=None):
    path = W / "jobs" / name
    path.mkdir(parents=True, exist_ok=True)
    (path / "job.toml").write_text(toml)
    if check:
        (path / "check").write_text(f"#!/bin/sh\n{check}\n")
        (path / "check").chmod(0o755)
    if instructions:
        (path / "instructions.md").write_text(instructions)
    return path


async def due(agent, path):
    """Run the job as if its last run was a day ago."""
    agent.state.setdefault("jobs", {}).setdefault(path.name, {})["last"] = (agent.now() - timedelta(days=1)).isoformat()
    await agent.look(path)


async def chat(agent, *texts):
    task = asyncio.create_task(agent.chat())
    for text in texts:
        await agent.receive(text)
    await asyncio.sleep(0.05)
    task.cancel()


async def test_schedule():
    at = lambda *t: datetime(2026, 12, *t, tzinfo=TZ)  # noqa: E731
    daily = a.Job("j", W, schedule="0 9 * * *")
    assert not daily.due(at(27, 9, 0), at(28, 8, 59))
    assert daily.due(at(27, 9, 0), at(28, 9, 0))
    assert daily.due(at(20, 9, 0), at(28, 12, 0))  # missed runs: once
    once = a.Job("j", W, at=at(28, 9, 0))
    assert not once.due(None, at(28, 8, 59)) and once.due(None, at(28, 9, 1))
    assert not once.due(at(28, 9, 1), at(29, 9, 0))


async def test_new_job_waits_for_its_schedule():
    agent = fresh()
    path = job("j", 'schedule = "* * * * *"', check="echo hi")
    await agent.look(path)
    assert agent.telegram.sent == [] and "last" in agent.state["jobs"]["j"]


async def test_check_without_instructions():
    agent = fresh()
    await due(agent, job("price", 'schedule = "0 * * * *"', check="echo it costs 10"))
    assert agent.telegram.sent == ["[price] it costs 10"] and agent.prompts == []
    await due(agent, job("price", 'schedule = "0 * * * *"', check="true"))
    assert len(agent.telegram.sent) == 1


async def test_check_wakes_claude_only_with_news():
    agent = fresh()
    path = job("ci", 'schedule = "0 * * * *"\nmodel = "opus"', check="true", instructions="Repair it")
    await due(agent, path)
    assert agent.prompts == []
    job("ci", 'schedule = "0 * * * *"\nmodel = "opus"', check="echo red")
    await due(agent, path)
    prompt, model, session = agent.prompts[0]
    assert "red" in prompt and "Repair it" in prompt and model == "opus" and session is None
    agent.answer = "NOTHING"
    await due(agent, path)
    assert agent.telegram.sent == ["[ci] answer"]


async def test_failing_check_is_told_once():
    agent = fresh()
    path = job("j", 'schedule = "0 * * * *"', check="echo bad >&2; exit 3")
    await due(agent, path)
    await due(agent, path)
    assert len(agent.prompts) == 1 and "bad" in agent.prompts[0][0]
    job("j", 'schedule = "0 * * * *"', check="true")
    await due(agent, path)
    job("j", 'schedule = "0 * * * *"', check="exit 1")
    await due(agent, path)
    assert len(agent.prompts) == 2


async def test_check_has_no_tokens():
    agent = fresh()
    os.environ |= {"CLAUDE_CODE_OAUTH_TOKEN": "x1", "TELEGRAM_BOT_TOKEN": "x2"}
    await due(agent, job("j", 'schedule = "0 * * * *"', check="env | grep -c TOKEN || true"))
    assert agent.telegram.sent == ["[j] 0"]


async def test_check_that_hangs():
    agent, a.CHECK_TIMEOUT_S = fresh(), 0.2
    code, _ = await agent.check(job("j", 'schedule = "0 * * * *"', check="sleep 60 & sleep 60"))
    a.CHECK_TIMEOUT_S = 300
    assert code == 124


async def test_broken_job_is_told_once():
    agent = fresh()
    path = job("j", 'schedule = "nope"', check="true")
    await agent.look(path)
    await agent.look(path)
    assert len(agent.telegram.sent) == 1 and "can't run" in agent.telegram.sent[0]
    for toml in ("schedule = '0 0 30 2 *'", "not toml", "color = 'red'", "at = 2026-01-01T09:00:00\nmodel = 'gpt'"):
        await agent.look(job("j", toml, check="true"))
    assert len(agent.telegram.sent) == 5


async def test_jobs_wait_when_the_subscription_is_nearly_used():
    agent = fresh()
    path = job("j", 'schedule = "0 * * * *"', instructions="x")
    agent.state["limit"] = {"used": 0.9, "resets": agent.now().timestamp() + 60}
    await due(agent, path)
    assert agent.prompts == []
    agent.state["limit"]["resets"] = agent.now().timestamp() - 1
    await agent.look(path)
    assert len(agent.prompts) == 1


async def test_chat_continues_and_knows_what_jobs_told():
    agent = fresh()
    await agent.tell("price", "it costs 10")
    session = W / ".state/claude/projects/x/session-1.jsonl"
    session.parent.mkdir(parents=True)
    session.touch()
    await chat(agent, "buy?", "and now?")
    assert "[price] it costs 10" in agent.prompts[0][0] and agent.prompts[0][2] is None
    assert agent.prompts[1][0] == "and now?" and agent.prompts[1][2] == "session-1"
    # Another process continues the same conversation.
    again = a.Agent(FakeTelegram(), TZ)
    assert again.state["session"] == "session-1"
    await agent.receive("/new")
    assert "session" not in agent.state


async def test_chat_failure_keeps_the_news():
    agent = fresh()
    await agent.tell("price", "it costs 10")
    agent.answer = RuntimeError("limit reached")
    await chat(agent, "hi")
    assert "limit reached" in agent.telegram.sent[-1] and len(agent.state["told"]) == 1


async def test_stop():
    agent = fresh()

    async def slow(*_, **__):
        await asyncio.sleep(60)

    agent.claude = slow
    task = asyncio.create_task(agent.chat())
    await agent.receive("hi")
    await asyncio.sleep(0.05)
    await agent.receive("/stop")
    await asyncio.sleep(0.05)
    assert agent.telegram.sent == ["Stopped.", "That failed: stopped"] and not task.done()
    task.cancel()


async def test_only_the_owner():
    telegram, got = FakeTelegram(), []

    async def receive(text):
        got.append(text)

    def update(sender, chat, text):
        return {"update_id": 1, "message": {"from": {"id": sender}, "chat": {"id": chat}, "text": text}}

    telegram.updates = [update(8, 8, "stranger"), update(8, 7, "x"), update(7, -5, "in a group"), update(7, 7, "owner")]
    task = asyncio.create_task(telegram.listen(receive))
    await asyncio.sleep(0.05)
    task.cancel()
    assert got == ["owner"] and telegram.sent == []


async def test_long_messages():
    telegram = FakeTelegram()
    text = "\n".join(f"line {i}" for i in range(2000))
    await telegram.send(text)
    assert max(map(len, telegram.sent)) <= 4000 and "\n".join(telegram.sent) == text
    telegram.sent.clear()
    await telegram.send("x" * 9000)
    assert "".join(telegram.sent) == "x" * 9000


for name, test in list(globals().items()):
    if name.startswith("test_"):
        asyncio.run(asyncio.wait_for(test(), 20))
        print("ok", name)
