"""A stand-in for the Steam Deck's built-in controller (USB 28de:1205), as a second gadget on
dummy_udc.1, so the plugin's controller grab runs against a real USB device on a real host
stack: sysfs discovery, usbhid unbind and rebind, the usbfs interface claim, its feature
commands (SET_REPORT on endpoint 0) and its interrupt reads.

What it is NOT: the Deck's controller firmware. Interface 2 is, as on the real one, the vendor
HID interface the plugin reads, streaming 64-byte 0x09 state reports in the real format
(tests/fakes.py raw_report) every 4 ms like the hardware; interfaces 0 and 1 (keyboard and mouse
on the real one) are stand-ins (see __init__). The report descriptor is minimal, so the host's
hid-steam driver treats it as a plain HID device, and nothing hid-steam sends is answered.
"""
import os
import select
import threading
import time

import kit

from fakes import raw_report
from sdcd import gadget as g

NAME = "deckwire_it_deck"
# drivers of interfaces 0, 1, 2 while nobody has grabbed it (see __init__ for 0 and 1)
AT_REST = ["cdc_acm", "cdc_acm", "usbhid"]
VID, PID = 0x28DE, 0x1205

GAMEPAD = bytes([0x06, 0xFF, 0xFF, 0x09, 0x01, 0xA1, 0x01, 0x09, 0x02, 0x15, 0x00, 0x26, 0xFF, 0x00,
                 0x75, 0x08, 0x95, 0x40, 0x81, 0x02, 0xC0])


class FakeDeckController:
    def __init__(self):
        self.gadget = g.Gadget(name=NAME)
        self.report = raw_report()
        self.commands: list[bytes] = []  # feature commands the plugin sent (SET_REPORT)
        self.sent = 0
        self.stop_event = threading.Event()
        self.threads: list[threading.Thread] = []
        self.dev = None
        self.gamepad_ep = None
        fs, p = self.gadget.fs, self.gadget._p
        self.gadget.ensure_configfs()
        fs.mkdir(self.gadget.root)
        fs.write(p("idVendor"), f"0x{VID:04x}")
        fs.write(p("idProduct"), f"0x{PID:04x}")
        fs.write(p("bcdUSB"), "0x0200")
        fs.mkdir(p("strings", "0x409"))
        fs.write(p("strings", "0x409", "manufacturer"), "deckwire test")
        fs.write(p("strings", "0x409", "product"), "Steam Deck controller stand-in")
        fs.write(p("strings", "0x409", "serialnumber"), "FAKEDECK")
        fs.mkdir(p("configs", "c.1"))
        # Interfaces 0 and 1: an ACM serial function (two interfaces) stands in for the real
        # controller's keyboard and mouse HID interfaces, because f_hid allows only four HID
        # functions in the whole kernel (HIDG_MINORS) and deckwire's gadget needs two of them.
        # The plugin only unbinds usbhid where it is bound, and its rebind of 0 and 1 fails
        # harmlessly here; interface 2 is the one it reads, and that is real HID.
        acm = p("functions", "acm.stand_in")
        fs.mkdir(acm)
        fs.symlink(acm, p("configs", "c.1", "acm.stand_in"))
        fdir = p("functions", "hid.pad")
        fs.mkdir(fdir)
        for attr, value in (("protocol", 0), ("subclass", 0), ("report_length", 64),
                            ("interval", 4), ("report_desc", GAMEPAD), ("no_out_endpoint", 1)):
            fs.write(os.path.join(fdir, attr), value)
        fs.symlink(fdir, p("configs", "c.1", "hid.pad"))
        fs.write(p("UDC"), kit.DECK_UDC)

    def start(self):
        self.dev = kit.host_device(VID, PID, bus_udc=kit.DECK_UDC)
        assert self.dev, "the stand-in controller didn't enumerate"
        desc = kit.parse_descriptors(self.dev)
        pad = [i for i in kit.interfaces(desc) if i["number"] == 2][0]
        self.gamepad_ep = next(e["address"] for e in pad["endpoints"] if e["address"] & 0x80)
        # as on a Deck at rest: usbhid has all three interfaces (Steam's view of the controller)
        assert kit.wait_for(lambda: self.drivers() == AT_REST, 15), self.drivers()
        path = self._hidg("hid.pad")
        assert kit.wait_for(lambda: os.path.exists(path), 10)
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        for target in (self._feed, self._drain):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self.threads.append(t)
        return self

    def _hidg(self, function_dir: str) -> str:
        dev = kit.read(os.path.join(self.gadget.root, "functions", function_dir, "dev"))
        uevent = kit.read(f"/sys/dev/char/{dev}/uevent", "")
        name = next(line.split("=", 1)[1] for line in uevent.splitlines()
                    if line.startswith("DEVNAME="))
        return "/dev/" + name

    def _feed(self):
        """One state report every 4 ms, like the Deck. f_hid holds one; the rest wait."""
        while not self.stop_event.is_set():
            if select.select([], [self.fd], [], 0.05)[1]:
                try:
                    os.write(self.fd, self.report)
                    self.sent += 1
                except OSError:
                    pass
            time.sleep(0.004)

    def _drain(self):
        while not self.stop_event.is_set():
            if not select.select([self.fd], [], [], 0.05)[0]:
                continue
            try:
                self.commands.append(os.read(self.fd, 64))
            except OSError:
                time.sleep(0.05)

    def set(self, **fields):
        self.report = raw_report(**fields)

    def drivers(self) -> list[str | None]:
        return [kit.interface_driver(self.dev, n) for n in (0, 1, 2)]

    def stop(self):
        self.stop_event.set()
        for t in self.threads:
            t.join(2)
        if getattr(self, "fd", None) is not None:
            os.close(self.fd)
            self.fd = None
        self.gadget.teardown()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    @staticmethod
    def remove_leftover():
        try:
            g.Gadget(name=NAME).teardown()
        except OSError:
            pass
