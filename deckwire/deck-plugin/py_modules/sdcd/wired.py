"""Wired mode's USB side, without the controller: the gadget, the network and its DHCP server.

Used by the daemon (Decky) and by bin/deckwire-gadget (Desktop Mode). Needs no D-Bus.

Only one process owns the cable at a time. It claims OWNER_FILE (its pid, the pid's start
time so a reused pid isn't mistaken for it, who it is and whether it holds the controller)
before touching anything, and another plugin or CLI instance refuses to start, and
restore() leaves the gadget alone, while that owner is alive. The owner writes its status to
STATE_FILE, so `deckwire-gadget status` can show the DHCP lease from another process.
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
OWNER_FILE = os.path.join(STATE_DIR, "owner.json")

USB_MODE_OFF = ("USB mode is off. Turn it on in the plugin (the Deck restarts), "
                "or set USB Dual Role Device to DRD in the BIOS.")


class CableBusy(RuntimeError):
    """Another live deckwire process owns the cable."""


def _start_time(pid: int) -> str | None:
    """The process's start time (clock ticks since boot), to tell a reused pid apart."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def read_owner(owner_file: str | None = None) -> dict | None:
    try:
        owner_file = owner_file or OWNER_FILE
        with open(owner_file) as f:
            info = json.load(f)
        return info if isinstance(info, dict) and isinstance(info.get("pid"), int) else None
    except (OSError, ValueError):
        return None


def live_owner(owner_file: str | None = None) -> dict | None:
    """The owner recorded in `owner_file`, if that process is still running."""
    info = read_owner(owner_file)
    if not info:
        return None
    start = _start_time(info["pid"])
    if start is None or start != info.get("start"):
        return None  # gone, or the pid now belongs to someone else
    return info


def claim(owner_file: str, who: str, controller: bool):
    """Become the cable's owner, or raise CableBusy naming the live one."""
    os.makedirs(os.path.dirname(owner_file), exist_ok=True)
    info = {"pid": os.getpid(), "start": _start_time(os.getpid()), "who": who,
            "controller": controller}
    for _ in range(3):
        try:
            fd = os.open(owner_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            other = live_owner(owner_file)
            if other and other["pid"] != os.getpid():
                raise CableBusy(f"the cable is in use by {other.get('who') or 'deckwire'} "
                                f"(pid {other['pid']})") from None
            try:
                os.remove(owner_file)  # stale: its owner is gone
            except FileNotFoundError:
                pass
            continue
        with os.fdopen(fd, "w") as f:
            json.dump(info, f)
        return
    raise CableBusy(f"couldn't claim {owner_file}")


def unclaim(owner_file: str):
    """Give up ownership, if this process has it."""
    info = read_owner(owner_file)
    if info and info["pid"] == os.getpid():
        try:
            os.remove(owner_file)
        except OSError:
            pass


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
                 on_change=None, dhcp_service=DhcpService, owner_file: str | None = None,
                 who: str = "deckwire", controller: bool = False):
        self.spec = spec
        self.owner_file = owner_file or OWNER_FILE
        self.who, self.controller = who, controller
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
        # what this instance did, so stop() undoes exactly that and nothing of anyone else's
        self.claimed = self.built = self.net_prepared = self.wrote_state = False

    # ---- lifecycle -------------------------------------------------------------

    def start(self):
        """Claim the cable, build and bind the gadget, bring up the network. On any failure
        everything done so far is undone before the exception propagates."""
        claim(self.owner_file, self.who, self.controller)  # raises CableBusy
        self.claimed = True
        try:
            udc = gadget_mod.udc_name(self.sysfs)
            if not udc:
                raise RuntimeError(USB_MODE_OFF)
            self.built = True  # from here a (partly) built gadget is ours to remove
            self.gadget.build(self.spec)
            if self.net_enabled:
                self.net_prepared = True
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
        """Undo what start() did (only that). Safe to call more than once.

        The gadget goes first: once the interface is gone, removing the NetworkManager file
        and reloading it can't make NetworkManager pick up a still-existing usb0."""
        if self.dhcp:
            self.dhcp.stop()
            self.dhcp = None
        gadget_gone = True
        if self.built:
            try:
                self.gadget.teardown()
                self.built = False
            except OSError:
                gadget_gone = False
                log.exception("removing the USB gadget failed")
        if self.net_prepared and gadget_gone:
            try:
                self.usbnet.down()
                self.net_prepared = False
            except Exception:
                log.exception("network teardown failed")
        self.udc = None
        self.carrier = False
        if self.wrote_state and self.state_file:
            try:
                os.remove(self.state_file)
            except OSError:
                pass
            self.wrote_state = False
        if self.claimed:
            unclaim(self.owner_file)
            self.claimed = False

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
        if not self.state_file or not self.claimed:
            return
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            tmp = self.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump({**self.status(), "pid": os.getpid(), "written": time.time()}, f)
            os.replace(tmp, self.state_file)
            self.wrote_state = True
        except OSError as e:
            log.debug("couldn't write %s: %s", self.state_file, e)


def read_state(state_file: str | None = None) -> dict | None:
    try:
        with open(state_file or STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def restore(state_file: str | None = None, owner_file: str | None = None,
            gadget: gadget_mod.Gadget | None = None, usbnet: UsbNet | None = None) -> bool:
    """Remove what a wired-mode process that's gone left behind (after a crash too): gadget,
    NetworkManager file, state. Does nothing while a live owner has the cable; returns
    whether it cleaned up."""
    state_file, owner_file = state_file or STATE_FILE, owner_file or OWNER_FILE
    owner = live_owner(owner_file)
    if owner:
        log.info("the cable is in use by %s (pid %s); leaving it alone",
                 owner.get("who") or "deckwire", owner["pid"])
        return False
    try:
        (gadget or gadget_mod.Gadget()).teardown()
    except OSError:
        log.exception("removing the USB gadget failed")
    (usbnet or UsbNet("")).down()
    for path in (state_file, owner_file):
        try:
            os.remove(path)
        except OSError:
            pass
    return True
