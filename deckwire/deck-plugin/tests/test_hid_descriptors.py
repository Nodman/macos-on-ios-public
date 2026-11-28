"""Parse the HID report descriptors and check them against the bytes the code writes."""
import pytest

import hidparse
from sdcd import gadget, mousekbd
from sdcd.deck import DeckInput
from sdcd.profiles import Battery, get_profile

GD, BUTTON, CONSUMER, KEYBOARD, LED = 0x01, 0x09, 0x0C, 0x07, 0x08


def u(page: int, usage: int) -> int:
    return page << 16 | usage


@pytest.fixture(scope="module")
def mk():
    return hidparse.parse(mousekbd.DESCRIPTOR)


def test_mousekbd_report_sizes(mk):
    assert mk.uses_report_ids
    assert mk.report_bytes("input") == {mousekbd.MOUSE_ID: 10, mousekbd.KEYBOARD_ID: 9}
    assert mk.report_bytes("output") == {mousekbd.KEYBOARD_ID: 2}
    assert mk.report_bytes("feature") == {}
    assert len(mousekbd.mouse_report(0, 0, 0)) == mousekbd.MOUSE_REPORT_LEN == 10
    assert len(mousekbd.keyboard_report()) == mousekbd.KEYBOARD_REPORT_LEN == 9
    assert mousekbd.LED_REPORT_LEN == 2
    # report_length (endpoint size, read buffer) covers the longest report
    assert mousekbd.REPORT_LENGTH == max(mk.report_bytes("input").values())
    assert mousekbd.REPORT_LENGTH >= max(mk.report_bytes("output").values())


def test_mousekbd_collections(mk):
    # mouse: application + physical; keyboard: application
    assert mk.collections == [0x01, 0x00, 0x01]


def test_mouse_fields(mk):
    rid = mousekbd.MOUSE_ID
    buttons, _ = mk.find("input", rid, u(BUTTON, 1))
    assert (buttons.size, buttons.count, buttons.usage_min, buttons.usage_max) == (1, 5, u(BUTTON, 1), u(BUTTON, 5))
    for usage in (u(GD, 0x30), u(GD, 0x31), u(GD, 0x38), u(CONSUMER, 0x238)):
        f, _ = mk.find("input", rid, usage)
        assert f.size == 16 and f.relative and f.variable
        assert (f.logical_min, f.logical_max) == (-32767, 32767)
    pad = [f for f in mk.fields_of("input", rid) if f.constant]
    assert [(f.size, f.count) for f in pad] == [(3, 1)]


@pytest.mark.parametrize("values", [(0x1F, 1, -1, 2, -2), (0x05, 32767, -32767, 0, 300),
                                    (0, -1234, 4321, -32767, 32767)])
def test_mouse_report_decodes(mk, values):
    buttons, dx, dy, wheel, pan = values
    r = mousekbd.mouse_report(buttons, dx, dy, wheel, pan)
    assert r[0] == mousekbd.MOUSE_ID
    for i in range(5):
        assert mk.decode("input", r, u(BUTTON, i + 1)) == (buttons >> i) & 1
    assert mk.decode("input", r, u(GD, 0x30)) == dx
    assert mk.decode("input", r, u(GD, 0x31)) == dy
    assert mk.decode("input", r, u(GD, 0x38)) == wheel
    assert mk.decode("input", r, u(CONSUMER, 0x238)) == pan


def test_mouse_report_clamps():
    r = mousekbd.mouse_report(0xFF, 100000, -100000, 40000, -40000)
    mk = hidparse.parse(mousekbd.DESCRIPTOR)
    assert mk.decode("input", r, u(GD, 0x30)) == 32767
    assert mk.decode("input", r, u(GD, 0x31)) == -32767
    assert r[1] == 0x1F  # only five buttons exist


def test_keyboard_fields(mk):
    rid = mousekbd.KEYBOARD_ID
    mods = mk.fields_of("input", rid)[0]
    assert (mods.size, mods.count, mods.usage_min, mods.usage_max) == (1, 8, u(KEYBOARD, 0xE0), u(KEYBOARD, 0xE7))
    reserved = mk.fields_of("input", rid)[1]
    assert reserved.constant and (reserved.size, reserved.count, reserved.bit_offset) == (8, 1, 8)
    keys = mk.fields_of("input", rid)[2]
    assert not keys.variable and (keys.size, keys.count, keys.bit_offset) == (8, 6, 16)
    leds = mk.fields_of("output", rid)
    assert leds[0].usage_min == u(LED, 1) and leds[0].usage_max == u(LED, 5)
    assert (leds[0].size, leds[0].count) == (1, 5)
    assert leds[1].constant and (leds[1].size, leds[1].count) == (3, 1)


def test_keyboard_report_layout(mk):
    r = mousekbd.keyboard_report(0x02, (0x04, 0x05))
    assert r == bytes([mousekbd.KEYBOARD_ID, 0x02, 0, 0x04, 0x05, 0, 0, 0, 0])
    assert mk.decode("input", r, u(KEYBOARD, 0xE1)) == 1  # left shift
    assert mk.decode("input", r, u(KEYBOARD, 0xE0)) == 0
    assert len(mousekbd.keyboard_report(0, tuple(range(4, 12)))) == 9  # at most 6 keys


def test_led_report(mk):
    assert mousekbd.parse_leds(bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_CAPS_LOCK])) == mousekbd.LED_CAPS_LOCK
    assert mousekbd.parse_leds(bytes([0x03])) is None  # no report ID: not ours
    assert mousekbd.parse_leds(bytes([mousekbd.MOUSE_ID, 1, 2])) is None
    assert mousekbd.parse_leds(b"") is None
    # a DualSense driver's rumble output report (ID 0x02) must not be read as LEDs
    assert mousekbd.parse_leds(bytes([0x02, 0x03, 0xFF, 0xFF] + [0] * 44)) is None


def test_dualsense_usb_descriptor_matches_reports():
    profile = get_profile("dualsense_edge")
    ds = hidparse.parse(profile.usb_descriptor)
    inputs = ds.report_bytes("input")
    assert inputs == {0x01: 64}
    assert ds.report_bytes("output") == {0x02: 48}
    # what the daemon writes to /dev/hidgN is exactly report 0x01
    encoder = profile.new_encoder()
    report = profile.usb_report(encoder.encode(DeckInput(rpad_touch=True), Battery()))
    assert report[0] == 0x01 and len(report) == inputs[0x01]
    # report_length must hold the longest input report and every feature report
    assert gadget.DUALSENSE_REPORT_LENGTH >= max(inputs.values())
    assert gadget.DUALSENSE_REPORT_LENGTH >= max(ds.report_bytes("feature").values())
    # the preloaded GET_REPORT answers have the sizes the descriptor declares
    features = ds.report_bytes("feature")
    for rid in (0x05, 0x09, 0x20):
        assert len(profile.feature_report(rid, bytes(6))) == features[rid]


def test_parser_catches_a_broken_descriptor():
    """The checks above mean something: a wrong padding size or a 1-byte-short field is caught."""
    broken = bytearray(mousekbd.DESCRIPTOR)
    i = broken.index(bytes([0x75, 0x03]))  # mouse button padding: 3 bits
    broken[i + 1] = 0x02
    with pytest.raises(AssertionError, match="not whole bytes"):
        hidparse.parse(bytes(broken)).report_bytes("input")
    shorter = bytearray(mousekbd.DESCRIPTOR)
    i = shorter.index(bytes([0x09, 0x38, 0x95, 0x01]))  # wheel: count 1 -> 0
    shorter[i + 3] = 0x00
    assert hidparse.parse(bytes(shorter)).report_bytes("input")[mousekbd.MOUSE_ID] == 8


def test_report_ids_dont_collide_with_the_dualsense():
    """Under the Sony identity both HID interfaces carry the DualSense VID/PID; a driver that
    opens every one must not see mouse reports as DualSense input 0x01, nor have its rumble
    output 0x02 read as keyboard LEDs."""
    ds = hidparse.parse(get_profile("dualsense_edge").usb_descriptor)
    ds_ids = set()
    for kind in ("input", "output", "feature"):
        ds_ids |= set(ds.reports(kind))
    mk = hidparse.parse(mousekbd.DESCRIPTOR)
    ours = set(mk.reports("input")) | set(mk.reports("output"))
    assert ours == {mousekbd.MOUSE_ID, mousekbd.KEYBOARD_ID}
    assert not ours & ds_ids
