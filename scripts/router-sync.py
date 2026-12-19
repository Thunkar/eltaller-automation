#!/usr/bin/env python3
"""Make the router match config/dhcp-reservations.txt.

Run it through scripts/router-sync.sh, which loads ROUTER_URL,
ROUTER_USERNAME, ROUTER_PASSWORD, ROUTER_DNS_IPV4 and ROUTER_DNS_IPV6. It
drives the web interface of the Digi ZTE F8748 and syncs two of its lists:

  - the DHCP reservations: Red local > LAN > IPv4 > Restricción de DHCP;
  - the internet blocks of the devices marked "lan": Internet > Seguridad >
    Controles Parentales, a rule with "Acceso a internet prohibido" all day.
    The block stops internet traffic only. The LAN still reaches the device.

It also sets the DNS servers that the router's DHCP servers hand out:
ROUTER_DNS_IPV4 (two servers) and ROUTER_DNS_IPV6 (up to three), both
comma-separated. The router's own resolver forwards to Digi's, which
answers 127.0.0.1 for torrent indexers.

  router-sync.py                  show the differences and change nothing
  router-sync.py --apply          add the missing entries, fix wrong ones
  router-sync.py --apply --prune  also delete the entries not in the file
  router-sync.py --dhcp on|off    turn the router's DHCP and DHCPv6 servers on
                                  or off, and nothing else
  router-sync.py --leases         print the router's leases in the format of
                                  dnsmasq's lease file, and change nothing

Without --prune it keeps the router's extra entries and lists them. The
router holds at most 10 reservations. Needs only the Python standard
library and the openssl command.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "config" / "dhcp-reservations.txt"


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
    def __init__(self, url):
        self.url = url.rstrip("/")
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

    @property
    def host(self):
        return urllib.parse.urlparse(self.url).hostname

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


class Reservations:
    """Red local > LAN > IPv4 > Restricción de DHCP."""
    title = "DHCP reservation"
    view = "/?_type=menuView&_tag=lanMgrIpv4&Menu3Location=0"
    data = "/?_type=menuData&_tag=Localnet_LanMgrIpv4_DHCPStaticRule_lua.lua"
    mac_key = "MACAddr"

    @staticmethod
    def wanted(rows):
        return [{"Name": n, "MACAddr": mac, "IPAddr": ip} for n, mac, ip, _ in rows]

    @staticmethod
    def fields(inst_id, e):
        mac, ip = e["MACAddr"], e["IPAddr"]
        return ([("_InstID", inst_id), ("MACAddr", mac), ("IPAddr", ip), ("Name", e["Name"])]
                + [(f"sub_MACAddr{i}", p) for i, p in enumerate(mac.split(":"))]
                + [(f"sub_IPAddr{i}", p) for i, p in enumerate(ip.split("."))]
                + [("Btn_cancel_DHCPStaticRule", ""), ("Btn_apply_DHCPStaticRule", "")])


class InternetBlocks:
    """Internet > Seguridad > Controles Parentales: no internet, all day."""
    title = "internet block"
    view = "/?_type=menuView&_tag=parentCtrl&Menu3Location=0"
    data = "/?_type=menuData&_tag=firewall_parentctrl_lua.lua"
    mac_key = "ChildId"
    rule = {"Enable": "1", "Week": "127", "StartHour": "0", "StartMin": "0",
            "EndHour": "23", "EndMin": "59", "FilterMode": "NotAllowed"}

    @classmethod
    def wanted(cls, rows):
        return [{"Name": n, "ChildId": mac, **cls.rule}
                for n, mac, _, access in rows if access == "lan"]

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


class Ipv4Dns:
    """Red local > LAN > IPv4 > Servidor DHCP: ISP DNS off, two servers."""
    title = "DHCPv4 DNS"
    view = "/?_type=menuView&_tag=lanMgrIpv4&Menu3Location=0"
    data = "/?_type=menuData&_tag=Localnet_LanMgrIpv4_DHCPBasicCfg_lua.lua"
    encoded = ("IPAddr", "MinAddress", "MaxAddress", "DNSServer1", "DNSServer2")

    @staticmethod
    def servers(config):
        c = next(i for i in config if "DnsServerSource" in i)
        return [c["DNSServer1"], c["DNSServer2"]] if c["DnsServerSource"] == "0" else ["ISP DNS"]

    @staticmethod
    def form(config, servers, host):
        c = next(i for i in config if "DnsServerSource" in i)
        dns1, dns2 = servers
        return ([("IF_URL_HOST", host), ("_InstID", c["_InstID"]), ("IPAddr", c["IPAddr"]),
                 ("SubMask", c["SubMask"]), ("SubnetMask", c["SubnetMask"]),
                 ("MinAddress", c["MinAddress"]), ("MaxAddress", c["MaxAddress"]),
                 ("IPRouters", ""), ("DNSServer1", dns1), ("DNSServer2", dns2),
                 ("LeaseTime", c["LeaseTime"]), ("ServerEnable", c["ServerEnable"])]
                + ip_parts("IPAddr", c["IPAddr"]) + ip_parts("SubMask", c["SubMask"])
                + ip_parts("MinAddress", c["MinAddress"]) + ip_parts("MaxAddress", c["MaxAddress"])
                + [("DnsServerSource", "0")] + ip_parts("DNSServer1", dns1)
                + ip_parts("DNSServer2", dns2)
                + [("DomainName", c["DomainName"]), ("Btn_cancel_DHCPBasicCfg", ""),
                   ("Btn_apply_DHCPBasicCfg", "")])


class Ipv6Dns:
    """Red local > LAN > IPv6 > Servidor DHCPv6: manual DNS, up to three servers.

    The router's RA sets the "other configuration" flag, so clients take
    their DNS servers from DHCPv6.
    """
    title = "DHCPv6 DNS"
    view = "/?_type=menuView&_tag=lanMgrIpv6&Menu3Location=0"
    data = "/?_type=menuData&_tag=dhcp6s_dhcpserver_lua.lua"
    encoded = ()

    @staticmethod
    def servers(config):
        c = next(i for i in config if "ManualDNSEnable" in i)
        if c["ManualDNSEnable"] != "1":
            return ["Auto"]
        return [c[f"DNSAddr{n}"] for n in (1, 2, 3) if c[f"DNSAddr{n}"]]

    @staticmethod
    def form(config, servers, host):
        c = next(i for i in config if "ManualDNSEnable" in i)
        dns = next(i for i in config if "Ipv6DnsOrigin" in i)
        addrs = (servers + ["", "", ""])[:3]
        manual = [("IANAManualPrefixes", c["IANAManualPrefixes"])] if c["IsPrefixAutoMode"] != "1" else []
        return ([("_InstID", c["_InstID"]), ("_InstID_DNS", dns["_InstID"]), ("_InstID_POOL", ""),
                 ("IANAEnable", c["IANAEnable"]), ("IsPrefixAutoMode", c["IsPrefixAutoMode"])]
                + manual
                + [("Enable", c["Enable"]), ("ManualDNSEnable", "1")]
                + [(f"DNSAddr{n}", a) for n, a in enumerate(addrs, 1)]
                + [("DnsRefreshTime", c["DnsRefreshTime"]),
                   ("Btn_cancel_IPv6DHCPServer", ""), ("Btn_apply_IPv6DHCPServer", ""),
                   ("Btn_PrefixUpd_IPv6DHCPServer", ""), ("Btn_SelfUpd_IPv6DHCPServer", "")])


def sync_dns(router, page, servers, apply):
    """Set the DNS servers of one DHCP server. Return whether they differed."""
    config = router.read(page)
    now = page.servers(config)
    if now == servers:
        return False
    print(f"  fix {page.title}: {' '.join(now)} -> {' '.join(servers)}")
    if apply:
        router.submit(page.data, [("IF_ACTION", "Apply")]
                      + page.form(config, servers, router.host), page.encoded)
        if page.servers(router.read(page)) != servers:
            sys.exit(f"router: the {page.title} change did not stick")
    return True


class Leases:
    """Red local > LAN > IPv4 > Direcciones asignadas (DHCP)."""
    view = Ipv4Dns.view
    data = "/?_type=menuData&_tag=Localnet_LanMgrIpv4_DHCPHostInfo_lua.lua"


def print_leases(router):
    """dnsmasq's format: expiry, MAC, IP, name, client id. * is unknown."""
    now = int(time.time())
    for lease in router.read(Leases):
        left = int(lease["ExpiredTime"])
        if left > 0:  # -1 is a reservation: dnsmasq has those in its config
            name = html.unescape(lease["HostName"])
            if not re.fullmatch(r"[A-Za-z0-9-]{1,63}", name):
                name = "*"
            print(now + left, lease["MACAddr"].lower(), lease["IPAddr"], name, "*")


def set_dhcp(router, on):
    """Turn the DHCP and DHCPv6 servers on or off. They keep their settings."""
    want = "1" if on else "0"
    for page, key, servers in ((Ipv4Dns, "ServerEnable", dns_servers("ROUTER_DNS_IPV4", 2, 2)),
                               (Ipv6Dns, "Enable", dns_servers("ROUTER_DNS_IPV6", 1, 3))):
        name = page.title.removesuffix(" DNS")
        config = router.read(page)
        server = next(i for i in config if key in i)
        if server[key] != want:
            server[key] = want
            router.submit(page.data, [("IF_ACTION", "Apply")]
                          + page.form(config, servers, router.host), page.encoded)
            if next(i for i in router.read(page) if key in i)[key] != want:
                sys.exit(f"router: the {name} change did not stick")
        print(f"router: {name} server {'on' if on else 'off'}")


def dns_servers(name, low, high):
    servers = [s for s in os.environ[name].split(",") if s]
    if not low <= len(servers) <= high:
        sys.exit(f"{name}: give {low} to {high} servers, comma-separated")
    return servers


def rows():
    out = []
    for line in FILE.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            name, mac, ip, access = line.split()[:4]
            out.append((name, mac.lower(), ip, access))
    return out


def plan(page, wanted, current, prune):
    """Return the changes to make, the conflicts, and the router's extra entries.

    A change is (kind, instance id, entry, the router's entry or None).
    Deletions come first, so they free room for the additions.
    """
    by_mac = {r[page.mac_key].lower(): r for r in current}
    by_ip = {r["IPAddr"]: r for r in current if "IPAddr" in r}
    changes, conflicts = [], []
    for e in wanted:
        rule = by_mac.get(e[page.mac_key])
        other = by_ip.get(e.get("IPAddr"))
        if other and other[page.mac_key].lower() != e[page.mac_key]:
            conflicts.append(f"{e['Name']}: {e['IPAddr']} is reserved for "
                             f"{other['Name']} ({other[page.mac_key]})")
        elif rule is None:
            changes.append(("add", "-1", e, None))
        elif any(rule.get(k) != v for k, v in e.items() if k != page.mac_key):
            changes.append(("fix", rule["_InstID"], e, rule))
    macs = {e[page.mac_key] for e in wanted}
    extra = [r for r in current if r[page.mac_key].lower() not in macs]
    if prune:
        changes = [("delete", r["_InstID"], r, None) for r in extra] + changes
        extra = []
    return changes, conflicts, extra


def describe(page, e):
    return f"{e['Name']:26} {e[page.mac_key]} {e.get('IPAddr', '')}".rstrip()


def report(page, changes, conflicts, extra):
    for kind, _, e, rule in changes:
        was = f" (now {rule['Name']})" if rule else ""
        print(f"  {kind} {page.title}: {describe(page, e)}{was}")
    for c in conflicts:
        print(f"  CONFLICT {page.title}: {c}")
    for r in extra:
        print(f"  extra {page.title} on the router, kept: {describe(page, r)}")


def sync(router, page, wanted, apply, prune):
    """Sync one list. Return whether it had conflicts and whether it differed."""
    changes, conflicts, extra = plan(page, wanted, router.read(page), prune)
    report(page, changes, conflicts, extra)
    if changes and apply:
        for kind, inst_id, e, _ in changes:
            router.send(page, "Delete" if kind == "delete" else "Apply", inst_id, e)
        left, _, _ = plan(page, wanted, router.read(page), prune)
        if left:
            report(page, left, [], [])
            sys.exit(f"router: some {page.title} changes did not stick")
    return bool(conflicts), bool(changes)


def main():
    args = sys.argv[1:]
    if args not in ([], ["--apply"], ["--apply", "--prune"], ["--leases"],
                    ["--dhcp", "on"], ["--dhcp", "off"]):
        sys.exit(__doc__)
    apply, prune = bool(args), "--prune" in args
    entries = rows()
    dns = [(Ipv4Dns, dns_servers("ROUTER_DNS_IPV4", 2, 2)),
           (Ipv6Dns, dns_servers("ROUTER_DNS_IPV6", 1, 3))]
    router = Router(os.environ["ROUTER_URL"])
    router.login(os.environ["ROUTER_USERNAME"], os.environ["ROUTER_PASSWORD"])
    try:
        if args[:1] == ["--leases"]:
            return print_leases(router)
        if args[:1] == ["--dhcp"]:
            return set_dhcp(router, args[1] == "on")
        results = [sync(router, page, page.wanted(entries), apply, prune)
                   for page in (Reservations, InternetBlocks)]
        results += [(False, sync_dns(router, page, servers, apply)) for page, servers in dns]
    finally:
        router.logout()
    if not any(changed for _, changed in results):
        print("the router matches config/dhcp-reservations.txt and its DNS variables")
    elif apply:
        print("applied: the router matches config/dhcp-reservations.txt and its DNS variables")
    else:
        print("dry run: run with --apply to make these changes")
    if any(conflict for conflict, _ in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
