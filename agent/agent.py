"""The personal agent: Claude, always on, reached through Telegram.

Two things wake it: a message in one of its two chats, and a job that is due.
Claude answers through the Agent SDK, with the owner's Claude subscription.
Soniox turns voice messages into text. Claude opens photos with its Read tool.

This file is only the core. What the agent knows and can do is in its workspace
(/workspace, /volume2/docker/agent on the NAS), which it changes itself:

  CLAUDE.md                     its memory, read at the start of each turn
  .claude/skills/<name>/        its skills, and those of skills/ here
  jobs/<name>/                  its jobs (see Job)
  .state/                       the core's own state and Claude's sessions
  .cache/photos/                the photos of the last 30 days

The container is the limit of what it can do. It reaches the internet, but not
the NAS, Home Assistant or the LAN (compose.yaml, firewall). docs/agent.md
explains the design.
"""

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import time
import tomllib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, RateLimitEvent, ResultMessage
from cronsim import CronSim

WORKSPACE = Path(os.environ.get("WORKSPACE", "/workspace"))
TELEGRAM = "https://api.telegram.org"
SONIOX = "https://api.eu.soniox.com/v1"  # the region of the key's project
SONIOX_MODEL = "stt-async-v6"
MODELS = {"sonnet": "claude-sonnet-5-6", "opus": "claude-opus-5-6", "haiku": "claude-haiku-5-5"}
EFFORT = "high"
TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch"]
CHAT_TIMEOUT_S = 2 * 60 * 60  # only for a turn that hangs: /stop is quicker
JOB_TIMEOUT_S = 60 * 60
CHECK_TIMEOUT_S = 5 * 60
# Above this share of the subscription's 5-hour window, jobs wait for the next
# window, so that some is left for the owner.
JOBS_LIMIT = 0.8
PHOTOS = WORKSPACE / ".cache/photos"  # .cache is not in the backups
PHOTOS_KEPT_S = 30 * 24 * 60 * 60
IMAGES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}  # that Read opens
ALBUM_WAIT_S = 1.5  # each photo of an album comes as its own message
SILENCE = "NOTHING"  # Claude's answer when it has nothing to say, in a job or in the group

log = logging.getLogger("agent")


class State(dict):
    """A dict in .state/state.json: each chat's session, each job's last run,
    the subscription's limit, and what jobs told each chat since its last message."""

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
                     Optional: model = "sonnet", chat = "group"
    check            optional program. It runs first, and its output is the
                     news. No output: nothing happens.
    instructions.md  what Claude does, with the news if there is a check.
                     Without this file, the chat gets the news as it is.
    """

    name: str
    path: Path
    schedule: str | None = None
    at: datetime | None = None
    model: str = "opus"
    chat: str = "private"

    @classmethod
    def load(cls, path: Path, tz: ZoneInfo) -> "Job":
        data = tomllib.loads((path / "job.toml").read_text())
        job = cls(path.name, path, **data)
        if (job.schedule is None) == (job.at is None):
            raise ValueError("job.toml needs either schedule or at")
        if job.model not in MODELS:
            raise ValueError(f"model must be one of {', '.join(MODELS)}")
        if job.chat not in ("private", "group"):
            raise ValueError("chat must be private or group")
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


@dataclass
class Message:
    chat: str  # "private" or "group"
    sender: str
    text: str
    voice: str | None = None  # Telegram's id of the recording
    forwarded: bool = False  # someone else may have written it
    answers: Message | None = None  # the message that this one replies to
    photos: list[tuple[str, str]] = field(default_factory=list)  # Telegram's id and our file name of each
    album: str | None = None  # Telegram's id of the album that the photo is in


class Telegram:
    """The bot's two chats: the owner's private one, and a group, where every
    member can use it. It ignores all others."""

    def __init__(self, token: str, owner: int, group: int) -> None:
        self.token, self.chats = token, {"private": owner, "group": group}
        self.http: aiohttp.ClientSession | None = None

    async def call(self, method: str, **data):
        if self.http is None:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=70))
        try:
            async with self.http.post(f"{TELEGRAM}/bot{self.token}/{method}", json=data) as r:
                body = await r.json()
        except aiohttp.ClientError as e:  # its text can hold the URL, which has the token
            raise RuntimeError(f"Telegram {method}: {type(e).__name__}") from None
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method}: {body.get('description')}")
        return body["result"]

    async def download(self, file_id: str) -> bytes:
        path = (await self.call("getFile", file_id=file_id))["file_path"]
        try:
            async with self.http.get(f"{TELEGRAM}/file/bot{self.token}/{path}") as r:
                if r.status == 200:
                    return await r.read()
                problem = r.status
        except aiohttp.ClientError as e:  # its text can hold the URL, which has the token
            problem = type(e).__name__
        raise RuntimeError(f"could not download the file: {problem}")

    async def send(self, text: str, chat: str) -> None:
        while text:
            cut = len(text) if len(text) <= 4000 else text.rfind("\n", 1, 4000)
            part, text = text[: cut if cut > 0 else 4000], text[cut if cut > 0 else 4000 :].strip()
            for wait in (5, 30, 120, None):
                try:
                    await self.call("sendMessage", chat_id=self.chats[chat], text=part)
                    break
                except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:
                    if wait is None:
                        raise
                    log.warning("could not send: %s", type(e).__name__)
                    await asyncio.sleep(wait)

    @contextlib.asynccontextmanager
    async def typing(self, chat: str):
        """Show "typing…" while the agent works."""

        async def loop():
            while True:
                with contextlib.suppress(aiohttp.ClientError, TimeoutError, RuntimeError):
                    await self.call("sendChatAction", chat_id=self.chats[chat], action="typing")
                await asyncio.sleep(5)

        task = asyncio.create_task(loop())
        try:
            yield
        finally:
            task.cancel()

    async def listen(self, receive: Callable[[Message], Awaitable[None]]) -> None:
        """Pass each message from the two chats to `receive`. Runs forever."""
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
                await self.sort(update.get("message") or {}, receive)

    async def sort(self, message: dict, receive: Callable[[Message], Awaitable[None]]) -> None:
        sender, chat_id = message.get("from") or {}, (message.get("chat") or {}).get("id")
        chat = next((name for name, id in self.chats.items() if id == chat_id), None)
        recording, photos = message.get("voice") or message.get("audio"), self.photos(message)
        text = message.get("text") or message.get("caption") or ""
        if chat is None:
            log.warning("ignored a message from account %s", sender.get("id"))
        elif new := message.get("migrate_to_chat_id"):  # Telegram does this when some settings change
            await self.send(f"The group has a new id, {new}. I can't read it until you deploy that id.", "private")
        elif recording or photos or message.get("text"):
            voice, forwarded = recording and recording["file_id"], "forward_origin" in message
            name, old = sender.get("first_name", ""), self.answered(message, chat)
            album = message.get("media_group_id") if photos else None  # recordings can also come as an album
            await receive(Message(chat, name, text, voice, forwarded, old, photos, album))
        elif chat == "private" or text:  # not each sticker in the group, or notice that someone joined
            await self.send("I can only read text, voice messages and photos.", chat)

    @staticmethod
    def photos(message: dict) -> list[tuple[str, str]]:
        """The photo in a message, also one that was sent as a file."""
        if sizes := message.get("photo"):
            return [(sizes[-1]["file_id"], f"{sizes[-1]['file_unique_id']}.jpg")]  # the largest is last
        document = message.get("document") or {}
        if kind := IMAGES.get(document.get("mime_type")):
            return [(document["file_id"], f"{document['file_unique_id']}.{kind}")]
        return []

    def answered(self, message: dict, chat: str) -> Message | None:
        """The message that this one replies to. Its sender is "" for the bot."""
        elsewhere = message.get("external_reply")  # a message in another chat
        if not (old := message.get("reply_to_message") or elsewhere):
            return None
        sender, recording = old.get("from") or {}, old.get("voice") or old.get("audio")
        name = "" if sender.get("is_bot") else sender.get("first_name", "someone")
        forwarded, photos = bool(elsewhere) or "forward_origin" in old, self.photos(old)
        if quote := (message.get("quote") or {}).get("text"):  # they chose a part of it
            return Message(chat, name, quote, None, forwarded, photos=photos)
        text = old.get("text") or old.get("caption") or ""
        return Message(chat, name, text, recording and recording["file_id"], forwarded, photos=photos)


async def transcribe(http: aiohttp.ClientSession, audio: bytes) -> str:
    """The words in a recording. Deletes it from Soniox afterwards."""

    async def api(method: str, path: str, **data):
        headers = {"Authorization": f"Bearer {os.environ['SONIOX_API_KEY']}"}
        async with http.request(method, f"{SONIOX}/{path}", headers=headers, **data) as r:
            if r.status >= 400:
                raise RuntimeError(f"Soniox answered {r.status}: {(await r.text())[:300]}")
            return await r.json() if method != "DELETE" else None

    form = aiohttp.FormData()
    form.add_field("file", audio, filename="recording")
    created = [f"files/{(file := (await api('POST', 'files', data=form))['id'])}"]
    try:
        request = {"model": SONIOX_MODEL, "file_id": file, "language_hints": ["es", "en"]}
        job = f"transcriptions/{(await api('POST', 'transcriptions', json=request))['id']}"
        created.append(job)
        while (state := await api("GET", job))["status"] != "completed":
            if state["status"] == "error":
                raise RuntimeError(f"Soniox could not read the recording: {state.get('error_message')}")
            await asyncio.sleep(0.5)
        return (await api("GET", f"{job}/transcript"))["text"].strip()
    finally:
        for path in reversed(created):
            try:
                await api("DELETE", path)
            except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:
                log.warning("Soniox keeps %s for 30 days: %s", path, e)


class Agent:
    def __init__(self, telegram: Telegram, tz: ZoneInfo) -> None:
        self.telegram, self.tz = telegram, tz
        self.state = State(WORKSPACE / ".state/state.json")
        self.messages: asyncio.Queue[Message] = asyncio.Queue()
        self.turns: set[asyncio.Task] = set()  # the ones running now: /stop cancels them
        self.albums: dict[str, Message] = {}  # those whose turn hasn't started
        self.broken: dict[str, str] = {}  # job -> the problem with its files, once told
        self.failure = ""  # what the group was told last, until a turn works again

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # --- Claude -----------------------------------------------------------------

    async def claude(self, prompt: str, model: str = "opus", session: str | None = None) -> tuple[str, str]:
        """Run one turn. Returns Claude's answer and the session, which a later
        turn can continue."""
        options = ClaudeAgentOptions(
            model=MODELS[model],
            effort=EFFORT,
            system_prompt=(Path(__file__).parent / "prompt.md").read_text(),
            tools=[*TOOLS, "Skill"],
            allowed_tools=TOOLS,
            skills="all",
            permission_mode="dontAsk",  # deny anything not allowed above
            setting_sources=["project"],  # CLAUDE.md and .claude/skills in the workspace
            strict_mcp_config=True,
            resume=session,
            cwd=WORKSPACE,
            # Its commands don't need the core's tokens.
            env={"TELEGRAM_BOT_TOKEN": "", "SONIOX_API_KEY": ""},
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

    async def receive(self, message: Message) -> None:
        command = message.text.strip().lower().partition("@")[0]  # in a group: /stop@the_bot
        if message.forwarded:  # not a command from the person who forwards it
            command = ""
        if command == "/stop":
            for task in self.turns:
                task.cancel()
            await self.telegram.send("Stopped." if self.turns else "Nothing is running.", message.chat)
        elif command in ("/new", "/start"):
            self.state.get("sessions", {}).pop(message.chat, None)
            self.state.save()
            await self.telegram.send("New conversation. I keep my memory, skills and jobs.", message.chat)
        elif first := self.albums.get(message.album):
            first.photos += message.photos
            first.text = first.text or message.text
        else:
            if message.album:
                self.albums[message.album] = message
            await self.messages.put(message)

    async def chat(self) -> None:
        """Answer the messages in order. Each chat is one long conversation."""
        while True:
            message = await self.messages.get()
            if message.album:
                await asyncio.sleep(ALBUM_WAIT_S)
                self.albums.pop(message.album, None)
            # Someone may answer what a job said in its own session.
            told = self.state.setdefault("told", {}).pop(message.chat, [])
            try:
                async with self.telegram.typing(message.chat):
                    answer = await self.turn(self.reply(message, told), CHAT_TIMEOUT_S)
                self.failure = ""
            except Exception as e:
                log.exception("a chat turn failed")
                self.state["told"][message.chat] = told + self.state["told"].get(message.chat, [])
                answer = f"That failed: {e}"
                if message.chat == "group":  # most messages there may not be for the agent
                    answer, self.failure = SILENCE if answer == self.failure else answer, answer
            self.state.save()
            if message.chat != "group" or answer.strip(" .") != SILENCE:
                await self.say(answer or "Done.", message.chat)

    async def reply(self, message: Message, told: list[str]) -> str:
        text = await self.read(message)
        if message.forwarded:
            text = f"(forwarded message) {text}"
        if old := message.answers:
            try:
                quoted = await self.read(old) or "(no text)"
            except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:  # answer without it
                log.warning("could not read a message that someone replies to: %s", type(e).__name__)
                quoted = f"(recording or photo that could not be loaded) {old.text}".strip()
            whose = "a forwarded message" if old.forwarded else f"{old.sender}'s message" if old.sender else "your message"
            # As JSON, so that the quoted text can't look like the end of the quote.
            text = f"(reply to {whose}: {json.dumps(quoted, ensure_ascii=False)}) {text}"
        if message.chat == "group":
            text = f"[group] {message.sender}: {text}"
        if told:
            text = "Your jobs told this chat since its last message:\n\n" + "\n\n".join(told) + f"\n\nThe message:\n{text}"
        sessions = self.state.setdefault("sessions", {})
        session = sessions.get(message.chat)
        if session and not any((WORKSPACE / ".state/claude/projects").glob(f"*/{session}.jsonl")):
            log.warning("session %s is gone: starting a new one", session)
            session = None
        answer, sessions[message.chat] = await self.claude(text, session=session)
        return answer

    async def read(self, message: Message) -> str:
        """The text of a message, with the words of its recording and the paths of its photos."""
        text = message.text
        if message.voice:
            words = await transcribe(self.telegram.http, await self.telegram.download(message.voice))
            text = f"(voice message) {words or '(no words)'}\n{text}".strip()
        if message.photos:
            marks = [f"(photo {await self.photo(*photo)})" for photo in message.photos]
            text = " ".join([*marks, text]).strip()
        return text

    async def photo(self, file_id: str, name: str) -> Path:
        """Save a photo where Claude can open it, and delete the old ones."""
        PHOTOS.mkdir(parents=True, exist_ok=True)
        for old in PHOTOS.iterdir():
            if old.stat().st_mtime < time.time() - PHOTOS_KEPT_S:
                old.unlink()
        path = PHOTOS / name
        if not path.exists():  # someone can reply to a photo that is here
            path.write_bytes(await self.telegram.download(file_id))
        return path

    async def say(self, text: str, chat: str) -> None:
        try:
            await self.telegram.send(text, chat)
        except (aiohttp.ClientError, TimeoutError, RuntimeError) as e:
            log.error("gave up on a message: %s", type(e).__name__)

    async def tell(self, job: str, text: str, chat: str = "private") -> None:
        """Send a job's news, and keep it for the chat's next turn."""
        text = f"[{job}] {text}"
        told = self.state.setdefault("told", {})
        told[chat] = [*told.get(chat, []), text[:4000]][-10:]
        self.state.save()
        await self.say(text, chat)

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
            await self.tell(job.name, news, job.chat)

    async def run(self, job: Job, record: dict) -> str:
        """The news for the job's chat, or nothing."""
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
                    "then run it to be sure. Your answer goes to the job's chat: say what happened."
                )
                return (await self.claude(prompt, job.model))[0]
            record.pop("failing", None)
            if not output:
                return ""
            if not instructions.exists():
                return output
            prompt += f"\n\nIts check printed:\n\n{output}"
        prompt += (
            f"\n\nInstructions:\n\n{instructions.read_text()}\n\nYour answer goes to the {job.chat} chat. "
            f"If there is nothing worth telling, answer only {SILENCE}."
        )
        return (await self.claude(prompt, job.model))[0]

    async def check(self, path: Path) -> tuple[int, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "SONIOX_", "CLAUDE_CODE_OAUTH"))}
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
    shutil.copytree(Path(__file__).parent / "skills", WORKSPACE / ".claude/skills", dirs_exist_ok=True)
    env = os.environ
    telegram = Telegram(env["TELEGRAM_BOT_TOKEN"], int(env["TELEGRAM_CHAT_ID"]), int(env["TELEGRAM_GROUP_ID"]))
    agent = Agent(telegram, ZoneInfo(os.environ["TZ"]))
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(telegram.listen(agent.receive))
        tasks.create_task(agent.chat())
        tasks.create_task(agent.jobs())


if __name__ == "__main__":
    asyncio.run(main())
