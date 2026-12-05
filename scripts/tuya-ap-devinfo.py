#!/usr/bin/env python3
"""Print the device info of a Tuya device in AP pairing mode. Read-only.

Join the device's open SmartLife-XXXX network first, then run:

    python3 scripts/tuya-ap-devinfo.py <UnTuyaOS3 checkout> [device address]

ap-ota.py expects the device at 192.168.176.1. Some modules use another AP
subnet. Pass the gateway of the address the AP gave you (`ip -4 route show
dev wlan0`) as the second argument.

It sends only FRM_AP_CFG_GET_DEV_INFO, the first request of UnTuyaOS3's
ap-ota.py, and changes nothing on the device. Use the result to check the
product key and firmware version before you flash (see docs/tuya-flashing.md).
Needs the UnTuyaOS3 Python requirements (pycryptodome, py-datastruct, sslpsk3).
"""
import importlib.util
import json
import sys
from hashlib import md5
from pathlib import Path

if len(sys.argv) not in (2, 3):
    sys.exit(__doc__)
ap_ota = Path(sys.argv[1]) / "scripts" / "ap-ota.py"
spec = importlib.util.spec_from_file_location("ap_ota", ap_ota)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
if len(sys.argv) == 3:
    m.VICTIM_IP = sys.argv[2]
print(f"device: {m.VICTIM_IP}")

# The AP-mode key that ap-ota.py uses.
key = md5(bytes.fromhex("4f 58 4c 76 73 6c 43 76 55 78 63 54 50 4c 47 4f")).digest()
sock = m.get_socket(True)
frame = m.Lpv35Frame(type=m.FRM_AP_CFG_GET_DEV_INFO, sequence=1, data=b"")
sock.sendall(frame.encrypt_and_pack(key))
reply = m.Lpv35Frame.unpack_and_decrypt(sock.recv(1024), key)
sock.close()
info = json.loads(reply.data)
for k in ("productKey", "softVer", "modules_softVer", "baselineVer", "protocolVer", "hid"):
    print(f"{k}: {info.get(k)}")
