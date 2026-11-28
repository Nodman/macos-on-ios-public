"""Wired mode's USB side, without the controller: the gadget, the network and its DHCP server.

Used by the daemon (Decky) and by bin/deckwire-gadget (Desktop Mode). Needs no D-Bus.

Only one process owns the cable at a time. Ownership is an exclusive flock() on the lock file
next to OWNER_FILE, held for the owner's lifetime: the kernel drops it when the process exits
or is killed, so there is no stale-owner guessing and no window in which two starters both
decide the cable is free. OWNER_FILE (pid, the pid's start time, who it is and whether it
holds the controller) is only information for `status` and messages, written after the lock
is taken. restore() takes the same lock while it cleans up, so it can never remove a new
owner's files. The owner writes its status to STATE_FILE, so `deckwire-gadget status` can show
the DHCP lease from another process.
"""
import fcntl
import json
import logging
import os
import threading
import time

from . import gadget as gadget_mod
from .dhcp import DhcpService, LeaseServer
from .net import DECK_IP, MAC_IP, PREFIX, UsbNet

log = logging.getLogger("sdcd.wired")

STATE_DIR = "/run/deckwire"
STATE_FILE = os.path.join(STATE_DIR, "link.json")
OWNER_FILE = os.path.join(STATE_DIR, "owner.json")
CLAIM_WAIT = 3.0  # seconds a starter waits for a lock held by a clean-up (restore) to go

USB_MODE_OFF = ("USB mode is off. Turn it on in the plugin (the Deck restarts), "
                "or set USB Dual Role Device to DRD in the BIOS.")


class CableBusy(RuntimeError):
    """Another live deckwire process owns the cable."""


def lock_file(owner_file: str) -> str:
    return owner_file + ".lock"


# owner file -> the fd holding its lock in this process (claim())
_held: dict[str, int] = {}
_held_lock = threading.Lock()


def _start_time(pid: int) -> str | None:
    """The process's start time (clock ticks since boot), to tell a reused pid apart."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def process_running(pid: int, start: str | None) -> bool:
    """Whether the process `pid` that started at `start` still runs (an exited one waiting to
    be reaped by its parent, a zombie, doesn't)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return False
    return fields[0] not in ("Z", "X") and (start is None or fields[19] == start)


def _try_lock(owner_file: str) -> int | None:
    """Take the cable's lock without waiting: the fd holding it, or None if someone has it."""
    os.makedirs(os.path.dirname(owner_file), exist_ok=True)
    fd = os.open(lock_file(owner_file), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _lock(owner_file: str, wait: float) -> int | None:
    deadline = time.monotonic() + wait
    while True:
        fd = _try_lock(owner_file)
        if fd is not None or time.monotonic() >= deadline:
            return fd
        time.sleep(0.05)


def read_owner(owner_file: str | None = None) -> dict | None:
    try:
        owner_file = owner_file or OWNER_FILE
        with open(owner_file) as f:
            info = json.load(f)
        return info if isinstance(info, dict) and isinstance(info.get("pid"), int) else None
    except (OSError, ValueError):
        return None


def live_owner(owner_file: str | None = None) -> dict | None:
    """The cable's owner if one is alive (it holds the lock), else None. The details come
    from OWNER_FILE; while an owner is between taking the lock and writing that file (or a
    clean-up holds the lock) they are {"pid": None, "who": None, "controller": False}."""
    owner_file = owner_file or OWNER_FILE
    with _held_lock:
        if owner_file in _held:  # this process
            return read_owner(owner_file) or {"pid": os.getpid(), "who": None, "controller": False}
    try:
        fd = os.open(lock_file(owner_file), os.O_RDWR | os.O_CLOEXEC)
    except OSError:
        return None  # nobody has claimed the cable since boot
    try:
        # a shared lock is refused only while someone holds the exclusive one
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        info = read_owner(owner_file)
        return info if info else {"pid": None, "who": None, "controller": False}
    finally:
        os.close(fd)  # also drops the shared lock
    return None


def claim(owner_file: str, who: str, controller: bool, wait: float | None = None):
    """Become the cable's owner, or raise CableBusy naming the live one. Waits up to `wait`
    seconds (CLAIM_WAIT), so a clean-up holding the lock for a moment doesn't refuse a starter."""
    with _held_lock:
        if owner_file in _held:
            raise CableBusy(f"the cable is already claimed by this process (pid {os.getpid()})")
    fd = _lock(owner_file, CLAIM_WAIT if wait is None else wait)
    if fd is None:
        other = read_owner(owner_file) or {}
        raise CableBusy(f"the cable is in use by {other.get('who') or 'deckwire'} "
                        f"(pid {other.get('pid') or 'unknown'})")
    info = {"pid": os.getpid(), "start": _start_time(os.getpid()), "who": who,
            "controller": controller}
    try:
        tmp = f"{owner_file}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(info, f)
        os.replace(tmp, owner_file)
    except BaseException:
        os.close(fd)
        raise
    with _held_lock:
        _held[owner_file] = fd


def unclaim(owner_file: str):
    """Give up ownership, if this process has it: remove OWNER_FILE, then drop the lock.
    A process that doesn't hold the lock never touches the file (it is another owner's)."""
    with _held_lock:
        fd = _held.pop(owner_file, None)
    if fd is None:
        return
    try:
        os.remove(owner_file)
    except OSError:
        pass
    os.close(fd)


def spec_from_options(options: dict, profile, bt_mac: bytes,
                      sysfs: str = gadget_mod.SYSFS) -> gadget_mod.GadgetSpec:
    from .usb import usb_serial
    serial = usb_serial(bt_mac)
    seed = gadget_mod.deck_serial(sysfs, fallback=serial)
    return gadget_mod.build_spec(options.get("usb_functions", ",".join(gadget_mod.FUNCTIONS)),
                                 options.get("usb_speed", gadget_mod.DEFAULT_SPEED),
                                 options.get("usb_identity", gadget_mod.DEFAULT_IDENTITY),
                                 profile, serial, seed, pairing_mac=bt_mac)


class WiredStack:
    def __init__(self, spec: gadget_mod.GadgetSpec, net: bool = True,
                 gadget: gadget_mod.Gadget | None = None, usbnet: UsbNet | None = None,
                 state_file: str | None = STATE_FILE, sysfs: str = gadget_mod.SYSFS,
                 on_change=None, dhcp_service=DhcpService, owner_file: str | None = None,
                 who: str = "deckwire", controller: bool = False, preload=None):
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
        self.preload = preload or gadget_mod.preload_get_reports  # ioctl; tests record instead
        self.udc: str | None = None
        self.leases: LeaseServer | None = None
        self.dhcp: DhcpService | None = None
        self.carrier = False
        self.state_lock = threading.Lock()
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
            self.preload_reports()
            if self.net_enabled:
                self._start_net()
        except Exception:
            self.stop()
            raise
        self._changed()

    def preload_reports(self):
        """Right after binding, before anything else: the host is enumerating already and
        asks for the DualSense's feature reports at once; f_hid holds each request for 2.5 s
        waiting for userspace, then answers zeros, which Linux's hid-playstation rejects (the
        controller never appears). Loading them here serves the daemon and `deckwire-gadget
        up` alike; the answers stay with the function, whoever has /dev/hidgN open."""
        for function, reports in self.spec.get_reports.items():
            if function not in self.spec.functions or not reports:
                continue
            path = self.hidg_path(function)
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            try:
                self.preload(fd, reports)
            except OSError as e:
                if function == "dualsense":
                    raise RuntimeError(f"this kernel can't preload the DualSense's feature "
                                       f"reports (GADGET_HID_WRITE_GET_REPORT, Linux 6.12+): {e}")
                log.warning("couldn't preload GET_REPORT answers for %s: %s", function, e)
            finally:
                os.close(fd)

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
        with self.state_lock:  # no write_state() on another thread can recreate it after this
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
        """Called from several threads (the USB loop, the DHCP server, the daemon): one at a
        time, never after stop() has removed the file, and always through a temp file of this
        process so a reader never sees half a file."""
        status = self.status()
        with self.state_lock:
            if not self.state_file or not self.claimed:
                return
            try:
                os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
                tmp = f"{self.state_file}.{os.getpid()}.tmp"
                with open(tmp, "w") as f:
                    json.dump({**status, "pid": os.getpid(), "written": time.time()}, f)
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
            gadget: gadget_mod.Gadget | None = None, usbnet: UsbNet | None = None,
            rebind=None) -> bool:
    """Remove what a wired-mode process that's gone left behind (after a crash too): gadget,
    NetworkManager file, state. Holds the cable's lock while it does, so a live owner is left
    alone and a new one can't claim half way through. `rebind` (give the Deck controller back
    to usbhid) is called first, unless a live owner holds the controller.
    Returns whether it cleaned up."""
    state_file, owner_file = state_file or STATE_FILE, owner_file or OWNER_FILE
    fd = _lock(owner_file, 1.0)
    if fd is None:
        owner = read_owner(owner_file) or {}
        log.info("the cable is in use by %s (pid %s); leaving it alone",
                 owner.get("who") or "deckwire", owner.get("pid"))
        if rebind and not owner.get("controller"):
            rebind()
        return False
    try:
        if rebind:
            rebind()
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
    finally:
        os.close(fd)
    return True
