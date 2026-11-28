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
        self.last = raw_report()

    def read(self):
        """Like the real controller, it never runs dry: a report every 4 ms, the last state
        repeated once the script is done (the session ends then), so the loop's "no report"
        branch (a read timeout) only runs for an explicit pause (a float in the script)."""
        self.clock.t += self.step
        if not self.reports:
            self.link.close()
            return self.last
        r = self.reports.pop(0)
        if isinstance(r, float):  # a pause: just time passing
            self.clock.t += r
            return None
        self.last = r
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


def test_hold_qam_gives_the_controller_back_and_keeps_the_cable(daemon_mod, tmp_path, monkeypatch):
    """The plugin over the cable: holding ⋯ (also right after a chord) ends the session, so
    the controller goes back to Steam, but the daemon (gadget, network, stream) keeps going;
    "Use as controller" takes it again."""
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, mode="touchpad")
    reports = [raw_report(qam=True), raw_report(qam=True, r1=True), raw_report(qam=True),
               1.0, raw_report(qam=True), 1.2, raw_report(qam=True)]
    run(d, link, clock, reports)
    assert not link.alive.is_set()  # the session ended
    assert d.want_controller is False and not d.stopping.is_set()
    assert {"type": "released_from_deck"} in d.events
    d.set_controller(True)
    assert d.want_controller is True


def test_hold_qam_stops_the_cli(daemon_mod, tmp_path, monkeypatch):
    """`deckwire-gadget up --grab` has no panel to take the controller again: ⋯ stops it."""
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, mode="touchpad")
    d.commands = False
    run(d, link, clock, [raw_report(qam=True), 1.0, raw_report(qam=True), 1.2, raw_report(qam=True)])
    assert d.stop_reason == "stopped from the Deck"


def test_controller_off_from_the_panel_ends_the_session(daemon_mod, tmp_path, monkeypatch):
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch)
    d.set_controller(False)
    assert not link.alive.is_set() and d.want_controller is False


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

    def broken(*a):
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
    d.output.close()
    assert not d.output.thread.is_alive()  # the writer survived both and ended on close()


def test_blocked_stdout_blocks_nobody(daemon_mod, tmp_path, monkeypatch):
    """Review: a full pipe or a paused terminal (Konsole Ctrl-S) must not stall emit(): it
    runs on the Deck reader (hold-⋯) and on the main loop (SIGTERM)."""
    import time as real_time
    d = daemon_mod.Daemon(str(tmp_path), {"connection": "usb"})
    gate = threading.Event()

    class Stuck:
        def write(self, s):
            gate.wait(10)

        def flush(self):
            pass
    monkeypatch.setattr(daemon_mod.sys, "stdout", Stuck())
    start = real_time.monotonic()
    results = [d.emit(type="state", n=i) for i in range(daemon_mod.Output.QUEUE + 10)]
    assert real_time.monotonic() - start < 2  # never waited for the writer
    assert results[-1] is False and d.output.dropped >= 9
    d.emit_state()  # a dropped state isn't remembered as sent ...
    assert d.last_state is None  # ... so the next change sends it whole
    gate.set()
    d.output.close()


# ---- second-pass review regressions ----------------------------------------------------------

def test_owed_key_up_goes_out_while_the_deck_streams(daemon_mod, tmp_path, monkeypatch):
    """Review R1: the host stalled mid-keystroke (key-down taken, key-up owed). The Deck streams
    a report every 4 ms and never times out, so the retry must run on every report, in either
    pad mode, or the computer auto-repeats the key until the session ends."""
    from test_mousekbd import FHid
    for mode in ("touchpad", "mouse"):
        d, link, clock, _ = setup(daemon_mod, tmp_path / mode, monkeypatch, mode=mode)
        hid = FHid()
        d.mousekbd = MouseKeyboard(3, write=hid.write, wait_writable=hid.wait)
        # typing "a" when the host stopped polling: the key-down went out, the key-up is owed
        # (as type_text() leaves it; not called here: this test's clock is frozen)
        assert hid.write(3, mousekbd.keyboard_report(0, (0x04,)))
        d.mousekbd.keys_down = True
        hid.poll()  # the host is back and has the key-down
        deck = FakeDeck(link, [raw_report()] * 50, clock)
        real = deck.read

        def read(real=real, hid=hid):
            hid.poll()  # the host polls between Deck reports
            return real()
        deck.read = read
        d._read_deck(link, deck, SharedInput())
        hid.poll()
        assert mousekbd.keyboard_report(0) in hid.received, f"key-up never sent ({mode})"
        assert not d.mousekbd.keys_down


def test_panel_mode_switch_during_a_click_leaves_no_button_held(daemon_mod, tmp_path, monkeypatch):
    """Review R5: the panel switches to touchpad mode while the reader handles a report with the
    right pad clicked. Whatever the interleaving, the host must end with the button up: the
    reader routes and sends under pad_lock, the switch's release() takes the same lock."""
    from test_mousekbd import FHid
    d, link, clock, _ = setup(daemon_mod, tmp_path, monkeypatch, mode="mouse")
    hid = FHid()
    d.mousekbd = MouseKeyboard(3, write=hid.write, wait_writable=hid.wait)
    switched = threading.Event()
    switch = threading.Thread(target=lambda: (d.options.__setitem__("pad_mode", "touchpad"),
                                              d._apply_pad_options(), switched.set()))
    real_route, real_move = d.router.route, d.mousekbd.move

    def route(state, now):
        if state.rpad_click and not switch.is_alive() and not switched.is_set():
            switch.start()  # the panel's switch arrives right now
        return real_route(state, now)

    def move(*a, **k):
        switched.wait(0.3)  # give the switch every chance to run before the reader sends
        hid.poll()
        return real_move(*a, **k)
    monkeypatch.setattr(d.router, "route", route)
    monkeypatch.setattr(d.mousekbd, "move", move)
    clicked = raw_report(rpad_touch=True, rpad_click=True)
    run(d, link, clock, [clicked, clicked])
    switch.join(2)
    for _ in range(3):
        hid.poll()
        d.mousekbd.flush()
    last = [r for r in hid.received + [hid.in_flight or b""] if r[:1] == bytes([mousekbd.MOUSE_ID])][-1]
    assert last[1] & BUTTON_LEFT == 0, "left button stuck down on the host in touchpad mode"
