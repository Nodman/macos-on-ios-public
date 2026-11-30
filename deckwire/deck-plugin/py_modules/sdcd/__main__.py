"""Entry point: python3 -m sdcd --settings-dir DIR [--options JSON] | --restore | --drd ACTION"""
import argparse
import json
import logging
import os
import sys

parser = argparse.ArgumentParser(prog="sdcd")
parser.add_argument("--settings-dir",
                    help="the daemon's settings (default /tmp/deckwire); with --drd, where the "
                         "AmdSetup backup goes (default: the plugin's Decky settings dir)")
parser.add_argument("--options", default="{}", help="initial options as JSON")
parser.add_argument("--restore", action="store_true",
                    help="undo everything controller mode changes (bluetoothd, controller, USB gadget, USB network)")
parser.add_argument("--drd", choices=("status", "on", "off"),
                    help="USB mode (BIOS USB Dual Role Device) for the next boot; prints the status as JSON")
args = parser.parse_args()

# Touch /run/deckwire-debug on the Deck to log host output reports and control messages.
level = logging.DEBUG if os.path.exists("/run/deckwire-debug") else logging.INFO
logging.basicConfig(stream=sys.stderr, level=level, format="%(name)s: %(message)s")

if args.restore:
    from . import deck, wired
    # Under the cable's lock: a live owner (e.g. deckwire-gadget in Desktop Mode) keeps its
    # gadget, and its controller if it holds it; a new one can't start half way through.
    wired.restore(rebind=deck.rebind_all)
    from . import bluez  # needs D-Bus; the controller and the cable are already restored
    bluez.restore_stock()
elif args.drd:
    from . import usb
    try:
        status = (usb.drd_status() if args.drd == "status" else
                  usb.set_drd(args.drd == "on", args.settings_dir or usb.default_backup_dir()))
    except Exception as e:
        status = {**usb.drd_status(), "error": str(e)}
    print(json.dumps(status))
else:
    try:
        from .daemon import Daemon
    except ModuleNotFoundError as e:
        if e.name not in ("dbus", "gi"):
            raise
        # SteamOS ships these bindings; some other distros (e.g. CachyOS) don't.
        print(json.dumps({"type": "stopped", "reason":
                          f"error: the system Python is missing the '{e.name}' module. "
                          "Install the D-Bus and GObject bindings for Python, e.g. on CachyOS "
                          "or Arch: sudo pacman -S python-dbus python-gobject"}))
        sys.exit(1)
    Daemon(args.settings_dir or "/tmp/deckwire", json.loads(args.options)).run()
