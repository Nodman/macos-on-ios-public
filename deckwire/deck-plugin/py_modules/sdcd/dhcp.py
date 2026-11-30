"""A minimal single-lease DHCPv4 server for the USB network link (RFC 2131 / 2132).

The link is point-to-point: the Deck at one end, the Mac at the other. macOS configures
a new network service by DHCP, so this hands the Mac its one address and nothing else:
no router (the Mac must not send its internet traffic to the Deck) and no DNS server.

LeaseServer is pure logic (bytes in, replies out) and is what the tests exercise.
DhcpService runs it on a UDP socket bound to the USB interface only (SO_BINDTODEVICE),
and also checks the arrival interface of every packet (IP_PKTINFO).

Lease rules:
- One lease. The first client to ask gets it; another client is ignored (DISCOVER) or
  refused (NAK) while that lease is held, until it expires, is released, or the link
  goes down (reset(), called on every cable disconnect).
- An OFFER reserves the address for OFFER_HOLD seconds.
- REQUEST with another server's identifier: the client picked someone else; stay quiet.
- INIT-REBOOT / RENEW / REBIND for an address that isn't the client's: NAK, so a Mac that
  remembers an old address starts over at once instead of waiting.
"""
import ipaddress
import logging
import select
import socket
import struct
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("sdcd.dhcp")

SERVER_PORT, CLIENT_PORT = 67, 68
MAGIC = b"\x63\x82\x53\x63"
BOOTREQUEST, BOOTREPLY = 1, 2
HTYPE_ETHER = 1
FLAG_BROADCAST = 0x8000
MIN_PACKET = 300  # BOOTP minimum; some clients drop shorter replies

DISCOVER, OFFER, REQUEST, DECLINE, ACK, NAK, RELEASE, INFORM = 1, 2, 3, 4, 5, 6, 7, 8
MESSAGE_NAMES = {DISCOVER: "DISCOVER", OFFER: "OFFER", REQUEST: "REQUEST", DECLINE: "DECLINE",
                 ACK: "ACK", NAK: "NAK", RELEASE: "RELEASE", INFORM: "INFORM"}

OPT_PAD, OPT_SUBNET_MASK, OPT_HOSTNAME = 0, 1, 12
OPT_REQUESTED_IP, OPT_LEASE_TIME, OPT_MESSAGE_TYPE, OPT_SERVER_ID = 50, 51, 53, 54
OPT_PARAM_LIST, OPT_MESSAGE, OPT_RENEWAL, OPT_REBINDING, OPT_CLIENT_ID = 55, 56, 58, 59, 61
OPT_END = 255

LEASE_SECONDS = 24 * 3600
OFFER_HOLD = 60.0
ZERO = "0.0.0.0"
BROADCAST = "255.255.255.255"

_HEADER = struct.Struct("!BBBBIHH4s4s4s4s16s64s128s")  # 236 bytes, then the magic cookie


@dataclass
class Packet:
    op: int = BOOTREQUEST
    htype: int = HTYPE_ETHER
    hlen: int = 6
    hops: int = 0
    xid: int = 0
    secs: int = 0
    flags: int = 0
    ciaddr: str = ZERO
    yiaddr: str = ZERO
    siaddr: str = ZERO
    giaddr: str = ZERO
    chaddr: bytes = bytes(16)
    options: dict[int, bytes] = field(default_factory=dict)

    @property
    def mac(self) -> bytes:
        return self.chaddr[:self.hlen]

    @property
    def message_type(self) -> int | None:
        value = self.options.get(OPT_MESSAGE_TYPE)
        return value[0] if value and len(value) == 1 else None

    def ip_option(self, code: int) -> str | None:
        value = self.options.get(code)
        return socket.inet_ntoa(value) if value and len(value) == 4 else None


def parse(data: bytes) -> Packet | None:
    """A DHCP packet, or None if it isn't one (too short, no magic cookie, bad options)."""
    if len(data) < _HEADER.size + 4 or data[_HEADER.size:_HEADER.size + 4] != MAGIC:
        return None
    (op, htype, hlen, hops, xid, secs, flags, ciaddr, yiaddr, siaddr, giaddr,
     chaddr, _sname, _file) = _HEADER.unpack_from(data)
    if hlen > 16:
        return None
    options: dict[int, bytes] = {}
    i = _HEADER.size + 4
    while i < len(data):
        code = data[i]
        if code == OPT_PAD:
            i += 1
            continue
        if code == OPT_END:
            break
        if i + 1 >= len(data):
            return None
        length = data[i + 1]
        value = data[i + 2:i + 2 + length]
        if len(value) != length:
            return None
        # RFC 3396: repeated options are concatenated
        options[code] = options.get(code, b"") + value
        i += 2 + length
    return Packet(op=op, htype=htype, hlen=hlen, hops=hops, xid=xid, secs=secs, flags=flags,
                  ciaddr=socket.inet_ntoa(ciaddr), yiaddr=socket.inet_ntoa(yiaddr),
                  siaddr=socket.inet_ntoa(siaddr), giaddr=socket.inet_ntoa(giaddr),
                  chaddr=chaddr, options=options)


def build(p: Packet) -> bytes:
    """Encode a packet: message type first, then server id, then the rest by code."""
    out = bytearray(_HEADER.pack(p.op, p.htype, p.hlen, p.hops, p.xid, p.secs, p.flags,
                                 socket.inet_aton(p.ciaddr), socket.inet_aton(p.yiaddr),
                                 socket.inet_aton(p.siaddr), socket.inet_aton(p.giaddr),
                                 p.chaddr.ljust(16, b"\0")[:16], bytes(64), bytes(128)))
    out += MAGIC
    order = sorted(p.options, key=lambda c: (c != OPT_MESSAGE_TYPE, c != OPT_SERVER_ID, c))
    for code in order:
        value = p.options[code]
        for start in range(0, max(1, len(value)), 255):  # RFC 3396 for long values
            chunk = value[start:start + 255]
            out += bytes([code, len(chunk)]) + chunk
    out.append(OPT_END)
    if len(out) < MIN_PACKET:
        out += bytes(MIN_PACKET - len(out))
    return bytes(out)


def _ip(addr: str) -> bytes:
    return socket.inet_aton(addr)


def _u32(value: int) -> bytes:
    return struct.pack("!I", value)


def format_mac(mac: bytes) -> str:
    return ":".join(f"{b:02x}" for b in mac)


@dataclass
class Reply:
    data: bytes
    address: str  # where to send it (UDP port 68): BROADCAST, or the client's current address


class LeaseServer:
    """The DHCP logic for one interface and one client address."""

    def __init__(self, server_ip: str, client_ip: str, prefix: int,
                 lease_seconds: int = LEASE_SECONDS, ifindex: int | None = None):
        network = ipaddress.ip_network(f"{server_ip}/{prefix}", strict=False)
        if ipaddress.ip_address(client_ip) not in network:
            raise ValueError(f"{client_ip} is not in {network}")
        self.server_ip, self.client_ip = server_ip, client_ip
        self.netmask = str(network.netmask)
        self.lease_seconds = lease_seconds
        self.ifindex = ifindex
        self.requests = 0  # DHCP requests received on the interface: are any arriving at all?
        self.reset()

    def reset(self):
        """Forget the lease (a new connection: the client may be a different machine)."""
        self.owner: bytes | None = None
        self.expires = 0.0
        self.bound = False

    def lease(self, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        active = self.bound and self.owner is not None and now < self.expires
        return {"client_ip": self.client_ip if active else None,
                "client_mac": format_mac(self.owner) if active else None,
                "expires_in": int(self.expires - now) if active else None}

    def lease_key(self) -> tuple:
        """What the lease is, without its countdown: changes only when the lease does."""
        return self.owner, self.bound

    def _eligible(self, mac: bytes, now: float) -> bool:
        return self.owner is None or self.owner == mac or now >= self.expires

    def handle(self, data: bytes, ifindex: int | None = None, now: float | None = None) -> list[Reply]:
        now = time.monotonic() if now is None else now
        if self.ifindex is not None and ifindex is not None and ifindex != self.ifindex:
            return []  # arrived on another interface
        p = parse(data)
        if p is None or p.op != BOOTREQUEST or p.htype != HTYPE_ETHER or p.hlen != 6:
            return []
        self.requests += 1
        if p.giaddr != ZERO:
            return []  # relayed: never on a point-to-point USB link
        kind = p.message_type
        mac = p.mac
        if kind == DISCOVER:
            if not self._eligible(mac, now):
                log.info("DISCOVER from %s ignored: the lease belongs to %s",
                         format_mac(mac), format_mac(self.owner))
                return []
            if self.owner != mac or not self.bound:
                self.owner, self.bound, self.expires = mac, False, now + OFFER_HOLD
            return [self._reply(p, OFFER, self.client_ip)]
        if kind == REQUEST:
            return self._request(p, mac, now)
        if kind == DECLINE:
            if p.ip_option(OPT_SERVER_ID) == self.server_ip and self.owner == mac:
                log.warning("%s declined %s (address conflict?)", format_mac(mac), self.client_ip)
                self.reset()
            return []
        if kind == RELEASE:
            if self.owner == mac and p.ciaddr == self.client_ip:
                log.info("%s released %s", format_mac(mac), self.client_ip)
                self.reset()
            return []
        if kind == INFORM:
            if p.ciaddr == ZERO:
                return []
            return [self._reply(p, ACK, ZERO, to=p.ciaddr)]
        return []

    def _request(self, p: Packet, mac: bytes, now: float) -> list[Reply]:
        server_id = p.ip_option(OPT_SERVER_ID)
        requested = p.ip_option(OPT_REQUESTED_IP)
        if server_id is not None:  # SELECTING: answering an OFFER
            if server_id != self.server_ip:
                if self.owner == mac and not self.bound:
                    self.reset()  # it chose another server; drop our offer
                return []
            wanted = requested or p.ciaddr
        elif p.ciaddr != ZERO:  # RENEWING / REBINDING
            wanted = p.ciaddr
        else:  # INIT-REBOOT
            wanted = requested
        if wanted != self.client_ip or not self._eligible(mac, now):
            log.info("NAK to %s for %s", format_mac(mac), wanted)
            return [self._reply(p, NAK, ZERO)]
        self.owner, self.bound, self.expires = mac, True, now + self.lease_seconds
        log.info("lease %s to %s", self.client_ip, format_mac(mac))
        return [self._reply(p, ACK, self.client_ip, to=p.ciaddr if p.ciaddr != ZERO else None)]

    def _reply(self, req: Packet, kind: int, yiaddr: str, to: str | None = None) -> Reply:
        options = {OPT_MESSAGE_TYPE: bytes([kind]), OPT_SERVER_ID: _ip(self.server_ip)}
        if kind == NAK:
            options[OPT_MESSAGE] = b"wrong address for this link"
        else:
            options[OPT_SUBNET_MASK] = _ip(self.netmask)
            if kind != ACK or yiaddr != ZERO:  # an INFORM reply carries no lease times
                options[OPT_LEASE_TIME] = _u32(self.lease_seconds)
                options[OPT_RENEWAL] = _u32(self.lease_seconds // 2)
                options[OPT_REBINDING] = _u32(self.lease_seconds * 7 // 8)
        reply = Packet(op=BOOTREPLY, htype=req.htype, hlen=req.hlen, xid=req.xid, flags=req.flags,
                       ciaddr=req.ciaddr if kind == ACK else ZERO, yiaddr=yiaddr,
                       siaddr=ZERO, giaddr=ZERO, chaddr=req.chaddr, options=options)
        # NAKs and anything for a client without an address are broadcast (RFC 2131 4.1).
        return Reply(build(reply), to if (to and kind != NAK) else BROADCAST)


class DhcpService:
    """Runs a LeaseServer on `ifname`'s UDP port 67 in a background thread."""

    def __init__(self, ifname: str, server: LeaseServer, on_change=None,
                 port: int = SERVER_PORT, client_port: int = CLIENT_PORT):
        self.ifname, self.server, self.on_change = ifname, server, on_change
        self.port, self.client_port = port, client_port
        self.sock: socket.socket | None = None
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, self.ifname.encode())
            s.setsockopt(socket.IPPROTO_IP, socket.IP_PKTINFO, 1)
            s.bind((ZERO, self.port))
        except OSError:
            s.close()
            raise
        self.server.ifindex = socket.if_nametoindex(self.ifname)
        self.sock = s
        self.thread = threading.Thread(target=self._loop, daemon=True, name="dhcp")
        self.thread.start()
        log.info("DHCP server on %s: %s for the Mac", self.ifname, self.server.client_ip)

    def stop(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=2)
        if self.sock:
            self.sock.close()
            self.sock = None

    def _loop(self):
        anc_size = socket.CMSG_SPACE(12)  # struct in_pktinfo
        while not self.stopping.is_set():
            try:
                readable, _, _ = select.select([self.sock], [], [], 0.5)
                if not readable:
                    continue
                data, ancdata, _, _ = self.sock.recvmsg(2048, anc_size)
            except OSError as e:
                log.warning("DHCP receive failed: %s", e)
                self.stopping.wait(1)
                continue
            ifindex = None
            for level, kind, value in ancdata:
                if level == socket.IPPROTO_IP and kind == socket.IP_PKTINFO and len(value) >= 4:
                    ifindex = struct.unpack_from("i", value)[0]
            before = self.server.lease_key()
            for reply in self.server.handle(data, ifindex):
                try:
                    self.sock.sendto(reply.data, (reply.address, self.client_port))
                except OSError as e:
                    log.warning("DHCP send to %s failed: %s", reply.address, e)
            if self.on_change and self.server.lease_key() != before:
                try:
                    self.on_change()
                except Exception:
                    log.exception("DHCP lease change handler failed; still serving")
