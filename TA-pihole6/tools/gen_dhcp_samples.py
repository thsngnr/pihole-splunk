#!/usr/bin/env python3
"""Generate realistic Pi-hole v6 DHCP log lines (dnsmasq-dhcp) for testing.

Pi-hole v6 writes DHCP activity to /var/log/pihole/pihole.log with the
process name dnsmasq-dhcp. With dhcp.logging=true (dnsmasq log-dhcp) every
transaction is prefixed with its xid and followed by option details; with
misc.extraLogging=true DNS lines get the "<id> <client>/<port>" prefix.

Usage:
  gen_dhcp_samples.py [--hours 24] [--clients 25] [--seed 1] [--tz UTC] > pihole_dhcp.log
Timestamps are written in syslog format (no year / zone) like dnsmasq does.
All addresses are fictitious (192.168.50.0/24, fd00:50::/64, locally
administered MAC addresses).
"""
import argparse
import datetime as dt
import random

DEVICES = [
    ("laptop-ayse", "MSFT 5.0"), ("iphone-mehmet", None), ("ipad-salon", None),
    ("android-ali", "android-dhcp-15"), ("Pixel-8", "android-dhcp-15"), ("macbook-pro", None),
    ("smart-tv", "udhcp 1.36.1"), ("printer-hp", "Hewlett-Packard JetDirect"),
    ("roborock-s8", "udhcp 1.30.1"), ("hue-bridge", "udhcp 1.24.2"), ("nas", "dhcpcd-10.0.6:Linux-6.6"),
    ("raspberrypi", "dhcpcd-9.4.1:Linux-6.1"), ("ps5", None), ("xbox", "MSFT 5.0"),
    ("shelly-plug-1", "ESP32"), ("shelly-plug-2", "ESP32"), ("ring-doorbell", "udhcp 1.31.1"),
    ("work-laptop", "MSFT 5.0"), ("kindle", "udhcp 1.20.2"), ("sonos-kitchen", None),
    ("chromecast", "android-dhcp-12"), ("thermostat", "udhcp 1.29.3"), ("echo-dot", None),
    ("guest-phone", "android-dhcp-14"), ("windows-desktop", "MSFT 5.0"),
]
IFACE = "eth0"
RANGE = ("192.168.50.100", "192.168.50.199")
LEASE = "1d"


def mac(i):
    return "02:50:{:02x}:{:02x}:{:02x}:{:02x}".format(0xa0 + i // 256, i % 256, (i * 37) % 256, (i * 91) % 256)


def duid(i):
    return "00:01:00:01:2e:{:02x}:{:02x}:{:02x}:".format(i, (i * 7) % 256, (i * 13) % 256) + mac(i)


class Writer:
    def __init__(self, tz):
        self.lines = []
        self.tz = tz

    def add(self, t, proc, pid, msg):
        ts = t.strftime("%b %d %H:%M:%S")
        if ts[4] == "0":
            ts = ts[:4] + " " + ts[5:]  # syslog pads the day with a space
        self.lines.append((t, "{} {}[{}]: {}".format(ts, proc, pid, msg)))


def transaction(w, t, pid, xid, i, ip, name, vendor, kind, detail):
    dh = "dnsmasq-dhcp"
    p = (str(xid) + " ") if detail else ""
    m = mac(i)

    def s(sec):
        return t + dt.timedelta(milliseconds=sec)

    if kind in ("new", "nak", "full"):
        if detail:
            w.add(s(0), dh, pid, "{}available DHCP range: {} -- {}".format(p, *RANGE))
            if vendor:
                w.add(s(0), dh, pid, "{}vendor class: {}".format(p, vendor))
            w.add(s(0), dh, pid, "{}client provides name: {}".format(p, name))
        if kind == "full":
            w.add(s(1), dh, pid, "{}DHCPDISCOVER({}) {} no address available".format(p, IFACE, m))
            return
        w.add(s(1), dh, pid, "{}DHCPDISCOVER({}) {}".format(p, IFACE, m))
        if detail:
            w.add(s(2), dh, pid, "{}tags: {}".format(p, IFACE))
        w.add(s(2), dh, pid, "{}DHCPOFFER({}) {} {}".format(p, IFACE, ip, m))
        if detail:
            w.add(s(2), dh, pid, "{}requested options: 1:netmask, 3:router, 6:dns-server, 15:domain-name, 28:broadcast, 51:lease-time".format(p))
            w.add(s(2), dh, pid, "{}next server: 192.168.50.2".format(p))
            w.add(s(2), dh, pid, "{}sent size:  1 option: 53 message-type  2".format(p))
            w.add(s(2), dh, pid, "{}sent size:  4 option: 54 server-identifier  192.168.50.2".format(p))
            w.add(s(2), dh, pid, "{}sent size:  4 option: 51 lease-time  {}".format(p, LEASE))
            w.add(s(2), dh, pid, "{}sent size:  4 option:  3 router  192.168.50.1".format(p))
            w.add(s(2), dh, pid, "{}sent size:  4 option:  6 dns-server  192.168.50.2".format(p))
    if kind == "nak":
        w.add(s(40), dh, pid, "{}DHCPREQUEST({}) 10.0.0.23 {}".format(p, IFACE, m))
        w.add(s(41), dh, pid, "{}DHCPNAK({}) 10.0.0.23 {} wrong network".format(p, IFACE, m))
        return
    if kind in ("new", "renew"):
        w.add(s(50), dh, pid, "{}DHCPREQUEST({}) {} {}".format(p, IFACE, ip, m))
        w.add(s(51), dh, pid, "{}DHCPACK({}) {} {} {}".format(p, IFACE, ip, m, name))
        if detail:
            w.add(s(51), dh, pid, "{}sent size:  4 option: 51 lease-time  {}".format(p, LEASE))
        # dnsmasq registers the DHCP name in DNS
        w.add(s(52), "dnsmasq", pid, "DHCP {} is {}".format(name, ip))
    elif kind == "release":
        w.add(s(0), dh, pid, "{}DHCPRELEASE({}) {} {}".format(p, IFACE, ip, m))
    elif kind == "inform":
        w.add(s(0), dh, pid, "{}DHCPINFORM({}) {} {}".format(p, IFACE, ip, m))
        w.add(s(1), dh, pid, "{}DHCPACK({}) {} {} {}".format(p, IFACE, ip, m, name))
    elif kind == "decline":
        w.add(s(0), dh, pid, "{}DHCPDECLINE({}) {} {}".format(p, IFACE, ip, m))
    elif kind == "v6":
        ip6 = "fd00:50::{:x}".format(0x100 + i)
        d = duid(i)
        w.add(s(0), dh, pid, "{}DHCPSOLICIT({}) {}".format(p, IFACE, d))
        w.add(s(1), dh, pid, "{}DHCPADVERTISE({}) {} {}".format(p, IFACE, ip6, d))
        w.add(s(30), dh, pid, "{}DHCPREQUEST({}) {}".format(p, IFACE, d))
        w.add(s(31), dh, pid, "{}DHCPREPLY({}) {} {} {}".format(p, IFACE, ip6, d, name))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--clients", type=int, default=len(DEVICES))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tz", default="UTC", help="UTC or local")
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    now = dt.datetime.now(dt.timezone.utc) if a.tz == "UTC" else dt.datetime.now()
    start = now - dt.timedelta(hours=a.hours)
    w = Writer(a.tz)
    pid = 2115
    # service start
    w.add(start, "dnsmasq-dhcp", pid, "DHCP, IP range {} -- {}, lease time {}".format(RANGE[0], RANGE[1], LEASE))
    w.add(start, "dnsmasq-dhcp", pid, "DHCPv6, IP range fd00:50::100 -- fd00:50::1ff, lease time {}".format(LEASE))
    w.add(start, "dnsmasq-dhcp", pid, "DHCP packet received on wlan0 which has no address")
    devs = DEVICES[: a.clients]
    xid = 1000000000 + rnd.randint(0, 99999)
    for i, (name, vendor) in enumerate(devs):
        ip = "192.168.50.{}".format(100 + i)
        detail = i % 3 != 0  # mix of log-dhcp and plain lines
        t = start + dt.timedelta(minutes=rnd.randint(1, 30))
        xid += rnd.randint(1, 5000000)
        transaction(w, t, pid, xid, i, ip, name, vendor, "new", detail)
        # renewals roughly every half lease (12h) plus jitter, some mobile devices come and go
        t2 = t
        while True:
            t2 = t2 + dt.timedelta(hours=rnd.choice([1, 2, 4, 6, 12]), minutes=rnd.randint(0, 59))
            if t2 >= now:
                break
            xid += rnd.randint(1, 5000000)
            kind = rnd.choices(["renew", "release", "inform", "v6", "new"], [60, 8, 6, 10, 16])[0]
            if kind == "v6" and i % 2:
                kind = "renew"
            transaction(w, t2, pid, xid, i, ip, name, vendor, kind, detail)
    # a few failures
    for k in range(3):
        xid += 77
        t = start + dt.timedelta(hours=rnd.uniform(1, a.hours - 0.1))
        transaction(w, t, pid, xid, 200 + k, "192.168.50.250", "unknown-{}".format(k), None, "nak", True)
    t = start + dt.timedelta(hours=a.hours * 0.7)
    transaction(w, t, pid, xid + 1, 210, None, "visitor-tablet", "android-dhcp-13", "full", True)
    transaction(w, t + dt.timedelta(minutes=3), pid, xid + 2, 3, "192.168.50.103", "android-ali", None, "decline", False)
    w.add(t + dt.timedelta(minutes=5), "dnsmasq-dhcp", pid,
          "not giving name raspberrypi to the DHCP lease of 192.168.50.111 because the name exists in /etc/hosts with address 192.168.50.5")
    for _, line in sorted(w.lines, key=lambda x: x[0]):
        print(line)


if __name__ == "__main__":
    main()
