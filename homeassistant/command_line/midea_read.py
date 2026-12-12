"""Print the heat pump readings that the midea integration leaves out.

  python3 /config/command_line/midea_read.py
  {"outdoor": 7, "buffer_tank": 36, "activity": "Hot water"}

For the command_line sensor in packages/heat_pump.yaml. The controller sends
these values in the same reply as the water temperatures, but HA's midea
integration drops them. This opens its own short connection to the
controller, next to the integration's, and only reads. It uses the
integration's library and takes the address, token and key from its config
entry. Runs inside the homeassistant container.
"""

import asyncio
import json
import sys

from midealocal.const import ProtocolVersion
from midealocal.devices.c3 import MideaC3Device
from midealocal.devices.c3.message import MessageC3Response, MessageQueryUnitPara

NOT_CONNECTED = 127  # the value of a sensor that is not fitted
HEADER = 10  # bytes before the body of a reply

# What the pump is doing: (body byte, bit, name), first match wins. From the
# vendor's script for this controller: T_0000_C3_171H120F_2023062601.lua in
# https://github.com/wuwentao/midea-lua
ACTIVITIES = (
    (29, 1, "Defrosting"),  # fgDefrost
    (29, 2, "Freeze protection"),  # fgAntiFreezeRun
    (31, 5, "Hot water"),  # fgDHWRun
    (31, 4, "Heating"),  # fgHeatRun
    (31, 3, "Cooling"),  # fgCoolRun
)


class Reader(MideaC3Device):
    """The heat pump, asked only for its unit parameters."""

    reply: MessageC3Response | None = None
    raw: bytes = b""

    def build_query(self):
        return [MessageQueryUnitPara(self._message_protocol_version)]

    def process_message(self, msg):
        message = MessageC3Response(msg)
        if hasattr(message, "temp_t4"):
            self.reply = message
            self.raw = bytes(msg)[HEADER:]
        return super().process_message(msg)


def celsius(value: int) -> int | None:
    """Decode a signed byte."""
    if value == NOT_CONNECTED:
        return None
    return value - 256 if value > NOT_CONNECTED else value


def activity(body: bytes) -> str:
    """Name what the pump is doing."""
    return next((name for byte, bit, name in ACTIVITIES if body[byte] >> bit & 1), "Idle")


async def main() -> None:
    with open("/config/.storage/core.config_entries") as f:
        entries = json.load(f)["data"]["entries"]
    d = next(e["data"] for e in entries if e["domain"] == "midea")
    pump = Reader(
        name=d["name"], device_id=d["device_id"], ip_address=d["ip_address"],
        port=d["port"], token=d["token"], key=d["key"],
        device_protocol=ProtocolVersion(d["protocol"]), model=d["model"],
        subtype=d["subtype"], mac=d.get("mac"), serial_number=d.get("sn"),
    )
    try:
        await pump.connect(check_protocol=True)
    finally:
        await pump.close_socket()
    if pump.reply is None:
        sys.exit("the heat pump did not answer")
    print(json.dumps({
        "outdoor": celsius(pump.reply.temp_t4),  # T4
        "buffer_tank": celsius(pump.reply.temp_tb_t1),  # Tbt1
        "activity": activity(pump.raw),
    }))


asyncio.run(asyncio.wait_for(main(), 20))
