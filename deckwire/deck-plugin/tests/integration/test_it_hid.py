"""The two HID functions against a real f_hid and a real host HID stack (Linux, not macOS).

Proves: the kernel's HID parser accepts both report descriptors; Linux's hid-playstation
accepts the DualSense emulation (feature reports, input, rumble); the mouse/keyboard reports
the plugin's writer produces become the expected evdev events; keyboard LEDs come back
through SET_REPORT with no OUT endpoint; f_hid's real back-pressure and disconnect
behaviour, and what the writer does about them.
"""
import errno
import fcntl
import os
import struct
import threading
import time

import pytest

import kit
from sdcd import mousekbd
from sdcd.deck import DeckInput
from sdcd.mousekbd import MouseKeyboard
from sdcd.profiles import get_profile

EDGE = get_profile("dualsense_edge")
NEUTRAL = (0x1D6B, 0x0104)
SONY = (0x054C, 0x0DF2)


def _ioc(direction, kind, nr, size):
    return (direction << 30) | (size << 16) | (ord(kind) << 8) | nr


def EVIOCGKEY(n):
    return _ioc(2, "E", 0x18, n)


def HIDIOCGFEATURE(n):
    return _ioc(3, "H", 0x07, n)


def HIDIOCGINPUT(n):
    return _ioc(3, "H", 0x0A, n)


EVIOCSFF = _ioc(1, "E", 0x80, 48)
EV_FF, FF_RUMBLE = 0x15, 0x50


def key_down(evdev_path: str, code: int) -> bool:
    fd = os.open(evdev_path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        buf = bytearray(96)
        fcntl.ioctl(fd, EVIOCGKEY(len(buf)), buf)
        return bool(buf[code // 8] >> (code % 8) & 1)
    finally:
        os.close(fd)


def hidraw_of(dev: str, interface: int) -> str | None:
    import glob
    nodes = glob.glob(f"{dev}:1.{interface}/*/hidraw/hidraw*")
    return "/dev/" + os.path.basename(nodes[0]) if nodes else None


def get_report(node: str, request, report_id: int, length: int) -> tuple[bytes, float]:
    fd = os.open(node, os.O_RDWR)
    try:
        buf = bytearray(length)
        buf[0] = report_id
        start = time.monotonic()
        n = fcntl.ioctl(fd, request(length), buf, True)
        return bytes(buf[:n if isinstance(n, int) and n > 0 else length]), time.monotonic() - start
    finally:
        os.close(fd)


# ---- the DualSense under the Sony identity: Linux's hid-playstation -----------------------

@pytest.fixture
def dualsense():
    with kit.Up("--functions", "ncm,dualsense,mousekbd", "--identity", "sony", "--no-net") as up:
        up.wait_started()
        dev = kit.host_device(*SONY)
        assert dev
        yield up, dev


def find_input(dev, interface, suffix=""):
    def look():
        for i in kit.input_devices(dev):
            if i["interface"] == interface and i["event"] and i["name"].endswith(suffix) \
                    and (suffix or "Motion" not in i["name"] and "Touchpad" not in i["name"]):
                return i
        return None
    return kit.wait_for(look, 20)


def hid_dir(dev: str, interface: int) -> str | None:
    """The HID device the host made of one interface (…/2-1:1.0/0003:054C:0DF2.0004)."""
    import glob
    found = glob.glob(f"{dev}:1.{interface}/0003:*")
    return found[0] if found else None


def hid_driver(dev: str, interface: int) -> str | None:
    d = hid_dir(dev, interface)
    link = os.path.join(d, "driver") if d else ""
    return os.path.basename(os.path.realpath(link)) if d and os.path.exists(link) else None


def test_hid_playstation_accepts_the_dualsense(dualsense):
    up, dev = dualsense
    pad = find_input(dev, 0)
    assert pad, f"hid-playstation created no gamepad:\n{kit.sh('dmesg').stdout[-3000:]}"
    assert kit.interface_driver(dev, 0) == "usbhid"
    assert hid_driver(dev, 0) == "playstation"
    names = sorted(i["name"] for i in kit.input_devices(dev) if i["interface"] == 0)
    base = "Sony Interactive Entertainment DualSense Edge Wireless Controller"
    assert names == sorted([base, base + " Motion Sensors", base + " Touchpad"]), names
    caps = pad["caps"]
    for code in (kit.BTN_SOUTH, kit.BTN_EAST, kit.BTN_NORTH, kit.BTN_WEST):
        assert kit.has(caps, "key", code)
    for code in (kit.ABS_X, kit.ABS_Y):
        assert kit.has(caps, "abs", code)
    name = os.path.basename(hid_dir(dev, 0))
    log = [line for line in kit.sh("dmesg").stdout.splitlines() if name in line]
    kit.save("dmesg-hid-playstation.txt", "\n".join(log))
    assert any("Registered DualSense controller" in line for line in log), log
    assert not [line for line in log if "Failed" in line or "Invalid" in line], log
def test_feature_reports_are_answered_byte_for_byte_and_at_once(dualsense):
    """GET_REPORT through the preloaded answers (GADGET_HID_WRITE_GET_REPORT)."""
    _, dev = dualsense
    node = kit.wait_for(lambda: hidraw_of(dev, 0), 20)
    assert node
    for rid, size in ((0x05, 41), (0x09, 20), (0x20, 64)):
        data, took = get_report(node, HIDIOCGFEATURE, rid, size)
        assert data == EDGE.feature_report(rid, bytes(6)), (rid, data.hex())
        assert took < 1.0  # not f_hid's 2.5 s wait for userspace


def test_input_report_and_rumble_through_hid_playstation(dualsense):
    """The plugin's DualSense encoder -> f_hid -> hid-playstation -> evdev; and the host's
    rumble -> output report on the OUT endpoint -> the plugin's rumble parser."""
    up, dev = dualsense
    pad = find_input(dev, 0)
    path = kit.hidg_for("dualsense")
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    enc = EDGE.new_encoder()
    from sdcd.profiles import Battery
    with kit.Evdev(pad["event"]) as ev:
        ev.drain()
        state = DeckInput(a=True, lx=32767)
        os.write(fd, EDGE.usb_report(enc.encode(state, Battery(percent=80))))
        got = ev.events(3, until=lambda e: (kit.EV_KEY, kit.BTN_SOUTH, 1) in e)
        assert (kit.EV_KEY, kit.BTN_SOUTH, 1) in got, got
        assert any(k == kit.EV_ABS and c == kit.ABS_X and v > 250 for k, c, v in got), got
        # rumble: an FF_RUMBLE effect played on the host's gamepad
        # struct ff_effect (48 bytes on 64-bit): 14 bytes of header, padding, then the union
        effect = struct.pack("<HhHHHHH2x", FF_RUMBLE, -1, 0, 0, 0, 1000, 0) + \
            struct.pack("<HH", 0xC000, 0x4000) + bytes(28)
        buf = bytearray(effect)
        fcntl.ioctl(ev.fd, EVIOCSFF, buf)
        effect_id = struct.unpack_from("<h", buf, 2)[0]
        os.write(ev.fd, kit.EVENT.pack(0, 0, EV_FF, effect_id, 1))
        rumble = None
        deadline = time.monotonic() + 5
        while rumble is None and time.monotonic() < deadline:
            try:
                msg = os.read(fd, 64)
            except BlockingIOError:
                time.sleep(0.02)
                continue
            rumble = EDGE.parse_usb_rumble(msg)
        assert rumble, "no rumble output report reached the gadget"
        low, high, _ = rumble
        assert low > 0 and high > 0  # strong -> left/low motor, weak -> right/high motor
        assert low > high
    os.close(fd)


def test_sony_identity_mouse_keyboard_is_claimed_by_hid_playstation_on_linux(dualsense):
    """A finding, not a wish: under the DualSense's VID/PID Linux's hid-playstation binds every
    HID interface of the device, fails on the mouse/keyboard one (it is no DualSense) and
    hid-generic then leaves it alone. On a Linux host the trackpad mouse and the keyboard do
    nothing with the Sony identity; with the neutral identity they work (below). macOS's
    behaviour here is unknown and is on the device checklist."""
    _, dev = dualsense
    hid1 = kit.wait_for(lambda: hid_dir(dev, 1), 20)
    assert hid1
    name = os.path.basename(hid1)
    assert kit.wait_for(lambda: f"{name}: probe with driver playstation failed"
                        in kit.sh("dmesg").stdout, 20)
    assert hid_driver(dev, 1) is None
    assert not [i for i in kit.input_devices(dev) if i["interface"] == 1]


# ---- mouse and keyboard under the neutral identity: hid-generic ----------------------------

@pytest.fixture
def mk_host():
    """Neutral identity, so hid-generic binds the mouse/keyboard interface (interface 1)."""
    with kit.Up("--functions", "dualsense,mousekbd", "--identity", "neutral") as up:
        up.wait_started()
        dev = kit.host_device(*NEUTRAL)
        assert dev
        mouse = kit.wait_for(lambda: next((i for i in kit.input_devices(dev) if i["interface"] == 1
                                           and kit.has(i["caps"], "rel", kit.REL_X)), None), 20)
        kbd = kit.wait_for(lambda: next((i for i in kit.input_devices(dev) if i["interface"] == 1
                                         and kit.has(i["caps"], "key", kit.KEY_A)), None), 20)
        assert mouse and kbd, kit.input_devices(dev)
        fd = os.open(kit.hidg_for("mousekbd"), os.O_RDWR | os.O_NONBLOCK)
        mk = MouseKeyboard(fd)
        stop = threading.Event()
        yield dev, mouse, kbd, mk, stop
        stop.set()
        if mk.fd is not None:
            mk.close()


def test_descriptor_parsed_into_mouse_and_keyboard(mk_host):
    dev, mouse, kbd, _, _ = mk_host
    for code in (kit.REL_X, kit.REL_Y, kit.REL_WHEEL, kit.REL_HWHEEL):
        assert kit.has(mouse["caps"], "rel", code), hex(code)
    for code in (kit.BTN_LEFT, kit.BTN_RIGHT, kit.BTN_MIDDLE, kit.BTN_SIDE, kit.BTN_EXTRA):
        assert kit.has(mouse["caps"], "key", code)
    for code in (kit.LED_NUML, kit.LED_CAPSL, kit.LED_SCROLLL):
        assert kit.has(kbd["caps"], "led", code)
    assert kit.has(kbd["caps"], "key", kit.KEY_LEFTSHIFT)


def test_mouse_reports_become_evdev_events(mk_host):
    _, mouse, _, mk, _ = mk_host
    with kit.Evdev(mouse["event"]) as ev:
        ev.drain()
        mk.move(dx=10, dy=-5)
        got = ev.events(2, until=lambda e: (kit.EV_REL, kit.REL_Y, -5) in e)
        assert (kit.EV_REL, kit.REL_X, 10) in got and (kit.EV_REL, kit.REL_Y, -5) in got, got
        mk.move(wheel=1)
        got = ev.events(2, until=lambda e: (kit.EV_REL, kit.REL_WHEEL, 1) in e)
        assert (kit.EV_REL, kit.REL_WHEEL, 1) in got, got
        mk.move(pan=-2)
        got = ev.events(2, until=lambda e: (kit.EV_REL, kit.REL_HWHEEL, -2) in e)
        assert (kit.EV_REL, kit.REL_HWHEEL, -2) in got, got
        for bit, code in ((mousekbd.BUTTON_LEFT, kit.BTN_LEFT), (mousekbd.BUTTON_RIGHT, kit.BTN_RIGHT),
                          (mousekbd.BUTTON_MIDDLE, kit.BTN_MIDDLE), (mousekbd.BUTTON_BACK, kit.BTN_SIDE),
                          (mousekbd.BUTTON_FORWARD, kit.BTN_EXTRA)):
            mk.move(buttons=bit)
            got = ev.events(2, until=lambda e: (kit.EV_KEY, code, 1) in e)
            assert (kit.EV_KEY, code, 1) in got, (hex(code), got)
            mk.move(buttons=0)
            got = ev.events(2, until=lambda e: (kit.EV_KEY, code, 0) in e)
            assert (kit.EV_KEY, code, 0) in got, (hex(code), got)


def test_typing_and_modifiers(mk_host):
    _, _, kbd, mk, _ = mk_host
    with kit.Evdev(kbd["event"]) as ev:
        ev.drain()
        assert mk.type_text("aA") == ""
        got = [e for e in ev.events(3, until=lambda e: len([x for x in e if x[0] == kit.EV_KEY]) >= 6)
               if e[0] == kit.EV_KEY]
        assert got == [(kit.EV_KEY, kit.KEY_A, 1), (kit.EV_KEY, kit.KEY_A, 0),
                       (kit.EV_KEY, kit.KEY_LEFTSHIFT, 1), (kit.EV_KEY, kit.KEY_A, 1),
                       (kit.EV_KEY, kit.KEY_A, 0), (kit.EV_KEY, kit.KEY_LEFTSHIFT, 0)], got
        # every modifier bit is a modifier key
        mk._send_now(lambda: mousekbd.keyboard_report(0x01 | 0x40), mk._keys_pressed, 1)
        got = ev.events(2, until=lambda e: (kit.EV_KEY, kit.KEY_RIGHTALT, 1) in e)
        assert (kit.EV_KEY, kit.KEY_LEFTCTRL, 1) in got and (kit.EV_KEY, kit.KEY_RIGHTALT, 1) in got
        assert mk.release(1)
        got = ev.events(2, until=lambda e: (kit.EV_KEY, kit.KEY_RIGHTALT, 0) in e)
        assert (kit.EV_KEY, kit.KEY_LEFTCTRL, 0) in got and (kit.EV_KEY, kit.KEY_RIGHTALT, 0) in got


def test_keyboard_leds_come_back_via_set_report(mk_host):
    """The host sets Caps Lock: usbhid sends the output report as SET_REPORT on endpoint 0
    (there is no OUT endpoint), f_hid hands it to read() with the report ID first."""
    _, _, kbd, mk, stop = mk_host
    changes = []
    mk.start_rx(stop, lambda: changes.append(mk.leds))
    with kit.Evdev(kbd["event"]) as ev:
        ev.set_led(kit.LED_CAPSL, True)
        assert kit.wait_for(lambda: mk.leds == mousekbd.LED_CAPS_LOCK, 5), mk.leds
        ev.set_led(kit.LED_NUML, True)
        assert kit.wait_for(lambda: mk.leds == mousekbd.LED_CAPS_LOCK | mousekbd.LED_NUM_LOCK, 5)
        ev.set_led(kit.LED_CAPSL, False)
        ev.set_led(kit.LED_NUML, False)
        assert kit.wait_for(lambda: mk.leds == 0, 5)
    assert changes[:2] == [mousekbd.LED_CAPS_LOCK, mousekbd.LED_CAPS_LOCK | mousekbd.LED_NUM_LOCK]


def test_get_report_on_the_mouse_keyboard_interface(mk_host):
    """Preloaded input reports are answered at once; an ID nobody loaded waits f_hid's 2.5 s
    for userspace and then comes back as zeros."""
    dev = mk_host[0]
    node = kit.wait_for(lambda: hidraw_of(dev, 1), 20)
    data, took = get_report(node, HIDIOCGINPUT, mousekbd.MOUSE_ID, 10)
    assert data == mousekbd.mouse_report(0, 0, 0) and took < 1.0
    data, took = get_report(node, HIDIOCGINPUT, mousekbd.KEYBOARD_ID, 9)
    assert data == mousekbd.keyboard_report(0) and took < 1.0


# ---- f_hid's real back-pressure, and what the writer does about it ------------------------

def unbind_usbhid(dev: str, number: int):
    kit.write("/sys/bus/usb/drivers/usbhid/unbind", f"{os.path.basename(dev)}:1.{number}")


def bind_usbhid(dev: str, number: int):
    kit.write("/sys/bus/usb/drivers/usbhid/bind", f"{os.path.basename(dev)}:1.{number}")


def writable(fd: int) -> bool:
    import select
    return bool(select.select([], [fd], [], 0)[1])


def test_one_report_in_flight_then_eagain(mk_host):
    """The host stops polling (usbhid unbound): f_hid takes one report, then EAGAIN and select()
    says not writable; when the host polls again the slot frees."""
    dev, _, _, mk, _ = mk_host
    fd = mk.fd
    unbind_usbhid(dev, 1)
    try:
        time.sleep(0.2)  # let an in-flight transfer of the host's finish
        while writable(fd):  # fill the one slot
            os.write(fd, mousekbd.mouse_report(0, 1, 0))
        assert not writable(fd)
        with pytest.raises(BlockingIOError):
            os.write(fd, mousekbd.mouse_report(0, 1, 0))
    finally:
        bind_usbhid(dev, 1)
    assert kit.wait_for(lambda: writable(fd), 10), "the host polled again but f_hid stayed full"


def test_stale_motion_dropped_and_owed_key_up_retried(mk_host):
    dev, _, kbd, mk, _ = mk_host
    unbind_usbhid(dev, 1)
    try:
        time.sleep(0.2)
        mk.move(dx=5)        # taken: in flight until the host polls
        mk.move(dx=7)        # can't go: pending
        assert mk.pending()
        time.sleep(mk.STALE_MOTION * 3)
        mk.flush()           # too old now: dropped, not sent as a jump later
        assert not mk.pending() and mk.dropped == 1
    finally:
        bind_usbhid(dev, 1)
    assert kit.wait_for(lambda: writable(mk.fd), 10)
    # a keystroke the host stops reading in the middle of
    kbd = kit.wait_for(lambda: next((i for i in kit.input_devices(dev) if i["interface"] == 1
                                     and kit.has(i["caps"], "key", kit.KEY_A)), None), 20)
    with kit.Evdev(kbd["event"]):
        unbind_usbhid(dev, 1)
        time.sleep(0.2)
        mk.type_text("a")  # key-down taken, key-up owed: typing gives up after 0.5 s
        assert mk.keys_down
        bind_usbhid(dev, 1)
    kbd = kit.wait_for(lambda: next((i for i in kit.input_devices(dev) if i["interface"] == 1
                                     and kit.has(i["caps"], "key", kit.KEY_A)), None), 20)
    with kit.Evdev(kbd["event"]):
        # the stale key-down reached the host: "a" is held there (auto-repeat) ...
        assert kit.wait_for(lambda: key_down(kbd["event"], kit.KEY_A), 5)
        # ... until the writer's retry (the daemon calls flush() on every Deck report)
        for _ in range(100):
            mk.flush()
            if not mk.keys_down:
                break
            time.sleep(0.01)
        assert not mk.keys_down
        assert kit.wait_for(lambda: not key_down(kbd["event"], kit.KEY_A), 5)


def test_buttons_released_before_close(mk_host):
    """f_hid's release() does nothing: a button the host saw pressed stays pressed after the
    device file is closed. The writer's release() lets go first."""
    dev, mouse, _, mk, _ = mk_host
    with kit.Evdev(mouse["event"]) as ev:
        mk.move(buttons=mousekbd.BUTTON_LEFT)
        assert kit.wait_for(lambda: key_down(mouse["event"], kit.BTN_LEFT), 5)
        # closing a second fd of the device, without releasing, changes nothing
        os.close(os.open(kit.hidg_for("mousekbd"), os.O_RDWR))
        time.sleep(0.3)
        assert key_down(mouse["event"], kit.BTN_LEFT)
        assert mk.release(1)
        mk.close()
        assert kit.wait_for(lambda: not key_down(mouse["event"], kit.BTN_LEFT), 5)
        del ev


def test_unplug_gives_eshutdown_and_replug_works(mk_host):
    """Before the host configures the device and after it disconnects, write() fails with
    ESHUTDOWN (not EAGAIN) and select() never says writable. After a re-plug the LED reader
    still works (it must survive the read errors of a disconnect)."""
    dev, _, _, mk, stop = mk_host
    mk.start_rx(stop)
    kit.soft_connect(False)
    try:
        assert kit.host_gone(dev)
        time.sleep(0.2)
        with pytest.raises(OSError) as e:
            os.write(mk.fd, mousekbd.mouse_report(0, 1, 0))
        assert e.value.errno == errno.ESHUTDOWN
        assert not writable(mk.fd)
        with pytest.raises(OSError):
            mk.move(dx=1)  # the daemon catches this; the session ends via the DualSense link
    finally:
        kit.soft_connect(True)
    dev = kit.host_device(*NEUTRAL)
    assert dev and kit.wait_for(lambda: writable(mk.fd), 10)
    time.sleep(0.5)
    assert mk.rx_thread.is_alive(), "the LED reader died with the disconnect"
    kbd = kit.wait_for(lambda: next((i for i in kit.input_devices(dev) if i["interface"] == 1
                                     and kit.has(i["caps"], "key", kit.KEY_A)), None), 20)
    with kit.Evdev(kbd["event"]) as ev:
        ev.set_led(kit.LED_SCROLLL, True)
        assert kit.wait_for(lambda: mk.leds & mousekbd.LED_SCROLL_LOCK, 5), mk.leds
        ev.set_led(kit.LED_SCROLLL, False)


def test_removing_functions_with_hidg_open():
    """configfs lets the gadget be torn down while /dev/hidgN is still open (the daemon's
    clean-up order relies on this not hanging); the open fd then fails cleanly."""
    with kit.Up("--functions", "dualsense,mousekbd", "--identity", "neutral", "--no-net") as up:
        up.wait_started()
        fd = os.open(kit.hidg_for("mousekbd"), os.O_RDWR | os.O_NONBLOCK)
        assert up.stop() == 0
    kit.assert_clean()
    with pytest.raises(OSError):
        os.write(fd, mousekbd.mouse_report(0, 1, 0))
    os.close(fd)
