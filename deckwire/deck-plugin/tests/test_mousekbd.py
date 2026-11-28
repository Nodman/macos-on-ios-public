import os
import struct
import threading
import time

from sdcd import mousekbd
from sdcd.mousekbd import BUTTON_LEFT, MouseKeyboard, keyboard_report, text_to_keys


class FHid:
    """/dev/hidgN as f_hid behaves (checked on Linux 7.2 with dummy_hcd, tests/integration):
    write() takes ONE report and holds it until the host polls; until then writes fail with
    EAGAIN. While the host has the device deconfigured (`configured` False: before it sets the
    configuration, after it lets go) writes fail with ESHUTDOWN instead, and a report that was
    in flight is lost. `polling` makes the host poll on every wait."""

    def __init__(self):
        self.in_flight: bytes | None = None
        self.received: list[bytes] = []  # what the host has read, in order
        self.polling = True
        self.configured = True

    def write(self, fd, data):
        if not self.configured:
            raise OSError(108, "Cannot send after transport endpoint shutdown")  # ESHUTDOWN
        if self.in_flight is not None:
            raise BlockingIOError
        self.in_flight = bytes(data)
        return len(data)

    def poll(self):
        """The host reads the pending report (one interrupt IN transfer)."""
        if self.configured and self.in_flight is not None:
            self.received.append(self.in_flight)
            self.in_flight = None

    def deconfigure(self):
        self.configured = False
        self.in_flight = None

    def wait(self, timeout):
        if self.polling:
            self.poll()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(clock=None):
    hid = FHid()
    mk = MouseKeyboard(3, write=hid.write, wait_writable=hid.wait, clock=clock or Clock())
    return hid, mk


def mouse(r: bytes):
    return struct.unpack(mousekbd.MOUSE_FORMAT, r)[1:]


def mice(reports):
    return [mouse(r) for r in reports if r[0] == mousekbd.MOUSE_ID]


def test_motion_is_kept_while_the_host_is_a_report_behind():
    clock = Clock()
    hid, mk = make(clock)
    mk.move(5, -3, 1, 0, 0)  # accepted, in flight
    clock.t += 0.004
    mk.move(7, 1, 0, 0, 0)   # EAGAIN: kept
    clock.t += 0.004
    mk.move(1, 0, 0, 2, 0)   # still EAGAIN: added up
    hid.poll()
    mk.flush()
    hid.poll()
    assert mice(hid.received) == [(0, 5, -3, 1, 0), (0, 8, 1, 0, 2)]  # nothing lost
    mk.move(0, 0, 0, 0, 0)
    hid.poll()
    assert len(hid.received) == 2  # nothing to say: no report


def test_stale_motion_dropped_when_host_stops_polling():
    """The reviewer's repro: 10 s at 250 Hz while the host doesn't poll (asleep, or before
    macOS starts polling), then it resumes: no 5000-count jump."""
    clock = Clock()
    hid, mk = make(clock)
    for _ in range(2500):
        mk.move(2, 0)
        clock.t += 0.004
    hid.poll()  # the stale in-flight report: the very first move, 2 counts
    mk.flush()
    hid.poll()
    sent = mice(hid.received)
    assert sent[0] == (0, 2, 0, 0, 0)
    assert sum(r[1] for r in sent[1:]) <= 2 * (mk.STALE_MOTION / 0.004 + 1)  # ≤ ~50 ms of motion
    assert mk.dx == 0 and mk.dropped > 0


def test_buttons_survive_a_stall():
    clock = Clock()
    hid, mk = make(clock)
    mk.move(1, 0)  # in flight
    mk.move(buttons=BUTTON_LEFT)  # pressed while the host is away
    clock.t += 5
    mk.move(3, 0)  # long after: motion is old, the button is not
    hid.poll()
    mk.flush()
    hid.poll()
    assert mice(hid.received)[-1][0] == BUTTON_LEFT
    assert mk.sent_buttons == BUTTON_LEFT


def test_buttons_always_reported():
    hid, mk = make()
    mk.move(buttons=BUTTON_LEFT)
    hid.poll()
    mk.move(buttons=0)
    hid.poll()
    assert [r[0] for r in mice(hid.received)] == [BUTTON_LEFT, 0]


def test_huge_motion_split_over_reports():
    hid, mk = make()
    mk.move(40000, 0, 0, 0, 0)
    hid.poll()
    mk.flush()
    hid.poll()
    assert [r[1] for r in mice(hid.received)] == [32767, 40000 - 32767]


def test_release_only_counts_when_the_host_took_it():
    hid, mk = make()
    mk.move(buttons=BUTTON_LEFT)
    hid.poll()
    mk.move(10, 0, 0, 0, BUTTON_LEFT)  # in flight
    hid.polling = False  # and the host stops (Mac asleep)
    assert mk.release(timeout=0.01) is False
    assert mk.sent_buttons == BUTTON_LEFT  # still owed: not marked released
    hid.polling = True
    hid.poll()
    mk.flush()  # the next Deck report
    hid.poll()
    assert mice(hid.received)[-1] == (0, 0, 0, 0, 0)
    assert mk.sent_buttons == 0 and not mk.pending()


def test_type_text_press_release_shift():
    hid, mk = make()
    assert mk.type_text("aB!\n") == ""
    hid.poll()
    assert hid.received == [
        keyboard_report(0, (0x04,)), keyboard_report(0),
        keyboard_report(0x02, (0x05,)), keyboard_report(0),
        keyboard_report(0x02, (0x1E,)), keyboard_report(0),
        keyboard_report(0, (0x28,)), keyboard_report(0),
    ]
    assert mk.keys_down is False


def test_type_text_does_not_block_the_reader():
    """The reviewer's repro: while typing waits for a host that doesn't poll, the Deck
    reader's move() must not wait behind it."""
    hid = FHid()
    hid.polling = False
    mk = MouseKeyboard(3, write=hid.write, wait_writable=lambda t: time.sleep(t))
    mk.move(1, 0)  # fills the slot, so typing has to wait
    t = threading.Thread(target=mk.type_text, args=("hello",))
    t.start()
    time.sleep(0.05)
    start = time.monotonic()
    mk.move(1, 0)
    blocked = time.monotonic() - start
    t.join()
    assert blocked < 0.02


def test_stuck_key_released_when_the_host_comes_back():
    """Key-down taken, then the host stops polling (Mac sleeps mid-typing): the key-up is
    owed, and goes out as soon as the host polls again, so the Mac doesn't auto-repeat."""
    hid, mk = make()
    hid.polling = False
    mk.type_text("a")  # key-down accepted (in flight); key-up times out
    assert hid.in_flight == keyboard_report(0, (0x04,)) and mk.keys_down
    hid.poll()  # the host wakes up and reads the key-down...
    mk.flush()  # ...and the next Deck report sends the key-up
    hid.poll()
    assert hid.received == [keyboard_report(0, (0x04,)), keyboard_report(0)]
    assert mk.keys_down is False


def test_release_lets_go_of_keys_too():
    hid, mk = make()
    hid.polling = False
    mk.type_text("a")
    hid.polling = True
    assert mk.release(timeout=0.05) is True  # session end / mode switch
    assert hid.received[-1] == keyboard_report(0) or hid.in_flight == keyboard_report(0)


def test_host_away_is_an_error_not_back_pressure():
    """f_hid answers ESHUTDOWN while the host has the device deconfigured (asleep, cable out):
    the writer raises (the daemon's callers catch it and the session ends), typing stops at
    once, and everything works again once the host is back."""
    import pytest
    hid, mk = make()
    hid.deconfigure()
    with pytest.raises(OSError):
        mk.move(1, 0)
    start = time.monotonic()
    assert mk.type_text("abc") == ""
    assert time.monotonic() - start < 0.5  # no waiting on a host that isn't there
    hid.configured = True
    mk.move(0, 0, buttons=BUTTON_LEFT)
    hid.poll()
    assert hid.received and hid.received[-1][1] == BUTTON_LEFT


def test_type_text_gives_up_on_a_dead_host():
    hid, mk = make()
    hid.polling = False
    mk.move(1, 0)  # the slot stays full forever
    start = time.monotonic()
    mk.type_text("abc", threading.Event())
    assert time.monotonic() - start < 2  # returns instead of hanging
    assert hid.received == []


def test_close_stops_writers_and_reader_before_closing():
    r, w = os.pipe()
    writes = []
    mk = MouseKeyboard(r, write=lambda fd, data: writes.append(fd))
    stop = threading.Event()
    mk.start_rx(stop)
    mk.close()
    assert not mk.rx_thread.is_alive()  # done with the fd before it was closed
    try:
        os.fstat(r)
        assert False, "fd still open"
    except OSError:
        pass
    os.close(w)
    mk.move(5, 0)  # after close: nothing is written to a (possibly reused) fd number
    mk.flush()
    assert writes == []
    assert mk.type_text("abc") == "" and writes == []


def test_text_to_keys_us_layout():
    keys, skipped = text_to_keys("Hi, 0~é")
    assert keys == [(0x02, 0x0B), (0, 0x0C), (0, 0x36), (0, 0x2C), (0, 0x27), (0x02, 0x35)]
    assert skipped == "é"


def test_leds_from_host():
    _, mk = make()
    assert mk.handle_output(bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_CAPS_LOCK])) is True
    assert mk.leds == mousekbd.LED_CAPS_LOCK
    assert mk.handle_output(bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_CAPS_LOCK])) is False
    assert mk.handle_output(bytes([0x02, 0x01, 0xFF])) is False  # a DualSense rumble report
    assert mk.leds == mousekbd.LED_CAPS_LOCK


def test_rx_loop_reads_leds_from_a_pipe():
    r, w = os.pipe()
    mk = MouseKeyboard(r)
    stop = threading.Event()
    changed = threading.Event()
    mk.start_rx(stop, changed.set)
    os.write(w, bytes([mousekbd.KEYBOARD_ID, mousekbd.LED_NUM_LOCK]))
    assert changed.wait(2)
    stop.set()
    mk.close()
    os.close(w)
    assert mk.leds == mousekbd.LED_NUM_LOCK
