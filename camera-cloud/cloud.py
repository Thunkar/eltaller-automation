"""Stands in for IMOU's cloud (Easy4IP) for the IMOU cameras.

Without its cloud, an IMOU camera drops off the WiFi every two minutes. This
server answers the cloud's DNS names, TLS services and UDP messages the way
IMOU's servers do, so the cameras stay connected and nothing leaves the LAN.
The cameras use this container as their gateway, and start.sh sends all of
their internet traffic here (docs/devices.md, "Garage camera").
"""
import asyncio
import datetime
import json
import logging
import os
import re
import ssl
import struct
import time

OWN_IP = os.environ["OWN_IP"]
CERT, KEY = os.environ.get("CERT", "/tmp/cert.pem"), os.environ.get("KEY", "/tmp/key.pem")
log = logging.getLogger("camera-cloud")
seen = set()


def log_once(*args):
    """Logs a message the first time only: the camera repeats most of them."""
    if args not in seen:
        seen.add(args)
        log.info(*args)


def utc(fmt):
    return datetime.datetime.now(datetime.timezone.utc).strftime(fmt)


# --- DNS: every name resolves to this host ----------------------------------
class Dns(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        try:
            qid, flags = struct.unpack(">HH", data[:4])
            i, labels = 12, []
            while data[i]:
                labels.append(data[i + 1:i + 1 + data[i]].decode())
                i += 1 + data[i]
            qtype = struct.unpack(">H", data[i + 1:i + 3])[0]
            question = data[12:i + 5]
        except (IndexError, struct.error, UnicodeDecodeError):
            return
        name = ".".join(labels)
        answers = b""
        if qtype == 1:
            answers = b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + bytes(map(int, OWN_IP.split(".")))
        log_once("dns %s %s", name, "A" if qtype == 1 else f"type {qtype}: no answer")
        header = struct.pack(">HHHHHH", qid, 0x8180 | (flags & 0x0100), 1, 1 if answers else 0, 0, 0)
        self.transport.sendto(header + question + answers, addr)


# --- NTP: this host's clock ---------------------------------------------------
class Ntp(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if len(data) < 48:
            return
        now = time.time() + 2208988800
        stamp = struct.pack(">II", int(now), int((now % 1) * 2**32))
        reply = (bytes([0x24, 2, data[2], 0xEC]) + b"\0" * 8 + b"LOCL"
                 + stamp + data[40:48] + stamp + stamp)
        self.transport.sendto(reply, addr)


# --- UDP P2P servers (ports 8800-8815): plain text "NFGET" messages ---------
class P2p(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        text = data.decode("latin1")
        path = text.split(" ", 2)[1] if " " in text else "?"
        cseq = re.search(r"CSeq: (-?\d+)", text)
        cseq = cseq[1] if cseq else "0"
        date = utc("%Y-%m-%dT%H:%M:%SZ")
        body = ""
        if path.startswith("/online/p2psrv/"):
            body = f"<body><DS>{OWN_IP}:8802</DS><US>{OWN_IP}:8803</US></body>"
        elif path == "/online/stun":
            body = ('<?xml version="1.0" encoding="UTF-8"?><body>'
                    f"<STUN>{OWN_IP}:8810</STUN><PortNum>6</PortNum><CheckSpace>240</CheckSpace></body>")
        elif path == "/p2p/stun/probe":
            seq = re.search(r"<seq>(-?\d+)</seq>", text)
            body = ('<?xml version="1.0" encoding="UTF-8"?><body>'
                    f"<seq>{seq[1] if seq else 0}</seq><ip>{addr[0]}</ip><port>{addr[1]}</port></body>")
        log_once("udp %s", path)
        head = f"HTTP/1.1 200 OK\r\nCSeq: {cseq}\r\nDate: {date}\r\n"
        if body:
            head += f"Content-Type: \r\nContent-Length: {len(body)}\r\n"
        self.transport.sendto((head + "\r\n" + body).encode(), addr)


# --- TLS services: HTTP-style requests with JSON bodies ---------------------
def dst_rules():
    """Europe's summer time: last Sunday of March to last Sunday of October."""
    year = datetime.date.today().year

    def last_sunday(month):
        d = datetime.date(year, month + 1, 1) - datetime.timedelta(days=1)
        return d - datetime.timedelta(days=(d.weekday() + 1) % 7)
    return {"areaID": 452, "offset": "3600", "timeZone": 1,
            "beginSunTime": last_sunday(3).strftime("%m-%d 03:00:00"),
            "endSunTime": last_sunday(10).strftime("%m-%d 03:00:00")}


def reply_for(path, peer):
    """Returns (body, close) for a request path, as IMOU's servers answer it."""
    replies = {
        "/register": {"IP": peer, "ruleVersion": "paas", "type": "easy4ip",
                      "DMS": {"port": 15301, "addr": "devicehttpproxy-fk.easy4ipcloud.com"},
                      "DevCfgServer": {"port": 42045, "addr": "deviceconfigserver.easy4ipcloud.com"},
                      "P2P": {"port": 8800, "addr": "www.easy4ipcloud.com"}},
        "/p2p/register": {"code": 10000, "desc": "success", "data": {}},
        "/logserver": {},
        "/login": {"heartBeatGap": 60, "reportStatusGap": 300},
        "/event/information/channelstatus": {"Msg": "Success", "Result": 20000},
        "/event/msgReport/query": {"msgReport": False},
    }
    if path == "/event/time/dst/check":
        return dst_rules(), False
    return replies.get(path), path == "/logserver"


def log_wifi(request, camera):
    """Logs the WiFi report the camera sends at each login, minus secrets."""
    try:
        report = json.loads(request)
    except ValueError:
        log.info("wifi report from %s: %r", camera, request[:300])
        return

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()
                    if not any(s in k.lower() for s in ("pass", "key", "psk", "pwd"))}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value
    log.info("wifi report from %s: %s", camera, json.dumps(clean(report), separators=(",", ":"))[:600])


async def http_session(reader, writer):
    peer = writer.get_extra_info("peername")[0]
    port = writer.get_extra_info("sockname")[1]
    try:
        while True:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin1").split("\r\n")
            path = lines[0].split(" ")[1] if " " in lines[0] else "?"
            headers = dict(l.split(": ", 1) for l in lines[1:] if ": " in l)
            request = await reader.readexactly(int(headers.get("Content-Length", 0)))
            if path == "/event/information/wifi":
                log_wifi(request, peer)
            body, close = reply_for(path, peer)
            data = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
            if path in ("/register", "/login"):
                log.info("tls %d %s from %s", port, path, peer)
            else:
                log_once("tls %d %s", port, path)
            out = ["HTTP/1.1 200 OK", f"CSeq: {headers.get('CSeq', '0')}",
                   f"X-Seq: {headers.get('X-Seq', headers.get('CSeq', '0'))}",
                   f"X-Date: {utc('%Y%m%dT%H%M%SZ')}", "Content-Type: application/json",
                   f"Content-Length: {len(data)}", "Connection: " + ("close" if close else "Keep-Alive")]
            writer.write(("\r\n".join(out) + "\r\n\r\n").encode() + data)
            await writer.drain()
            if close:
                break
    except (asyncio.IncompleteReadError, ConnectionError, ssl.SSLError, ValueError):
        pass
    finally:
        writer.close()


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%F %T")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(CERT, KEY)
    # The camera offers only old RSA cipher suites.
    tls.set_ciphers("ALL:@SECLEVEL=0")
    tls.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(Dns, local_addr=("0.0.0.0", 53))
    await loop.create_datagram_endpoint(Ntp, local_addr=("0.0.0.0", 123))
    for port in range(8800, 8816):
        await loop.create_datagram_endpoint(P2p, local_addr=("0.0.0.0", port))
    for port in (10000, 12337, 15301, 42045):
        await asyncio.start_server(http_session, "0.0.0.0", port, ssl=tls)
    log.info("serving on %s", OWN_IP)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
