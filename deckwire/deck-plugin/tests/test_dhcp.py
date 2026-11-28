import os
import socket
import struct
import time

import pytest

from sdcd import dhcp
from sdcd.dhcp import (ACK, BOOTREPLY, BROADCAST, DISCOVER, INFORM, NAK, OFFER, RELEASE, REQUEST,
                       DECLINE, LeaseServer, Packet, build, parse)

SERVER, CLIENT = "10.77.90.1", "10.77.90.2"
MAC_A = bytes.fromhex("0a1122334455")
MAC_B = bytes.fromhex("0affeeddccbb")
IFINDEX = 7


def server(**kw):
    return LeaseServer(SERVER, CLIENT, 30, ifindex=IFINDEX, **kw)


def request(kind, mac=MAC_A, xid=0x1234, ciaddr="0.0.0.0", options=None, **fields):
    opts = {dhcp.OPT_MESSAGE_TYPE: bytes([kind]),
            dhcp.OPT_PARAM_LIST: bytes([1, 3, 6, 15, 119, 252, 95, 44, 46, 108])}  # like macOS
    opts.update(options or {})
    return build(Packet(xid=xid, ciaddr=ciaddr, chaddr=mac + bytes(10), options=opts, **fields))


def ip(addr):
    return socket.inet_aton(addr)


def one(replies):
    assert len(replies) == 1, replies
    return parse(replies[0].data), replies[0]


def discover(s, mac=MAC_A, now=0.0):
    return s.handle(request(DISCOVER, mac), IFINDEX, now)


def select(s, mac=MAC_A, now=1.0, server_id=SERVER, wanted=CLIENT):
    return s.handle(request(REQUEST, mac, options={dhcp.OPT_SERVER_ID: ip(server_id),
                                                   dhcp.OPT_REQUESTED_IP: ip(wanted)}), IFINDEX, now)


# ---- packets ---------------------------------------------------------------------

def test_build_parse_round_trip():
    p = Packet(op=BOOTREPLY, xid=0xDEADBEEF, secs=3, flags=dhcp.FLAG_BROADCAST, ciaddr="1.2.3.4",
               yiaddr=CLIENT, chaddr=MAC_A + bytes(10),
               options={dhcp.OPT_MESSAGE_TYPE: b"\x02", dhcp.OPT_SERVER_ID: ip(SERVER),
                        dhcp.OPT_HOSTNAME: b"x" * 300})
    data = build(p)
    assert len(data) >= dhcp.MIN_PACKET
    assert data[240:243] == b"\x35\x01\x02"  # message type first
    q = parse(data)
    assert (q.op, q.xid, q.secs, q.flags, q.ciaddr, q.yiaddr, q.mac) == \
        (BOOTREPLY, 0xDEADBEEF, 3, dhcp.FLAG_BROADCAST, "1.2.3.4", CLIENT, MAC_A)
    assert q.options[dhcp.OPT_HOSTNAME] == b"x" * 300  # split into 255-byte pieces and joined
    assert q.message_type == OFFER and q.ip_option(dhcp.OPT_SERVER_ID) == SERVER


def test_parse_rejects_garbage():
    assert parse(b"") is None
    assert parse(bytes(300)) is None  # no magic cookie
    good = bytearray(request(DISCOVER))
    assert parse(bytes(good[:239])) is None
    truncated = bytes(good[:240]) + bytes([dhcp.OPT_HOSTNAME, 20, 1, 2])
    assert parse(truncated) is None
    padded = bytes(good[:240]) + bytes([0, 0, dhcp.OPT_MESSAGE_TYPE, 1, DISCOVER, 255])
    assert parse(padded).message_type == DISCOVER


def test_parse_fixed_header_layout():
    data = request(REQUEST, ciaddr=CLIENT)
    assert data[0] == 1 and data[1] == 1 and data[2] == 6
    assert struct.unpack_from("!I", data, 4)[0] == 0x1234
    assert data[12:16] == ip(CLIENT)
    assert data[28:34] == MAC_A
    assert data[236:240] == dhcp.MAGIC


# ---- DISCOVER / OFFER / REQUEST / ACK -----------------------------------------------------

def test_full_round_trip():
    s = server()
    offer, r = one(discover(s))
    assert r.address == BROADCAST
    assert offer.op == BOOTREPLY and offer.message_type == OFFER and offer.xid == 0x1234
    assert offer.yiaddr == CLIENT and offer.mac == MAC_A
    assert offer.ip_option(dhcp.OPT_SERVER_ID) == SERVER
    assert offer.ip_option(dhcp.OPT_SUBNET_MASK) == "255.255.255.252"
    assert struct.unpack("!I", offer.options[dhcp.OPT_LEASE_TIME])[0] == dhcp.LEASE_SECONDS
    # never a router or DNS server: the Mac must keep its own internet connection
    for code in (3, 6, 15, 121, 249, 252):
        assert code not in offer.options
    assert s.lease(0.5)["client_ip"] is None  # an offer isn't a lease
    ack, r = one(select(s))
    assert ack.message_type == ACK and ack.yiaddr == CLIENT and r.address == BROADCAST
    assert 3 not in ack.options and 6 not in ack.options
    assert s.lease(2.0) == {"client_ip": CLIENT, "client_mac": "0a:11:22:33:44:55",
                            "expires_in": dhcp.LEASE_SECONDS - 1}


def test_renew_is_unicast_and_extends():
    s = server()
    discover(s)
    select(s, now=1.0)
    ack, r = one(s.handle(request(REQUEST, ciaddr=CLIENT), IFINDEX, 40000.0))
    assert ack.message_type == ACK and r.address == CLIENT and ack.ciaddr == CLIENT
    assert s.lease(40001.0)["expires_in"] == dhcp.LEASE_SECONDS - 1


def test_init_reboot_known_and_wrong_address():
    s = server()
    ack, _ = one(s.handle(request(REQUEST, options={dhcp.OPT_REQUESTED_IP: ip(CLIENT)}), IFINDEX, 0))
    assert ack.message_type == ACK  # a Mac that remembers the address gets it straight back
    s = server()
    nak, r = one(s.handle(request(REQUEST, options={dhcp.OPT_REQUESTED_IP: ip("192.168.1.50")}),
                          IFINDEX, 0))
    assert nak.message_type == NAK and nak.yiaddr == "0.0.0.0" and r.address == BROADCAST
    assert dhcp.OPT_LEASE_TIME not in nak.options


def test_request_for_another_server_is_silent_and_drops_offer():
    s = server()
    discover(s, MAC_A)
    assert select(s, MAC_A, server_id="192.168.1.1") == []
    offer, _ = one(discover(s, MAC_B, now=2.0))  # the reservation is gone
    assert offer.mac == MAC_B


def test_wrong_requested_address_is_nak():
    s = server()
    discover(s)
    nak, _ = one(select(s, wanted="10.77.90.3"))
    assert nak.message_type == NAK


# ---- one lease: foreign clients and requests ----------------------------------------------

def test_second_client_ignored_while_leased():
    s = server()
    discover(s, MAC_A)
    select(s, MAC_A)
    assert discover(s, MAC_B, now=5.0) == []
    nak, _ = one(select(s, MAC_B, now=5.0))
    assert nak.message_type == NAK
    assert s.lease(6.0)["client_mac"] == "0a:11:22:33:44:55"


def test_offer_reservation_expires():
    s = server()
    discover(s, MAC_A, now=0.0)
    assert discover(s, MAC_B, now=10.0) == []
    offer, _ = one(discover(s, MAC_B, now=dhcp.OFFER_HOLD + 1))
    assert offer.mac == MAC_B


def test_lease_expiry_frees_the_address():
    s = server()
    discover(s)
    select(s, now=1.0)
    assert discover(s, MAC_B, now=dhcp.LEASE_SECONDS) == []
    one(discover(s, MAC_B, now=dhcp.LEASE_SECONDS + 2))
    assert s.lease(dhcp.LEASE_SECONDS + 2)["client_ip"] is None


def test_reset_on_new_link():
    s = server()
    discover(s, MAC_A)
    select(s, MAC_A)
    s.reset()
    one(discover(s, MAC_B, now=3.0))


def test_release_and_decline():
    s = server()
    discover(s)
    select(s)
    s.handle(request(RELEASE, MAC_B, ciaddr=CLIENT), IFINDEX, 2.0)  # not its lease
    assert s.lease(2.0)["client_ip"] == CLIENT
    assert s.handle(request(RELEASE, ciaddr=CLIENT), IFINDEX, 3.0) == []
    assert s.lease(3.0)["client_ip"] is None
    discover(s)
    select(s)
    s.handle(request(DECLINE, options={dhcp.OPT_SERVER_ID: ip(SERVER),
                                       dhcp.OPT_REQUESTED_IP: ip(CLIENT)}), IFINDEX, 4.0)
    assert s.lease(4.0)["client_ip"] is None


def test_inform_gets_options_without_lease():
    s = server()
    ack, r = one(s.handle(request(INFORM, ciaddr=CLIENT), IFINDEX, 0))
    assert ack.message_type == ACK and ack.yiaddr == "0.0.0.0" and r.address == CLIENT
    assert dhcp.OPT_LEASE_TIME not in ack.options
    assert ack.ip_option(dhcp.OPT_SUBNET_MASK) == "255.255.255.252"
    assert s.handle(request(INFORM), IFINDEX, 0) == []  # INFORM needs an address


def test_ignored_packets():
    s = server()
    assert s.handle(request(DISCOVER), IFINDEX + 1, 0) == []  # another interface
    assert s.handle(request(DISCOVER, op=BOOTREPLY), IFINDEX, 0) == []  # a server's reply
    assert s.handle(request(DISCOVER, giaddr="10.0.0.1"), IFINDEX, 0) == []  # relayed
    assert s.handle(request(DISCOVER, htype=6), IFINDEX, 0) == []  # not Ethernet
    assert s.handle(request(OFFER), IFINDEX, 0) == []
    assert s.handle(b"\x01" * 400, IFINDEX, 0) == []
    no_type = build(Packet(chaddr=MAC_A + bytes(10)))
    assert s.handle(no_type, IFINDEX, 0) == []
    assert s.owner is None  # nothing above reserved the address


def test_client_must_be_in_subnet():
    with pytest.raises(ValueError):
        LeaseServer(SERVER, "10.77.90.9", 30)


# ---- the socket service --------------------------------------------------------------

@pytest.mark.skipif(os.geteuid() != 0, reason="SO_BINDTODEVICE needs root")
def test_service_on_loopback():
    """DhcpService's socket path (SO_BINDTODEVICE, IP_PKTINFO, recvmsg) on lo, with a renew,
    whose ACK is unicast (lo can't carry the broadcast replies a new client gets)."""
    leases = LeaseServer("127.0.0.1", "127.0.0.2", 30)
    changes = []
    svc = dhcp.DhcpService("lo", leases, on_change=lambda: changes.append(1),
                           port=16767, client_port=16768)
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.bind(("127.0.0.2", 16768))
    client.settimeout(3)
    svc.start()
    try:
        assert leases.ifindex == socket.if_nametoindex("lo")
        client.sendto(request(REQUEST, ciaddr="127.0.0.2"), ("127.0.0.1", 16767))
        data, addr = client.recvfrom(2048)
        reply = parse(data)
        assert reply.message_type == ACK and reply.yiaddr == "127.0.0.2"
        assert addr == ("127.0.0.1", 16767)
        assert leases.lease()["client_ip"] == "127.0.0.2"
        for _ in range(100):  # on_change runs in the server thread just after the send
            if changes:
                break
            time.sleep(0.01)
        assert changes == [1]
    finally:
        svc.stop()
        client.close()
