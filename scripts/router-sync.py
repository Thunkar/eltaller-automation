#!/usr/bin/env python3
"""Make the router match this repo.

Run it through scripts/router-sync.sh, which loads ROUTER_HOST,
ROUTER_USERNAME and ROUTER_PASSWORD. It drives the web interface of the Digi
ZTE F8748:

  - The internet blocks: one for each device with internet = false in
    config/devices.toml (Internet > Seguridad > Controles Parentales, a rule
    with "Acceso a internet prohibido" all day). A block stops internet
    traffic only. The LAN still reaches the device.
  - The DHCP and DHCPv6 servers: off, because dnsmasq on the NAS is the DHCP
    server (Red local > LAN).
  - The DNS servers in its IPv6 announcements: the NAS instead of Digi's (Red
    local > DNS, and "DNS Address Specified" in the DHCPv6 server's form).

  router-sync.py            show the differences and change nothing
  router-sync.py --apply    make the changes. It also deletes the blocks that
                            are not in the file
  router-sync.py --dhcp-on  turn the router's DHCP servers on and announce
                            Digi's DNS servers, for when the NAS is off
                            (docs/services.md, "DNS and DHCP")

Needs only the Python standard library and the openssl command.
"""

import base64
import hashlib
import html
import http.cookiejar
import ipaddress
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

import devices


def encode(value):
    """Encode a value as the page's encodeURIComponent does."""
    return urllib.parse.quote(str(value), safe="-_.!~*'()")


def run(args, data):
    return subprocess.run(args, input=data, capture_output=True, check=True).stdout


def aes(value, key, iv, decrypt=False):
    """The page's encodeParaValue and decodeParaValue: AES-256-CBC with zero
    padding, keyed by the SHA-256 of key and of iv."""
    args = ["openssl", "enc", "-aes-256-cbc", "-nopad",
            "-K", hashlib.sha256(key.encode()).hexdigest(),
            "-iv", hashlib.sha256(iv.encode()).hexdigest()[:32]]
    if decrypt:
        return run(args + ["-d"], base64.b64decode(value)).rstrip(b"\0").decode()
    raw = value.encode()
    return base64.b64encode(run(args, raw + b"\0" * (-len(raw) % 16))).decode()


def instances(xml):
    """Return the <Instance> elements of a router reply as dicts."""
    return [
        dict(re.findall(r"<ParaName>(.*?)</ParaName>\s*<ParaValue>(.*?)</ParaValue>", inst))
        for inst in re.findall(r"<Instance>(.*?)</Instance>", xml, re.S)
    ]


class Router:
    def __init__(self, host):
        self.host = host
        self.url = f"http://{host}"
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.token = ""
        self.pubkey = ""

    def get(self, path):
        with self.opener.open(self.url + path, timeout=30) as r:
            return r.read().decode("utf-8", "replace")

    def post(self, path, body, headers=None):
        req = urllib.request.Request(self.url + path, body.encode(), headers or {})
        with self.opener.open(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")

    def login(self, username, password):
        page = self.get("/")
        key = re.search(r'var pubKey = "(-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----)"', page)
        if not key:
            sys.exit("router: no public key on the login page (new firmware?)")
        self.pubkey = key.group(1).replace("\\n", "\n")
        sess = json.loads(self.get("/?_type=loginData&_tag=login_entry"))["sess_token"]
        random = re.search(r">([^<]+)<", self.get("/?_type=loginData&_tag=login_token")).group(1)
        body = urllib.parse.urlencode({
            "action": "login",
            "Password": hashlib.sha256((password + random).encode()).hexdigest(),
            "Username": username,
            "_sessionTOKEN": sess,
        })
        reply = json.loads(self.post("/?_type=loginData&_tag=login_entry", body))
        if not reply.get("login_need_refresh"):
            reply.pop("sess_token", None)
            sys.exit(f"router: login failed: {reply}")

    def logout(self):
        # The router allows one admin session: free it for the browser.
        self.post("/?_type=loginData&_tag=logout_entry",
                  f"IF_LogOff=1&_sessionTOKEN={encode(self.token)}")

    def read(self, page):
        """Open the page's view, keep its session token, and read its list.

        The router encrypts the values its <encode> element names, with the
        session token as key: decrypt them.
        """
        view = self.get(page.view)
        token = re.search(r'_sessionTmpToken = "((?:\\x[0-9a-fA-F]{2})+)"', view)
        if not token:
            sys.exit("router: no session token on the page (login expired?)")
        self.token = bytes.fromhex(token.group(1).replace("\\x", "")).decode()
        xml = self.check(self.get(page.data))
        encoded = ",".join(re.findall(r"<encode>(.*?)</encode>", xml)).split(",")
        return [{k: aes(v, self.token, self.token[::-1], decrypt=True)
                 if k in encoded and v else v for k, v in inst.items()}
                for inst in instances(xml)]

    @staticmethod
    def check(xml):
        error = re.search(r"<IF_ERRORSTR>(.*?)</IF_ERRORSTR>", xml)
        if not error or error.group(1) != "SUCC":
            sys.exit(f"router: {html.unescape(error.group(1)) if error else xml[:200]}")
        return xml

    def send(self, page, action, inst_id, entry):
        """Send one entry, as the page's buttons do.

        action is Apply (inst_id -1 adds an entry) or Delete.
        """
        self.submit(page.data, [("IF_ACTION", action)] + page.fields(inst_id, entry))

    def submit(self, path, fields, encoded=()):
        """Post a form as the page does.

        The page encrypts the fields it read encrypted, with a new key, and
        sends that key encrypted with the router's public key.
        """
        if encoded:
            key, iv = ("".join(random.choices("0123456789", k=16)) for _ in range(2))
            fields = [(k, aes(v, key, iv) if k in encoded else v) for k, v in fields]
            fields.append(("encode", self.rsa(f"{key}+{iv}")))
        body = "&".join(f"{k}={encode(v)}" for k, v in fields)
        body += f"&_sessionTOKEN={self.token}"
        digest = hashlib.sha256(body.encode()).hexdigest()
        self.check(self.post(path, body, {"Check": self.rsa(digest)}))

    def rsa(self, text):
        """The page's asyEncode: RSA with the router's public key, in base64."""
        with tempfile.NamedTemporaryFile("w", suffix=".pem") as pem:
            pem.write(self.pubkey)
            pem.flush()
            out = run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", pem.name,
                       "-pkeyopt", "rsa_padding_mode:pkcs1"], text.encode())
        return base64.b64encode(out).decode()


def having(config, field):
    """Return the instance of a page's list that has the field."""
    return next(i for i in config if field in i)


class InternetBlocks:
    """Internet > Seguridad > Controles Parentales: no internet, all day."""
    view = "/?_type=menuView&_tag=parentCtrl&Menu3Location=0"
    data = "/?_type=menuData&_tag=firewall_parentctrl_lua.lua"
    rule = {"Enable": "1", "Week": "127", "StartHour": "0", "StartMin": "0",
            "EndHour": "23", "EndMin": "59", "FilterMode": "NotAllowed"}

    @classmethod
    def wanted(cls):
        return {d["mac"].lower(): {"Name": name, "ChildId": d["mac"].lower(), **cls.rule}
                for name, d in devices.load().items() if not d["internet"]}

    @staticmethod
    def fields(inst_id, e):
        mac = e["ChildId"]
        return ([("Enable", e["Enable"]), ("_InstID", inst_id), ("ChildId", mac),
                 ("Week", e["Week"]), ("Name", e["Name"])]
                + [(f"sub_ChildId{i}", p) for i, p in enumerate(mac.split(":"))]
                + [(k, e[k]) for k in ("StartHour", "StartMin", "EndHour", "EndMin", "FilterMode")]
                + [("Btn_cancel_ParentCtrl", ""), ("Btn_apply_ParentCtrl", "")])


def ip_parts(name, addr):
    return [(f"sub_{name}{i}", p) for i, p in enumerate(addr.split("."))]


class Dhcpv4:
    """Red local > LAN > IPv4 > Servidor DHCP."""
    title = "DHCP server"
    view = "/?_type=menuView&_tag=lanMgrIpv4&Menu3Location=0"
    data = "/?_type=menuData&_tag=Localnet_LanMgrIpv4_DHCPBasicCfg_lua.lua"
    encoded = ("IPAddr", "MinAddress", "MaxAddress", "DNSServer1", "DNSServer2")

    @staticmethod
    def wanted(on):
        return {"ServerEnable": "1" if on else "0"}

    @staticmethod
    def form(config, host):
        c = having(config, "ServerEnable")
        return ([("IF_URL_HOST", host), ("_InstID", c["_InstID"]), ("IPAddr", c["IPAddr"]),
                 ("SubMask", c["SubMask"]), ("SubnetMask", c["SubnetMask"]),
                 ("MinAddress", c["MinAddress"]), ("MaxAddress", c["MaxAddress"]),
                 ("IPRouters", ""), ("DNSServer1", c["DNSServer1"]), ("DNSServer2", c["DNSServer2"]),
                 ("LeaseTime", c["LeaseTime"]), ("ServerEnable", c["ServerEnable"])]
                + ip_parts("IPAddr", c["IPAddr"]) + ip_parts("SubMask", c["SubMask"])
                + ip_parts("MinAddress", c["MinAddress"]) + ip_parts("MaxAddress", c["MaxAddress"])
                + [("DnsServerSource", c["DnsServerSource"])]
                + ip_parts("DNSServer1", c["DNSServer1"]) + ip_parts("DNSServer2", c["DNSServer2"])
                + [("DomainName", c["DomainName"]), ("Btn_cancel_DHCPBasicCfg", ""),
                   ("Btn_apply_DHCPBasicCfg", "")])


class Dhcpv6:
    """Red local > LAN > IPv6 > Servidor DHCPv6.

    Ipv6DnsOrigin also chooses the DNS servers that the router's IPv6
    announcements carry, even with the server off: 1 is Digi's ("DNS Address
    Through"), 0 is those of the Dns page ("DNS Address Specified").
    """
    title = "DHCPv6 server"
    view = "/?_type=menuView&_tag=lanMgrIpv6&Menu3Location=0"
    data = "/?_type=menuData&_tag=dhcp6s_dhcpserver_lua.lua"
    encoded = ()

    @staticmethod
    def wanted(on):
        return {"Enable": "1" if on else "0", "ManualDNSEnable": "0",
                "Ipv6DnsOrigin": "1" if on else "0"}

    @staticmethod
    def form(config, host):
        c, dns = having(config, "Enable"), having(config, "Ipv6DnsOrigin")
        manual = [("IANAManualPrefixes", c["IANAManualPrefixes"])] if c["IsPrefixAutoMode"] != "1" else []
        return ([("_InstID", c["_InstID"]), ("_InstID_DNS", dns["_InstID"]), ("_InstID_POOL", ""),
                 ("IANAEnable", c["IANAEnable"]), ("IsPrefixAutoMode", c["IsPrefixAutoMode"])]
                + manual
                + [("Enable", c["Enable"]), ("ManualDNSEnable", c["ManualDNSEnable"])]
                + [(f"DNSAddr{n}", c[f"DNSAddr{n}"]) for n in (1, 2, 3)]
                + [("Ipv6DnsOrigin", dns["Ipv6DnsOrigin"]), ("DnsRefreshTime", c["DnsRefreshTime"]),
                   ("Btn_cancel_IPv6DHCPServer", ""), ("Btn_apply_IPv6DHCPServer", ""),
                   ("Btn_PrefixUpd_IPv6DHCPServer", ""), ("Btn_SelfUpd_IPv6DHCPServer", "")])


class Dns:
    """Red local > DNS > DNS. Its IPv4 servers stay as they are."""
    title = "DNS servers"
    view = "/?_type=menuView&_tag=dns&Menu3Location=0"
    data = "/?_type=menuData&_tag=dns_localdns_lua.lua"
    encoded = ()

    @staticmethod
    def wanted(on):
        # The NAS's link-local address, which comes from its MAC address.
        mac = bytes.fromhex(devices.load()["nas"]["mac"].replace(":", ""))
        host = bytes([mac[0] ^ 2]) + mac[1:3] + b"\xff\xfe" + mac[3:]
        return {"SerIPv6Address1": str(ipaddress.IPv6Address(b"\xfe\x80" + bytes(6) + host)),
                "SerIPv6Address2": "::"}  # none

    @staticmethod
    def form(config, host):
        c = having(config, "SerIPv6Address1")
        return ([("_InstID", c["_InstID"])]
                + [(k, c[k]) for k in ("SerIPAddress1", "SerIPAddress2")]
                + ip_parts("SerIPAddress1", c["SerIPAddress1"]) + ip_parts("SerIPAddress2", c["SerIPAddress2"])
                + [(k, c[k]) for k in ("SerIPv6Address1", "SerIPv6Address2")]
                + [("Btn_cancel_LocalDnsServer", ""), ("Btn_apply_LocalDnsServer", "")])


def plan_blocks(router):
    """Return the changes to make: (verb, instance id, entry).

    Deletions come first, so they free room for the additions.
    """
    wanted = InternetBlocks.wanted()
    current = {r["ChildId"].lower(): r for r in router.read(InternetBlocks)}
    changes = [("delete", r["_InstID"], r) for mac, r in current.items() if mac not in wanted]
    for mac, entry in wanted.items():
        rule = current.get(mac)
        if rule is None:
            changes.append(("add", "-1", entry))
        elif any(rule.get(k) != v for k, v in entry.items() if k != "ChildId"):
            changes.append(("fix", rule["_InstID"], entry))
    return changes


def sync_blocks(router, apply):
    """Sync the internet blocks. Return whether they differed."""
    changes = plan_blocks(router)
    for verb, inst_id, entry in changes:
        print(f"  {verb} internet block: {entry['Name']} {entry['ChildId']}")
        if apply:
            router.send(InternetBlocks, "Delete" if verb == "delete" else "Apply", inst_id, entry)
    if changes and apply and plan_blocks(router):
        sys.exit("router: some internet block changes did not stick")
    return bool(changes)


def sync_page(router, page, on, apply):
    """Sync one page's settings. Return whether they differed."""
    config, wanted = router.read(page), page.wanted(on)
    changes = {k: v for k, v in wanted.items() if having(config, k)[k] != v}
    for k, v in changes.items():
        print(f"  {page.title}: {k} {having(config, k)[k]} -> {v}")
        having(config, k)[k] = v
    if changes and apply:
        router.submit(page.data, [("IF_ACTION", "Apply")] + page.form(config, router.host), page.encoded)
        config = router.read(page)
        if any(having(config, k)[k] != v for k, v in wanted.items()):
            sys.exit(f"router: the {page.title} changes did not stick")
    return bool(changes)


def main():
    if sys.argv[1:] not in ([], ["--apply"], ["--dhcp-on"]):
        sys.exit(__doc__)
    apply, dhcp_on = len(sys.argv) > 1, "--dhcp-on" in sys.argv
    router = Router(os.environ["ROUTER_HOST"])
    router.login(os.environ["ROUTER_USERNAME"], os.environ["ROUTER_PASSWORD"])
    try:
        changed = [sync_page(router, page, dhcp_on, apply) for page in (Dns, Dhcpv4, Dhcpv6)]
        if not dhcp_on:
            changed.append(sync_blocks(router, apply))
    finally:
        router.logout()
    if not any(changed):
        print("the router needs no changes")
    else:
        print("applied" if apply else "dry run: run with --apply to make these changes")


if __name__ == "__main__":
    main()
