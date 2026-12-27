"""Apply homeassistant/http.yaml to HA's HTTP settings via the websocket API.

Runs INSIDE the homeassistant container (it has aiohttp and PyYAML); see
scripts/deploy.sh. Reads an admin access token from stdin.

  ha-http-config.py apply     stage http.yaml as a trial config if it differs
                              (HA restarts); prints "restarting" or "up to date"
  ha-http-config.py promote   confirm the trial config as the stable one

HA keeps a trial ("pending") config for 5 minutes and reverts to the stable
one unless it is promoted, so a bad proxy setting cannot lock us out.
"""

import asyncio
import ipaddress
import sys

import aiohttp
import yaml

URL = "http://127.0.0.1:8123/api/websocket"
DESIRED_FILE = "/config/http.yaml"
# Keys of HA's HTTP storage schema (homeassistant/components/http/config.py).
SCHEMA_KEYS = {
    "server_host", "server_port", "ssl_certificate", "ssl_peer_certificate",
    "ssl_key", "cors_allowed_origins", "use_x_forwarded_for", "trusted_proxies",
    "login_attempts_threshold", "ip_ban_enabled", "ssl_profile",
    "use_x_frame_options",
}


def normalize(conf: dict) -> dict:
    conf = {k: v for k, v in conf.items() if k in SCHEMA_KEYS}
    if "trusted_proxies" in conf:
        conf["trusted_proxies"] = sorted(
            str(ipaddress.ip_network(p, strict=False)) for p in conf["trusted_proxies"])
    return conf


async def call(ws, msg_id: int, payload: dict) -> dict:
    await ws.send_json({"id": msg_id, **payload})
    while True:
        r = await ws.receive_json()
        if r.get("id") == msg_id:
            if not r.get("success"):
                sys.exit(f"{payload['type']} failed: {r.get('error')}")
            return r.get("result")


async def main(mode: str, token: str) -> None:
    async with aiohttp.ClientSession() as s, s.ws_connect(URL) as ws:
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": token})
        if (await ws.receive_json())["type"] != "auth_ok":
            sys.exit("auth failed: check HA_TOKEN (op://eltaller/home-assistant/deploy-token)")
        state = await call(ws, 1, {"type": "http/config"})

        if mode == "promote":
            if state["active_config_type"] == "pending" and state["pending"]:
                await call(ws, 2, {"type": "http/config/promote"})
                print("promoted")
            else:
                print("nothing to promote")
            return

        desired = normalize(yaml.safe_load(open(DESIRED_FILE)) or {})
        current = normalize(state["stable"])
        wanted = {**current, **desired}
        if wanted == current:
            print("up to date")
            return
        changed = sorted(k for k in wanted if wanted[k] != current.get(k))
        print("changing: " + ", ".join(changed), file=sys.stderr)
        # After a restart HA answers before it has finished starting, and
        # refuses the change until then.
        msg_id = 2
        async with asyncio.timeout(300):
            while (await call(ws, msg_id, {"type": "get_config"}))["state"] != "RUNNING":
                msg_id += 1
                await asyncio.sleep(2)
        await call(ws, msg_id + 1, {"type": "http/config/configure", "config": wanted})
        print("restarting")


asyncio.run(main(sys.argv[1], sys.stdin.readline().strip()))
