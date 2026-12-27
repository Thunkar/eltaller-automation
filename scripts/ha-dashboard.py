"""Copy the main dashboard between HA and homeassistant/dashboards/home.yaml.

The main dashboard ("lovelace", the Overview) is edited in the HA UI, and HA
stores it in .storage. git keeps an exported copy for history and restores.

Runs INSIDE the homeassistant container (it has aiohttp and PyYAML); see
scripts/dashboard.sh. Reads an admin access token from the first line of
stdin.

  ha-dashboard.py export   print the live dashboard as YAML
  ha-dashboard.py import   replace the live dashboard with the YAML that
                           follows the token on stdin
"""

import asyncio
import sys

import aiohttp
import yaml

URL = "http://127.0.0.1:8123/api/websocket"
HEADER = """\
# Main dashboard ("Overview"), exported from HA by scripts/dashboard.sh pull
# (also run by scripts/pull-from-nas.sh). Edit it in the HA UI, not here: HA
# keeps the live copy in .storage, and this file is its history in git.
# `scripts/dashboard.sh push` loads this file back into HA, e.g. to restore.
"""


async def call(ws, msg_id: int, payload: dict) -> dict:
    await ws.send_json({"id": msg_id, **payload})
    while True:
        msg = await ws.receive_json()
        if msg.get("id") == msg_id:
            return msg


async def main(action: str) -> None:
    token = sys.stdin.readline().strip()
    async with aiohttp.ClientSession() as session, session.ws_connect(URL) as ws:
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": token})
        if (await ws.receive_json()).get("type") != "auth_ok":
            sys.exit("authentication failed: check HA_TOKEN (op://eltaller/home-assistant/deploy-token)")

        if action == "export":
            # No url_path: HA picks the main dashboard, whether it's the
            # built-in default or a migrated "lovelace" dashboard entry.
            msg = await call(ws, 1, {"type": "lovelace/config"})
            if not msg["success"]:
                sys.exit(f"export failed: {msg['error']}")
            print(HEADER + yaml.safe_dump(
                msg["result"], sort_keys=False, allow_unicode=True, width=100), end="")
            return

        config = yaml.safe_load(sys.stdin.read())
        msg = await call(ws, 1, {"type": "lovelace/config/save", "config": config})
        if not msg["success"]:
            sys.exit(f"import failed: {msg['error']}")
        print("imported")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("export", "import"):
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1]))
