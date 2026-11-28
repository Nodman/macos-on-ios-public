"""Mouse and keyboard on one USB HID interface (functions/hid.mousekbd), told apart by report ID.

Input report 0x10, mouse (10 bytes with the ID):
  buttons  u8   bit 0 left, 1 right, 2 middle, 3 back, 4 forward (bits 5-7 padding)
  x, y     i16  relative, -32767..32767
  wheel    i16  vertical, + = away from the user (scroll up)
  pan      i16  horizontal (Consumer AC Pan), + = right
The wheel and pan are 16 bits wide so a Resolution Multiplier can be added later without
changing the report; today each unit is one wheel detent.

Input report 0x11, keyboard (9 bytes with the ID): modifiers u8, reserved u8, 6 key usages.
Output report 0x11, keyboard LEDs (2 bytes with the ID): num, caps, scroll, compose, kana.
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

# Not 0x01 / 0x02: under the Sony identity this interface carries the DualSense's VID/PID too,
# and the DualSense uses 0x01 (input) and 0x02 (output, rumble). A driver that opens every
# interface of a "DualSense" then can't mistake these reports for the controller's, and its
# rumble reports aren't taken for keyboard LEDs (parse_leds only accepts KEYBOARD_ID).
MOUSE_ID, KEYBOARD_ID = 0x10, 0x11

DESCRIPTOR = bytes([
    0x05, 0x01,        # Usage Page (Generic Desktop)
    0x09, 0x02,        # Usage (Mouse)
    0xA1, 0x01,        # Collection (Application)
    0x85, MOUSE_ID,    #   Report ID (0x10)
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
    0x85, KEYBOARD_ID, #   Report ID (0x11)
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
    """LED bits from the keyboard's output report; None for anything else (with report IDs
    in use, both SET_REPORT and the OUT endpoint carry the ID first)."""
    if len(msg) >= LED_REPORT_LEN and msg[0] == KEYBOARD_ID:
        return msg[1] & 0x1F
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

    f_hid holds one report until the host polls for it; until then writes fail with EAGAIN.
    - Motion that can't be sent yet is kept and added to the next report, but only for
      STALE_MOTION seconds: if the host hasn't polled for longer than that (it's asleep, or
      hasn't started polling yet), the old motion is dropped so the pointer doesn't jump
      when it resumes. Button state is never dropped: a report goes out whenever the
      buttons differ from the last one the host was given.
    - A key that went down stays "held" until a key-up report was accepted; flush() keeps
      retrying the key-up, so a host that stopped polling mid-keystroke doesn't auto-repeat.
    - The lock is held for one write attempt at a time, never while waiting for the host.
    """

    STALE_MOTION = 0.05  # seconds

    def __init__(self, fd: int, write=os.write, wait_writable=None, clock=time.monotonic):
        self.fd: int | None = fd
        self._write = write
        self._wait = wait_writable or self._select_writable
        self._clock = clock
        self.lock = threading.Lock()
        self.dx = self.dy = self.wheel = self.pan = 0
        self.motion_since: float | None = None  # when the oldest unsent motion arrived
        self.buttons = 0
        self.sent_buttons = 0
        self.keys_down = False  # a key-down was accepted and no key-up after it yet
        self.typing = threading.Lock()  # one type_text() at a time
        self.leds = 0
        self.sent = self.skipped = self.dropped = 0
        self.rx_thread: threading.Thread | None = None

    def _select_writable(self, timeout: float) -> bool:
        fd = self.fd
        if fd is None:
            return False
        try:
            return bool(select.select([], [fd], [], timeout)[1])
        except (OSError, ValueError):
            return False

    def _try_write(self, report: bytes) -> bool:
        """One write attempt; call with the lock held. False if the host hasn't taken the last one."""
        if self.fd is None:
            raise OSError("mouse/keyboard device closed")
        try:
            self._write(self.fd, report)
        except BlockingIOError:
            self.skipped += 1
            return False
        self.sent += 1
        return True

    # ---- mouse ---------------------------------------------------------------

    def move(self, dx: int = 0, dy: int = 0, wheel: int = 0, pan: int = 0, buttons: int | None = None):
        """Add motion and set the buttons, then send what the host can take now."""
        with self.lock:
            now = self._clock()
            if self.motion_since is not None and now - self.motion_since > self.STALE_MOTION:
                self._drop_motion()
            if (dx or dy or wheel or pan) and self.motion_since is None:
                self.motion_since = now
            self.dx += dx
            self.dy += dy
            self.wheel += wheel
            self.pan += pan
            if buttons is not None:
                self.buttons = buttons & BUTTONS_MASK
            self._flush()

    def flush(self):
        """Send what's pending (motion, buttons, a key-up still owed). Call often."""
        with self.lock:
            if self.motion_since is not None and self._clock() - self.motion_since > self.STALE_MOTION:
                self._drop_motion()
            self._flush()
            if self.keys_down and self.fd is not None and not self.typing.locked():
                self._release_keys()

    def pending(self) -> bool:
        return bool(self.dx or self.dy or self.wheel or self.pan or self.buttons != self.sent_buttons)

    def _drop_motion(self):
        if self.dx or self.dy or self.wheel or self.pan:
            self.dropped += 1
            log.debug("dropped stale mouse motion (%d, %d, %d, %d)", self.dx, self.dy, self.wheel, self.pan)
        self.dx = self.dy = self.wheel = self.pan = 0
        self.motion_since = None

    def _flush(self):
        if not self.pending() or self.fd is None:
            return
        parts = [_clamp(v) for v in (self.dx, self.dy, self.wheel, self.pan)]
        if not self._try_write(mouse_report(self.buttons, *parts)):
            return
        self.dx -= parts[0]
        self.dy -= parts[1]
        self.wheel -= parts[2]
        self.pan -= parts[3]
        self.sent_buttons = self.buttons
        if not (self.dx or self.dy or self.wheel or self.pan):
            self.motion_since = None

    def release(self, timeout: float = 0.5) -> bool:
        """Let go of all buttons and keys and drop unsent motion (mode switch, session start
        and end). Returns False if the host didn't take it in time; flush() then retries."""
        with self.lock:
            self._drop_motion()
            self.buttons = 0
        ok = True
        if self.sent_buttons:
            ok = self._send_now(lambda: mouse_report(0, 0, 0), self._buttons_released, timeout)
        if self.keys_down and not self.typing.locked():
            ok = self._send_now(lambda: keyboard_report(0), self._keys_released, timeout) and ok
        return ok

    def _buttons_released(self):
        self.sent_buttons = 0

    def _keys_released(self):
        self.keys_down = False

    def _send_now(self, report, on_sent, timeout: float) -> bool:
        """Send one report, waiting up to `timeout` for the host to take the previous one.
        The lock is taken per attempt, so the Deck reader is never held up by the wait.
        The timeout is real elapsed time (time.monotonic), whatever clock ages motion."""
        deadline = time.monotonic() + timeout
        while True:
            with self.lock:
                if self._try_write(report()):
                    on_sent()
                    return True
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            self._wait(min(left, 0.05))

    # ---- keyboard ------------------------------------------------------------

    def _release_keys(self):
        if self._try_write(keyboard_report(0)):
            self.keys_down = False

    def _keys_pressed(self):
        self.keys_down = True

    def type_text(self, text: str, stop: threading.Event | None = None) -> str:
        """Press and release a key for each character (US layout). Returns skipped characters."""
        keys, skipped = text_to_keys(text)
        with self.typing:
            for modifiers, usage in keys:
                if (stop is not None and stop.is_set()) or self.fd is None:
                    break
                try:
                    ok = (self._send_now(lambda m=modifiers, u=usage: keyboard_report(m, (u,)),
                                         self._keys_pressed, 0.5)
                          and self._send_now(lambda: keyboard_report(0), self._keys_released, 0.5))
                except OSError:  # closed during teardown
                    break
                if not ok:
                    # a key-up may still be owed (keys_down): flush() keeps retrying it
                    log.info("typing stopped: the host isn't reading the keyboard")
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

    # ---- the host's output reports, and closing --------------------------------

    def start_rx(self, stop: threading.Event, on_change=None):
        self.rx_thread = threading.Thread(target=self.rx_loop, args=(stop, on_change),
                                          daemon=True, name="mousekbd-rx")
        self.rx_thread.start()

    def rx_loop(self, stop: threading.Event, on_change=None):
        """Read output reports (keyboard LEDs) until `stop` is set or the device is closed.

        While the host is away (cable out, host asleep) f_hid reports the device readable and
        read() fails (ENOMEM without an OUT endpoint, ESHUTDOWN with one), on Linux 7.2 with
        dummy_hcd. That is not the end: the reader waits and goes on, so LEDs still arrive
        after a re-plug. Only closing the fd ends it."""
        while not stop.is_set():
            fd = self.fd
            if fd is None:
                break
            try:
                readable, _, _ = select.select([fd], [], [], 0.2)
                if not readable or self.fd != fd:
                    continue
                msg = os.read(fd, REPORT_LENGTH)
            except BlockingIOError:
                continue
            except (OSError, ValueError):
                if self.fd != fd:  # closed under us
                    break
                stop.wait(0.2)  # the host is away; poll() stays readable meanwhile
                continue
            if self.handle_output(msg) and on_change:
                on_change()

    def close(self):
        """Stop using the fd (writers and the reader see None), wait for the reader, close it."""
        with self.lock:
            fd, self.fd = self.fd, None
        if self.rx_thread and self.rx_thread is not threading.current_thread():
            self.rx_thread.join(timeout=1)
        if fd is not None:
            os.close(fd)
