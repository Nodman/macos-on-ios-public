"""A stand-in for the Steam Deck's built-in controller (USB 28de:1205), as a second gadget on
dummy_udc.1, so the plugin's controller grab runs against a real USB device on a real host
stack: sysfs discovery, usbhid unbind and rebind, the usbfs interface claim, its feature
commands (SET_REPORT on endpoint 0) and its interrupt reads.

What it is NOT: the Deck's controller firmware. Its three interfaces have the real one's
layout (0 keyboard, 1 mouse, 2 the vendor gamepad interface the plugin reads) and it streams
64-byte 0x09 state reports in the real one's format (tests/fakes.py raw_report), every 4 ms
like the hardware; the report descriptors are minimal, so the host's hid-steam driver sees a
plain HID device rather than a Steam Deck, and nothing it sends is answered.
"""
import os
import select
import threading
import time

import kit

from fakes import raw_report
from sdcd import gadget as g

NAME = "deckwire_it_deck"
VID, PID = 0x28DE, 0x1205

KEYBOARD = bytes([0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00,
                  0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02, 0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
                  0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07, 0x19, 0x00, 0x29, 0x65,
                  0x81, 0x00, 0xC0])
MOUSE = bytes([0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x09, 0x01, 0xA1, 0x00, 0x05, 0x09, 0x19, 0x01,
               0x29, 0x03, 0x15, 0x00, 0x25, 0x01, 0x95, 0x03, 0x75, 0x01, 0x81, 0x02, 0x95, 0x01,
               0x75, 0x05, 0x81, 0x01, 0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x15, 0x81, 0x25, 0x7F,
               0x75, 0x08, 0x95, 0x02, 0x81, 0x06, 0xC0, 0xC0])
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
        for name, desc, length in (("hid.kbd", KEYBOARD, 8), ("hid.mouse", MOUSE, 3),
                                   ("hid.pad", GAMEPAD, 64)):
            fdir = p("functions", name)
            fs.mkdir(fdir)
            for attr, value in (("protocol", 0), ("subclass", 0), ("report_length", length),
                                ("interval", 4), ("report_desc", desc), ("no_out_endpoint", 1)):
                fs.write(os.path.join(fdir, attr), value)
            fs.symlink(fdir, p("configs", "c.1", name))
        fs.write(p("UDC"), kit.DECK_UDC)

    def start(self):
        self.dev = kit.host_device(VID, PID, bus_udc=kit.DECK_UDC)
        assert self.dev, "the stand-in controller didn't enumerate"
        desc = kit.parse_descriptors(self.dev)
        pad = [i for i in kit.interfaces(desc) if i["number"] == 2][0]
        self.gamepad_ep = next(e["address"] for e in pad["endpoints"] if e["address"] & 0x80)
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
