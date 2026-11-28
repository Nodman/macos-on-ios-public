"""The daemon's Deck-report loop with the trackpad router, chord and ⋯ escape.

daemon.py imports dbus and gi (BlueZ, GLib main loop), which only exist on the Deck, so
they're replaced by stubs here. Nothing below touches Bluetooth or the main loop.
"""
import struct
import threading

from fakes import raw_report
from sdcd import mousekbd
from sdcd.deck import SharedInput
from sdcd.mousekbd import BUTTON_LEFT, MouseKeyboard
from sdcd.pointer import PadRouter, PadSettings


class Clock:
    def __init__(self):
        self.t = 100.0

    def monotonic(self):
        return self.t


class FakeDeck:
    def __init__(self, link, reports, clock, step=0.004):
        self.link, self.reports, self.clock, self.step = link, list(reports), clock, step
        self.haptics, self.rumbles, self.clicks = [], [], []

    def read(self):
        if not self.reports:
            self.link.close()
            return None
        self.clock.t += self.step
        r = self.reports.pop(0)
        if isinstance(r, float):  # a pause: just time passing
            self.clock.t += r
            return None
        return r

    def configure(self):
        pass

    def haptic(self, cmd):
        self.haptics.append(cmd)

    def rumble(self, *a):
        self.rumbles.append(a)

    def click_pulse(self, left):
        self.clicks.append(left)


class FakeLink:
    def __init__(self):
        self.alive = threading.Event()
        self.alive.set()

    def notify_input(self):
        pass

    def close(self):
        self.alive.clear()


class Hidg:
    def __init__(self):
        self.reports = []

    def write(self, fd, data):
        self.reports.append(bytes(data))
        return len(data)


def setup(daemon_mod, tmp_path, monkeypatch, mode="touchpad", **options):
    clock = Clock()
    monkeypatch.setattr(daemon_mod.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(daemon_mod.time, "sleep", lambda s: None)
    d = daemon_mod.Daemon(str(tmp_path), {"connection": "usb", "pad_mode": mode,
                                          "pointer_accel": 0.0, **options})
    d.events = []
    monkeypatch.setattr(d, "emit", lambda **e: d.events.append(e))
    hidg = Hidg()
    d.mousekbd = MouseKeyboard(3, write=hidg.write, wait_writable=lambda t: None)
    d.router = PadRouter(mode, PadSettings.from_options(d.options), mouse_available=True)
    link = FakeLink()
    d.link = link
    return d, link, clock, hidg


def run(d, link, clock, reports):
    deck = FakeDeck(link, reports, clock)
    latest = SharedInput()
    d._read_deck(link, deck, latest)
    return deck, latest


def mouse_reports(hidg):
    return [struct.unpack(mousekbd.MOUSE_FORMAT, r)[1:] for r in hidg.reports
            if r[0] == mousekbd.MOUSE_ID]


def test_mouse_mode_moves_pointer_and_hides_touches(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, mode="mouse")
    reports = [raw_report(rpad_touch=True, rpad_x=0)] * 3 + [raw_report(rpad_touch=True, rpad_x=6400)]
    _, latest = run(d, link, clock, reports)
    assert mouse_reports(hidg) == [(0, 100, 0, 0, 0)]
    state = latest.take()
    assert not state.rpad_touch  # the DualSense sees no touch


def test_touchpad_mode_sends_no_mouse(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, mode="touchpad")
    reports = [raw_report(rpad_touch=True, rpad_x=x) for x in (0, 0, 0, 6400)]
    _, latest = run(d, link, clock, reports)
    assert hidg.reports == []
    assert latest.take().rpad_touch


def test_click_is_left_button_with_haptic_tick(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, mode="mouse")
    reports = [raw_report(rpad_touch=True, rpad_click=True), raw_report(rpad_touch=True)]
    deck, latest = run(d, link, clock, reports)
    assert [r[0] for r in mouse_reports(hidg)] == [BUTTON_LEFT, 0]
    assert deck.clicks == [False]  # one tick, on the right pad
    assert not latest.take().rpad_click  # not a DualSense touchpad click


def test_chord_toggles_mode_without_screen_toggle(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, mode="touchpad")
    reports = [raw_report(qam=True), raw_report(qam=True, r1=True), raw_report(qam=False, r1=True),
               raw_report()]
    deck, latest = run(d, link, clock, reports)
    assert d.options["pad_mode"] == "mouse" and d.router.mode == "mouse"
    assert {"type": "option", "key": "pad_mode", "value": "mouse"} in d.events  # the plugin saves it
    assert deck.haptics and deck.haptics[0][0] == 0x8F  # the double tick
    assert d.screen_off is False  # the ⋯ tap that made the chord doesn't blank the screen
    assert not latest.take().r1  # R1 never reached the host
    assert d.stop_reason == "stopped"


def test_plain_qam_tap_still_toggles_screen(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch)
    run(d, link, clock, [raw_report(qam=True), raw_report(qam=True), raw_report()])
    assert d.screen_off is True


def test_hold_qam_still_stops_after_a_chord(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, mode="touchpad")
    reports = [raw_report(qam=True), raw_report(qam=True, r1=True), raw_report(qam=True),
               1.0, raw_report(qam=True), 1.2, raw_report(qam=True)]
    run(d, link, clock, reports)
    assert d.stop_reason == "stopped from the Deck"


def test_chord_off(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, toggle_chord="off")
    _, latest = run(d, link, clock, [raw_report(qam=True), raw_report(qam=True, r1=True)])
    assert d.options["pad_mode"] == "touchpad"
    assert latest.take().r1


def test_runtime_option_switches_mode_and_releases(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, mode="mouse")
    run(d, link, clock, [raw_report(rpad_touch=True, rpad_click=True)])
    assert mouse_reports(hidg)[-1][0] == BUTTON_LEFT
    d.options["pad_mode"] = "touchpad"
    d._apply_pad_options()
    assert d.router.mode == "touchpad"
    assert mouse_reports(hidg)[-1] == (0, 0, 0, 0, 0)  # the held button was let go


def test_bluetooth_keeps_upstream_qam_behaviour(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, connection="bluetooth")
    _, latest = run(d, link, clock, [raw_report(qam=True), raw_report(qam=True, r1=True), raw_report()])
    assert d.options["pad_mode"] == "touchpad"  # no chord over Bluetooth
    assert latest.take().r1  # R1 went to the host as before
    assert d.screen_off is True  # and the ⋯ tap toggled the screen, as upstream


def test_chord_survives_a_failing_release(daemon_mod, tmp_path, monkeypatch):
    """The mode switch lets go of mouse buttons; if that write fails, the reader goes on."""
    d, link, clock, hidg = setup(daemon_mod, tmp_path, monkeypatch, mode="mouse")

    def broken():
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(d.mousekbd, "release", broken)
    _, latest = run(d, link, clock, [raw_report(qam=True), raw_report(qam=True, r1=True),
                                     raw_report(), raw_report(rpad_touch=True)])
    assert d.router.mode == "touchpad"
    assert latest.take().rpad_touch  # the report after the switch still reached the DualSense


def test_any_reader_error_ends_the_session(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, mode="mouse")

    def bug(*a):
        raise RuntimeError("a bug")
    monkeypatch.setattr(d.router, "route", bug)
    run(d, link, clock, [raw_report()] * 3)  # returns instead of raising
    assert not link.alive.is_set()  # the link closed: the session ends and releases the Deck


def test_emit_never_raises(daemon_mod, tmp_path, monkeypatch):
    d = daemon_mod.Daemon(str(tmp_path), {"connection": "usb"})

    class Broken:
        def write(self, s):
            raise BrokenPipeError(32, "Broken pipe")

        def flush(self):
            raise BrokenPipeError(32, "Broken pipe")
    monkeypatch.setattr(daemon_mod.sys, "stdout", Broken())
    d.emit(type="state")
    d.emit_state()
