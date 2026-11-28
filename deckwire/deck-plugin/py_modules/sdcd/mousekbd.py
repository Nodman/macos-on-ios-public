"""Mouse and keyboard on one USB HID interface (functions/hid.mousekbd), told apart by report ID.

Input report 1, mouse (10 bytes with the ID):
  buttons  u8   bit 0 left, 1 right, 2 middle, 3 back, 4 forward (bits 5-7 padding)
  x, y     i16  relative, -32767..32767
  wheel    i16  vertical, + = away from the user (scroll up)
  pan      i16  horizontal (Consumer AC Pan), + = right
The wheel and pan are 16 bits wide so a Resolution Multiplier can be added later without
changing the report; today each unit is one wheel detent.

Input report 2, keyboard (9 bytes with the ID): modifiers u8, reserved u8, 6 key usages.
Output report 2, keyboard LEDs (2 bytes with the ID): num, caps, scroll, compose, kana.
The gadget is built without an OUT endpoint where the kernel allows it, so the LEDs come
as SET_REPORT on endpoint 0; f_hid hands both kinds to read() on /dev/hidgN.
"""
import logging
import os
import select
import struct
import threading
import time

log = logging.getLogger("sdcd.mousekbd")

MOUSE_ID, KEYBOARD_ID = 0x01, 0x02

DESCRIPTOR = bytes([
    0x05, 0x01,        # Usage Page (Generic Desktop)
    0x09, 0x02,        # Usage (Mouse)
    0xA1, 0x01,        # Collection (Application)
    0x85, MOUSE_ID,    #   Report ID (1)
    0x09, 0x01,        #   Usage (Pointer)
    0xA1, 0x00,        #   Collection (Physical)
    0x05, 0x09,        #     Usage Page (Button)
    0x19, 0x01,        #     Usage Minimum (1)
    0x29, 0x05,        #     Usage Maximum (5)
    0x15, 0x00,        #     Logical Minimum (0)
    0x25, 0x01,        #     Logical Maximum (1)
    0x75, 0x01,        #     Report Size (1)
    0x95, 0x05,        #     Report Count (5)
    0x81, 0x02,        #     Input (Data, Variable, Absolute)
    0x75, 0x03,        #     Report Size (3)
    0x95, 0x01,        #     Report Count (1)
    0x81, 0x01,        #     Input (Constant): padding
    0x05, 0x01,        #     Usage Page (Generic Desktop)
    0x09, 0x30,        #     Usage (X)
    0x09, 0x31,        #     Usage (Y)
    0x16, 0x01, 0x80,  #     Logical Minimum (-32767)
    0x26, 0xFF, 0x7F,  #     Logical Maximum (32767)
    0x75, 0x10,        #     Report Size (16)
    0x95, 0x02,        #     Report Count (2)
    0x81, 0x06,        #     Input (Data, Variable, Relative)
    0x09, 0x38,        #     Usage (Wheel)
    0x95, 0x01,        #     Report Count (1)
    0x81, 0x06,        #     Input (Data, Variable, Relative)
    0x05, 0x0C,        #     Usage Page (Consumer)
    0x0A, 0x38, 0x02,  #     Usage (AC Pan)
    0x95, 0x01,        #     Report Count (1)
    0x81, 0x06,        #     Input (Data, Variable, Relative)
    0xC0,              #   End Collection
    0xC0,              # End Collection

    0x05, 0x01,        # Usage Page (Generic Desktop)
    0x09, 0x06,        # Usage (Keyboard)
    0xA1, 0x01,        # Collection (Application)
    0x85, KEYBOARD_ID, #   Report ID (2)
    0x05, 0x07,        #   Usage Page (Keyboard/Keypad)
    0x19, 0xE0,        #   Usage Minimum (Left Control)
    0x29, 0xE7,        #   Usage Maximum (Right GUI)
    0x15, 0x00,        #   Logical Minimum (0)
    0x25, 0x01,        #   Logical Maximum (1)
    0x75, 0x01,        #   Report Size (1)
    0x95, 0x08,        #   Report Count (8)
    0x81, 0x02,        #   Input (Data, Variable, Absolute): modifiers
    0x75, 0x08,        #   Report Size (8)
    0x95, 0x01,        #   Report Count (1)
    0x81, 0x01,        #   Input (Constant): reserved byte
    0x05, 0x08,        #   Usage Page (LEDs)
    0x19, 0x01,        #   Usage Minimum (Num Lock)
    0x29, 0x05,        #   Usage Maximum (Kana)
    0x75, 0x01,        #   Report Size (1)
    0x95, 0x05,        #   Report Count (5)
    0x91, 0x02,        #   Output (Data, Variable, Absolute): LEDs
    0x75, 0x03,        #   Report Size (3)
    0x95, 0x01,        #   Report Count (1)
    0x91, 0x01,        #   Output (Constant): padding
    0x05, 0x07,        #   Usage Page (Keyboard/Keypad)
    0x19, 0x00,        #   Usage Minimum (0)
    0x29, 0x65,        #   Usage Maximum (101)
    0x15, 0x00,        #   Logical Minimum (0)
    0x25, 0x65,        #   Logical Maximum (101)
    0x75, 0x08,        #   Report Size (8)
    0x95, 0x06,        #   Report Count (6)
    0x81, 0x00,        #   Input (Data, Array, Absolute): keys
    0xC0,              # End Collection
])

MOUSE_FORMAT = "<BBhhhh"
KEYBOARD_FORMAT = "<BBB6B"
MOUSE_REPORT_LEN = struct.calcsize(MOUSE_FORMAT)        # 10
KEYBOARD_REPORT_LEN = struct.calcsize(KEYBOARD_FORMAT)  # 9
LED_REPORT_LEN = 2
# f_hid report_length: the longest report, which sizes the endpoint and read() buffer.
REPORT_LENGTH = max(MOUSE_REPORT_LEN, KEYBOARD_REPORT_LEN)

BUTTON_LEFT, BUTTON_RIGHT, BUTTON_MIDDLE, BUTTON_BACK, BUTTON_FORWARD = 0x01, 0x02, 0x04, 0x08, 0x10
BUTTONS_MASK = 0x1F
AXIS_MAX = 32767

LED_NUM_LOCK, LED_CAPS_LOCK, LED_SCROLL_LOCK, LED_COMPOSE, LED_KANA = 0x01, 0x02, 0x04, 0x08, 0x10

MOD_LSHIFT = 0x02
KEY_ENTER, KEY_TAB, KEY_SPACE = 0x28, 0x2B, 0x2C


def _clamp(v: int) -> int:
    return max(-AXIS_MAX, min(AXIS_MAX, v))


def mouse_report(buttons: int, dx: int, dy: int, wheel: int = 0, pan: int = 0) -> bytes:
    return struct.pack(MOUSE_FORMAT, MOUSE_ID, buttons & BUTTONS_MASK,
                       _clamp(dx), _clamp(dy), _clamp(wheel), _clamp(pan))


def keyboard_report(modifiers: int = 0, keys: tuple[int, ...] = ()) -> bytes:
    keys = tuple(keys)[:6]
    return struct.pack(KEYBOARD_FORMAT, KEYBOARD_ID, modifiers & 0xFF, 0, *(keys + (0,) * (6 - len(keys))))


def parse_leds(msg: bytes) -> int | None:
    """LED bits from an output report (with its report ID, or bare from hosts that omit it)."""
    if len(msg) >= 2 and msg[0] == KEYBOARD_ID:
        return msg[1] & 0x1F
    if len(msg) == 1:
        return msg[0] & 0x1F
    return None


# US layout: character -> (shift, usage). The Mac maps usages by its own keyboard layout.
_US = {" ": (False, KEY_SPACE), "\n": (False, KEY_ENTER), "\t": (False, KEY_TAB)}
for _i, _c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _US[_c] = (False, 0x04 + _i)
    _US[_c.upper()] = (True, 0x04 + _i)
for _i, (_plain, _shifted) in enumerate(zip("1234567890", "!@#$%^&*()")):
    _US[_plain] = (False, 0x1E + _i)
    _US[_shifted] = (True, 0x1E + _i)
for _usage, _plain, _shifted in ((0x2D, "-", "_"), (0x2E, "=", "+"), (0x2F, "[", "{"), (0x30, "]", "}"),
                                 (0x31, "\\", "|"), (0x33, ";", ":"), (0x34, "'", '"'), (0x35, "`", "~"),
                                 (0x36, ",", "<"), (0x37, ".", ">"), (0x38, "/", "?")):
    _US[_plain] = (False, _usage)
    _US[_shifted] = (True, _usage)


def text_to_keys(text: str) -> tuple[list[tuple[int, int]], str]:
    """(modifiers, usage) per character on a US layout, and the characters that have no key."""
    keys, skipped = [], ""
    for c in text.replace("\r\n", "\n"):
        if c in _US:
            shift, usage = _US[c]
            keys.append((MOD_LSHIFT if shift else 0, usage))
        else:
            skipped += c
    return keys, skipped


class MouseKeyboard:
    """Writes mouse and keyboard reports to the mousekbd function's /dev/hidgN.

    Motion that can't be sent yet (f_hid holds one report until the host polls) is kept
    and added to the next report, so no movement is lost. Button changes are never merged
    away: a report goes out whenever the buttons differ from the last one sent.
    """

    def __init__(self, fd: int, write=os.write, wait_writable=None):
        self.fd = fd
        self._write = write
        self._wait = wait_writable or self._select_writable
        self.lock = threading.Lock()
        self.dx = self.dy = self.wheel = self.pan = 0
        self.buttons = 0
        self.sent_buttons = 0
        self.leds = 0
        self.sent = self.skipped = 0

    def _select_writable(self, timeout: float) -> bool:
        return bool(select.select([], [self.fd], [], timeout)[1])

    def move(self, dx: int = 0, dy: int = 0, wheel: int = 0, pan: int = 0, buttons: int | None = None):
        """Add motion and set the buttons, then send what the host can take now."""
        with self.lock:
            self.dx += dx
            self.dy += dy
            self.wheel += wheel
            self.pan += pan
            if buttons is not None:
                self.buttons = buttons & BUTTONS_MASK
            self._flush()

    def flush(self):
        with self.lock:
            self._flush()

    def pending(self) -> bool:
        return bool(self.dx or self.dy or self.wheel or self.pan or self.buttons != self.sent_buttons)

    def _flush(self):
        if not self.pending():
            return
        parts = [_clamp(v) for v in (self.dx, self.dy, self.wheel, self.pan)]
        try:
            self._write(self.fd, mouse_report(self.buttons, *parts))
        except BlockingIOError:
            self.skipped += 1
            return
        self.dx -= parts[0]
        self.dy -= parts[1]
        self.wheel -= parts[2]
        self.pan -= parts[3]
        self.sent_buttons = self.buttons
        self.sent += 1

    def release(self):
        """Let go of all buttons and drop unsent motion (mode switch, session end)."""
        with self.lock:
            self.dx = self.dy = self.wheel = self.pan = 0
            self.buttons = 0
            if self.sent_buttons:
                self._send_now(mouse_report(0, 0, 0))
                self.sent_buttons = 0

    def _send_now(self, report: bytes, timeout: float = 0.5) -> bool:
        """Send one report, waiting up to `timeout` for the host to take the previous one."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                self._write(self.fd, report)
                return True
            except BlockingIOError:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._wait(min(left, 0.05))

    def type_text(self, text: str, stop: threading.Event | None = None) -> str:
        """Press and release a key for each character (US layout). Returns skipped characters."""
        keys, skipped = text_to_keys(text)
        for modifiers, usage in keys:
            if stop is not None and stop.is_set():
                break
            with self.lock:
                ok = (self._send_now(keyboard_report(modifiers, (usage,)))
                      and self._send_now(keyboard_report(0)))
            if not ok:
                log.info("typing stopped: the host isn't reading the keyboard")
                with self.lock:
                    self._send_now(keyboard_report(0))
                break
        return skipped

    def handle_output(self, msg: bytes) -> bool:
        """An output report from the host. Returns True if the LEDs changed."""
        leds = parse_leds(msg)
        if leds is None or leds == self.leds:
            return False
        self.leds = leds
        log.info("keyboard LEDs from host: 0x%02x", leds)
        return True

    def rx_loop(self, stop: threading.Event, on_change=None):
        """Read output reports (keyboard LEDs) until `stop` is set or the fd goes away."""
        while not stop.is_set():
            try:
                readable, _, _ = select.select([self.fd], [], [], 0.2)
                if not readable:
                    continue
                msg = os.read(self.fd, REPORT_LENGTH)
            except BlockingIOError:
                continue
            except (OSError, ValueError):  # closed under us
                break
            if self.handle_output(msg) and on_change:
                on_change()
