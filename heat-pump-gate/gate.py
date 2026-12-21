"""Lets the heat pump reach Midea's cloud for 5 minutes after it starts.

After each power-up, the pump's WiFi module accepts HA's local key only once
it has talked to Midea's cloud. After that it runs without the cloud. DHCP
makes this container the pump's gateway. The gate forwards nothing, except
in a window: after the pump's DHCP broadcast, which it sends when it starts,
and after this container starts, in case the NAS was off too. In the window
it forwards only TCP to the cloud's port. When the window closes, the pump's
cloud connection dies (docs/devices.md, "Heat pump").
"""
import logging
import os
import socket
import struct
import subprocess
import threading
import time

PUMP_IP = os.environ["PUMP_HOST"]
PUMP_MAC = bytes.fromhex(os.environ["PUMP_MAC"].replace(":", ""))
LAN = os.environ["LAN_SUBNET"]
CLOUD_PORT = os.environ.get("CLOUD_PORT", "28443")  # module-eu.msmartlife.net
WINDOW = int(os.environ.get("WINDOW_SECONDS", "300"))
OPEN_RULE = ["-s", PUMP_IP, "-p", "tcp", "--dport", CLOUD_PORT, "-j", "ACCEPT"]
log = logging.getLogger("heat-pump-gate")
closes_at = 0.0
lock = threading.Lock()


def iptables(*args, check=True):
    return subprocess.run(["iptables-legacy", *args], check=check).returncode


def setup():
    """Forward nothing but the cloud's replies, until a window opens.

    A restarted container keeps its rules, so this starts from scratch.
    """
    iptables("-P", "FORWARD", "DROP")
    iptables("-F", "FORWARD")
    iptables("-N", "WINDOW", check=False)
    iptables("-F", "WINDOW")
    iptables("-A", "FORWARD", "-d", PUMP_IP, "-m", "state", "--state", "ESTABLISHED", "-j", "ACCEPT")
    iptables("-A", "FORWARD", "-j", "WINDOW")
    iptables("-t", "nat", "-F", "POSTROUTING")
    iptables("-t", "nat", "-A", "POSTROUTING", "-s", PUMP_IP, "!", "-d", LAN, "-j", "MASQUERADE")


def open_window(reason):
    global closes_at
    with lock:
        if closes_at == 0:
            iptables("-A", "WINDOW", *OPEN_RULE)
            log.info("window open for %d s: %s", WINDOW, reason)
        closes_at = time.monotonic() + WINDOW


def close_when_due():
    global closes_at
    while True:
        time.sleep(5)
        with lock:
            if closes_at and time.monotonic() >= closes_at:
                iptables("-F", "WINDOW")
                closes_at = 0
                log.info("window closed")


def watch_dhcp():
    """Open a window at each DHCP broadcast from the pump: it has started."""
    sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800))
    while True:
        frame = sock.recv(2048)
        ip = frame[14:]
        if frame[6:12] != PUMP_MAC or len(ip) < 28 or ip[9] != 17:
            continue
        udp = ip[(ip[0] & 15) * 4:]
        if struct.unpack(">H", udp[2:4])[0] == 67:
            open_window("the pump asked for an address")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    setup()
    threading.Thread(target=close_when_due, daemon=True).start()
    open_window("this gate started")
    watch_dhcp()
