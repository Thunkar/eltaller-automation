#!/usr/bin/env python3
"""Make the router's DHCP reservations match config/dhcp-reservations.txt.

Run it through scripts/router-dhcp.sh, which loads ROUTER_URL,
ROUTER_USERNAME and ROUTER_PASSWORD. It drives the web interface of the
Digi ZTE F8748: Red local > LAN > IPv4 > Restricción de DHCP.

  router-dhcp.py                  show the differences and change nothing
  router-dhcp.py --apply          add the missing reservations, fix wrong ones
  router-dhcp.py --apply --prune  also delete the reservations not in the file

Without --prune it keeps the router's extra reservations and lists them.
The router holds at most 10 reservations. Needs only the Python standard
library and the openssl command.
"""

import hashlib
import html
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "config" / "dhcp-reservations.txt"
VIEW = "/?_type=menuView&_tag=lanMgrIpv4&Menu3Location=0"
RULES = "/?_type=menuData&_tag=Localnet_LanMgrIpv4_DHCPStaticRule_lua.lua"


def encode(value):
    """Encode a value as the page's encodeURIComponent does."""
    return urllib.parse.quote(str(value), safe="-_.!~*'()")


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

    def rules(self):
        """Open the IPv4 page, keep its session token, and read the rules."""
        page = self.get(VIEW)
        token = re.search(r'_sessionTmpToken = "((?:\\x[0-9a-fA-F]{2})+)"', page)
        if not token:
            sys.exit("router: no session token on the LAN page (login expired?)")
        self.token = bytes.fromhex(token.group(1).replace("\\x", "")).decode()
        return instances(self.check(self.get(RULES)))

    @staticmethod
    def check(xml):
        error = re.search(r"<IF_ERRORSTR>(.*?)</IF_ERRORSTR>", xml)
        if not error or error.group(1) != "SUCC":
            sys.exit(f"router: {html.unescape(error.group(1)) if error else xml[:200]}")
        return xml

    def send(self, action, inst_id, name, mac, ip):
        """Send one rule, as the page's buttons do.

        action is Apply (inst_id -1 adds a rule) or Delete.
        """
        fields = [("IF_ACTION", action), ("_InstID", inst_id),
                  ("MACAddr", mac), ("IPAddr", ip), ("Name", name)]
        fields += [(f"sub_MACAddr{i}", part) for i, part in enumerate(mac.split(":"))]
        fields += [(f"sub_IPAddr{i}", part) for i, part in enumerate(ip.split("."))]
        fields += [("Btn_cancel_DHCPStaticRule", ""), ("Btn_apply_DHCPStaticRule", "")]
        body = "&".join(f"{k}={encode(v)}" for k, v in fields)
        body += f"&_sessionTOKEN={self.token}"
        self.check(self.post(RULES, body, {"Check": self.signature(body)}))

    def signature(self, body):
        """The page's integrity check: RSA of the body's SHA-256, in base64."""
        digest = hashlib.sha256(body.encode()).hexdigest()
        with tempfile.NamedTemporaryFile("w", suffix=".pem") as pem:
            pem.write(self.pubkey)
            pem.flush()
            out = subprocess.run(
                ["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", pem.name,
                 "-pkeyopt", "rsa_padding_mode:pkcs1"],
                input=digest.encode(), capture_output=True, check=True).stdout
        return subprocess.run(["base64", "-w0"], input=out, capture_output=True,
                              check=True).stdout.decode()


def wanted():
    rows = []
    for line in FILE.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            name, mac, ip = line.split()[:3]
            rows.append((name, mac.lower(), ip))
    return rows


def plan(rows, current, prune=False):
    """Return the changes to make, the conflicts, and the router's extra rules.

    Deletions come first, so they free room for the additions.
    """
    by_mac = {r["MACAddr"].lower(): r for r in current}
    by_ip = {r["IPAddr"]: r for r in current}
    changes, conflicts = [], []
    for name, mac, ip in rows:
        rule = by_mac.get(mac)
        other = by_ip.get(ip)
        if other and other["MACAddr"].lower() != mac:
            conflicts.append(f"{name}: {ip} is reserved for {other['Name']} ({other['MACAddr']})")
        elif rule is None:
            changes.append(("add", "-1", name, mac, ip, None))
        elif rule["IPAddr"] != ip or rule["Name"] != name:
            changes.append(("fix", rule["_InstID"], name, mac, ip, rule))
    macs = {mac for _, mac, _ in rows}
    extra = [r for r in current if r["MACAddr"].lower() not in macs]
    if prune:
        changes = [("delete", r["_InstID"], r["Name"], r["MACAddr"], r["IPAddr"], None)
                   for r in extra] + changes
        extra = []
    return changes, conflicts, extra


def report(changes, conflicts, extra):
    for kind, _, name, mac, ip, rule in changes:
        was = f" (now {rule['Name']} {rule['IPAddr']})" if rule else ""
        print(f"  {kind} {name:24} {mac} {ip}{was}")
    for c in conflicts:
        print(f"  CONFLICT {c}")
    for r in extra:
        print(f"  extra on the router, kept: {r['Name']} {r['MACAddr']} {r['IPAddr']}")


def main():
    args = sys.argv[1:]
    if args not in ([], ["--apply"], ["--apply", "--prune"]):
        sys.exit(__doc__)
    prune = "--prune" in args
    router = Router(os.environ["ROUTER_URL"])
    router.login(os.environ["ROUTER_USERNAME"], os.environ["ROUTER_PASSWORD"])
    try:
        changes, conflicts, extra = plan(wanted(), router.rules(), prune)
        report(changes, conflicts, extra)
        if not changes:
            print("router reservations match config/dhcp-reservations.txt")
        elif args:
            for kind, inst_id, name, mac, ip, _ in changes:
                router.send("Delete" if kind == "delete" else "Apply", inst_id, name, mac, ip)
            changes, conflicts, extra = plan(wanted(), router.rules(), prune)
            if changes:
                report(changes, [], [])
                sys.exit("router: some changes did not stick")
            print("applied: router reservations match config/dhcp-reservations.txt")
        else:
            print("dry run: run with --apply to make these changes")
    finally:
        router.logout()
    if conflicts:
        sys.exit(1)


if __name__ == "__main__":
    main()
