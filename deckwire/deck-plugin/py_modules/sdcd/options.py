"""Plugin options and their defaults, shared by the Decky backend, the daemon and the CLI."""
import math

from .gadget import DEFAULT_IDENTITY, DEFAULT_SPEED, FUNCTIONS
from .pointer import DEFAULT_CHORD, DEFAULT_MODE, PadSettings
from .profiles import DEFAULT_PROFILE

ACCESS_MODES = ("grab", "shared")

_PAD = PadSettings()

DEFAULT_OPTIONS = {
    # Deck as Controller's options. screen_off is off here (upstream: on): with deckwire the
    # Deck's screen is the display. keep_awake stays on: while the controller is taken Steam
    # sees no input and would put the Deck to sleep in the middle of a stream.
    "screen_off": False, "pad_haptics": True, "qam_to_host": False,
    "keep_awake": True, "switch_deck_layout": False,
    "profile": DEFAULT_PROFILE,
    "connection": "usb",  # deckwire is about the cable; Bluetooth still works as upstream
    # Wired: take the controller as soon as a computer is attached ("connect", upstream's
    # behaviour), or only when "Use as controller" is switched on in the panel ("manual"; the
    # cable carries the network, mouse and keyboard until then).
    "controller_grab": "connect",
    # Wired: "grab" takes the whole controller from Steam (upstream's way); "shared" reads it
    # beside Steam and sends only sticks, buttons and triggers, so Steam keeps the trackpads,
    # STEAM and ⋯ (for a stream client's mouse and for SteamOS).
    "controller_access": "grab",
    # Shared only: buttons kept from the computer, comma separated (e.g. "l4,r4,l5,r5" when
    # Steam Input binds the paddles to the stream client's shortcuts).
    "controller_mask": "",
    # The USB gadget: fixed while it exists (see NEXT_START_OPTIONS)
    "usb_functions": ",".join(FUNCTIONS),
    "usb_speed": DEFAULT_SPEED,
    "usb_identity": DEFAULT_IDENTITY,
    "usb_net": True,
    # Trackpads: change at any time
    "pad_mode": DEFAULT_MODE,
    "toggle_chord": DEFAULT_CHORD,
    "pointer_speed": _PAD.sensitivity,
    "pointer_accel": _PAD.acceleration,
    "scroll_speed": _PAD.scroll_speed,
    "scroll_invert": _PAD.scroll_invert,
    "mouse_back_buttons": _PAD.back_buttons,
}

# Sent to a running daemon, which applies them at once.
RUNTIME_OPTIONS = ("screen_off", "pad_haptics", "qam_to_host", "keep_awake", "switch_deck_layout",
                   "pad_mode", "toggle_chord", "pointer_speed", "pointer_accel", "scroll_speed",
                   "scroll_invert", "mouse_back_buttons")
# Change the daemon's identity or transport; changing them restarts it (as upstream).
RESTART_OPTIONS = ("profile", "connection")
# Shape the USB gadget. Rebuilding it re-enumerates the device and drops the network, so
# these are only saved while the daemon runs and take effect the next time it starts.
NEXT_START_OPTIONS = ("usb_functions", "usb_speed", "usb_identity", "usb_net", "controller_grab",
                      "controller_access", "controller_mask")
# Options the daemon itself can change (the trackpad chord); the backend saves them.
DAEMON_OWNED_OPTIONS = ("pad_mode",)


def validate(options: dict) -> dict:
    """Known options with the default's type, everything else dropped. A malformed value
    (wrong type, unknown choice, NaN) falls back to the default instead of failing later."""
    from .deck import parse_mask
    from .gadget import IDENTITIES, SPEEDS, GadgetError, parse_functions
    from .pointer import CHORD_BUTTONS, MODES
    choices = {"connection": ("bluetooth", "usb"), "usb_speed": tuple(SPEEDS),
               "usb_identity": IDENTITIES, "pad_mode": MODES,
               "toggle_chord": CHORD_BUTTONS + ("off",), "controller_grab": ("connect", "manual"),
               "controller_access": ACCESS_MODES}
    out = {}
    for key, default in DEFAULT_OPTIONS.items():
        if key not in options:
            continue
        value = options[key]
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, float):
            ok = (isinstance(value, (int, float)) and not isinstance(value, bool)
                  and math.isfinite(value))
            value = float(value) if ok else value
        elif key == "controller_mask":
            try:
                value = ",".join(parse_mask(value)) if isinstance(value, str) else None
                ok = value is not None
            except ValueError:
                ok = False
        elif key == "usb_functions":
            try:
                value = ",".join(parse_functions(value)) if isinstance(value, (str, list)) else None
                ok = value is not None
            except GadgetError:
                ok = False
        else:
            ok = isinstance(value, str) and (key not in choices or value in choices[key])
        out[key] = value if ok else default
    return out
