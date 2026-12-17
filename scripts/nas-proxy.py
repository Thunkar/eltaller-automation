#!/usr/bin/env python3
"""Give the NAS's services <name>.local names. Runs ON the NAS, as root.

    ssh <nas> 'cat > nas-proxy.py' < scripts/nas-proxy.py   # DSM has no SFTP
    ssh -t <nas> sudo python3 nas-proxy.py           # show the plan
    ssh -t <nas> sudo python3 nas-proxy.py --apply   # change DSM

- LOCAL: a DSM reverse proxy entry <name>.local on port 80 for each service,
  with the LAN-only access control profile (--profile, default "home"). The
  mdns service (compose.yaml) announces every proxy name that ends in .local,
  so no DNS server is needed.
- The default servers on ports 80 and 443 close the connection for any name
  that no proxy entry serves (DEFAULT_DENY).

The other proxy entries are set up in DSM by hand and stay out of this public
repo. The script never changes them.

The script creates missing .local entries and fixes the backend, the profile and
the WebSocket headers of existing ones. It keeps their other settings and
never deletes an entry.
It uses DSM's own API (synowebapi), the same calls as the Login Portal page.
Python 3.8, stdlib only: that is what DSM has.
"""
import argparse
import json
import os
import re
import subprocess
import sys

# name -> where the proxy sends <name>.local. Use localhost where the service
# listens there: HA accepts proxied requests only from localhost and the
# docker networks.
LOCAL = {
    "ha": "http://localhost:8123",
    "esphome": "http://localhost:6052",
    "frigate": "http://localhost:8971",
    "jellyfin": "http://localhost:8096",
    "qbittorrent": "http://localhost:9865",
    "sonarr": "http://localhost:8989",
    "radarr": "http://localhost:7878",
    "prowlarr": "http://localhost:9696",
    "jackett": "http://localhost:9117",
    "seerr": "http://localhost:5055",
    "music": "http://localhost:8095",
    "immich": "http://localhost:2283",
    # It listens only on the NAS's LAN address (NAS_HOST).
    "voiceincubator": "http://192.168.1.181:8099",
    "webdav": "http://localhost:8080",
    "portainer": "http://localhost:9000",
    # DSM itself, which announces vault.local. Its port 5000 only redirects
    # the browser to https://vault.local:5001, where the certificate doesn't
    # match.
    "vault": "https://localhost:5001",
}

WEBSOCKET = [
    {"name": "Upgrade", "value": "$http_upgrade"},
    {"name": "Connection", "value": "$connection_upgrade"},
]
HTTP, HTTPS = 0, 1

# nginx.conf includes conf.d/www.*.conf only in its default servers on 80 and
# 443, so this file affects requests for names no proxy entry serves. 444
# closes the connection without an answer. Let's Encrypt HTTP challenges
# still pass.
DEFAULT_DENY_PATH = "/usr/local/etc/nginx/conf.d/www.eltaller-default-deny.conf"
DEFAULT_DENY = """\
# Written by eltaller-automation scripts/nas-proxy.py: close connections for
# names that no reverse proxy entry serves. Delete this file to undo.
ssl_reject_handshake on;
if ($request_uri !~ "^/\\.well-known/acme-challenge/") {
    return 444;
}
"""


def api(name, method, **params):
    cmd = ["/usr/syno/bin/synowebapi", "--exec", f"api={name}", f"method={method}", "version=1"]
    cmd += [f"{k}={json.dumps(v)}" for k, v in params.items()]
    out = subprocess.run(cmd, capture_output=True, text=True)
    try:
        res, _ = json.JSONDecoder().raw_decode(out.stdout[out.stdout.index("{"):])
    except ValueError:
        res = {}
    if not res.get("success"):
        sys.exit(f"{name} {method} failed:\n{out.stdout}{out.stderr}")
    return res.get("data") or {}


def fix(entry, backend, acl):
    """Return a copy of entry with our fields set."""
    e = json.loads(json.dumps(entry))
    scheme, host, port = re.fullmatch(r"(https?)://([^:/]+):(\d+)", backend).groups()
    e["backend"] = {"fqdn": host, "port": int(port), "protocol": HTTPS if scheme == "https" else HTTP}
    e["frontend"]["acl"] = acl
    headers = [{"name": h["name"], "value": h["value"]} for h in e.get("customize_headers", [])]
    names = {h["name"].lower() for h in headers}
    e["customize_headers"] = headers + [h for h in WEBSOCKET if h["name"].lower() not in names]
    return e


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--profile", default="home", help="the LAN-only access control profile")
    p.add_argument("--apply", action="store_true", help="change DSM (default: show the plan)")
    a = p.parse_args()
    if os.geteuid() != 0:
        sys.exit("run as root: sudo python3 nas-proxy.py ...")

    profiles = {x["name"]: x["UUID"] for x in api("SYNO.Core.AppPortal.AccessControl", "list").get("entries", [])}
    if a.profile not in profiles:
        sys.exit(f'no access control profile "{a.profile}"; there are: {", ".join(profiles) or "none"}')
    acl = profiles[a.profile]

    entries = api("SYNO.Core.AppPortal.ReverseProxy", "list").get("entries", [])
    by_front = {(e["frontend"].get("fqdn") or "", e["frontend"].get("port")): e for e in entries}
    changes = []
    for name, backend in LOCAL.items():
        fqdn = f"{name}.local"
        current = by_front.pop((fqdn, 80), None)
        if current is None:
            entry = fix({
                "description": f"{name} (local)",
                "frontend": {"fqdn": fqdn, "port": 80, "protocol": HTTP, "https": {"hsts": False}},
                "customize_headers": [],
                "proxy_connect_timeout": 60, "proxy_read_timeout": 60, "proxy_send_timeout": 60,
                "proxy_http_version": 1, "proxy_intercept_errors": False,
            }, backend, acl)
            changes.append(("create", fqdn, backend, entry))
        else:
            entry = fix(current, backend, acl)
            if entry != current:
                changes.append(("update", fqdn, backend, entry))

    for verb, fqdn, backend, _ in changes:
        print(f"{verb:7} {fqdn} -> {backend}, profile: {a.profile}")
    if not changes:
        print(".local entries: up to date")
    print(f"other entries, not changed: {len(by_front)}")

    deny_current = open(DEFAULT_DENY_PATH).read() if os.path.exists(DEFAULT_DENY_PATH) else None
    if deny_current != DEFAULT_DENY:
        print(f"write   {DEFAULT_DENY_PATH} (unknown names get no answer)")

    if not a.apply:
        print("\nnothing changed: run again with --apply")
        return

    for verb, *_, entry in changes:
        api("SYNO.Core.AppPortal.ReverseProxy", verb, entry=entry)

    if deny_current != DEFAULT_DENY:
        with open(DEFAULT_DENY_PATH, "w") as f:
            f.write(DEFAULT_DENY)
        test = subprocess.run(["/usr/bin/nginx", "-t"], capture_output=True, text=True)
        if test.returncode != 0:
            if deny_current is None:
                os.remove(DEFAULT_DENY_PATH)
            else:
                with open(DEFAULT_DENY_PATH, "w") as f:
                    f.write(deny_current)
            sys.exit(f"nginx rejected {DEFAULT_DENY_PATH}, restored the old state:\n{test.stderr}")
        subprocess.run(["/usr/bin/nginx", "-s", "reload"], check=True)
    print("done")


if __name__ == "__main__":
    main()
