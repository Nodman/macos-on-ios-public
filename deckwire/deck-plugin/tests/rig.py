"""A fake wired Deck for running the daemon and the CLI end to end off-device.

- stub `dbus` and `gi` modules (they exist only on the Deck), with a GLib main loop that
  really blocks until quit(), so Daemon.run() behaves as on the Deck
- a fake configfs, sysfs (UDC, usb0) and /dev/hidgN (FIFOs), NetworkManager dir, owner
  and state files, all under one temp directory
- a fake Deck controller, bluez and usbhid rebind that write what happens to an event log
  (a file, so a test can read it from another process)
"""
import json
import os
import threading
import time
import types

from fakes import FakeConfigfs, make_sysfs, raw_report

UDC = "dwc3.1.auto"


# ---- dbus / gi stubs ------------------------------------------------------------------

class MainLoop:
    def __init__(self):
        self._quit = threading.Event()

    def run(self):
        while not self._quit.wait(0.05):  # short waits, so signal handlers run promptly
            pass

    def quit(self):
        self._quit.set()


def stub_modules() -> dict:
    dbus = types.ModuleType("dbus")
    for name in ("Interface", "UInt32", "Boolean", "SystemBus"):
        setattr(dbus, name, type(name, (), {}))
    dbus.DBusException = type("DBusException", (Exception,), {})
    service = types.ModuleType("dbus.service")
    service.Object = object
    service.method = lambda *a, **k: (lambda f: f)
    mainloop = types.ModuleType("dbus.mainloop")
    glib_ml = types.ModuleType("dbus.mainloop.glib")
    glib_ml.threads_init = lambda: None
    glib_ml.DBusGMainLoop = lambda **k: None
    mainloop.glib = glib_ml
    dbus.service, dbus.mainloop = service, mainloop
    gi = types.ModuleType("gi")
    repo = types.ModuleType("gi.repository")
    repo.GLib = types.SimpleNamespace(MainLoop=MainLoop,
                                      idle_add=lambda fn, *a: fn(*a),
                                      timeout_add_seconds=lambda *a: None)
    gi.repository = repo
    return {"dbus": dbus, "dbus.service": service, "dbus.mainloop": mainloop,
            "dbus.mainloop.glib": glib_ml, "gi": gi, "gi.repository": repo}


# ---- the fake Deck ----------------------------------------------------------------------

class Rig:
    def __init__(self, root: str, udc: bool = True, configured: bool = True):
        self.root = root
        self.devfs = os.path.join(root, "dev")
        # /dev/hidgN appear a moment after binding and go at unbinding, as with udev
        self.fs = FakeConfigfs(os.path.join(root, "config"), devfs=self.devfs)
        self.sysfs = make_sysfs(os.path.join(root, "sys"), udc=UDC if udc else None,
                                state="configured" if configured else "not attached")
        os.makedirs(os.path.join(self.sysfs, "class/net/usb0"))
        with open(os.path.join(self.sysfs, "class/net/usb0/carrier"), "w") as f:
            f.write("1\n" if configured else "0\n")
        self.nm_dir = os.path.join(root, "nm")
        self.owner_file = os.path.join(root, "run/owner.json")
        self.state_file = os.path.join(root, "run/link.json")
        self.events_file = os.path.join(root, "events.log")
        self.deck_script: list = []  # reports (bytes), "crash", or None for idle

    # event log, readable from another process
    def event(self, *what):
        with open(self.events_file, "a") as f:
            f.write(json.dumps(list(what)) + "\n")

    @staticmethod
    def read_events(root: str) -> list:
        try:
            with open(os.path.join(root, "events.log")) as f:
                return [tuple(json.loads(line)) for line in f]
        except FileNotFoundError:
            return []

    def events(self) -> list:
        return self.read_events(self.root)

    def run(self, *args):
        self.event("run", *args)
        return 0, ""

    def host_connected(self) -> bool:
        try:
            with open(os.path.join(self.sysfs, "class/udc", UDC, "state")) as f:
                return f.read().strip() == "configured"
        except OSError:
            return False

    def stack_class(self):
        from sdcd import gadget as g
        from sdcd import net, wired
        rig = self

        class FakeDhcp:
            def __init__(self, ifname, server, on_change=None):
                self.ifname = ifname

            def start(self):
                rig.event("dhcp", "start", self.ifname)

            def stop(self):
                rig.event("dhcp", "stop")

        class Stack(wired.WiredStack):
            def __init__(self, spec, net=True, **kw):
                kw.pop("sysfs", None)
                super().__init__(
                    spec, net=net, sysfs=rig.sysfs,
                    gadget=g.Gadget(configfs=rig.fs.configfs, sysfs=rig.sysfs, devfs=rig.devfs,
                                    fs=rig.fs, run=lambda *a: None),
                    usbnet=net_mod.UsbNet(spec.dev_mac, run=rig.run, sysfs=rig.sysfs,
                                          nm_conf_dir=rig.nm_dir),
                    state_file=rig.state_file, owner_file=rig.owner_file,
                    dhcp_service=FakeDhcp, preload=rig.fs.preload, **kw)
        net_mod = net
        return Stack

    def deck_class(self, opened: str = "grab", closed: str = "release"):
        """The fake controller; the shared one logs "open_shared" / "close_shared"."""
        rig = self

        class FakeDeck:
            def grab(self):
                rig.event(opened)

            def release(self):
                rig.event(closed)

            def read(self, timeout_ms: int = 100):
                time.sleep(0.004)
                item = rig.deck_script.pop(0) if rig.deck_script else None
                if item == "crash":
                    rig.event("crash")
                    raise ValueError("a bug in the report loop")
                return item or raw_report()

            def configure(self):
                pass

            def rumble(self, *a):
                pass

            def haptic(self, cmd):
                pass

            def click_pulse(self, left):
                pass
        return FakeDeck

    def patch_daemon(self, daemon_mod, setattr_):
        """Point the daemon at this rig. `setattr_` is monkeypatch.setattr or plain setattr."""
        from sdcd import wired
        setattr_(wired, "WiredStack", self.stack_class())
        setattr_(daemon_mod, "DeckController", self.deck_class())
        setattr_(daemon_mod, "SharedDeckController", self.deck_class("open_shared", "close_shared"))
        setattr_(daemon_mod, "rebind_all", lambda: self.event("rebind"))
        setattr_(daemon_mod.usb, "open_hidg", lambda path, profile, mac: os.open(path, os.O_RDWR | os.O_NONBLOCK))
        setattr_(daemon_mod.usb, "host_connected", self.host_connected)
        setattr_(daemon_mod.bluez, "enter_gamepad_mode", lambda p: self.event("bluez", "enter_gamepad_mode"))
        setattr_(daemon_mod.bluez, "restore_stock", lambda: self.event("bluez", "restore_stock"))
        rig = self

        class Adapter:
            mac_bytes = bytes(6)
            pairing_until = None

            def __init__(self, *a):
                rig.event("bluez", "Adapter")

            def open_pairing(self, seconds):
                rig.event("bluez", "open_pairing")

            def close_pairing(self):
                pass

            def pairing_open(self):
                return False
        setattr_(daemon_mod.bluez, "Adapter", Adapter)

    # ---- the invariant: after any exit path ----------------------------------------------

    def assert_clean(self, grabbed: bool = True):
        events = self.events()
        names = [e[0] for e in events]
        assert os.listdir(self.fs.gadgets) == [], "the gadget is still there"
        assert not os.path.exists(os.path.join(self.nm_dir, "90-deckwire-usb.conf")), "NM conf left"
        assert not os.path.exists(self.owner_file), "still claimed"
        assert not os.path.exists(self.state_file), "state file left"
        if ("run", "ip", "addr", "add", "10.77.90.1/30", "dev", "usb0") in events:
            assert ("run", "ip", "addr", "flush", "dev", "usb0") in events, "address left"
        if grabbed:
            assert "rebind" in names, "the controller wasn't given back to usbhid"
            assert names.count("release") >= names.count("grab") > 0
        else:  # rebinding what it never took could undo another process's grab
            assert "rebind" not in names and "grab" not in names
        assert not [e for e in events if e[0] == "bluez"], f"bluetooth touched: {events}"


def wait_for(check, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.01)
    return False
