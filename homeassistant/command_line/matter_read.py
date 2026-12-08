"""Read one attribute from a Matter node and print its value.

  python3 /config/command_line/matter_read.py <node id> <endpoint/cluster/attribute>

For command_line sensors (packages/wifi.yaml). Some attributes, such as a
WiFi relay's RSSI (0/54/4), are never reported on change, so HA's Matter
entity keeps its first value. This asks the matter-server container, at
127.0.0.1:5580 on the host network, to read the attribute from the device.
Runs inside the homeassistant container, which has aiohttp.
"""

import asyncio
import json
import sys

import aiohttp


async def main(node: int, path: str) -> None:
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect("http://127.0.0.1:5580/ws", timeout=10) as ws:
            await ws.receive_json()  # server info
            await ws.send_json({"message_id": "1", "command": "read_attribute",
                                "args": {"node_id": node, "attribute_path": path}})
            while True:
                msg = await ws.receive_json()
                if msg.get("message_id") == "1":
                    break
    if "result" not in msg:
        sys.exit(f"node {node} {path}: {msg.get('details') or msg}")
    print(json.dumps(msg["result"][path]))


asyncio.run(asyncio.wait_for(main(int(sys.argv[1]), sys.argv[2]), 15))
