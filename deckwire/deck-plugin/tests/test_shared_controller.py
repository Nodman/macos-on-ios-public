"""Shared controller mode: the Deck's controller is read through hidraw beside Steam.

Sticks, buttons and triggers go to the gadget's DualSense; trackpads, STEAM and ⋯ stay with
SteamOS (so Steam Input can give the trackpads to a stream client as a mouse). Nothing is
unbound, no controller settings are sent, and nothing is rebound on exit.
"""
import os
import signal
import subprocess

import pytest

from fakes import raw_report
from rig import Rig, wait_for
from sdcd import deck as deck_mod
from sdcd.deck import (DeckInput, SharedDeckController, SharedInput, find_hidraw, parse_mask,
                       shared_mode_input)
from sdcd.options import NEXT_START_OPTIONS, validate
from test_cli import cli, spawn  # noqa: F401  (fixtures)
from test_daemon_loop import run, setup
from test_daemon_run import names, start


# ---- what the computer gets ----------------------------------------------------------------

def test_sticks_buttons_triggers_pass_and_trackpads_do_not():
    s = DeckInput(a=True, l1=True, r2=True, up=True, l4=True, r5=True, view=True, menu=True,
                  lx=1000, ry=-2000, lt=300, rt=400, ax=5, gz=-7,
                  lpad_touch=True, rpad_touch=True, lpad_click=True, rpad_click=True,
                  lpad_x=100, lpad_y=200, rpad_x=300, rpad_y=400,
                  lpad_pressure=50, rpad_pressure=60)
    out = shared_mode_input(s)
    assert (out.a, out.l1, out.r2, out.up, out.l4, out.r5, out.view, out.menu) == (True,) * 8
    assert (out.lx, out.ry, out.lt, out.rt, out.ax, out.gz) == (1000, -2000, 300, 400, 5, -7)
    for name in deck_mod.TRACKPAD_FIELDS:
        assert not getattr(out, name), name
    assert s.rpad_touch  # the input is left alone


@pytest.mark.parametrize("held", ["steam", "qam"])
def test_steam_and_qam_are_never_sent_and_mute_while_held(held):
    s = DeckInput(**{held: True}, r1=True, a=True, lx=9000, rt=500, ax=11, gy=3)
    out = shared_mode_input(s)
    assert out == DeckInput(ax=11, gy=3)  # a neutral pad; motion sensors kept


def test_mask_keeps_named_buttons_from_the_computer():
    s = DeckInput(l4=True, r4=True, l5=True, r5=True, a=True, lx=500)
    out = shared_mode_input(s, ("l4", "r4", "l5", "r5"))
    assert not (out.l4 or out.r4 or out.l5 or out.r5)
    assert out.a and out.lx == 500


def test_parse_mask():
    assert parse_mask(" L4, r4,,l4 ") == ("l4", "r4")
    assert parse_mask("") == ()
    for bad in ("steam", "qam", "rpad_click", "l2", "lx", "paddle"):
        with pytest.raises(ValueError, match="unknown button"):
            parse_mask(bad)


# ---- finding the hidraw node ---------------------------------------------------------------

def make_hidraw(tmp_path, nodes: dict) -> str:
    """nodes: hidrawN -> the sysfs path (under tmp_path/devices) its `device` link points to."""
    cls = tmp_path / "class/hidraw"
    for name, target in nodes.items():
        dev = tmp_path / "devices" / target
        dev.mkdir(parents=True, exist_ok=True)
        (cls / name).mkdir(parents=True)
        os.symlink(dev, cls / name / "device")
    return str(cls)


def test_find_hidraw_picks_the_gamepad_interface(tmp_path):
    cls = make_hidraw(tmp_path, {
        "hidraw0": "usb3/3-3/3-3:1.0/0003:28DE:1205.0001",   # keyboard
        "hidraw1": "usb3/3-3/3-3:1.1/0003:28DE:1205.0002",   # mouse
        "hidraw2": "usb1/13-3/13-3:1.2/0003:1234:5678.0009",  # another device, similar name
        "hidraw11": "usb3/3-3/3-3:1.2/0003:28DE:1205.0004",
        "hidraw9": "usb3/3-3/3-3:1.2/0003:28DE:1205.0003",
    })
    assert find_hidraw("/sys/bus/usb/devices/3-3", cls, "/dev") == "/dev/hidraw9"


def test_find_hidraw_none(tmp_path):
    cls = make_hidraw(tmp_path, {"hidraw0": "usb3/3-3/3-3:1.0/0003:28DE:1205.0001"})
    assert find_hidraw("/sys/bus/usb/devices/3-3", cls) is None
    assert find_hidraw("/sys/bus/usb/devices/3-3", str(tmp_path / "missing")) is None


# ---- the controller object -----------------------------------------------------------------

@pytest.fixture
def shared_deck(tmp_path, monkeypatch):
    """A SharedDeckController on a plain file as its hidraw node; usbhid and every ioctl
    recorded instead of touched."""
    cls = make_hidraw(tmp_path, {"hidraw4": "usb3/3-3/3-3:1.2/0003:28DE:1205.0003"})
    devfs = tmp_path / "dev"
    devfs.mkdir()
    (devfs / "hidraw4").write_bytes(b"")
    usbhid = tmp_path / "usbhid"
    usbhid.mkdir()
    monkeypatch.setattr(deck_mod, "USBHID", str(usbhid))
    monkeypatch.setattr(deck_mod, "find_device", lambda: "/sys/bus/usb/devices/3-3")
    rebinds = []
    monkeypatch.setattr(deck_mod, "rebind_all", lambda: rebinds.append(1))
    ioctls = []
    monkeypatch.setattr(deck_mod.fcntl, "ioctl", lambda fd, req, arg: ioctls.append((req, arg)))
    ctl = SharedDeckController(hidraw_class=cls, devfs=str(devfs))
    yield ctl, ioctls, usbhid, rebinds
    ctl.release()


def test_open_unbinds_nothing_and_configures_nothing(shared_deck):
    ctl, ioctls, usbhid, rebinds = shared_deck
    ctl.grab()
    assert ctl.node.endswith("/dev/hidraw4") and ctl.fd is not None
    ctl.configure()
    assert os.listdir(usbhid) == []  # nothing written to usbhid/unbind
    assert ioctls == []  # no claim, no lizard mode, no watchdog, no IMU setting
    ctl.release()
    assert ctl.fd is None and rebinds == []
    assert [arg[1] for _, arg in ioctls] == [deck_mod.ID_TRIGGER_RUMBLE_CMD]  # motors off only


def test_rumble_goes_out_as_a_hidraw_feature_report(shared_deck):
    ctl, ioctls, _, _ = shared_deck
    ctl.grab()
    ctl._send_rumble(255, 128)
    req, arg = ioctls[-1]
    assert req == deck_mod.hidiocsfeature(65) == 0xC0414806
    assert len(arg) == 65 and arg[0] == 0  # report number 0, then the 64-byte report
    assert arg[1:3] == bytes([deck_mod.ID_TRIGGER_RUMBLE_CMD, 9])


def test_open_fails_clearly_without_a_node(shared_deck, monkeypatch):
    ctl, *_ = shared_deck
    monkeypatch.setattr(deck_mod, "find_device", lambda: "/sys/bus/usb/devices/9-9")
    with pytest.raises(RuntimeError, match="no hidraw node"):
        ctl.grab()
    monkeypatch.setattr(deck_mod, "find_device", lambda: None)
    with pytest.raises(RuntimeError, match="not found"):
        ctl.grab()


def test_read_returns_a_report_or_none(shared_deck):
    ctl, *_ = shared_deck
    r, w = os.pipe()
    ctl.fd = r
    try:
        assert ctl.read(timeout_ms=10) is None
        os.write(w, raw_report(a=True))
        assert DeckInput.parse(ctl.read(timeout_ms=10)).a
    finally:
        ctl.fd = None
        os.close(r)
        os.close(w)


# ---- the daemon's reader in shared mode ----------------------------------------------------

def shared_setup(daemon_mod, tmp_path, monkeypatch, **options):
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, controller_access="shared",
                                 **options)
    d.router = None  # as _start_usb_session makes it
    assert d.shared
    return d, link, clock, hidg


def test_reader_sends_buttons_and_never_the_trackpads(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, hidg = shared_setup(daemon_mod, tmp_path, monkeypatch, pad_mode="mouse")
    reports = [raw_report(a=True, lx=4000, rpad_touch=True, rpad_x=x, rpad_click=True)
               for x in (0, 0, 0, 6400)]
    deck, latest = run(d, link, clock, reports)
    state = latest.take()
    assert state.a and state.lx == 4000
    assert not state.rpad_touch and not state.rpad_click and state.rpad_x == 0
    assert hidg.reports == []  # no gadget mouse either: the pads are Steam's
    assert deck.clicks == [] and deck.haptics == []  # Steam gives the trackpad ticks


def test_reader_applies_the_mask(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = shared_setup(daemon_mod, tmp_path, monkeypatch, controller_mask="l4,r5")
    _, latest = run(d, link, clock, [raw_report(l4=True, r5=True, r4=True, b=True)])
    state = latest.take()
    assert not state.l4 and not state.r5 and state.r4 and state.b


def test_qam_is_steamos_s(daemon_mod, tmp_path, monkeypatch):
    """⋯ tap, ⋯ + R1 and a long ⋯ hold do nothing here: they open SteamOS's menus."""
    d, link, clock, _ = shared_setup(daemon_mod, tmp_path, monkeypatch)
    reports = [raw_report(qam=True), raw_report(qam=True, r1=True), raw_report(qam=True),
               1.0, raw_report(qam=True), 1.5, raw_report(qam=True), raw_report()]
    deck, latest = run(d, link, clock, reports)
    assert d.options["pad_mode"] == "touchpad"
    assert d.screen_off is False and d.want_controller is True
    assert not d.stopping.is_set() and d.stop_reason == "stopped"
    assert {"type": "released_from_deck"} not in d.events
    assert deck.haptics == [] and deck.rumbles == []


def test_steam_chord_does_not_reach_the_computer(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = shared_setup(daemon_mod, tmp_path, monkeypatch)
    _, latest = run(d, link, clock, [raw_report(steam=True, r1=True)])
    state = latest.take()
    assert not state.steam and not state.r1


def test_read_error_ends_the_session(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = shared_setup(daemon_mod, tmp_path, monkeypatch)

    class Gone:
        def read(self, timeout_ms=100):
            raise OSError(5, "Input/output error")
    d._read_deck(link, Gone(), SharedInput())
    assert not link.alive.is_set()


def test_grab_mode_is_unchanged_by_default(daemon_mod, tmp_path, monkeypatch):
    d = daemon_mod.Daemon(str(tmp_path), {"connection": "usb"})
    assert not d.shared
    d = daemon_mod.Daemon(str(tmp_path), {"connection": "bluetooth", "controller_access": "shared"})
    assert not d.shared  # Bluetooth keeps upstream's grab


# ---- end to end on the fake Deck -----------------------------------------------------------

@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_daemon_shares_and_never_grabs_or_rebinds(daemon_mod, rig, monkeypatch, tmp_path, sig):
    rig.deck_script = [raw_report(a=True)] * 20
    running = start(daemon_mod, rig, monkeypatch, tmp_path, controller_access="shared")
    assert wait_for(lambda: "open_shared" in names(rig)), rig.events()
    assert running.daemon.router is None
    running.handlers[sig](sig, None)
    running.join()
    rig.assert_clean(grabbed=False)  # no grab, no usbhid rebind
    assert names(rig).count("close_shared") == 1


def test_panel_switch_ends_and_restarts_a_shared_session(daemon_mod, rig, monkeypatch, tmp_path):
    running = start(daemon_mod, rig, monkeypatch, tmp_path, commands=True,
                    controller_access="shared")
    assert wait_for(lambda: "open_shared" in names(rig)), rig.events()
    running.daemon.set_controller(False)
    assert wait_for(lambda: "close_shared" in names(rig))
    running.daemon.set_controller(True)
    assert wait_for(lambda: names(rig).count("open_shared") == 2), rig.events()
    running.handlers[signal.SIGTERM](signal.SIGTERM, None)
    running.join()
    rig.assert_clean(grabbed=False)


# ---- options and the CLI -------------------------------------------------------------------

def test_option():
    assert validate({"controller_access": "shared"}) == {"controller_access": "shared"}
    assert validate({"controller_access": "both"}) == {"controller_access": "grab"}
    assert validate({"controller_mask": "R4, l4"}) == {"controller_mask": "r4,l4"}
    for bad in ("steam", 4, None):
        assert validate({"controller_mask": bad}) == {"controller_mask": ""}
    assert {"controller_access", "controller_mask"} <= set(NEXT_START_OPTIONS)


def test_cli_flags(cli):  # noqa: F811
    a = cli.parse_args(["up", "--functions", "ncm,dualsense", "--shared"])
    assert a.shared and not a.grab
    assert not cli.parse_args(["up"]).shared
    assert cli.parse_args(["up", "--shared", "--mask", "L4,r4"]).mask == "l4,r4"
    for argv in (["up", "--grab", "--shared"], ["up", "--mask", "l4"],
                 ["up", "--shared", "--mask", "steam"]):
        with pytest.raises(SystemExit) as e:
            cli.parse_args(argv)
        assert e.value.code == 2, argv


def test_cli_passes_the_mask_to_the_daemon(cli, monkeypatch):  # noqa: F811
    seen = {}
    monkeypatch.setattr(cli, "_up_with_controller", lambda options: seen.update(options) or 0)
    monkeypatch.setattr(cli.wired, "live_owner", lambda: None)
    monkeypatch.setattr(cli.os, "geteuid", lambda: 0)
    assert cli.main(["up", "--shared", "--mask", "l4,r4,l5,r5"]) == 0
    assert (seen["controller_access"], seen["controller_mask"]) == ("shared", "l4,r4,l5,r5")


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGTERM])
def test_cli_up_shared_real_signal(spawn, sig):  # noqa: F811
    root, proc = spawn("up", "--functions", "ncm,dualsense", "--shared")
    assert wait_for(lambda: ("open_shared",) in Rig.read_events(root), 10), proc.stderr
    proc.send_signal(sig)
    try:
        code = proc.wait(10)
    except subprocess.TimeoutExpired:
        pytest.fail(f"{sig.name} didn't stop it")
    assert code == 0
    kinds = [e[0] for e in Rig.read_events(root)]
    assert "close_shared" in kinds
    assert "grab" not in kinds and "rebind" not in kinds
    assert os.listdir(os.path.join(root, "config/usb_gadget")) == []
    assert not os.path.exists(os.path.join(root, "run/owner.json"))
