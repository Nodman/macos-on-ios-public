"""Tests for code paths the second-pass review showed no test noticed reverting: each one
fails when the guarded line is removed (the review's mutation list)."""
import errno
import importlib.machinery
import importlib.util
import os
import runpy
import sys
import threading
import time

import pytest

from fakes import OtherOwner, raw_report
from rig import Rig, wait_for
from sdcd import mousekbd, usb, wired
from sdcd.mousekbd import MouseKeyboard
from sdcd.profiles import get_profile

EDGE = get_profile("dualsense_edge")
CLI = os.path.join(os.path.dirname(__file__), "..", "bin", "deckwire-gadget")


@pytest.fixture(scope="module")
def cli():
    loader = importlib.machinery.SourceFileLoader("deckwire_gadget_cov", CLI)
    spec = importlib.util.spec_from_loader("deckwire_gadget_cov", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# ---- usb.Link: the reader is done with the fd before run() returns -------------------------

def test_usb_link_run_joins_its_reader(monkeypatch):
    r, w = os.pipe()
    monkeypatch.setattr(usb, "host_connected", lambda: True)
    reading = threading.Event()
    real_select = usb.select.select

    def select(rl, wl, xl, timeout):
        if rl:
            reading.set()
            time.sleep(0.15)  # the reader is slow to notice the end
        return real_select(rl, wl, xl, 0)
    monkeypatch.setattr(usb.select, "select", select)
    link = usb.Link(w, EDGE, get_report=lambda: bytes(78), on_rumble=lambda *a: None)
    t = threading.Thread(target=link.run)
    t.start()
    assert reading.wait(2)
    link.close()
    t.join(5)
    assert not [x for x in threading.enumerate() if x.name == "usb-rx"], \
        "run() returned while its reader still uses the fd the daemon is about to close"
    os.close(r)
    os.close(w)


# ---- MouseKeyboard.close: stop the reader first, then close ---------------------------------

def test_close_joins_the_reader_before_closing_the_fd(monkeypatch):
    r, w = os.pipe()
    mk = MouseKeyboard(r)
    stop = threading.Event()
    mk.start_rx(stop)
    alive_at_close = []
    real_close = os.close

    def close(fd):
        if fd == r:
            alive_at_close.append(mk.rx_thread.is_alive())
        real_close(fd)
    monkeypatch.setattr(mousekbd.os, "close", close)
    mk.close()
    assert alive_at_close == [False]
    real_close(w)


def test_led_reader_survives_the_host_going_away(monkeypatch):
    """f_hid with no OUT endpoint: while the host is away, poll() says readable and read()
    fails with ENOMEM (seen on Linux 7.2); the reader must go on, not end for good."""
    r, w = os.pipe()
    real_read = os.read
    fails = [3]

    def read(fd, n):
        if fd == r and fails[0]:
            fails[0] -= 1
            raise OSError(errno.ENOMEM, "Cannot allocate memory")
        return real_read(fd, n)
    monkeypatch.setattr(mousekbd.os, "read", read)
    mk = MouseKeyboard(r)
    stop = threading.Event()
    changed = threading.Event()
    mk.start_rx(stop, changed.set)
    os.write(w, bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_CAPS_LOCK]))
    assert wait_for(lambda: mk.leds == mousekbd.LED_CAPS_LOCK, 5), "the reader gave up"
    stop.set()
    mk.close()
    os.close(w)


def test_type_text_does_not_block_the_reader_robust():
    """While typing waits for a host that doesn't poll, the reader's move() returns at once:
    checked by order of events (typing is still waiting when move() is back), not by time."""
    from test_mousekbd import FHid
    hid = FHid()
    hid.polling = False
    mk = MouseKeyboard(3, write=hid.write, wait_writable=lambda t: time.sleep(t))
    mk.move(1, 0)  # fills the slot, so typing has to wait
    t = threading.Thread(target=mk.type_text, args=("hello",))
    t.start()
    assert wait_for(lambda: mk.typing.locked(), 2)
    mk.move(1, 0)
    assert t.is_alive(), "move() only returned after typing gave up"
    t.join()


# ---- the daemon --------------------------------------------------------------------------------

def start_daemon(daemon_mod, rig, monkeypatch, tmp_path, **options):
    from test_daemon_run import start
    return start(daemon_mod, rig, monkeypatch, tmp_path, **options)


def test_cleanup_waits_for_typing_before_closing_the_keyboard(daemon_mod, rig, monkeypatch, tmp_path):
    run = start_daemon(daemon_mod, rig, monkeypatch, tmp_path)
    assert wait_for(lambda: "grab" in [e[0] for e in rig.events()])
    d = run.daemon
    order = []
    typing_done = threading.Event()

    def typing():
        time.sleep(0.3)
        order.append("typing ended")
        typing_done.set()
    d.typing_thread = threading.Thread(target=typing)
    d.typing_thread.start()
    real_close = d.mousekbd.close
    monkeypatch.setattr(d.mousekbd, "close", lambda: (order.append("closed"), real_close()))
    run.handlers[__import__("signal").SIGTERM](15, None)
    run.join()
    assert order == ["typing ended", "closed"]


def test_usb_loop_failure_stops_the_daemon_cleanly(daemon_mod, rig, monkeypatch, tmp_path):
    run = start_daemon(daemon_mod, rig, monkeypatch, tmp_path)
    assert wait_for(lambda: "grab" in [e[0] for e in rig.events()])

    def broken():
        raise ValueError("a bug in poll()")
    monkeypatch.setattr(run.daemon.wired, "poll", broken)
    run.join()
    assert run.daemon.stop_reason.startswith("error: a bug in poll()")
    rig.assert_clean()


def test_startup_failure_stops_every_helper(daemon_mod, tmp_path, monkeypatch):
    rig = Rig(str(tmp_path / "deck"), udc=False)
    run = start_daemon(daemon_mod, rig, monkeypatch, tmp_path)
    run.join()
    assert run.daemon.stopping.is_set()  # the stdin and USB threads see it and end


def test_session_start_lets_go_of_what_an_earlier_session_held(daemon_mod, rig, monkeypatch, tmp_path):
    run = start_daemon(daemon_mod, rig, monkeypatch, tmp_path)
    d = run.daemon
    assert wait_for(lambda: d.mousekbd is not None)
    releases = []
    real = d.mousekbd.release
    monkeypatch.setattr(d.mousekbd, "release", lambda *a: (releases.append(a), real(*a))[1])
    # end the first session, as an unplug would; the next one must start clean
    assert wait_for(lambda: d.link is not None)
    first = d.link
    first.close()
    assert wait_for(lambda: d.link is not None and d.link is not first, 10)
    assert wait_for(lambda: len(releases) >= 2)  # at the end of one and the start of the next
    run.handlers[__import__("signal").SIGTERM](15, None)
    run.join()


def test_controller_manual_waits_for_the_switch(daemon_mod, rig, monkeypatch, tmp_path):
    run = start_daemon(daemon_mod, rig, monkeypatch, tmp_path, controller_grab="manual")
    d = run.daemon
    assert wait_for(lambda: ("dhcp", "start", "usb0") in rig.events())
    time.sleep(0.8)  # a couple of USB loop rounds with a host attached
    assert "grab" not in [e[0] for e in rig.events()]
    d.set_controller(True)
    assert wait_for(lambda: "grab" in [e[0] for e in rig.events()], 5)
    d.set_controller(False)
    assert wait_for(lambda: "release" in [e[0] for e in rig.events()], 5)
    assert d.wired is not None and not d.stopping.is_set()  # the cable stays up
    run.handlers[__import__("signal").SIGTERM](15, None)
    run.join()
    rig.assert_clean()


# ---- `python3 -m sdcd --restore` -------------------------------------------------------------

class FakeGadget:
    def __init__(self):
        self.torn = 0

    def teardown(self):
        self.torn += 1
        return True


def run_restore(monkeypatch, tmp_path, rebinds, gadget):
    from rig import stub_modules
    from sdcd import deck, net
    for name, mod in stub_modules().items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(deck, "rebind_all", lambda: rebinds.append(1))
    monkeypatch.setattr(wired.gadget_mod, "Gadget", lambda: gadget)
    monkeypatch.setattr(wired, "UsbNet", lambda mac: net.UsbNet(
        mac, run=lambda *a: (0, ""), nm_conf_dir=str(tmp_path / "nm")))
    import types
    bluez = types.ModuleType("sdcd.bluez")
    bluez.restore_stock = lambda: None
    monkeypatch.setitem(sys.modules, "sdcd.bluez", bluez)
    import sdcd
    monkeypatch.setattr(sdcd, "bluez", bluez, raising=False)
    monkeypatch.setattr(sys, "argv", ["sdcd", "--restore"])
    runpy.run_module("sdcd.__main__", run_name="__main__")


def test_restore_leaves_a_live_controller_owner_alone(monkeypatch, tmp_path):
    rebinds, gadget = [], FakeGadget()
    with OtherOwner(wired.OWNER_FILE, "deckwire-gadget", controller=True):
        run_restore(monkeypatch, tmp_path, rebinds, gadget)
        assert rebinds == [] and gadget.torn == 0
    run_restore(monkeypatch, tmp_path, rebinds, gadget)  # its owner is gone now
    assert rebinds == [1] and gadget.torn == 1


# ---- `deckwire-gadget down` ----------------------------------------------------------------

def test_down_stops_the_owner_and_waits_for_it_to_exit(cli, monkeypatch):
    rebinds = []
    from sdcd import deck
    monkeypatch.setattr(deck, "rebind_all", lambda: rebinds.append(1))
    monkeypatch.setattr(cli.wired, "restore", lambda rebind=None: rebind() if rebind else None)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    other = OtherOwner(wired.OWNER_FILE, "the deckwire plugin", controller=True)
    try:
        assert cli.main(["down"]) == 0
        assert other.proc.poll() is not None  # it exited (SIGTERM), not just let go
        assert rebinds == [1]
    finally:
        other.kill()


def test_down_leaves_an_owner_that_does_not_stop(cli, monkeypatch, capsys):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(cli, "DOWN_WAIT", 0.5)
    restored = []
    monkeypatch.setattr(cli.wired, "restore", lambda rebind=None: restored.append(1))
    with OtherOwner(wired.OWNER_FILE, "deckwire-gadget", ignore_term=True) as other:
        assert cli.main(["down"]) == 1
        assert "didn't stop; leaving its gadget alone" in capsys.readouterr().err
        assert other.proc.poll() is None and restored == []


def test_down_with_nobody_running_cleans_up(cli, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    calls = []
    monkeypatch.setattr(cli.wired, "restore", lambda rebind=None: calls.append(rebind))
    assert cli.main(["down"]) == 0
    assert len(calls) == 1 and calls[0] is not None
