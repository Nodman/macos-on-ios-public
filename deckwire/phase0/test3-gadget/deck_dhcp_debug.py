#!/usr/bin/env python3
"""Deck side: why does the Mac get no DHCP lease? Run as root while `deckwire-gadget up` runs.

Listens on the USB interface for SECONDS (default 60) and prints every ARP and IPv4 UDP
frame, then the firewall, the sockets on ports 67/68 and the UDP counters. Changes nothing.
Usage: sudo phase0/test3-gadget/deck_dhcp_debug.py [IFNAME] [SECONDS]
"""
import socket
import subprocess
import sys
import time

ifname = sys.argv[1] if len(sys.argv) > 1 else "usb0"
seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 60
TYPES = {1: "DISCOVER", 2: "OFFER", 3: "REQUEST", 4: "DECLINE", 5: "ACK", 6: "NAK", 7: "RELEASE", 8: "INFORM"}


def mac(b):
    return ":".join("%02x" % x for x in b)


def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception as e:
        return "(%s)" % e


def counters():
    return sh("nstat -az UdpInDatagrams UdpNoPorts UdpInErrors UdpRcvbufErrors IpInDiscards 2>/dev/null | tail -n +2")


before = counters()
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(0x0003))
s.bind((ifname, 0))
s.settimeout(1)
print("listening on %s for %d s; replug the cable at the Mac now" % (ifname, seconds))
end, seen = time.time() + seconds, {}
while time.time() < end:
    try:
        d, addr = s.recvfrom(4096)
    except socket.timeout:
        continue
    direction = "out" if addr[2] == socket.PACKET_OUTGOING else "in "
    ethertype = d[12:14]
    if ethertype == b"\x08\x06":
        line = "%s ARP %s asks/says %s -> %s" % (direction, mac(d[6:12]), socket.inet_ntoa(d[28:32]),
                                                 socket.inet_ntoa(d[38:42]))
    elif ethertype == b"\x08\x00" and d[23] == 17:
        ihl = (d[14] & 15) * 4
        u = 14 + ihl
        sport, dport = int.from_bytes(d[u:u + 2], "big"), int.from_bytes(d[u + 2:u + 4], "big")
        line = "%s UDP %s %s:%d -> %s:%d len %d" % (direction, mac(d[6:12]), socket.inet_ntoa(d[26:30]), sport,
                                                    socket.inet_ntoa(d[30:34]), dport, len(d))
        if 67 in (sport, dport):
            b = d[u + 8:]
            kind, i = "?", 240
            while i + 1 < len(b) and b[i] != 255:
                if b[i] == 0:
                    i += 1
                    continue
                if b[i] == 53:
                    kind = TYPES.get(b[i + 2], str(b[i + 2]))
                i += 2 + b[i + 1]
            line += " DHCP %s hlen %d flags %04x chaddr %s cookie %s" % (
                kind, b[2], int.from_bytes(b[10:12], "big"), mac(b[28:34]), b[236:240].hex())
    else:
        continue
    seen[line] = seen.get(line, 0) + 1
    if seen[line] == 1:
        print(line)
print("--- frames seen (count x frame) ---")
for line, n in seen.items():
    print("%3d x %s" % (n, line))
if not seen:
    print("none: no ARP or IPv4 UDP crossed %s" % ifname)
print("--- UDP counters before ---\n%s\n--- after ---\n%s" % (before, counters()))
print("--- sockets on 67/68 ---\n%s" % sh("ss -ulnp | grep -E ':6[78] '"))
print("--- firewall ---")
print("nft lines: %s; drop/reject/policy lines:" % sh("nft list ruleset | grep -c ."))
print(sh("nft list ruleset | grep -nE 'drop|reject|policy' | head -12"))
print(sh("iptables -S 2>/dev/null | head -6"))
print("rp_filter all/%s: %s / %s" % (ifname, sh("cat /proc/sys/net/ipv4/conf/all/rp_filter"),
                                     sh("cat /proc/sys/net/ipv4/conf/%s/rp_filter" % ifname)))
