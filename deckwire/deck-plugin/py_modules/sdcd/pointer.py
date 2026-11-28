"""Trackpads as a mouse: pure logic, no I/O. The daemon feeds it every Deck report.

Deck trackpad positions are absolute int16 values (x: + right, y: + up), with a touch
flag, a click switch and a pressure value per pad. In "mouse" mode:

  right pad   moves the pointer: relative motion from the change in position
  right click left button   (hold it and move the finger to drag)
  left pad    scrolls, vertically and horizontally
  left click  right button  (hold it and move on the right pad to right-drag, e.g. a game camera)
  L4 / R4     back / forward buttons   } only with the option "mouse_back_buttons" (off by default:
  L5 / R5     middle button            } the paddles stay on the DualSense); when on, the DualSense
                                          doesn't see these four

Motion details:
- Each touch-down starts fresh: the first reports only set the anchor ("settle"), so the
  finger landing never moves the pointer.
- Jitter deadzone: the anchor stays put until the finger has moved `jitter` pad units from
  it, so a resting finger doesn't drift the pointer. Slow motion still gets through, in
  steps of about `jitter` units.
- A jump larger than `max_jump` in one report (a missed lift, a second finger) re-anchors
  instead of flinging the pointer.
- Around a click press or release, motion is ignored for `click_freeze` seconds, since
  pressing the pad moves the finger a little.
- Sub-count motion is kept and added up (the remainder), and dropped when the finger lifts.
- At the pad's edge the position saturates, so motion simply stops there (no edge scrolling).

Speed: `sensitivity` 1.0 makes the pad's full width 1024 mouse counts (about the feel of
an 800 CPI mouse moved 32 mm). `acceleration` adds up to that fraction of extra gain as
the finger speeds up, ramping linearly from ACCEL_SLOW to ACCEL_FAST pad widths per second.
macOS applies its own pointer acceleration on top, so the default is mild.

Scroll: `scroll_speed` 1.0 makes the pad's full height 16 wheel detents. Moving the finger
up scrolls up (wheel +) and right pans right; macOS "natural scrolling" (its default) then
flips both, which gives the same feel as its own trackpad. `scroll_invert` flips them here.
"""
import math
from dataclasses import dataclass

from .deck import DeckInput
from .mousekbd import BUTTON_BACK, BUTTON_FORWARD, BUTTON_LEFT, BUTTON_MIDDLE, BUTTON_RIGHT

MODES = ("touchpad", "mouse")
DEFAULT_MODE = "touchpad"  # Deck as Controller's behaviour

PAD_SPAN = 65536            # pad units across the full width or height
COUNTS_PER_PAD = 1024       # mouse counts across the pad at sensitivity 1.0
DETENTS_PER_PAD = 16        # wheel detents across the pad at scroll speed 1.0
ACCEL_SLOW, ACCEL_FAST = 0.5, 4.0  # pad widths per second
REPORT_DT = 0.004           # assumed time between Deck reports when there's no history


@dataclass
class PadSettings:
    sensitivity: float = 1.0
    acceleration: float = 0.5
    scroll_speed: float = 1.0
    scroll_invert: bool = False
    back_buttons: bool = False  # the paddles stay controller buttons unless asked
    jitter: int = 40           # pad units (of 65536)
    settle_reports: int = 2
    max_jump: int = 12000      # pad units in one report
    click_freeze: float = 0.06  # seconds

    @classmethod
    def from_options(cls, options: dict) -> "PadSettings":
        """From the plugin options; a missing or malformed value keeps the default."""
        s = cls()
        s.sensitivity = max(0.05, _number(options.get("pointer_speed"), s.sensitivity))
        s.acceleration = max(0.0, _number(options.get("pointer_accel"), s.acceleration))
        s.scroll_speed = max(0.05, _number(options.get("scroll_speed"), s.scroll_speed))
        s.scroll_invert = _flag(options.get("scroll_invert"), s.scroll_invert)
        s.back_buttons = _flag(options.get("mouse_back_buttons"), s.back_buttons)
        return s


def _number(value, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        number = float(value)
    except ValueError:
        return default
    return number if math.isfinite(number) else default


def _flag(value, default: bool) -> bool:
    return value if isinstance(value, bool) else default


@dataclass
class MouseOutput:
    dx: int = 0
    dy: int = 0
    wheel: int = 0
    pan: int = 0
    buttons: int = 0


class Finger:
    """One pad's finger: turns absolute positions into deadzoned relative steps."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.anchor: tuple[int, int] | None = None
        self.settle = 0
        self.last_step: float | None = None  # time of the last step that moved

    def step(self, touching: bool, x: int, y: int, now: float,
             s: PadSettings) -> tuple[int, int, float]:
        """(dx, dy, seconds since the previous moving step) in pad units, + y up."""
        if not touching:
            self.reset()
            return 0, 0, REPORT_DT
        if self.anchor is None:
            self.anchor, self.settle, self.last_step = (x, y), s.settle_reports, now
            return 0, 0, REPORT_DT
        if self.settle > 0:
            self.settle -= 1
            self.anchor, self.last_step = (x, y), now
            return 0, 0, REPORT_DT
        dx, dy = x - self.anchor[0], y - self.anchor[1]
        if abs(dx) > s.max_jump or abs(dy) > s.max_jump:
            self.anchor, self.last_step = (x, y), now
            return 0, 0, REPORT_DT
        if dx * dx + dy * dy < s.jitter * s.jitter:
            return 0, 0, REPORT_DT
        dt = now - self.last_step if self.last_step is not None else REPORT_DT
        self.anchor, self.last_step = (x, y), now
        return dx, dy, max(dt, 0.001)


def accel_gain(speed: float, acceleration: float) -> float:
    """1.0 below ACCEL_SLOW pad widths/s, rising linearly to 1 + acceleration at ACCEL_FAST."""
    t = (speed - ACCEL_SLOW) / (ACCEL_FAST - ACCEL_SLOW)
    return 1.0 + acceleration * min(1.0, max(0.0, t))


def _take_whole(value: float) -> tuple[int, float]:
    """(whole part toward zero, remainder)."""
    whole = int(value)
    return whole, value - whole


class PadMouse:
    """Both trackpads as one mouse. update() once per Deck report."""

    def __init__(self, settings: PadSettings | None = None):
        self.settings = settings or PadSettings()
        self.pointer = Finger()
        self.scroller = Finger()
        self.reset()

    def reset(self):
        self.pointer.reset()
        self.scroller.reset()
        self.rem_x = self.rem_y = 0.0
        self.rem_wheel = self.rem_pan = 0.0
        self.clicks = (False, False)
        self.freeze_until = 0.0

    def buttons(self, d: DeckInput) -> int:
        b = (BUTTON_LEFT if d.rpad_click else 0) | (BUTTON_RIGHT if d.lpad_click else 0)
        if self.settings.back_buttons:
            b |= ((BUTTON_BACK if d.l4 else 0) | (BUTTON_FORWARD if d.r4 else 0)
                  | (BUTTON_MIDDLE if d.l5 or d.r5 else 0))
        return b

    def update(self, d: DeckInput, now: float) -> MouseOutput:
        s = self.settings
        out = MouseOutput(buttons=self.buttons(d))
        clicks = (d.lpad_click, d.rpad_click)
        if clicks != self.clicks:
            self.freeze_until = now + s.click_freeze
        self.clicks = clicks
        frozen = now < self.freeze_until

        # Pointer (right pad). Frozen motion still moves the anchor, so it's dropped, not saved up.
        dx, dy, dt = self.pointer.step(d.rpad_touch, d.rpad_x, d.rpad_y, now, s)
        if not d.rpad_touch:
            self.rem_x = self.rem_y = 0.0
        elif (dx or dy) and not frozen:
            speed = (dx * dx + dy * dy) ** 0.5 / PAD_SPAN / dt
            gain = s.sensitivity * COUNTS_PER_PAD / PAD_SPAN * accel_gain(speed, s.acceleration)
            out.dx, self.rem_x = _take_whole(self.rem_x + dx * gain)
            out.dy, self.rem_y = _take_whole(self.rem_y - dy * gain)  # mouse y is + down

        # Scroll (left pad). Holding the left click (right button) pauses scrolling.
        scrolling = d.lpad_touch and not d.lpad_click
        sx, sy, _ = self.scroller.step(scrolling, d.lpad_x, d.lpad_y, now, s)
        if not scrolling:
            self.rem_wheel = self.rem_pan = 0.0
        elif (sx or sy) and not frozen:
            # keep to the main direction of each step so vertical scrolling doesn't pan
            if abs(sy) >= 2 * abs(sx):
                sx = 0
            elif abs(sx) >= 2 * abs(sy):
                sy = 0
            sign = -1 if s.scroll_invert else 1
            per_unit = s.scroll_speed * DETENTS_PER_PAD / PAD_SPAN * sign
            out.wheel, self.rem_wheel = _take_whole(self.rem_wheel + sy * per_unit)
            out.pan, self.rem_pan = _take_whole(self.rem_pan + sx * per_unit)
        return out


class PadRouter:
    """Sends the trackpads to the DualSense touchpad ("touchpad") or to the mouse ("mouse")."""

    def __init__(self, mode: str = DEFAULT_MODE, settings: PadSettings | None = None,
                 mouse_available: bool = True):
        self.mouse_available = mouse_available
        self.mouse = PadMouse(settings)
        self.mode = DEFAULT_MODE
        self.set_mode(mode)

    @property
    def settings(self) -> PadSettings:
        return self.mouse.settings

    def set_settings(self, settings: PadSettings):
        self.mouse.settings = settings

    def set_mode(self, mode: str) -> bool:
        """Switch modes (unknown modes, or mouse without a mouse function, mean touchpad).
        Returns True if the mode changed; the caller then releases any held mouse buttons."""
        if mode not in MODES or not self.mouse_available:
            mode = DEFAULT_MODE
        if mode == self.mode:
            return False
        self.mode = mode
        self.mouse.reset()
        return True

    def route(self, d: DeckInput, now: float) -> MouseOutput | None:
        """In mouse mode: the mouse report for this Deck report, and `d` is changed so the
        DualSense sees no touches (and no pad positions), no pad clicks and none of the
        buttons the mouse took.
        In touchpad mode: None, and `d` is left alone."""
        if self.mode != "mouse":
            return None
        out = self.mouse.update(d, now)
        d.lpad_touch = d.rpad_touch = d.lpad_click = d.rpad_click = False
        d.lpad_x = d.lpad_y = d.rpad_x = d.rpad_y = d.lpad_pressure = d.rpad_pressure = 0
        if self.settings.back_buttons:
            d.l4 = d.r4 = d.l5 = d.r5 = False
        return out


# Buttons that can be pressed while holding ⋯ to switch trackpad mode.
CHORD_BUTTONS = ("r1", "l1", "r3", "l3", "a", "b", "x", "y", "view", "menu")
DEFAULT_CHORD = "r1"


class ToggleChord:
    """⋯ held + a partner button pressed: switch trackpad mode.

    The partner press is hidden from the host until it's released. The ⋯ press that made
    the chord no longer counts as a tap (no screen toggle), but holding ⋯ for 2 s still
    stops controller mode: the escape is never blocked.
    """

    def __init__(self, partner: str | None = DEFAULT_CHORD):
        self.set_partner(partner)
        self.masking = False
        self.partner_was = False
        self.used = False  # this ⋯ press made a chord
        self.qam_was = False

    def set_partner(self, partner: str | None):
        self.partner = partner if partner in CHORD_BUTTONS else None

    def update(self, qam: bool, d: DeckInput) -> bool:
        """Call with the raw ⋯ state before anything else looks at `d`. Returns True to toggle."""
        if qam and not self.qam_was:
            self.used = False
        self.qam_was = qam
        if self.partner is None:
            return False
        pressed = bool(getattr(d, self.partner))
        toggle = qam and pressed and not self.partner_was
        self.partner_was = pressed
        if toggle:
            self.masking = self.used = True
        if self.masking:
            if pressed:
                setattr(d, self.partner, False)
            else:
                self.masking = False
        return toggle
