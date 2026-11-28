"""Wired mode's USB side, without the controller: the gadget, the network and its DHCP server.

Used by the daemon (Decky) and by bin/deckwire-gadget (Desktop Mode). Needs no D-Bus.
The running owner writes its status to STATE_FILE, so `deckwire-gadget status` can show
the DHCP lease from another process.
"""
import json
import logging
import os
import time

from . import gadget as gadget_mod
from .dhcp import DhcpService, LeaseServer
from .net import DECK_IP, MAC_IP, PREFIX, UsbNet

log = logging.getLogger("sdcd.wired")

STATE_DIR = "/run/deckwire"
STATE_FILE = os.path.join(STATE_DIR, "link.json")

USB_MODE_OFF = ("USB mode is off. Turn it on in the plugin (the Deck restarts), "
                "or set USB Dual Role Device to DRD in the BIOS.")


def spec_from_options(options: dict, profile, bt_mac: bytes,
                      sysfs: str = gadget_mod.SYSFS) -> gadget_mod.GadgetSpec:
    from .usb import usb_serial
    serial = usb_serial(bt_mac)
    seed = gadget_mod.deck_serial(sysfs, fallback=serial)
    return gadget_mod.build_spec(options.get("usb_functions", ",".join(gadget_mod.FUNCTIONS)),
                                 options.get("usb_speed", gadget_mod.DEFAULT_SPEED),
                                 options.get("usb_identity", gadget_mod.DEFAULT_IDENTITY),
                                 profile, serial, seed)


class WiredStack:
    def __init__(self, spec: gadget_mod.GadgetSpec, net: bool = True,
                 gadget: gadget_mod.Gadget | None = None, usbnet: UsbNet | None = None,
                 state_file: str | None = STATE_FILE, sysfs: str = gadget_mod.SYSFS,
                 on_change=None, dhcp_service=DhcpService):
        self.spec = spec
        self.gadget = gadget or gadget_mod.Gadget(sysfs=sysfs)
        self.sysfs = sysfs
        self.net_enabled = net and "ncm" in spec.functions
        self.usbnet = usbnet or UsbNet(spec.dev_mac, sysfs=sysfs)
        self.state_file = state_file
        self.on_change = on_change
        self.dhcp_service = dhcp_service
        self.udc: str | None = None
        self.leases: LeaseServer | None = None
        self.dhcp: DhcpService | None = None
        self.carrier = False
        self.error: str | None = None

    # ---- lifecycle -------------------------------------------------------------

    def start(self):
        udc = gadget_mod.udc_name(self.sysfs)
        if not udc:
            raise RuntimeError(USB_MODE_OFF)
        self.gadget.build(self.spec)
        try:
            if self.net_enabled:
                self.usbnet.prepare()
            self.gadget.bind(udc)
            self.udc = udc
            if self.net_enabled:
                self._start_net()
        except Exception:
            self.stop()
            raise
        self._changed()

    def _start_net(self):
        ifname = self.gadget.wait_for(self.gadget.ncm_ifname, timeout=5)
        if not ifname:
            raise RuntimeError("the USB network interface didn't appear")
        self.usbnet.up(ifname)
        self.leases = LeaseServer(DECK_IP, MAC_IP, PREFIX)
        self.dhcp = self.dhcp_service(ifname, self.leases, on_change=self._changed)
        self.dhcp.start()

    def stop(self):
        """Undo everything start() did. Safe to call more than once."""
        if self.dhcp:
            self.dhcp.stop()
            self.dhcp = None
        try:
            self.usbnet.down()
        except Exception:
            log.exception("network teardown failed")
        try:
            self.gadget.teardown()
        except OSError:
            log.exception("removing the USB gadget failed")
        self.udc = None
        self.carrier = False
        if self.state_file:
            try:
                os.remove(self.state_file)
            except OSError:
                pass

    def poll(self):
        """Call every so often: notices the Mac bringing the link up or down."""
        if not self.net_enabled:
            return
        carrier = self.usbnet.carrier()
        if carrier == self.carrier:
            return
        self.carrier = carrier
        if carrier and self.leases:
            self.leases.reset()  # a new connection: whoever asks first gets the address
        log.info("USB network link %s", "up" if carrier else "down")
        self._changed()

    def _changed(self):
        self.write_state()
        if self.on_change:
            self.on_change()

    # ---- the HID device nodes ------------------------------------------------------

    def hidg_path(self, function: str, timeout: float = 5.0) -> str:
        """/dev/hidgN of a HID function, once udev has created it."""
        path = self.gadget.hidg_path(function)
        if not self.gadget.wait_for(lambda: os.path.exists(path), timeout=timeout):
            raise RuntimeError(f"{path} ({function}) didn't appear")
        return path

    def host_connected(self) -> bool:
        """A host has enumerated and configured the gadget."""
        return gadget_mod.udc_attr(self.udc, "state", self.sysfs) == "configured"

    # ---- status ----------------------------------------------------------------------

    def status(self) -> dict:
        udc = self.udc
        net = None
        if self.net_enabled:
            lease = self.leases.lease() if self.leases else {}
            net = {**self.usbnet.status(), "up": self.carrier,
                   "leased": bool(lease.get("client_ip")),
                   "client_mac": lease.get("client_mac")}
        return {"gadget": self.spec.summary(), "udc": udc,
                "udc_state": gadget_mod.udc_attr(udc, "state", self.sysfs),
                "speed": gadget_mod.udc_attr(udc, "current_speed", self.sysfs),
                "udc_max_speed": gadget_mod.udc_attr(udc, "maximum_speed", self.sysfs),
                "net": net}

    def write_state(self):
        if not self.state_file:
            return
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            tmp = self.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump({**self.status(), "pid": os.getpid(), "written": time.time()}, f)
            os.replace(tmp, self.state_file)
        except OSError as e:
            log.debug("couldn't write %s: %s", self.state_file, e)


def read_state(state_file: str = STATE_FILE) -> dict | None:
    try:
        with open(state_file) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def restore(state_file: str = STATE_FILE):
    """Remove whatever wired mode left behind (after a crash too): gadget, NM config, state."""
    try:
        gadget_mod.Gadget().teardown()
    except OSError:
        log.exception("removing the USB gadget failed")
    UsbNet("").down()
    try:
        os.remove(state_file)
    except OSError:
        pass
