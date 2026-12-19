#!/usr/bin/env python3
"""Show or set the garage camera's network settings over ONVIF.

Run it through scripts/garage-camera-network.sh, which loads
GARAGE_CAMERA_HOST, CAMERA_GATEWAY_HOST and GARAGE_CAMERA_PASSWORD.

The camera must keep the address GARAGE_CAMERA_HOST, without DHCP, and use
camera-cloud (CAMERA_GATEWAY_HOST) as its gateway. With DHCP, the router
would become its gateway again and the camera would reach IMOU's cloud. The
camera ignores the DNS server that ONVIF sets: camera-cloud answers its DNS
queries anyway.

  garage-camera-network.py            show the settings, change nothing
  garage-camera-network.py --apply    set them
  garage-camera-network.py --online   turn DHCP back on: the router becomes
                                      the gateway, and the IMOU app works again
                                      until the next --apply

Each failed login counts: after a few, the camera blocks this computer for
about 30 minutes. Needs only the Python standard library.
"""

import base64
import datetime
import hashlib
import os
import re
import sys
import time
import urllib.error
import urllib.request

HOST = os.environ["GARAGE_CAMERA_HOST"]
GATEWAY = os.environ["CAMERA_GATEWAY_HOST"]
PASSWORD = os.environ["GARAGE_CAMERA_PASSWORD"]
NS = 'xmlns="http://www.onvif.org/ver10/device/wsdl" xmlns:tt="http://www.onvif.org/ver10/schema"'


def call(body):
    """Sends one ONVIF device call as admin, with a WS-Security digest."""
    nonce = os.urandom(16)
    created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + PASSWORD.encode()).digest()).decode()
    envelope = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"'
        ' xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"'
        ' xmlns:wsu="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">'
        "<s:Header><wsse:Security><wsse:UsernameToken><wsse:Username>admin</wsse:Username>"
        '<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
        f"{digest}</wsse:Password>"
        '<wsse:Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(nonce).decode()}</wsse:Nonce><wsu:Created>{created}</wsu:Created>"
        f"</wsse:UsernameToken></wsse:Security></s:Header><s:Body>{body}</s:Body></s:Envelope>"
    )
    request = urllib.request.Request(f"http://{HOST}/onvif/device_service", envelope.encode(),
                                     {"Content-Type": "application/soap+xml"})
    try:
        return urllib.request.urlopen(request, timeout=10).read().decode()
    except urllib.error.HTTPError as error:
        sys.exit(f"The camera refused {body[:40]}...: HTTP {error.code}\n{error.read().decode()[:500]}")


def show():
    """Prints the settings. Returns True when they are the wanted ones."""
    interfaces = call(f"<GetNetworkInterfaces {NS}/>")
    wlan = interfaces[interfaces.index('token="wlan0"'):]
    dhcp = re.search(r"<[\w:]*DHCP>(\w+)<", wlan)[1]
    addresses = re.findall(r"<[\w:]*Address>([\d.]+)<", wlan)
    gateway = re.search(r"<[\w:]*IPv4Address>([\d.]+)<", call(f"<GetNetworkDefaultGateway {NS}/>"))[1]
    print(f"wlan0: {', '.join(addresses)}, DHCP {dhcp}; gateway {gateway}")
    return dhcp == "false" and HOST in addresses and gateway == GATEWAY


def apply():
    call(f"<SetNetworkInterfaces {NS}><InterfaceToken>wlan0</InterfaceToken>"
         "<NetworkInterface><tt:Enabled>true</tt:Enabled><tt:IPv4><tt:Enabled>true</tt:Enabled>"
         f"<tt:Manual><tt:Address>{HOST}</tt:Address><tt:PrefixLength>24</tt:PrefixLength></tt:Manual>"
         "<tt:DHCP>false</tt:DHCP></tt:IPv4></NetworkInterface></SetNetworkInterfaces>")
    # The camera can take a few seconds to answer on its new settings.
    time.sleep(8)
    call(f"<SetNetworkDefaultGateway {NS}><IPv4Address>{GATEWAY}</IPv4Address></SetNetworkDefaultGateway>")


def online():
    call(f"<SetNetworkInterfaces {NS}><InterfaceToken>wlan0</InterfaceToken>"
         "<NetworkInterface><tt:Enabled>true</tt:Enabled><tt:IPv4><tt:Enabled>true</tt:Enabled>"
         "<tt:DHCP>true</tt:DHCP></tt:IPv4></NetworkInterface></SetNetworkInterfaces>")
    # dnsmasq gives it the same address (config/devices.toml).
    time.sleep(20)
    show()


def main():
    args = sys.argv[1:]
    if args not in ([], ["--apply"], ["--online"]):
        sys.exit(__doc__)
    if args == ["--online"]:
        online()
        return
    if show():
        print("The settings are right.")
        return
    if not args:
        sys.exit(f"Wanted: {HOST}, DHCP false; gateway {GATEWAY}. Run with --apply to set them.")
    apply()
    if not show():
        sys.exit("The camera did not keep the settings.")
    print("Done.")


if __name__ == "__main__":
    main()
