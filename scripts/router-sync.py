#!/usr/bin/env python3
"""Make the router match config/dhcp-reservations.txt.

Run it through scripts/router-sync.sh, which loads ROUTER_URL,
ROUTER_USERNAME and ROUTER_PASSWORD. It drives the web interface of the
Digi ZTE F8748 and syncs two of its lists:

  - the DHCP reservations: Red local > LAN > IPv4 > Restricción de DHCP;
  - the internet blocks of the devices marked "lan": Internet > Seguridad >
    Controles Parentales, a rule with "Acceso a internet prohibido" all day.
    The block stops internet traffic only. The LAN still reaches the device.

  router-sync.py                  show the differences and change nothing
  router-sync.py --apply          add the missing entries, fix wrong ones
  router-sync.py --apply --prune  also delete the entries not in the file

Without --prune it keeps the router's extra entries and lists them. The
router holds at most 10 reservations. Needs only the Python standard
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

    def read(self, page):
        """Open the page's view, keep its session token, and read its list."""
        view = self.get(page.view)
        token = re.search(r'_sessionTmpToken = "((?:\\x[0-9a-fA-F]{2})+)"', view)
        if not token:
            sys.exit("router: no session token on the page (login expired?)")
        self.token = bytes.fromhex(token.group(1).replace("\\x", "")).decode()
        return instances(self.check(self.get(page.data)))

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
        fields = [("IF_ACTION", action)] + page.fields(inst_id, entry)
        body = "&".join(f"{k}={encode(v)}" for k, v in fields)
        body += f"&_sessionTOKEN={self.token}"
        self.check(self.post(page.data, body, {"Check": self.signature(body)}))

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
    if args not in ([], ["--apply"], ["--apply", "--prune"]):
        sys.exit(__doc__)
    apply, prune = bool(args), "--prune" in args
    entries = rows()
    router = Router(os.environ["ROUTER_URL"])
    router.login(os.environ["ROUTER_USERNAME"], os.environ["ROUTER_PASSWORD"])
    try:
        results = [sync(router, page, page.wanted(entries), apply, prune)
                   for page in (Reservations, InternetBlocks)]
    finally:
        router.logout()
    if not any(changed for _, changed in results):
        print("the router matches config/dhcp-reservations.txt")
    elif apply:
        print("applied: the router matches config/dhcp-reservations.txt")
    else:
        print("dry run: run with --apply to make these changes")
    if any(conflict for conflict, _ in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
