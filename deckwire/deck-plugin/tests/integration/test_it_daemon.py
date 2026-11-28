"""`deckwire-gadget up --grab`: the full daemon with a controller on a real USB stack.

The Steam Deck's controller is played by a second gadget (fakedeck.py) on dummy_udc.1, so the
plugin's own grab runs for real: it finds the device in sysfs, unbinds usbhid from its three
interfaces, claims the gamepad interface through usbfs, sends its feature commands, reads
the 64-byte state reports, and gives everything back. Its reports come out of deckwire's
gadget on dummy_udc.0, where the host's drivers turn them into input events.
Not tested: the real controller's firmware (lizard mode, haptics, its timing).
"""
import os
import signal
import time

import pytest

import kit
from fakedeck import FakeDeckController
from sdcd import deck as deck_mod

GRAB = os.path.join(kit.HERE, "grab_driver.py")
SONY, NEUTRAL = (0x054C, 0x0DF2), (0x1D6B, 0x0104)


@pytest.fixture
def fake_deck():
    fd = FakeDeckController()
    try:
        yield fd.start()
    finally:
        fd.stop()


def grab_up(fake, *args):
    return kit.Up(*args, "--grab", driver=GRAB, env={"DECKWIRE_IT_DECK_EP": hex(fake.gamepad_ep)})


def pad_input(dev, identity):
    def look():
        for i in kit.input_devices(dev):
            if i["interface"] == 0 and i["event"] and kit.has(i["caps"], "abs", kit.ABS_X) \
                    and not i["name"].endswith(("Motion Sensors", "Touchpad")):
                return i
        return None
    return kit.wait_for(look, 20)


def test_grab_feeds_the_dualsense_and_gives_the_controller_back(fake_deck):
    assert fake_deck.drivers() == ["usbhid", "usbhid", "usbhid"]
    with grab_up(fake_deck, "--functions", "dualsense,mousekbd", "--identity", "sony", "--no-net") as up:
        dev = kit.host_device(*SONY)
        assert dev, up.stderr()
        # the plugin took the controller: usbhid is off all three interfaces
        assert kit.wait_for(lambda: fake_deck.drivers() == [None, None, "usbfs"], 15), \
            (fake_deck.drivers(), up.stderr())
        # usbhid can't take an interface the plugin holds through usbfs
        iface = f"{os.path.basename(fake_deck.dev)}:1.2"
        with pytest.raises(OSError):
            kit.write("/sys/bus/usb/drivers/usbhid/bind", iface)
        # its settings commands reached the controller (lizard mode off, ...) as SET_REPORT
        assert kit.wait_for(lambda: any(c[:1] == bytes([deck_mod.ID_SET_SETTINGS_VALUES])
                                        for c in fake_deck.commands), 10), fake_deck.commands
        pad = pad_input(dev, "sony")
        assert pad
        with kit.Evdev(pad["event"]) as ev:
            ev.drain()
            fake_deck.set(a=True, lx=32767)
            got = ev.events(5, until=lambda e: (kit.EV_KEY, kit.BTN_SOUTH, 1) in e)
            assert (kit.EV_KEY, kit.BTN_SOUTH, 1) in got, (got, up.stderr())
            fake_deck.set()
            got = ev.events(5, until=lambda e: (kit.EV_KEY, kit.BTN_SOUTH, 0) in e)
            assert (kit.EV_KEY, kit.BTN_SOUTH, 0) in got
        assert up.stop(signal.SIGTERM) == 0
    # the controller is back with usbhid, the gadget is gone
    assert kit.wait_for(lambda: fake_deck.drivers() == ["usbhid", "usbhid", "usbhid"], 10), \
        fake_deck.drivers()
    kit.assert_clean()


def test_trackpad_mouse_mode_moves_the_pointer(fake_deck):
    with grab_up(fake_deck, "--functions", "dualsense,mousekbd", "--identity", "neutral",
                 "--no-net", "--pad-mode", "mouse") as up:
        dev = kit.host_device(*NEUTRAL)
        assert dev
        mouse = kit.wait_for(lambda: next((i for i in kit.input_devices(dev) if i["interface"] == 1
                                           and kit.has(i["caps"], "rel", kit.REL_X)), None), 20)
        assert mouse
        assert kit.wait_for(lambda: "usbfs" in fake_deck.drivers(), 15), up.stderr()
        with kit.Evdev(mouse["event"]) as ev:
            ev.drain()
            # a finger lands on the right pad and slides right
            x = -8000
            fake_deck.set(rpad_touch=True, rpad_x=x)
            time.sleep(0.1)
            moved = []
            for _ in range(30):
                x += 600
                fake_deck.set(rpad_touch=True, rpad_x=x)
                moved += ev.events(0.02)
            moved += ev.events(0.5)
            dx = sum(v for k, c, v in moved if k == kit.EV_REL and c == kit.REL_X)
            assert dx > 0, moved
            # a right-pad click is the left button
            fake_deck.set(rpad_touch=True, rpad_x=x, rpad_click=True)
            got = ev.events(3, until=lambda e: (kit.EV_KEY, kit.BTN_LEFT, 1) in e)
            assert (kit.EV_KEY, kit.BTN_LEFT, 1) in got, got
            fake_deck.set()
            got = ev.events(3, until=lambda e: (kit.EV_KEY, kit.BTN_LEFT, 0) in e)
            assert (kit.EV_KEY, kit.BTN_LEFT, 0) in got
        assert up.stop(signal.SIGHUP) == 0  # Konsole closed
    assert kit.wait_for(lambda: fake_deck.drivers() == ["usbhid", "usbhid", "usbhid"], 10)
    kit.assert_clean()


def test_hold_menu_button_stops_the_cli(fake_deck):
    with grab_up(fake_deck, "--functions", "dualsense", "--identity", "sony", "--no-net") as up:
        assert kit.host_device(*SONY)
        assert kit.wait_for(lambda: "usbfs" in fake_deck.drivers(), 15), up.stderr()
        fake_deck.set(qam=True)
        assert up.proc.wait(20) == 0, up.stderr()
    assert kit.wait_for(lambda: fake_deck.drivers() == ["usbhid", "usbhid", "usbhid"], 10)
    kit.assert_clean()


def test_sigkill_leaves_the_controller_detached_until_down(fake_deck):
    """A known gap, documented: SIGKILL (or the OOM killer) skips every clean-up. The
    controller stays away from Steam and the gadget stays bound until `deckwire-gadget down`
    (or the plugin's next load, or a reboot) puts things back."""
    with grab_up(fake_deck, "--functions", "dualsense", "--identity", "sony", "--no-net") as up:
        assert kit.wait_for(lambda: "usbfs" in fake_deck.drivers(), 15), up.stderr()
        up.proc.kill()
        up.proc.wait()
        time.sleep(0.5)
        # the usbfs claim died with the process, but nothing rebinds usbhid by itself
        assert "usbhid" not in fake_deck.drivers()[1:], fake_deck.drivers()
        assert os.path.exists(os.path.join(kit.CONFIGFS, "deckwire"))
        assert kit.status()["owner"] is None  # the kernel dropped the lock with the process
        r = kit.cli("down")
        assert r.returncode == 0, r.stdout
    assert kit.wait_for(lambda: fake_deck.drivers() == ["usbhid", "usbhid", "usbhid"], 10)
    kit.assert_clean()
