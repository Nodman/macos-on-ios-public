"""What the first run on a real Deck found (STATUS.md, "Found on the real hardware"):
the firewall (item 2), USB mode's backup and message (item 1), a host that hangs before
enumerating (item 3) and USB 2 only cables (item 5)."""
import json
import logging
import os
import runpy
import sys

import pytest

from fakes import FakeConfigfs, make_sysfs, set_udc
from sdcd import firewall, net, usb, wired
from sdcd import gadget as g
from sdcd.dhcp import DISCOVER, OPT_MESSAGE_TYPE, LeaseServer, Packet, build
from sdcd.profiles import get_profile

EDGE = get_profile("dualsense_edge")


class FakeFirewalld:
    """firewall-cmd as the plugin uses it: --state and runtime interface bindings.
    `fail` names options (e.g. "change-interface") that fail; other commands succeed.
    `noise` is a stderr warning line, which run_command puts before the result. `state` is a
    fixed (code, output) for --state, e.g. a timeout."""

    def __init__(self, running=True, zones=None, fail=(), installed=True, noise="", state=None):
        self.running, self.installed = running, installed
        self.zones = dict(zones or {})
        self.fail = set(fail)
        self.noise, self.state = noise, state
        self.calls: list[tuple] = []

    def fw_calls(self) -> list[tuple]:
        return [c[1:] for c in self.calls if c[0] == "firewall-cmd"]

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] != "firewall-cmd":
            return 0, ""
        code, out = self._answer(args)
        return code, (self.noise + "\n" + out) if self.noise else out

    def _answer(self, args):
        if not self.installed:
            return 127, "firewall-cmd: not found"
        if args[1:] == ("--state",) and self.state:
            return self.state
        if args[1:] == ("--state",):
            return (0, "running") if self.running else (252, "not running")
        if not self.running:
            return 252, "FirewallD is not running"
        opts = dict(a[2:].split("=", 1) for a in args[1:])
        for name in opts:
            if name in self.fail:
                return 1, f"Error: {name} refused"
        if "get-zone-of-interface" in opts:
            zone = self.zones.get(opts["get-zone-of-interface"])
            return (0, zone) if zone else (2, "no zone")
        if "change-interface" in opts:
            self.zones[opts["change-interface"]] = opts["zone"]
            return 0, "success"
        if "remove-interface" in opts:
            if self.zones.get(opts["remove-interface"]) != opts["zone"]:
                return 34, "Error: UNKNOWN_INTERFACE"
            del self.zones[opts["remove-interface"]]
            return 0, "success"
        return 2, "unexpected"


@pytest.fixture
def record(tmp_path):
    return str(tmp_path / "run/firewall.json")


# ---- item 2: the firewall --------------------------------------------------------------------

def test_opens_the_interface_and_undoes_it(record):
    fw = FakeFirewalld()
    f = firewall.Firewall(fw, record)
    state = f.open("usb0")
    assert fw.zones == {"usb0": "trusted"}
    assert state == {"firewalld": "running", "zone": "trusted", "opened": True, "error": None}
    assert json.load(open(record)) == {"ifname": "usb0", "previous": None}
    f.close()
    assert fw.zones == {} and not os.path.exists(record)
    assert f.state["opened"] is False
    fw.calls.clear()
    f.close()  # twice is fine
    assert fw.calls == []


def test_an_earlier_zone_comes_back(record):
    fw = FakeFirewalld(zones={"usb0": "public"})
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    assert fw.zones == {"usb0": "trusted"}
    f.close()
    assert fw.zones == {"usb0": "public"}


def test_already_trusted_is_left_as_it_is(record):
    fw = FakeFirewalld(zones={"usb0": "trusted"})
    f = firewall.Firewall(fw, record)
    assert f.open("usb0")["zone"] == "trusted"
    assert not [c for c in fw.fw_calls() if any("change-interface" in a for a in c)]
    assert not os.path.exists(record)
    f.close()
    assert fw.zones == {"usb0": "trusted"}  # not ours to remove


@pytest.mark.parametrize("fw, expected", [(FakeFirewalld(installed=False), "not installed"),
                                          (FakeFirewalld(running=False), "not running")])
def test_without_firewalld_nothing_is_done(record, fw, expected):
    f = firewall.Firewall(fw, record)
    assert f.open("usb0") == {"firewalld": expected, "zone": None, "opened": False, "error": None}
    assert fw.fw_calls() == [("--state",)]
    f.close()
    assert fw.fw_calls() == [("--state",)] and not os.path.exists(record)


def test_a_refused_change_is_a_warning_not_an_error(record, caplog):
    fw = FakeFirewalld(zones={"usb0": "public"}, fail={"change-interface"})
    f = firewall.Firewall(fw, record)
    with caplog.at_level(logging.WARNING, "sdcd.firewall"):
        state = f.open("usb0")
    assert state["opened"] is False and "change-interface" in state["error"]
    assert "DHCP requests may be rejected" in caplog.text
    fw.fail.clear()
    f.close()  # the zone is still the user's own: left alone
    assert fw.zones == {"usb0": "public"} and not os.path.exists(record)


def test_an_unreadable_zone_changes_nothing(record):
    fw = FakeFirewalld(fail={"get-zone-of-interface"})
    state = firewall.Firewall(fw, record).open("usb0")
    assert state["error"] and fw.zones == {} and not os.path.exists(record)


def test_another_process_undoes_it_after_a_crash(record):
    """The record is what `down` and `--restore` go by: the owner may have been killed."""
    fw = FakeFirewalld(zones={"usb0": "home"})
    firewall.Firewall(fw, record).open("usb0")
    firewall.Firewall(fw, record).close()
    assert fw.zones == {"usb0": "home"}


def test_a_leftover_from_a_crash_keeps_the_original_zone(record):
    fw = FakeFirewalld(zones={"usb0": "public"})
    firewall.Firewall(fw, record).open("usb0")  # then killed: nothing undone
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    f.close()
    assert fw.zones == {"usb0": "public"}


def test_a_failed_undo_is_kept_for_the_next_clean_up(record):
    fw = FakeFirewalld()
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    fw.fail = {"remove-interface"}
    f.close()
    assert fw.zones == {"usb0": "trusted"} and os.path.exists(record)
    fw.fail.clear()
    firewall.Firewall(fw, record).close()
    assert fw.zones == {} and not os.path.exists(record)


def test_someone_elses_later_change_is_left_alone(record):
    fw = FakeFirewalld()
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    fw.zones["usb0"] = "work"
    f.close()
    assert fw.zones == {"usb0": "work"} and not os.path.exists(record)


def test_stderr_warnings_do_not_break_the_parsing(record):
    fw = FakeFirewalld(zones={"usb0": "public"},
                       noise="Warning: ALREADY_ENABLED: something unrelated")
    f = firewall.Firewall(fw, record)
    assert f.open("usb0")["zone"] == "trusted"
    f.close()
    assert fw.zones == {"usb0": "public"}


@pytest.mark.parametrize("state", [(124, "firewall-cmd: timed out"),
                                   (1, "Error: DBUS_ERROR: org.freedesktop.DBus.Error.NoReply")])
def test_an_unknown_firewalld_state_keeps_the_record(record, state):
    """A timeout or D-Bus error is not "not running": the record must stay, or usb0 would
    stay trusted for good."""
    fw = FakeFirewalld()
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    fw.state = state
    f.close()
    assert os.path.exists(record) and fw.zones == {"usb0": "trusted"}
    assert state[1] in f.state["error"]
    fw.state = None
    firewall.Firewall(fw, record).close()  # the next clean-up does it
    assert fw.zones == {} and not os.path.exists(record)


def test_an_unknown_firewalld_state_at_open_is_an_error(record):
    fw = FakeFirewalld(state=(124, "firewall-cmd: timed out"))
    state = firewall.Firewall(fw, record).open("usb0")
    assert state["error"] and "timed out" in state["error"] and state["firewalld"] is None
    assert not os.path.exists(record)


def test_a_record_for_another_interface_is_undone_first(record):
    fw = FakeFirewalld(zones={"usb1": "home"})
    firewall.Firewall(fw, record).open("usb1")  # an earlier run that crashed
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    assert fw.zones == {"usb1": "home", "usb0": "trusted"}
    assert json.load(open(record))["ifname"] == "usb0"
    f.close()
    assert fw.zones == {"usb1": "home"}


def test_a_record_for_another_interface_is_never_overwritten(record):
    fw = FakeFirewalld()
    firewall.Firewall(fw, record).open("usb1")
    fw.fail = {"remove-interface"}
    state = firewall.Firewall(fw, record).open("usb0")
    assert state["error"] and "usb0" not in fw.zones
    assert json.load(open(record))["ifname"] == "usb1"  # still there to undo later


def test_recheck_reopens_after_a_firewall_reload(record, caplog):
    fw = FakeFirewalld()
    f = firewall.Firewall(fw, record)
    f.open("usb0")
    assert f.recheck("usb0") is False
    fw.zones.clear()  # `firewall-cmd --reload` drops runtime bindings
    with caplog.at_level(logging.WARNING, "sdcd.firewall"):
        assert f.recheck("usb0") is True
    assert "firewall reloaded?" in caplog.text
    assert fw.zones == {"usb0": "trusted"} and f.state["reopened"] is True
    f.close()
    assert fw.zones == {}


def test_usbnet_opens_the_firewall_once_the_address_is_set(tmp_path):
    fw = FakeFirewalld()
    n = net.UsbNet("0a:bb:cc:dd:ee:ff", run=fw, sysfs=str(tmp_path),
                   nm_conf_dir=str(tmp_path / "nm"))
    n.up("usb0")
    calls = [c[:3] for c in fw.calls]
    assert calls.index(("ip", "link", "set")) < calls.index(("firewall-cmd", "--state"))
    assert fw.zones == {"usb0": "trusted"}
    assert n.status()["firewall"]["zone"] == "trusted"
    n.down()
    assert fw.zones == {}
    assert n.status()["firewall"]["opened"] is False


def test_restore_undoes_the_firewall_of_a_crashed_owner(tmp_path):
    fw = FakeFirewalld(zones={"usb0": "public"})
    firewall.Firewall(fw).open("usb0")  # the default record, as a real owner writes it
    usbnet = net.UsbNet("", run=fw, nm_conf_dir=str(tmp_path / "nm"))

    class NoGadget:
        def teardown(self):
            return False
    assert wired.restore(str(tmp_path / "s.json"), str(tmp_path / "run/owner.json"),
                         NoGadget(), usbnet) is True
    assert fw.zones == {"usb0": "public"}
    assert not os.path.exists(firewall.RECORD_FILE)


# ---- the wired stack: firewall, DHCP, enumeration and speed ---------------------------------

class FakeDhcp:
    def __init__(self, ifname, server, on_change=None):
        self.server = server

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def stack_env(tmp_path, monkeypatch):
    monkeypatch.setattr(wired, "RECONNECT_PAUSE", 0)
    fs = FakeConfigfs(str(tmp_path / "config"), devfs=str(tmp_path / "dev"))
    sysfs = make_sysfs(str(tmp_path / "sys"))
    os.makedirs(os.path.join(sysfs, "class/net/usb0"))
    with open(os.path.join(sysfs, "class/net/usb0/carrier"), "w") as f:
        f.write("0\n")
    soft_connect = os.path.join(sysfs, "class/udc/dwc3.1.auto/soft_connect")
    open(soft_connect, "w").close()

    def make(functions="ncm", use_net=True, speed="super-speed-plus", commands=None):
        spec = g.build_spec(functions, speed, "neutral", EDGE, "SERIAL", "FVAA1")
        gadget = g.Gadget(configfs=fs.configfs, sysfs=sysfs, devfs=str(tmp_path / "dev"), fs=fs,
                          run=lambda *a: None)
        usbnet = net.UsbNet(spec.dev_mac, run=commands or FakeFirewalld(running=False),
                            sysfs=sysfs, nm_conf_dir=str(tmp_path / "nm"))
        changes = []
        stack = wired.WiredStack(spec, net=use_net, gadget=gadget, usbnet=usbnet,
                                 state_file=str(tmp_path / "run/link.json"), sysfs=sysfs,
                                 owner_file=str(tmp_path / "run/owner.json"),
                                 on_change=lambda: changes.append(1), dhcp_service=FakeDhcp,
                                 preload=lambda fd, reports: None)
        clock = [1000.0]
        stack.clock = lambda: clock[0]
        return stack, clock, changes
    yield sysfs, soft_connect, make
    wired.unclaim(str(tmp_path / "run/owner.json"))


def carrier(sysfs, up):
    with open(os.path.join(sysfs, "class/net/usb0/carrier"), "w") as f:
        f.write("1\n" if up else "0\n")


def test_stack_opens_the_firewall_and_reports_it(stack_env):
    sysfs, _, make = stack_env
    fw = FakeFirewalld()
    stack, _, _ = make(commands=fw)
    stack.start()
    assert fw.zones == {"usb0": "trusted"}
    st = stack.status()
    assert st["net"]["firewall"] == {"firewalld": "running", "zone": "trusted", "opened": True,
                                     "error": None}
    with open(stack.state_file) as f:
        assert json.load(f)["net"]["firewall"]["zone"] == "trusted"
    stack.stop()
    assert fw.zones == {}


def test_stack_undoes_the_firewall_when_start_fails_later(stack_env, monkeypatch):
    sysfs, _, make = stack_env
    fw = FakeFirewalld()
    stack, _, _ = make(commands=fw)

    def no_dhcp(*a, **k):
        raise OSError(98, "Address already in use")
    stack.dhcp_service = no_dhcp
    with pytest.raises(OSError):
        stack.start()
    assert fw.zones == {} and not os.path.exists(firewall.RECORD_FILE)


def test_stack_warns_when_the_firewall_cannot_be_opened(stack_env):
    sysfs, _, make = stack_env
    stack, _, _ = make(commands=FakeFirewalld(fail={"change-interface"}))
    stack.start()  # the link still comes up
    st = stack.status()
    assert "Couldn't open usb0 in the Deck's firewall" in st["net"]["warning"]
    assert st["net"]["warning"] in st["warnings"]
    stack.stop()


def test_no_dhcp_request_with_the_link_up_is_reported(stack_env):
    """What a firewall rejecting DHCP looks like from the Deck (no firewalld here: an nft
    rule of someone else's, say)."""
    sysfs, _, make = stack_env
    stack, clock, _ = make()
    stack.start()
    carrier(sysfs, True)
    stack.poll()
    assert stack.status()["net"]["warning"] is None
    clock[0] += wired.DHCP_QUIET - 1
    assert stack.status()["net"]["warning"] is None
    clock[0] += 1
    warning = stack.status()["net"]["warning"]
    assert "no DHCP request arrived" in warning and "firewall" in warning
    assert warning in stack.status()["warnings"]
    stack.leases.requests += 1  # one arrived after all
    assert stack.status()["net"]["warning"] is None
    stack.leases.requests -= 1
    carrier(sysfs, False)  # link down: nothing to warn about
    stack.poll()
    assert stack.status()["net"]["warning"] is None
    stack.stop()


def test_a_request_before_the_poll_sees_the_link_is_no_false_warning(stack_env):
    """A fast client may ask before the 0.5 s poll notices carrier: it still counts."""
    sysfs, _, make = stack_env
    stack, clock, _ = make()
    stack.start()
    carrier(sysfs, True)
    stack.leases.requests += 1  # NAKed, say: no lease, but the request did arrive
    stack.poll()
    clock[0] += wired.DHCP_QUIET
    assert stack.status()["net"]["warning"] is None
    carrier(sysfs, False)
    stack.poll()
    carrier(sysfs, True)  # the next connection counts again from zero
    stack.poll()
    clock[0] += wired.DHCP_QUIET
    assert "no DHCP request arrived" in stack.status()["net"]["warning"]
    stack.stop()


def test_no_dhcp_request_with_the_firewall_open_points_at_the_mac(stack_env):
    sysfs, _, make = stack_env
    fw = FakeFirewalld()
    stack, clock, _ = make(commands=fw)
    stack.start()
    carrier(sysfs, True)
    stack.poll()
    clock[0] += wired.DHCP_QUIET
    stack.poll()  # checks the zone once: still trusted
    warning = stack.status()["net"]["warning"]
    assert "uses DHCP" in warning and "trusted firewall zone" in warning
    assert fw.zones == {"usb0": "trusted"}
    stack.stop()


def test_no_dhcp_request_rechecks_the_firewall_once(stack_env):
    """`firewall-cmd --reload` drops usb0 from the trusted zone while deckwire's state still
    says trusted: the first DHCP-quiet poll checks, puts it back and says so."""
    sysfs, _, make = stack_env
    fw = FakeFirewalld()
    stack, clock, _ = make(commands=fw)
    stack.start()
    carrier(sysfs, True)
    stack.poll()
    fw.zones.clear()
    stack.poll()
    assert fw.zones == {}  # nothing checked before DHCP_QUIET
    clock[0] += wired.DHCP_QUIET
    stack.poll()
    assert fw.zones == {"usb0": "trusted"}
    warning = stack.status()["net"]["warning"]
    assert "had left the Deck's trusted firewall zone" in warning
    with open(stack.state_file) as f:
        assert json.load(f)["net"]["warning"] == warning
    checks = len(fw.fw_calls())
    for _ in range(5):
        clock[0] += 1
        stack.poll()
    assert len(fw.fw_calls()) == checks  # once per connection
    stack.stop()


def test_the_dhcp_warning_survives_the_poll_clearing_the_link(stack_env):
    """status() runs on other threads (the DHCP server's on_change): poll() may set
    carrier_since to None half way through. It must not raise."""
    sysfs, _, make = stack_env
    stack, clock, _ = make()
    stack.start()
    carrier(sysfs, True)
    stack.poll()
    t = clock[0] + wired.DHCP_QUIET

    def racing_clock():
        stack.carrier_since = None
        return t
    stack.clock = racing_clock
    stack.status()  # no TypeError
    stack.stop()


def test_dhcp_server_keeps_serving_when_on_change_fails(caplog):
    import socket
    import threading
    import time
    from sdcd.dhcp import DhcpService
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server = LeaseServer("10.77.90.1", "10.77.90.2", 30)

    def broken():
        raise TypeError("a bug in the status code")
    svc = DhcpService("usb0", server, on_change=broken)
    svc.sock = sock  # what start() would bind (SO_BINDTODEVICE is Linux only)
    svc.thread = threading.Thread(target=svc._loop, daemon=True)
    svc.thread.start()
    discover = build(Packet(chaddr=bytes.fromhex("0a1122334455") + bytes(10),
                            options={OPT_MESSAGE_TYPE: bytes([DISCOVER])}))

    def wait_requests(n):
        deadline = time.monotonic() + 5
        while server.requests < n and time.monotonic() < deadline:
            time.sleep(0.01)
    try:
        with caplog.at_level(logging.ERROR, "sdcd.dhcp"):
            client.sendto(discover, sock.getsockname())
            wait_requests(1)
            server.reset()  # so the next DISCOVER changes the lease again
            client.sendto(discover, sock.getsockname())
            wait_requests(2)
        assert server.requests == 2 and svc.thread.is_alive()
        assert "still serving" in caplog.text
    finally:
        svc.stop()
        client.close()


def test_state_file_follows_time_based_changes(stack_env):
    """The daemon's tick calls refresh_state(): `deckwire-gadget status` reads the file."""
    sysfs, _, make = stack_env
    stack, clock, _ = make()
    stack.start()
    carrier(sysfs, True)
    stack.poll()
    clock[0] += wired.DHCP_QUIET  # no event writes the warning
    with open(stack.state_file) as f:
        assert json.load(f)["net"]["warning"] is None
    stack.refresh_state()
    with open(stack.state_file) as f:
        assert "no DHCP request arrived" in json.load(f)["net"]["warning"]
    written = os.stat(stack.state_file).st_mtime_ns
    os.utime(stack.state_file, ns=(1, 1))
    stack.refresh_state()  # nothing changed: not rewritten
    assert os.stat(stack.state_file).st_mtime_ns == 1 != written
    stack.stop()


def test_daemon_tick_refreshes_the_state_file(daemon_mod, tmp_path):
    d = daemon_mod.Daemon(str(tmp_path), {"connection": "usb"})
    calls = []

    class Stack:
        def refresh_state(self):
            calls.append(1)

        def status(self):
            return {}
    d.wired = Stack()
    d._tick()
    d.output.close()
    assert calls == [1]


def test_lease_server_counts_requests():
    s = LeaseServer("10.77.90.1", "10.77.90.2", 30, ifindex=7)
    discover = build(Packet(chaddr=bytes.fromhex("0a1122334455") + bytes(10),
                            options={OPT_MESSAGE_TYPE: bytes([DISCOVER])}))
    s.handle(discover, 7, 0.0)
    s.handle(discover, 8, 0.0)  # another interface
    s.handle(b"junk", 7, 0.0)
    assert s.requests == 1
    s.reset()  # a new connection keeps the count
    assert s.requests == 1


# ---- item 3: a host that hangs before enumerating ----------------------------------------

def port_log(monkeypatch):
    calls = []
    real = g.soft_connect
    monkeypatch.setattr(g, "soft_connect", lambda udc, on, sysfs=g.SYSFS: (
        calls.append("connect" if on else "disconnect"), real(udc, on, sysfs)))
    return calls


def stuck_until_reconnect(stack, clock, sysfs, first=False):
    set_udc(sysfs, "state", "default")
    stack.poll()
    clock[0] += wired.ENUM_FIRST_TIMEOUT if first else wired.ENUM_TIMEOUT
    stack.poll()


def test_a_stuck_host_gets_a_hint_reconnects_then_a_replug_message(stack_env, monkeypatch,
                                                                   caplog):
    sysfs, soft_connect, make = stack_env
    calls = port_log(monkeypatch)
    stack, clock, changes = make(use_net=False)
    stack.start()
    set_udc(sysfs, "state", "default")
    stack.poll()
    assert stack.status()["enumeration"]["hint"] is None  # a normal setup passes "default"
    clock[0] += wired.ENUM_HINT_AFTER
    stack.poll()
    st = stack.status()
    assert "Allow accessory to connect?" in st["enumeration"]["hint"]
    assert st["warnings"] == [st["enumeration"]["hint"]]
    clock[0] += wired.ENUM_FIRST_TIMEOUT - wired.ENUM_HINT_AFTER - 1
    stack.poll()
    assert calls == []  # the user may still be reading the Mac's prompt
    clock[0] += 1
    with caplog.at_level(logging.WARNING, "sdcd.wired"):
        stack.poll()
    assert calls == ["disconnect", "connect"]
    assert open(soft_connect).read() == "connect"  # switched on again, not left off
    assert "reconnecting from the Deck (1 of 2)" in caplog.text
    assert stack.status()["enumeration"] == {"reconnects": 1, "hint": None, "warning": None}
    stuck_until_reconnect(stack, clock, sysfs)  # later ones come sooner
    assert len(calls) == 4
    for _ in range(2):
        stuck_until_reconnect(stack, clock, sysfs)
    assert len(calls) == 2 * wired.ENUM_RECONNECTS
    st = stack.status()
    assert "Unplug the cable and plug it in again" in st["enumeration"]["warning"]
    assert st["enumeration"]["hint"] is None and len(st["warnings"]) == 1
    for _ in range(10):  # and then it stops trying
        clock[0] += wired.ENUM_TIMEOUT
        stack.poll()
    assert len(calls) == 2 * wired.ENUM_RECONNECTS
    set_udc(sysfs, "state", "configured")  # the user replugged
    changes.clear()
    stack.poll()
    assert stack.status()["enumeration"] == {"reconnects": 0, "hint": None, "warning": None}
    assert stack.status()["warnings"] == [] and changes
    stack.stop()


def test_the_hint_goes_when_the_host_sets_up_the_gadget(stack_env, monkeypatch):
    sysfs, _, make = stack_env
    calls = port_log(monkeypatch)
    stack, clock, _ = make(use_net=False)
    stack.start()
    set_udc(sysfs, "state", "default")
    stack.poll()
    clock[0] += 20  # the user clicks Allow after 20 s
    stack.poll()
    assert stack.status()["enumeration"]["hint"]
    set_udc(sysfs, "state", "configured")
    stack.poll()
    assert stack.status()["enumeration"] == {"reconnects": 0, "hint": None, "warning": None}
    assert calls == []
    stack.stop()


@pytest.mark.parametrize("state", ["not attached", "configured", "addressed", "suspended"])
def test_no_reconnect_without_a_cable_or_with_a_working_link(stack_env, monkeypatch, state):
    """No cable, a configured link, a host that deconfigured the gadget on purpose (sleep),
    or a suspended bus: never touched, however long it lasts."""
    sysfs, _, make = stack_env
    calls = port_log(monkeypatch)
    stack, clock, _ = make(use_net=False)
    stack.start()
    set_udc(sysfs, "state", state)
    for _ in range(20):
        stack.poll()
        clock[0] += wired.ENUM_FIRST_TIMEOUT
    assert calls == []
    assert stack.status()["enumeration"] == {"reconnects": 0, "hint": None, "warning": None}
    stack.stop()


def test_a_short_not_attached_after_a_reconnect_does_not_start_over(stack_env, monkeypatch):
    """The Deck's own disconnect may show as "not attached" for a moment: the count must
    still end, or a host that never answers would be reconnected forever."""
    sysfs, _, make = stack_env
    calls = port_log(monkeypatch)
    stack, clock, _ = make(use_net=False)
    stack.start()
    for _ in range(10):
        stuck_until_reconnect(stack, clock, sysfs, first=True)
        set_udc(sysfs, "state", "not attached")
        clock[0] += 0.5
        stack.poll()
    assert calls.count("disconnect") == wired.ENUM_RECONNECTS
    assert stack.status()["enumeration"]["warning"]
    clock[0] += wired.UNPLUGGED_FOR  # a real unplug: the next plug-in gets its own tries
    stack.poll()
    assert stack.status()["enumeration"]["reconnects"] == 0
    assert stack.status()["enumeration"]["warning"] is None
    stack.stop()


def test_a_failing_disconnect_goes_straight_to_the_replug_message(stack_env):
    sysfs, soft_connect, make = stack_env
    os.remove(soft_connect)
    stack, clock, _ = make(use_net=False)
    stack.start()
    stuck_until_reconnect(stack, clock, sysfs, first=True)  # no exception
    assert "Unplug the cable" in stack.status()["enumeration"]["warning"]
    stack.stop()


def test_a_port_left_off_is_switched_on_on_later_polls(stack_env, monkeypatch, caplog):
    """"disconnect" worked, "connect" didn't: replugging can't help a port that is off, so
    the message differs, and every poll tries again."""
    sysfs, soft_connect, make = stack_env
    stack, clock, _ = make(use_net=False)
    stack.start()
    real, fails = g.soft_connect, [3]

    def flaky(udc, on, sysfs=g.SYSFS):
        if on and fails[0]:
            fails[0] -= 1
            raise OSError(16, "Device or resource busy")
        real(udc, on, sysfs)
    monkeypatch.setattr(g, "soft_connect", flaky)
    with caplog.at_level(logging.WARNING, "sdcd.wired"):
        stuck_until_reconnect(stack, clock, sysfs, first=True)
    assert open(soft_connect).read() == "disconnect"
    st = stack.status()
    assert st["enumeration"]["warning"] == wired.PORT_OFF and "Unplug" not in wired.PORT_OFF
    stack.poll()
    stack.poll()
    assert stack.status()["enumeration"]["warning"] == wired.PORT_OFF
    stack.poll()  # the fourth try works
    assert open(soft_connect).read() == "connect"
    assert stack.status()["enumeration"]["warning"] is None
    stack.stop()


def test_stop_during_a_poll_does_not_break_the_watch(stack_env, monkeypatch):
    """stop() on another thread clears stack.udc: the watch uses the name it read first."""
    sysfs, _, make = stack_env
    calls = port_log(monkeypatch)
    stack, clock, _ = make(use_net=False)
    stack.start()
    stuck_until_reconnect(stack, clock, sysfs, first=False)  # starts the stuck timer
    clock[0] += wired.ENUM_FIRST_TIMEOUT
    real_attr = wired.gadget_mod.udc_attr

    def attr_then_stop(udc, name, sysfs=g.SYSFS):
        value = real_attr(udc, name, sysfs)
        stack.udc = None
        return value
    monkeypatch.setattr(wired.gadget_mod, "udc_attr", attr_then_stop)
    stack.poll()  # no TypeError from a None udc
    assert calls == ["disconnect", "connect"]
    monkeypatch.undo()
    stack.stop()


# ---- item 5: USB 2 only cables ---------------------------------------------------------------

@pytest.mark.parametrize("current, asked, controller, warns", [
    ("high-speed", "super-speed-plus", "super-speed-plus", True),
    ("full-speed", "super-speed", "super-speed-plus", True),
    ("super-speed", "super-speed-plus", "super-speed-plus", False),
    ("super-speed-plus", "super-speed-plus", "super-speed-plus", False),
    ("high-speed", "high-speed", "super-speed-plus", False),   # USB 2 was asked for
    ("high-speed", "super-speed-plus", "high-speed", False),   # the controller can't do more
    ("UNKNOWN", "super-speed-plus", "super-speed-plus", False),
    (None, "super-speed-plus", None, False),
])
def test_slow_link_warning(current, asked, controller, warns):
    warning = g.slow_link_warning(current, asked, controller)
    assert bool(warning) is warns
    if warns:
        assert g.SLOW_NAMES[current] in warning and "probably USB 2 only" in warning


def test_stack_warns_about_a_usb2_link(stack_env):
    sysfs, _, make = stack_env
    stack, _, _ = make(use_net=False)
    stack.start()
    set_udc(sysfs, "current_speed", "high-speed")
    assert stack.status()["speed_warning"] is None  # not connected yet
    set_udc(sysfs, "state", "configured")
    st = stack.status()
    assert "USB 2 only" in st["speed_warning"] and st["warnings"] == [st["speed_warning"]]
    with open(stack.state_file) as f:  # the state JSON other components read
        assert json.load(f)["speed_warning"] is None  # written at start
    stack.write_state()
    with open(stack.state_file) as f:
        assert "USB 2 only" in json.load(f)["speed_warning"]
    set_udc(sysfs, "current_speed", "super-speed-plus")
    assert stack.status()["speed_warning"] is None
    stack.stop()


def test_no_speed_warning_when_usb2_was_asked_for(stack_env):
    sysfs, _, make = stack_env
    stack, _, _ = make(use_net=False, speed="high-speed")
    stack.start()
    set_udc(sysfs, "state", "configured")
    set_udc(sysfs, "current_speed", "high-speed")
    assert stack.status()["speed_warning"] is None
    stack.stop()


# ---- item 1: USB mode ---------------------------------------------------------------------

def test_usb_mode_off_names_the_console_command():
    assert "sudo python3 " in wired.USB_MODE_OFF and " usb-mode on" in wired.USB_MODE_OFF
    assert "restart" in wired.USB_MODE_OFF
    assert os.path.isfile(wired.CLI) and wired.CLI.endswith(os.path.join("bin", "deckwire-gadget"))


def test_backup_dir_survives_a_reboot(monkeypatch, tmp_path):
    home = tmp_path / "home/deck"
    os.makedirs(home)
    monkeypatch.setenv("SUDO_USER", "deck")
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(home) if p == "~deck" else p)
    assert usb.default_backup_dir() == str(home / "homebrew/settings/deckwire")
    monkeypatch.setenv("SUDO_USER", "nobody-here")
    real_isdir = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda p: False if p == "/home/deck" else real_isdir(p))
    assert usb.default_backup_dir() == usb.FALLBACK_BACKUP_DIR
    assert not usb.default_backup_dir().startswith("/tmp")


@pytest.mark.parametrize("argv, expected", [([], "DEFAULT"), (["--settings-dir", "/x"], "/x")])
def test_drd_switch_keeps_its_backup_out_of_tmp(monkeypatch, capsys, argv, expected):
    seen = []
    monkeypatch.setattr(usb, "default_backup_dir", lambda: "DEFAULT")
    monkeypatch.setattr(usb, "set_drd", lambda enabled, d: seen.append((enabled, d)) or
                        {"bios": "F7G0114", "active": False, "configured": True})
    monkeypatch.setattr(sys, "argv", ["sdcd", "--drd", "on", *argv])
    runpy.run_module("sdcd.__main__", run_name="__main__")
    assert seen == [(True, expected)]
    assert json.loads(capsys.readouterr().out)["configured"] is True
