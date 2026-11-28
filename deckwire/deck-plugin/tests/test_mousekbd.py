import struct
import threading

from sdcd import mousekbd
from sdcd.mousekbd import BUTTON_LEFT, MouseKeyboard, keyboard_report, text_to_keys


class FakeHidg:
    """os.write stand-in: takes a report unless `busy` (f_hid still holds the previous one)."""

    def __init__(self):
        self.reports: list[bytes] = []
        self.busy = 0  # number of upcoming writes that fail with EAGAIN

    def write(self, fd, data):
        if self.busy:
            self.busy -= 1
            raise BlockingIOError
        self.reports.append(bytes(data))
        return len(data)


def mouse(r: bytes):
    return struct.unpack(mousekbd.MOUSE_FORMAT, r)[1:]


def make():
    hidg = FakeHidg()
    return hidg, MouseKeyboard(3, write=hidg.write, wait_writable=lambda t: None)


def test_motion_sent_and_nothing_when_idle():
    hidg, mk = make()
    mk.move(5, -3, 1, 0, 0)
    assert [mouse(r) for r in hidg.reports] == [(0, 5, -3, 1, 0)]
    mk.move(0, 0, 0, 0, 0)
    assert len(hidg.reports) == 1  # nothing to say: no report


def test_busy_endpoint_keeps_motion():
    hidg, mk = make()
    hidg.busy = 2
    mk.move(5, 0, 0, 0, 0)
    mk.move(7, 1, 0, 0, 0)
    assert hidg.reports == []
    mk.move(1, 0, 0, 2, 0)
    assert [mouse(r) for r in hidg.reports] == [(0, 13, 1, 0, 2)]  # nothing lost


def test_buttons_always_reported():
    hidg, mk = make()
    mk.move(buttons=BUTTON_LEFT)
    mk.move(buttons=0)
    assert [mouse(r)[0] for r in hidg.reports] == [BUTTON_LEFT, 0]


def test_huge_motion_split_over_reports():
    hidg, mk = make()
    mk.move(40000, 0, 0, 0, 0)
    mk.flush()
    assert [mouse(r)[1] for r in hidg.reports] == [32767, 40000 - 32767]


def test_release_lets_go_and_drops_motion():
    hidg, mk = make()
    mk.move(buttons=BUTTON_LEFT)
    hidg.busy = 1
    mk.move(10, 10, 0, 0, BUTTON_LEFT)  # pending
    mk.release()
    assert mouse(hidg.reports[-1]) == (0, 0, 0, 0, 0)
    assert not mk.pending()


def test_type_text_press_release_shift():
    hidg, mk = make()
    skipped = mk.type_text("aB!\n")
    assert skipped == ""
    assert hidg.reports == [
        keyboard_report(0, (0x04,)), keyboard_report(0),
        keyboard_report(0x02, (0x05,)), keyboard_report(0),
        keyboard_report(0x02, (0x1E,)), keyboard_report(0),
        keyboard_report(0, (0x28,)), keyboard_report(0),
    ]


def test_type_text_waits_for_the_host_and_gives_up():
    hidg, mk = make()
    hidg.busy = 3  # the host takes a moment
    mk.type_text("a")
    assert hidg.reports == [keyboard_report(0, (0x04,)), keyboard_report(0)]
    hidg2 = FakeHidg()
    hidg2.busy = 10 ** 9  # the host never reads
    mk2 = MouseKeyboard(3, write=hidg2.write, wait_writable=lambda t: None)
    stop = threading.Event()
    mk2.type_text("abc", stop)  # returns instead of hanging
    assert hidg2.reports == []


def test_text_to_keys_us_layout():
    keys, skipped = text_to_keys("Hi, 0~é")
    assert keys == [(0x02, 0x0B), (0, 0x0C), (0, 0x36), (0, 0x2C), (0, 0x27), (0x02, 0x35)]
    assert skipped == "é"


def test_leds_from_host():
    _, mk = make()
    assert mk.handle_output(bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_CAPS_LOCK])) is True
    assert mk.leds == mousekbd.LED_CAPS_LOCK
    assert mk.handle_output(bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_CAPS_LOCK])) is False
    assert mk.handle_output(b"\x07\x01\x02") is False


def test_rx_loop_reads_leds_from_a_pipe():
    import os
    r, w = os.pipe()
    mk = MouseKeyboard(r)
    stop = threading.Event()
    changed = threading.Event()
    t = threading.Thread(target=mk.rx_loop, args=(stop, changed.set))
    t.start()
    os.write(w, bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_NUM_LOCK]))
    assert changed.wait(2)
    stop.set()
    t.join(2)
    os.close(r)
    os.close(w)
    assert mk.leds == mousekbd.LED_NUM_LOCK
