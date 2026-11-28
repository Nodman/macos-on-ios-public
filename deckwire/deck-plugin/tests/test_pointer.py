import pytest

from sdcd.deck import DeckInput
from sdcd.mousekbd import BUTTON_BACK, BUTTON_FORWARD, BUTTON_LEFT, BUTTON_MIDDLE, BUTTON_RIGHT
from sdcd.pointer import (ACCEL_FAST, ACCEL_SLOW, PadMouse, PadRouter, PadSettings, ToggleChord,
                          accel_gain)
from sdcd.profiles import Battery, get_profile

DT = 0.004  # the Deck's report interval


def flat(**kw) -> PadSettings:
    """No acceleration, so counts are exactly position change x 1024/65536."""
    return PadSettings(acceleration=0.0, **kw)


class Driver:
    """Feeds PadMouse a finger on the right (or left) pad, one report per DT."""

    def __init__(self, mouse: PadMouse, pad: str = "r"):
        self.mouse, self.pad, self.t = mouse, pad, 0.0

    def report(self, x=0, y=0, touch=True, **kw):
        self.t += DT
        fields = {f"{self.pad}pad_x": x, f"{self.pad}pad_y": y, f"{self.pad}pad_touch": touch, **kw}
        return self.mouse.update(DeckInput(**fields), self.t)

    def touch_down(self, x=0, y=0, **kw):
        """Land and settle: returns the outputs while settling."""
        return [self.report(x, y, **kw) for _ in range(1 + self.mouse.settings.settle_reports)]


def total(outs):
    return (sum(o.dx for o in outs), sum(o.dy for o in outs),
            sum(o.wheel for o in outs), sum(o.pan for o in outs))


def test_touch_down_never_moves():
    m = PadMouse(flat())
    d = Driver(m)
    outs = d.touch_down(5000, -3000)
    assert total(outs) == (0, 0, 0, 0)


def test_relative_motion_and_axes():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(0, 0)
    o = d.report(6400, 0)
    assert (o.dx, o.dy) == (100, 0)  # 6400 * 1024 / 65536
    o = d.report(6400, 6400)  # finger moves up the pad: pointer moves up (mouse y is + down)
    assert (o.dx, o.dy) == (0, -100)


def test_reset_on_touch_down_no_jump():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(-20000, -20000)
    d.report(-19000, -20000)
    d.report(touch=False)  # lift
    outs = d.touch_down(25000, 25000)  # land far away
    assert total(outs) == (0, 0, 0, 0)
    o = d.report(25640, 25000)
    assert (o.dx, o.dy) == (10, 0)


def test_jitter_deadzone():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(1000, 1000)
    outs = [d.report(1000 + dx, 1000 + dy) for dx, dy in ((10, -5), (-20, 15), (25, 0), (0, 30))]
    assert total(outs) == (0, 0, 0, 0)  # a resting finger wobbling within 40 units
    # but slow, steady motion still gets through
    outs = [d.report(1000 + 20 * i, 1000) for i in range(1, 30)]
    assert total(outs)[0] > 0


def test_subcount_remainder_accumulates():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(0, 0)
    outs = [d.report(48 * i, 0) for i in range(1, 5)]  # 0.75 counts per step
    assert [o.dx for o in outs] == [0, 1, 1, 1]
    assert total(outs)[0] == 3  # 4 x 0.75


def test_remainder_dropped_on_lift():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(0, 0)
    d.report(48, 0)  # 0.75 kept
    d.report(touch=False)
    d.touch_down(0, 0)
    assert d.report(48, 0).dx == 0  # a fresh 0.75, not 1.5


def test_large_jump_reanchors():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(-30000, 0)
    o = d.report(30000, 0)  # a missed lift: the finger is somewhere else entirely
    assert o.dx == 0
    assert d.report(30640, 0).dx == 10


def test_edges_saturate_and_stop():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(32000, 0)
    d.report(32767, 0)
    assert d.report(32767, 0).dx == 0  # held against the edge: no runaway motion


def test_sensitivity_scales():
    m = PadMouse(flat(sensitivity=2.5))
    d = Driver(m)
    d.touch_down(0, 0)
    assert d.report(6400, 0).dx == 250


def test_acceleration_curve():
    assert accel_gain(0.0, 1.0) == 1.0
    assert accel_gain(ACCEL_SLOW, 1.0) == 1.0
    assert accel_gain(ACCEL_FAST, 1.0) == pytest.approx(2.0)
    assert accel_gain(100.0, 1.0) == pytest.approx(2.0)  # capped
    assert accel_gain((ACCEL_SLOW + ACCEL_FAST) / 2, 0.5) == pytest.approx(1.25)
    assert accel_gain(100.0, 0.0) == 1.0


def test_fast_swipe_goes_further_than_slow():
    def travel(step):
        m = PadMouse(PadSettings(acceleration=1.0))
        d = Driver(m)
        d.touch_down(-30000, 0)
        x, out = -30000, 0
        while x + step <= 30000:
            x += step
            out += d.report(x, 0).dx
        return out
    slow, fast = travel(100), travel(5000)  # 0.4 vs 19 pad widths per second
    assert slow == pytest.approx(60000 / 64, abs=2)  # no acceleration when slow
    assert fast > 1.8 * slow


def test_click_buttons_and_freeze():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(0, 0)
    o = d.report(640, 0, rpad_click=True)  # the press moves the finger a bit: ignored
    assert o.buttons == BUTTON_LEFT and o.dx == 0
    assert d.report(1280, 0, rpad_click=True).dx == 0  # still within click_freeze
    for _ in range(20):
        d.report(1280, 0, rpad_click=True)
    o = d.report(1920, 0, rpad_click=True)  # held: a drag
    assert (o.buttons, o.dx) == (BUTTON_LEFT, 10)
    o = d.report(2560, 0)  # release: frozen again
    assert (o.buttons, o.dx) == (0, 0)


def test_left_pad_click_is_right_button_and_right_drag():
    m = PadMouse(flat())
    d = Driver(m)
    d.touch_down(0, 0)
    for _ in range(20):
        d.report(0, 0, lpad_click=True, lpad_touch=True)
    o = d.report(640, 0, lpad_click=True, lpad_touch=True)
    assert o.buttons == BUTTON_RIGHT and o.dx == 10 and o.wheel == 0


def test_back_buttons():
    assert PadSettings().back_buttons is False  # default: the paddles stay on the DualSense
    m = PadMouse(flat())
    assert m.update(DeckInput(l4=True, r4=True, l5=True, r5=True), 0).buttons == 0
    m = PadMouse(flat(back_buttons=True))
    assert m.update(DeckInput(l4=True), 0).buttons == BUTTON_BACK
    assert m.update(DeckInput(r4=True), 0).buttons == BUTTON_FORWARD
    assert m.update(DeckInput(l5=True), 0).buttons == BUTTON_MIDDLE
    assert m.update(DeckInput(r5=True, rpad_click=True), 0).buttons == BUTTON_MIDDLE | BUTTON_LEFT


def test_scroll_vertical_and_accumulation():
    m = PadMouse(flat())
    d = Driver(m, pad="l")
    assert total(d.touch_down(0, 0)) == (0, 0, 0, 0)
    assert d.report(0, 4096).wheel == 1  # finger up = scroll up; 16 detents per pad height
    outs = [d.report(0, 4096 + 1024 * i) for i in range(1, 5)]  # quarter detents
    assert [o.wheel for o in outs] == [0, 0, 0, 1]
    assert d.report(0, 0).wheel == -2  # down 8192: two detents down (remainder kept separately)
    assert all(o.dx == 0 and o.dy == 0 for o in outs)


def test_scroll_horizontal_and_dominant_axis():
    m = PadMouse(flat())
    d = Driver(m, pad="l")
    d.touch_down(0, 0)
    o = d.report(8192, 1000)  # mostly right: pans, no stray vertical scroll
    assert (o.pan, o.wheel) == (2, 0)
    o = d.report(8192, 9192)  # mostly up
    assert (o.pan, o.wheel) == (0, 2)
    o = d.report(16384, 17384)  # diagonal: both
    assert (o.pan, o.wheel) == (2, 2)


def test_scroll_invert_and_speed():
    m = PadMouse(flat(scroll_invert=True, scroll_speed=2.0))
    d = Driver(m, pad="l")
    d.touch_down(0, 0)
    assert d.report(0, 4096).wheel == -2


def test_scroll_remainder_dropped_on_lift_and_paused_by_click():
    m = PadMouse(flat())
    d = Driver(m, pad="l")
    d.touch_down(0, 0)
    d.report(0, 3000)  # 0.73 detents kept
    d.report(touch=False)
    d.touch_down(0, 0)
    assert d.report(0, 3000).wheel == 0
    # holding the left click pauses scrolling, and releasing starts a fresh touch
    o = d.report(0, 30000, lpad_click=True)
    assert o.wheel == 0 and o.buttons == BUTTON_RIGHT
    outs = [d.report(0, 30000) for _ in range(3)]
    assert total(outs)[2] == 0


def test_router_touchpad_mode_leaves_input_alone():
    r = PadRouter("touchpad")
    d = DeckInput(rpad_touch=True, rpad_click=True, l4=True)
    assert r.route(d, 0.0) is None
    assert d.rpad_touch and d.rpad_click and d.l4


def test_router_mouse_mode_takes_the_pads():
    r = PadRouter("mouse", flat(back_buttons=True))
    d = DeckInput(rpad_touch=True, lpad_touch=True, rpad_click=True, lpad_click=True,
                  rpad_x=500, lpad_y=-700, rpad_pressure=900, l4=True, r4=True, l5=True, r5=True, a=True, r1=True)
    out = r.route(d, 0.0)
    assert out.buttons & BUTTON_LEFT and out.buttons & BUTTON_RIGHT
    assert not (d.rpad_touch or d.lpad_touch or d.rpad_click or d.lpad_click)
    assert (d.rpad_x, d.lpad_y, d.rpad_pressure) == (0, 0, 0)
    assert not (d.l4 or d.r4 or d.l5 or d.r5)
    assert d.a and d.r1  # everything else still goes to the DualSense
    r = PadRouter("mouse", flat())  # the default keeps the paddles on the DualSense
    d = DeckInput(l4=True, r5=True)
    assert r.route(d, 0.0).buttons == 0
    assert d.l4 and d.r5


def test_dualsense_reports_no_touches_in_mouse_mode():
    profile = get_profile("dualsense_edge")
    for mode, touching in (("touchpad", True), ("mouse", False)):
        r = PadRouter(mode)
        d = DeckInput(rpad_touch=True, rpad_x=1000, rpad_click=True)
        r.route(d, 0.0)
        report = profile.usb_report(profile.new_encoder().encode(d, Battery()))
        # USB report 0x01: touch 1 at bytes 33..36 (bit 7 set = no touch), pad click at byte 10 bit 1
        assert (not report[33] & 0x80, not report[37] & 0x80) == (False, touching)
        assert bool(report[10] & 0x02) == touching


def test_router_mode_switching():
    r = PadRouter("touchpad")
    assert r.set_mode("mouse") is True and r.mode == "mouse"
    assert r.set_mode("mouse") is False
    assert r.set_mode("bogus") is True and r.mode == "touchpad"
    r = PadRouter("mouse", mouse_available=False)  # no mouse function in this gadget
    assert r.mode == "touchpad"
    assert r.set_mode("mouse") is False and r.mode == "touchpad"


def test_router_switch_resets_motion_state():
    r = PadRouter("mouse", flat())
    t = 0.0
    for x in (0, 0, 0, 6400):
        t += DT
        r.route(DeckInput(rpad_touch=True, rpad_x=x), t)
    r.set_mode("touchpad")
    r.set_mode("mouse")
    t += DT
    out = r.route(DeckInput(rpad_touch=True, rpad_x=20000), t)
    assert out.dx == 0  # treated as a fresh touch, not a jump from 6400


def test_settings_from_options():
    s = PadSettings.from_options({"pointer_speed": "2", "pointer_accel": -1, "scroll_speed": 0,
                                  "scroll_invert": True, "mouse_back_buttons": True})
    assert (s.sensitivity, s.acceleration, s.scroll_speed, s.scroll_invert, s.back_buttons) == \
        (2.0, 0.0, 0.05, True, True)


@pytest.mark.parametrize("bad", ["fast", None, [], {}, float("nan"), float("inf"), True])
def test_settings_from_malformed_options_fall_back(bad):
    """A malformed option (hand-edited options.json, a frontend bug) must not raise inside the
    Deck reader: it falls back to the default."""
    s = PadSettings.from_options({"pointer_speed": bad, "pointer_accel": bad, "scroll_speed": bad,
                                  "scroll_invert": bad if bad is not True else 1,
                                  "mouse_back_buttons": bad if bad is not True else "yes"})
    d = PadSettings()
    assert (s.sensitivity, s.acceleration, s.scroll_speed, s.scroll_invert, s.back_buttons) == \
        (d.sensitivity, d.acceleration, d.scroll_speed, d.scroll_invert, d.back_buttons)


# ---- the toggle chord -------------------------------------------------------------

def test_chord_toggles_once_and_hides_partner():
    c = ToggleChord("r1")
    assert c.update(False, DeckInput(r1=True)) is False  # R1 alone: nothing
    d = DeckInput(r1=True)
    assert c.update(False, d) is False and d.r1  # still passed through
    c = ToggleChord("r1")
    assert c.update(True, DeckInput()) is False  # ⋯ down
    d = DeckInput(r1=True)
    assert c.update(True, d) is True  # + R1: toggle
    assert not d.r1 and c.used
    d = DeckInput(r1=True)
    assert c.update(True, d) is False and not d.r1  # held: no repeat, still hidden
    d = DeckInput(r1=True)
    assert c.update(False, d) is False and not d.r1  # ⋯ up, R1 still held: still hidden
    d = DeckInput()
    c.update(False, d)
    d = DeckInput(r1=True)
    assert c.update(False, d) is False and d.r1  # a new R1 press is the host's again


def test_chord_repeats_on_new_press_and_resets_used():
    c = ToggleChord("r1")
    c.update(True, DeckInput())
    assert c.update(True, DeckInput(r1=True)) is True
    c.update(True, DeckInput())
    assert c.update(True, DeckInput(r1=True)) is True  # press R1 again while holding ⋯
    c.update(False, DeckInput())
    c.update(True, DeckInput())  # a new ⋯ press that makes no chord
    assert c.used is False


def test_chord_r1_pressed_first_does_not_toggle():
    c = ToggleChord("r1")
    c.update(False, DeckInput(r1=True))
    assert c.update(True, DeckInput(r1=True)) is False  # R1 was already down before ⋯


def test_chord_off_and_other_buttons():
    c = ToggleChord("off")
    assert c.partner is None and c.update(True, DeckInput(r1=True)) is False
    c = ToggleChord("view")
    c.update(True, DeckInput())
    assert c.update(True, DeckInput(view=True)) is True
