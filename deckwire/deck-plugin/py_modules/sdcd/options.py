"""Plugin options and their defaults, shared by the Decky backend, the daemon and the CLI."""
from .gadget import DEFAULT_IDENTITY, DEFAULT_SPEED, FUNCTIONS
from .pointer import DEFAULT_CHORD, DEFAULT_MODE, PadSettings
from .profiles import DEFAULT_PROFILE

_PAD = PadSettings()

DEFAULT_OPTIONS = {
    # Deck as Controller's options
    "screen_off": True, "pad_haptics": True, "qam_to_host": False,
    "keep_awake": True, "switch_deck_layout": False,
    "profile": DEFAULT_PROFILE,
    "connection": "usb",  # deckwire is about the cable; Bluetooth still works as upstream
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
NEXT_START_OPTIONS = ("usb_functions", "usb_speed", "usb_identity", "usb_net")
# Options the daemon itself can change (the trackpad chord); the backend saves them.
DAEMON_OWNED_OPTIONS = ("pad_mode",)
