"""The personal agent: Claude, always on, reached through Telegram.

Two things wake it: a message from the owner, and a job that is due. Claude
answers through the Agent SDK, with the owner's Claude subscription.

This file is only the core. What the agent knows and can do is in its workspace
(/workspace, /volume2/docker/agent on the NAS), which it changes itself:

  CLAUDE.md                     its memory, read at the start of each turn
  .claude/skills/<name>/        its skills
  jobs/<name>/                  its jobs (see Job)
  .state/                       the core's own state and Claude's sessions

The container is the limit of what it can do. It reaches the internet, but not
the NAS, Home Assistant or the LAN (compose.yaml, firewall). docs/agent.md
explains the design.
"""

import asyncio
import contextlib
import json
import logging
import os
import signal
import tomllib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, RateLimitEvent, ResultMessage
from cronsim import CronSim

WORKSPACE = Path(os.environ.get("WORKSPACE", "/workspace"))
TELEGRAM = "https://api.telegram.org"
MODELS = {"sonnet": "claude-sonnet-5-6", "opus": "claude-opus-5-6", "haiku": "claude-haiku-5-5"}
TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch"]
CHAT_TIMEOUT_S = 20 * 60
JOB_TIMEOUT_S = 60 * 60
CHECK_TIMEOUT_S = 5 * 60
# Above this share of the subscription's 5-hour window, jobs wait for the next
# window, so that some is left for the owner.
JOBS_LIMIT = 0.8
SILENCE = "NOTHING"  # Claude's answer when a job has nothing to tell

log = logging.getLogger("agent")


class State(dict):
    """A dict in .state/state.json: the chat's session, each job's last run,
    the subscription's limit, and what jobs told the owner since the last chat."""

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(json.loads(path.read_text()) if path.exists() else {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps(self, indent=1, ensure_ascii=False))
        new.replace(self.path)


@dataclass
class Job:
    """A folder in jobs/:

    job.toml         schedule = "0 9 * * *", or at = 2026-12-31T09:00:00 for once.
                     Optional: model = "opus"
    check            optional program. It runs first, and its output is the
                     news. No output: nothing happens.
    instructions.md  what Claude does, with the news if there is a check.
                     Without this file, the owner gets the news as it is.
    """

    name: str
    path: Path
    schedule: str | None = None
    at: datetime | None = None
    model: str = "sonnet"

    @classmethod
    def load(cls, path: Path, tz: ZoneInfo) -> "Job":
        data = tomllib.loads((path / "job.toml").read_text())
        job = cls(path.name, path, **data)
        if (job.schedule is None) == (job.at is None):
            raise ValueError("job.toml needs either schedule or at")
        if job.model not in MODELS:
            raise ValueError(f"model must be one of {', '.join(MODELS)}")
        if not (path / "check").exists() and not (path / "instructions.md").exists():
            raise ValueError("needs check, instructions.md or both")
        if job.schedule:
            next(CronSim(job.schedule, datetime.now(tz)))  # fails if it is wrong or never comes
        elif job.at.tzinfo is None:
            job.at = job.at.replace(tzinfo=tz)
        return job

    def due(self, last: datetime | None, now: datetime) -> bool:
        """Whether it should run. After an outage, a missed job runs once."""
        if self.at:
            return self.at <= now and (last is None or last < self.at)
        return last is not None and next(CronSim(self.schedule, last)) <= now


class Telegram:
    """The owner's private chat with the bot. It ignores everyone else."""

    def __init__(self, token: str, owner: int) -> None:
        self.base, self.owner = f"{TELEGRAM}/bot{token}", owner
        self.http: aiohttp.ClientSession | None = None

    async def call(self, method: str, **data):
        if self.http is None:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=70))
        async with self.http.post(f"{self.base}/{method}", json=data) as r:
            body = await r.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method}: {body.get('description')}")
        return body["result"]

    async def send(self, text: str) -> None:
        while text:
            cut = len(text) if len(text) <= 4000 else text.rfind("\n", 1, 4000)
            part, text = text[: cut if cut > 0 else 4000], text[cut if cut > 0 else 4000 :].strip()
            for wait in (5, 30, 120, None):
                try:
                    await self.call("sendMessage", chat_id=self.owner, text=part)
                    break
                except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:
                    if wait is None:
                        raise
                    log.warning("could not send: %s", type(e).__name__)
                    await asyncio.sleep(wait)

    @contextlib.asynccontextmanager
    async def typing(self):
        """Show "typing…" while the agent works."""

        async def loop():
            while True:
                with contextlib.suppress(aiohttp.ClientError, TimeoutError, RuntimeError):
                    await self.call("sendChatAction", chat_id=self.owner, action="typing")
                await asyncio.sleep(5)

        task = asyncio.create_task(loop())
        try:
            yield
        finally:
            task.cancel()

    async def listen(self, receive: Callable[[str], Awaitable[None]]) -> None:
        """Pass each message from the owner to `receive`. Runs forever."""
        offset = 0
        while True:
            try:
                updates = await self.call("getUpdates", offset=offset, timeout=50, allowed_updates=["message"])
            except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:
                # The exception's text can hold the URL, which has the token.
                log.warning("could not reach Telegram: %s", type(e).__name__)
                await asyncio.sleep(10)
                continue
            Path("/tmp/alive").touch()  # the container's health check
            for update in updates:
                offset = update["update_id"] + 1
                message = update.get("message") or {}
                sender, chat = message.get("from") or {}, message.get("chat") or {}
                if sender.get("id") != self.owner or chat.get("id") != self.owner:
                    log.warning("ignored a message from account %s", sender.get("id"))
                elif text := message.get("text"):
                    await receive(text)
                else:
                    await self.send("I can only read text messages.")


class Agent:
    def __init__(self, telegram: Telegram, tz: ZoneInfo) -> None:
        self.telegram, self.tz = telegram, tz
        self.state = State(WORKSPACE / ".state/state.json")
        self.messages: asyncio.Queue[str] = asyncio.Queue()
        self.turns: set[asyncio.Task] = set()  # the ones running now: /stop cancels them
        self.broken: dict[str, str] = {}  # job -> the problem with its files, once told

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # --- Claude -----------------------------------------------------------------

    async def claude(self, prompt: str, model: str = "sonnet", session: str | None = None) -> tuple[str, str]:
        """Run one turn. Returns Claude's answer and the session, which a later
        turn can continue."""
        options = ClaudeAgentOptions(
            model=MODELS[model],
            system_prompt=(Path(__file__).parent / "prompt.md").read_text(),
            tools=[*TOOLS, "Skill"],
            allowed_tools=TOOLS,
            skills="all",
            permission_mode="dontAsk",  # deny anything not allowed above
            setting_sources=["project"],  # CLAUDE.md and .claude/skills in the workspace
            strict_mcp_config=True,
            resume=session,
            cwd=WORKSPACE,
            # Its commands don't need the bot's token.
            env={"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""},
        )
        result = None
        async with ClaudeSDKClient(options) as client:
            await client.query(f"[{self.now():%A %Y-%m-%d %H:%M}]\n{prompt}")
            async for message in client.receive_response():
                if isinstance(message, RateLimitEvent):
                    if w := (message.rate_limit_info.raw.get("unifiedWindows") or {}).get("five_hour"):
                        self.state["limit"] = {"used": w["utilization"], "resets": w["resetsAt"]}
                elif isinstance(message, ResultMessage):
                    result = message
        if result is None or result.is_error:
            raise RuntimeError((result and (result.result or result.subtype)) or "Claude gave no answer")
        log.info("%s: %d turns, %d s", model, result.num_turns, result.duration_ms / 1000)
        return (result.result or "").strip(), result.session_id

    def limited(self) -> bool:
        limit = self.state.get("limit") or {}
        return limit.get("used", 0) >= JOBS_LIMIT and self.now().timestamp() < limit["resets"]

    async def turn(self, work: Awaitable, timeout: float):
        """Run `work` so that /stop can cancel it."""
        task = asyncio.create_task(asyncio.wait_for(work, timeout))
        self.turns.add(task)
        try:
            return await task
        except asyncio.CancelledError:
            if not task.cancelled():  # the whole agent stops, not only this turn
                task.cancel()
                raise
            raise RuntimeError("stopped") from None
        except TimeoutError:
            raise RuntimeError(f"stopped after {timeout / 60:.0f} minutes") from None
        finally:
            self.turns.discard(task)

    # --- Messages ---------------------------------------------------------------

    async def receive(self, text: str) -> None:
        command = text.strip().lower()
        if command == "/stop":
            for task in self.turns:
                task.cancel()
            await self.telegram.send("Stopped." if self.turns else "Nothing is running.")
        elif command in ("/new", "/start"):
            self.state.pop("session", None)
            self.state.save()
            await self.telegram.send("New conversation. I keep my memory, skills and jobs.")
        else:
            await self.messages.put(text)

    async def chat(self) -> None:
        """Answer the owner's messages in order, in one long conversation."""
        while True:
            text = await self.messages.get()
            # The owner may answer something that a job said in its own session.
            told = self.state.pop("told", [])
            if told:
                text = "Your jobs told me this since my last message:\n\n" + "\n\n".join(told) + f"\n\nMy message:\n{text}"
            try:
                async with self.telegram.typing():
                    answer = await self.turn(self.reply(text), CHAT_TIMEOUT_S)
            except Exception as e:
                log.exception("a chat turn failed")
                self.state["told"] = told + self.state.get("told", [])
                answer = f"That failed: {e}"
            self.state.save()
            await self.say(answer or "Done.")

    async def reply(self, text: str) -> str:
        session = self.state.get("session")
        if session and not any((WORKSPACE / ".state/claude/projects").glob(f"*/{session}.jsonl")):
            log.warning("session %s is gone: starting a new one", session)
            session = None
        answer, self.state["session"] = await self.claude(text, session=session)
        return answer

    async def say(self, text: str) -> None:
        try:
            await self.telegram.send(text)
        except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:
            log.error("gave up on a message: %s", type(e).__name__)

    async def tell(self, job: str, text: str) -> None:
        """Send a job's news, and keep it for the next chat turn."""
        text = f"[{job}] {text}"
        self.state["told"] = [*self.state.get("told", []), text[:4000]][-10:]
        self.state.save()
        await self.say(text)

    # --- Jobs -------------------------------------------------------------------

    async def jobs(self) -> None:
        """Run the due jobs, one at a time. Runs forever."""
        while True:
            for path in sorted((WORKSPACE / "jobs").glob("*/job.toml")):
                await self.look(path.parent)
            await asyncio.sleep(20)

    async def look(self, path: Path) -> None:
        """Run the job in this folder if it is due."""
        try:
            job = Job.load(path, self.tz)
            self.broken.pop(path.name, None)
        except Exception as e:  # the agent wrote it, so anything can be wrong
            problem = f"{type(e).__name__}: {e}"
            if self.broken.get(path.name) != problem:
                self.broken[path.name] = problem
                await self.tell(path.name, f"This job can't run. {problem}")
            return
        record = self.state.setdefault("jobs", {}).setdefault(job.name, {})
        last = datetime.fromisoformat(record["last"]) if "last" in record else None
        if last is None and job.schedule:  # new: its first run is the next one in the schedule
            record["last"] = self.now().isoformat()
            self.state.save()
            return
        if not job.due(last, self.now()):
            return
        if (path / "instructions.md").exists() and self.limited():
            return  # stays due until the next window
        record["last"] = self.now().isoformat()
        self.state.save()
        log.info("job %s", job.name)
        try:
            news = await self.turn(self.run(job, record), JOB_TIMEOUT_S)
        except Exception as e:
            log.exception("job %s failed", job.name)
            news = f"This job failed: {e}"
        self.state.save()
        if news and news.strip(" .") != SILENCE:
            await self.tell(job.name, news)

    async def run(self, job: Job, record: dict) -> str:
        """The news for the owner, or nothing."""
        instructions = job.path / "instructions.md"
        prompt = f"Your job `{job.name}` (jobs/{job.name}/) is due."
        if (job.path / "check").exists():
            code, output = await self.check(job.path)
            if code != 0:
                if record.get("failing"):  # told already
                    return ""
                record["failing"] = True
                prompt += (
                    f" Its check failed (exit code {code}):\n\n{output}\n\nFind out why and fix it if you can, "
                    "then run it to be sure. Tell the owner what happened."
                )
                return (await self.claude(prompt, job.model))[0]
            record.pop("failing", None)
            if not output:
                return ""
            if not instructions.exists():
                return output
            prompt += f"\n\nIts check printed:\n\n{output}"
        prompt += (
            f"\n\nInstructions:\n\n{instructions.read_text()}\n\nYour answer goes to the owner's phone. "
            f"If there is nothing worth telling, answer only {SILENCE}."
        )
        return (await self.claude(prompt, job.model))[0]

    async def check(self, path: Path) -> tuple[int, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "CLAUDE_CODE_OAUTH"))}
        try:
            p = await asyncio.create_subprocess_exec(
                path / "check", cwd=path, env=env, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True,
            )
        except OSError as e:  # not executable, or a bad first line
            return 126, str(e)
        try:
            out, err = await asyncio.wait_for(p.communicate(), CHECK_TIMEOUT_S)
        except TimeoutError:
            return 124, f"no result after {CHECK_TIMEOUT_S // 60} minutes"
        finally:
            with contextlib.suppress(ProcessLookupError):  # it and all it started
                os.killpg(p.pid, signal.SIGKILL)
        text = out.decode(errors="replace").strip()
        if p.returncode != 0:
            text = f"{text}\n{err.decode(errors='replace').strip()}".strip()
        return p.returncode, text[-8000:]


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for folder in (".claude/skills", "jobs", ".state"):
        (WORKSPACE / folder).mkdir(parents=True, exist_ok=True)
    telegram = Telegram(os.environ["TELEGRAM_BOT_TOKEN"], int(os.environ["TELEGRAM_CHAT_ID"]))
    agent = Agent(telegram, ZoneInfo(os.environ["TZ"]))
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(telegram.listen(agent.receive))
        tasks.create_task(agent.chat())
        tasks.create_task(agent.jobs())


if __name__ == "__main__":
    asyncio.run(main())
