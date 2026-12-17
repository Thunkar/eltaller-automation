"""Claude's tools for films and shows: search, status and requests, in Seerr.
Also the podcast episodes that the family left halfway, in Music Assistant.

Seerr knows what the Jellyfin library holds, and sends each request to
Radarr (films) or Sonarr (shows). The API key acts as Seerr's only user, the
family account, so every request goes in under it. Seerr calls HA's webhook
when a request becomes available (homeassistant/packages/assistant.yaml).

Music Assistant keeps how far each episode played, for its one user, the
family's. Playing an episode again resumes it there. YouTube Music's own
progress doesn't count: Music Assistant neither reads nor writes it. The
token is the read-only Music Assistant account "ha-monitor"'s.
"""

import os
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import aiohttp
from yarl import URL
from claude_agent_sdk import create_sdk_mcp_server, tool

LANGUAGE = "es"  # titles as Seerr shows them in Spain
MAX_RESULTS = 6

# Seerr's MediaStatus
STATUS = {
    1: "not requested",
    2: "requested, waiting for approval",
    3: "requested, not downloaded yet",
    4: "partly available",
    5: "available in Jellyfin",
    6: "blocked in Seerr",
    7: "deleted",
}


class Seerr:
    def __init__(self) -> None:
        self.url = os.environ["SEERR_URL"] + "/api/v1"
        self.headers = {"X-Api-Key": os.environ["SEERR_API_KEY"]}
        self.tz = ZoneInfo(os.environ["TZ"])

    async def call(self, method: str, path: str, params: dict | None = None, **kwargs: Any) -> Any:
        # Seerr rejects "+" for spaces: encode the query string with %20.
        query = "?" + urlencode(params, quote_via=quote) if params else ""
        async with (
            aiohttp.ClientSession(headers=self.headers, timeout=aiohttp.ClientTimeout(total=20)) as s,
            s.request(method, URL(self.url + path + query, encoded=True), **kwargs) as r,
        ):
            body = await r.json(content_type=None)
            if r.status >= 400:
                raise SeerrError((body or {}).get("message") or f"HTTP {r.status}")
            return body

    def downloads(self, info: dict) -> list[str]:
        """One line per download in progress, with its share done and ETA."""
        lines = []
        for d in info.get("downloadStatus") or []:
            size, left = d.get("size") or 0, d.get("sizeLeft") or 0
            done = f"{100 * (size - left) / size:.0f}% done" if size else "starting"
            eta = d.get("estimatedCompletionTime")
            when = (
                f", ready about {datetime.fromisoformat(eta).astimezone(self.tz):%H:%M %d/%m}"
                if eta
                else ""
            )
            lines.append(f"downloading {d.get('title', '')}: {done}{when}")
        return lines


class SeerrError(Exception):
    pass


class MusicAssistantError(Exception):
    pass


class MusicAssistant:
    def __init__(self) -> None:
        self.url = os.environ["MUSIC_ASSISTANT_URL"] + "/api"
        self.headers = {"Authorization": f"Bearer {os.environ['MUSIC_ASSISTANT_TOKEN']}"}

    async def call(self, command: str, **args: Any) -> Any:
        async with (
            aiohttp.ClientSession(headers=self.headers, timeout=aiohttp.ClientTimeout(total=20)) as s,
            s.post(self.url, json={"command": command, "args": args}) as r,
        ):
            body = await r.json(content_type=None)
            if r.status >= 400:
                message = body.get("error") or body.get("details") if isinstance(body, dict) else None
                raise MusicAssistantError(message or f"HTTP {r.status}")
            return body


def text(s: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": s}], "is_error": error}


def build_server(seerr: Seerr, music: MusicAssistant):
    @tool(
        "search_media",
        "Search films and TV shows by title, in Seerr (TMDB). Returns each match's "
        "type, TMDB id, title, year and whether it is in the house's Jellyfin library.",
        {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The title, in any language"}},
            "required": ["query"],
        },
    )
    async def search_media(args: dict) -> dict:
        try:
            d = await seerr.call("GET", "/search", params={"query": args["query"], "language": LANGUAGE})
        except (SeerrError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Seerr failed: {e}", error=True)
        lines = []
        for r in d.get("results", []):
            if r.get("mediaType") not in ("movie", "tv"):
                continue
            title = r.get("title") or r.get("name")
            original = r.get("originalTitle") or r.get("originalName")
            year = (r.get("releaseDate") or r.get("firstAirDate") or "")[:4] or "?"
            status = STATUS.get((r.get("mediaInfo") or {}).get("status", 1), "unknown")
            also = f" (original: {original})" if original and original != title else ""
            lines.append(f"{r['mediaType']} {r['id']} | {title}{also} | {year} | {status}")
            if len(lines) == MAX_RESULTS:
                break
        return text("\n".join(lines) or "No matches.")

    @tool(
        "media_status",
        "The status of one film or show: in the library, requested, or downloading "
        "with its progress and estimated time. For a show, the status of each season.",
        {
            "type": "object",
            "properties": {
                "media_type": {"type": "string", "enum": ["movie", "tv"]},
                "tmdb_id": {"type": "integer"},
            },
            "required": ["media_type", "tmdb_id"],
        },
    )
    async def media_status(args: dict) -> dict:
        try:
            d = await seerr.call("GET", f"/{args['media_type']}/{args['tmdb_id']}", params={"language": LANGUAGE})
        except (SeerrError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Seerr failed: {e}", error=True)
        info = d.get("mediaInfo") or {}
        lines = [f"{d.get('title') or d.get('name')}: {STATUS.get(info.get('status', 1), 'unknown')}"]
        if args["media_type"] == "tv":
            # A requested season gets its own status once Sonarr starts on it.
            # Until then, only the request lists it, and the season's own
            # status, if any, is 1 (unknown).
            seasons = {
                s["seasonNumber"]: 2 if r["status"] == 1 else 3
                for r in info.get("requests", [])
                if r["status"] in (1, 2)  # pending, approved
                for s in r.get("seasons", [])
            }
            seasons |= {s["seasonNumber"]: s["status"] for s in info.get("seasons", []) if s["status"] > 1}
            for s in d.get("seasons", []):
                n = s["seasonNumber"]
                if n > 0:
                    lines.append(f"season {n}: {STATUS.get(seasons.get(n, 1), 'unknown')}")
        lines += seerr.downloads(info)
        if info.get("status") == 3 and not info.get("downloadStatus"):
            lines.append("no download yet: Radarr or Sonarr is still looking for a release")
        return text("\n".join(lines))

    @tool(
        "request_media",
        "Request a film or show, so that it downloads into the Jellyfin library. "
        "For a show, give the seasons, or leave them out for all seasons. Seerr "
        "skips seasons that are available, partly available or already requested: "
        "the result says which seasons it requested.",
        {
            "type": "object",
            "properties": {
                "media_type": {"type": "string", "enum": ["movie", "tv"]},
                "tmdb_id": {"type": "integer"},
                "seasons": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["media_type", "tmdb_id"],
        },
    )
    async def request_media(args: dict) -> dict:
        body: dict[str, Any] = {"mediaType": args["media_type"], "mediaId": args["tmdb_id"]}
        if args["media_type"] == "tv":
            body["seasons"] = args.get("seasons") or "all"
        try:
            r = await seerr.call("POST", "/request", json=body)
        except (SeerrError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"The request failed: {e}", error=True)
        status = STATUS.get(r.get("media", {}).get("status", 1), "unknown")
        done = f"Requested. Status: {status}."
        if args["media_type"] == "tv":
            got = sorted(x["seasonNumber"] for x in r.get("seasons", []))
            skipped = sorted(set(args.get("seasons") or []) - set(got))
            done = f"Requested seasons {', '.join(map(str, got))}. Status: {status}."
            if skipped:
                done += (
                    f" Seerr skipped seasons {', '.join(map(str, skipped))}: it doesn't"
                    " request seasons that are available, partly available or already requested."
                )
        return text(done + " The phones get a notification when it is available.")

    @tool(
        "podcasts_in_progress",
        "The podcast episodes and audiobooks that the family left halfway, the "
        "most recent first. Play one with Home Assistant's play media tool: its "
        "uri as media_content_id and its type as media_content_type. It resumes "
        "where it stopped. Episodes heard only in the YouTube Music app aren't listed.",
        {"type": "object", "properties": {}},
    )
    async def podcasts_in_progress(args: dict) -> dict:
        try:
            items = await music.call("music/in_progress_items", limit=MAX_RESULTS, all_users=True)
        except (MusicAssistantError, aiohttp.ClientError, TimeoutError) as e:
            return text(f"Music Assistant failed: {e}", error=True)
        lines = [f"{i['media_type']} | {i['name']} | {i['uri']}" for i in items or []]
        return text("\n".join(lines) or "Nothing is in progress.")

    return create_sdk_mcp_server(
        name="media", tools=[search_media, media_status, request_media, podcasts_in_progress]
    )
