#!/usr/bin/env python3
"""Read config/devices.toml: the devices with a fixed address.

Run it to check the file (scripts/check-env.sh does). render.py and
router-sync.py import it.
"""
import ipaddress
import re
import sys
import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config"
FIELDS = {"mac": str, "ip": str, "internet": bool, "why": str}
OPTIONAL = {"gateway": str}  # the name of another device


def load():
    """Return {name: {mac, ip, internet, why[, gateway]}}, or exit with every error."""
    devices = tomllib.loads((CONFIG / "devices.toml").read_text())
    errors, seen = [], {}
    for name, device in devices.items():
        if not re.fullmatch(r"[a-z0-9-]+", name):
            errors.append(f"{name}: use a-z, 0-9 and - in the name")
        types = {k: type(v) for k, v in device.items()} if isinstance(device, dict) else {}
        if {k: v for k, v in types.items() if k not in OPTIONAL} != FIELDS or any(
            types[k] != OPTIONAL[k] for k in types.keys() & OPTIONAL.keys()
        ):
            errors.append(f"{name}: needs exactly mac, ip, internet (true or false) and why, and may have gateway")
            continue
        if "gateway" in device and device["gateway"] not in devices.keys() - {name}:
            errors.append(f"{name}: gateway {device['gateway']} is not another device here")
        if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", device["mac"]):
            errors.append(f"{name}: {device['mac']} is not a MAC address in capitals")
        try:
            ipaddress.IPv4Address(device["ip"])
        except ValueError:
            errors.append(f"{name}: {device['ip']} is not an IPv4 address")
        for key in ("mac", "ip"):
            other = seen.setdefault(device[key], name)
            if other != name:
                errors.append(f"{name}: {other} has the same {key}, {device[key]}")
    hosts = re.findall(r"^([A-Z0-9_]+_HOST)=([\d.]+)$", (CONFIG / "variables.env").read_text(), re.M)
    errors += [f"{name}={ip} (variables.env) is not here" for name, ip in hosts if ip not in seen]
    if errors:
        sys.exit("config/devices.toml:\n  " + "\n  ".join(errors))
    return devices


def dnsmasq_conf():
    """The devices as dnsmasq options: a fixed address and a name for each,
    and a gateway for those that have one."""
    lines = ["# Rendered by scripts/render.py from config/devices.toml."]
    devices = load()
    for name, device in devices.items():
        if "gateway" in device:
            lines.append(f"dhcp-host={device['mac']},set:{name},{device['ip']},{name}")
            lines.append(f"dhcp-option=tag:{name},option:router,{devices[device['gateway']]['ip']}")
        else:
            lines.append(f"dhcp-host={device['mac']},{device['ip']},{name}")
        lines.append(f"host-record={name}.ehome,{device['ip']}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(f"config/devices.toml OK ({len(load())} devices)")
