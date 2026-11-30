"""The deckwire USB gadget: one composite device built with configfs/libcomposite.

Functions (any subset, all in one configuration c.1):
  ncm        CDC-NCM network (functions/ncm.usb0); macOS has a built-in NCM host driver.
  dualsense  the DualSense HID that Deck as Controller presents (functions/hid.dualsense)
  mousekbd   a mouse and a keyboard on one HID interface, told apart by report ID
             (functions/hid.mousekbd, see mousekbd.py)

The gadget is built once when wired mode starts and stays until it stops. Changing
its functions, speed or identity means rebuilding it, which re-enumerates the device
and drops the network, so everything that can change while connected (trackpad mode,
sensitivity, ...) is done in userspace instead.

Every path (configfs, sysfs, /dev) can be given to Gadget, and all filesystem access
goes through an Fs object, so the builder can be tested against a fake configfs tree.
"""
import hashlib
import logging
import os
import subprocess
import time
from dataclasses import dataclass

log = logging.getLogger("sdcd.gadget")

CONFIGFS = "/sys/kernel/config"
SYSFS = "/sys"
DEVFS = "/dev"
GADGET_NAME = "deckwire"  # Deck as Controller uses "deck_as_controller"; the two can't collide
CONFIG = "c.1"
LANG = "0x409"

FUNCTIONS = ("ncm", "dualsense", "mousekbd")
FUNCTION_DIRS = {"ncm": "ncm.usb0", "dualsense": "hid.dualsense", "mousekbd": "hid.mousekbd"}
# Interface order in the configuration: the DualSense stays interface 0, as in Deck as Controller.
LINK_ORDER = ("dualsense", "mousekbd", "ncm")
# Function sets offered in the UI; "dualsense" alone is what Deck as Controller builds.
FUNCTION_PRESETS = {
    "all": ("ncm", "dualsense", "mousekbd"),
    "ncm_dualsense": ("ncm", "dualsense"),
    "dualsense_mousekbd": ("dualsense", "mousekbd"),
    "dualsense": ("dualsense",),
    "ncm": ("ncm",),
}

# max_speed value -> bcdUSB. The kernel rewrites bcdUSB in the device descriptor to
# match the speed it actually connects at, so this is what we ask for, not a promise.
SPEEDS = {"high-speed": 0x0200, "super-speed": 0x0300, "super-speed-plus": 0x0320}
# Fastest first. The Deck's dwc3 trains at 5 and 10 Gbit/s in device mode (owner's Deck,
# 30 Nov 2026, read on the Mac); current_speed in the status shows what a link got.
DEFAULT_SPEED = "super-speed-plus"

IDENTITIES = ("sony", "neutral")
DEFAULT_IDENTITY = "sony"
# Linux Foundation "Multifunction Composite Gadget", the usual id for Linux composite gadgets.
NEUTRAL_VENDOR_ID, NEUTRAL_PRODUCT_ID = 0x1D6B, 0x0104
NEUTRAL_MANUFACTURER, NEUTRAL_PRODUCT = "deckwire", "deckwire composite device"

MAX_POWER_MA = 500
HID_INTERVAL = 4  # bInterval at high and super speed: 2^(4-1) x 125 us = 1 ms
DUALSENSE_REPORT_LENGTH = 64
DUALSENSE_FEATURE_REPORTS = (0x05, 0x09, 0x20)  # calibration, pairing info, firmware info
# f_hid (Linux 6.12+): preload GET_REPORT answers. struct usb_hidg_report is report_id u8,
# userspace_req u8 (0 = answer every future request from this copy), length u16, data[64], pad[4].
GADGET_HID_WRITE_GET_REPORT = 0x40000000 | (72 << 16) | (ord("g") << 8) | 0x42


def preload_get_reports(fd: int, reports: dict):
    """Give f_hid the answers to GET_REPORT for these report IDs (data starts with the ID).
    Raises OSError (ENOTTY) on kernels before 6.12, which lack the ioctl."""
    import fcntl
    import struct
    for report_id, data in reports.items():
        fcntl.ioctl(fd, GADGET_HID_WRITE_GET_REPORT,
                    struct.pack("<BBH64s4x", report_id, 0, len(data), data))


class GadgetError(RuntimeError):
    pass


def parse_functions(value) -> tuple[str, ...]:
    """"ncm,dualsense" / a preset name / a list -> the functions in canonical order."""
    if isinstance(value, str):
        names = FUNCTION_PRESETS.get(value) or [n.strip() for n in value.split(",") if n.strip()]
    else:
        names = list(value)
    unknown = [n for n in names if n not in FUNCTIONS]
    if unknown:
        raise GadgetError(f"unknown USB function(s): {', '.join(unknown)} "
                          f"(choose from {', '.join(FUNCTIONS)})")
    if not names:
        raise GadgetError("no USB functions selected")
    return tuple(n for n in FUNCTIONS if n in names)


def derive_mac(serial: str, role: str) -> str:
    """A stable, locally administered unicast MAC address for `role` ("host" or "dev")."""
    digest = hashlib.sha256(f"deckwire:ncm:{role}:{serial}".encode()).digest()
    mac = bytearray(digest[:6])
    mac[0] = (mac[0] | 0x02) & 0xFE  # locally administered, unicast
    return ":".join(f"{b:02x}" for b in mac)


def ncm_macs(serial: str) -> tuple[str, str]:
    """(host_addr, dev_addr): the Mac's end and the Deck's end of the NCM link."""
    host, dev = derive_mac(serial, "host"), derive_mac(serial, "dev")
    if host == dev:  # practically impossible, but the link would not work
        dev = dev[:-2] + f"{int(dev[-2:], 16) ^ 0x01:02x}"
    return host, dev


def deck_serial(sysfs: str = SYSFS, fallback: str = "") -> str:
    """The Deck's serial number (DMI, root only), or `fallback` if it can't be read."""
    for name in ("product_serial", "board_serial", "product_uuid"):
        try:
            with open(os.path.join(sysfs, "class/dmi/id", name)) as f:
                value = f.read().strip()
        except OSError:
            continue
        if value and value.lower() not in ("none", "to be filled by o.e.m.", "default string"):
            return value
    return fallback


@dataclass
class GadgetSpec:
    """Everything the gadget is built from. See build_spec()."""
    functions: tuple[str, ...]
    speed: str = DEFAULT_SPEED
    identity: str = DEFAULT_IDENTITY
    vendor_id: int = NEUTRAL_VENDOR_ID
    product_id: int = NEUTRAL_PRODUCT_ID
    manufacturer: str = NEUTRAL_MANUFACTURER
    product: str = NEUTRAL_PRODUCT
    serial: str = "DECKWIRE"
    dualsense_descriptor: bytes = b""
    mousekbd_descriptor: bytes = b""
    mousekbd_report_length: int = 0
    host_mac: str = ""
    dev_mac: str = ""
    # GET_REPORT answers preloaded into f_hid right after binding, per function: hosts ask
    # for them while enumerating (see WiredStack.preload_reports)
    get_reports: dict = None

    def __post_init__(self):
        if self.get_reports is None:
            self.get_reports = {}

    def summary(self) -> dict:
        return {"functions": list(self.functions), "speed": self.speed, "identity": self.identity,
                "vendor_id": f"{self.vendor_id:04x}", "product_id": f"{self.product_id:04x}",
                "host_mac": self.host_mac, "dev_mac": self.dev_mac}


def build_spec(functions, speed: str, identity: str, profile, serial: str,
               mac_seed: str, pairing_mac: bytes = bytes(6)) -> GadgetSpec:
    """The gadget for these options. `profile` is the DualSense profile (identity and HID
    descriptor), `serial` the USB serial number string, `mac_seed` what the NCM MACs come from,
    `pairing_mac` the address the DualSense's pairing-info feature report gives."""
    from . import mousekbd
    functions = parse_functions(functions)
    if speed not in SPEEDS:
        raise GadgetError(f"unknown USB speed {speed!r} (choose from {', '.join(SPEEDS)})")
    if identity not in IDENTITIES:
        raise GadgetError(f"unknown USB identity {identity!r} (choose from {', '.join(IDENTITIES)})")
    if "dualsense" in functions and not profile.usb_descriptor:
        raise GadgetError(f"{profile.id} has no USB descriptor")
    spec = GadgetSpec(functions=functions, speed=speed, identity=identity, serial=serial)
    if identity == "sony":
        spec.vendor_id, spec.product_id = profile.vendor_id, profile.product_id
        spec.manufacturer, spec.product = profile.provider, profile.bt_name
    spec.dualsense_descriptor = profile.usb_descriptor
    spec.mousekbd_descriptor = mousekbd.DESCRIPTOR
    spec.mousekbd_report_length = mousekbd.REPORT_LENGTH
    spec.host_mac, spec.dev_mac = ncm_macs(mac_seed)
    if "dualsense" in functions:
        # Calibration, pairing info and firmware version: Linux's hid-playstation (and so,
        # likely, other hosts' drivers) reads them while probing and rejects a DualSense
        # that doesn't answer. f_hid answers unloaded IDs with zeros after 2.5 s.
        reports = {rid: profile.feature_report(rid, pairing_mac) for rid in DUALSENSE_FEATURE_REPORTS}
        spec.get_reports["dualsense"] = {rid: r for rid, r in reports.items() if r}
    if "mousekbd" in functions:
        # A host may read the current input state with GET_REPORT: nothing pressed.
        spec.get_reports["mousekbd"] = {mousekbd.MOUSE_ID: mousekbd.mouse_report(0, 0, 0),
                                        mousekbd.KEYBOARD_ID: mousekbd.keyboard_report(0)}
    return spec


class Fs:
    """Filesystem access for the builder (the real one). Tests substitute a fake configfs."""

    def exists(self, path: str) -> bool:
        return os.path.lexists(path)

    def isdir(self, path: str) -> bool:
        return os.path.isdir(path) and not os.path.islink(path)

    def islink(self, path: str) -> bool:
        return os.path.islink(path)

    def listdir(self, path: str) -> list[str]:
        return sorted(os.listdir(path))

    def mkdir(self, path: str):
        os.mkdir(path)

    def rmdir(self, path: str):
        os.rmdir(path)

    def symlink(self, target: str, link: str):
        os.symlink(target, link)

    def unlink(self, path: str):
        os.unlink(path)

    def read(self, path: str) -> str:
        with open(path) as f:
            return f.read().strip()

    def write(self, path: str, value):
        """One write() of the whole value, as configfs attributes need."""
        data = value if isinstance(value, bytes) else str(value).encode()
        fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


def _run(*args: str):
    subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


# ---- the device controller (UDC) ---------------------------------------------

def udc_names(sysfs: str = SYSFS) -> list[str]:
    try:
        return sorted(os.listdir(os.path.join(sysfs, "class/udc")))
    except OSError:
        return []


def udc_name(sysfs: str = SYSFS) -> str | None:
    """The USB device controller, present only while the port is in DRD mode."""
    return next(iter(udc_names(sysfs)), None)


def udc_attr(udc: str | None, name: str, sysfs: str = SYSFS) -> str | None:
    """state ("configured", "not attached", ...), current_speed, maximum_speed, ..."""
    if not udc:
        return None
    try:
        with open(os.path.join(sysfs, "class/udc", udc, name)) as f:
            return f.read().strip()
    except OSError:
        return None


# Link speeds slowest first, as the kernel names them (current_speed, maximum_speed, max_speed).
SPEED_ORDER = ("low-speed", "full-speed", "high-speed", "super-speed", "super-speed-plus")
SLOW_NAMES = {"low-speed": "USB 1 (1.5 Mbit/s)", "full-speed": "USB 1 (12 Mbit/s)",
              "high-speed": "USB 2 (480 Mbit/s)"}


def slow_link_warning(current: str | None, asked: str | None, controller: str | None) -> str | None:
    """A warning when the link came up at USB 2 or slower although both the gadget and the
    controller could go faster: almost always a USB 2 only cable."""
    rank = {name: i for i, name in enumerate(SPEED_ORDER)}
    usb3 = rank["super-speed"]
    if (current not in rank or rank[current] >= usb3 or rank.get(asked, -1) < usb3
            or rank.get(controller, -1) < usb3):
        return None
    return (f"The link is {SLOW_NAMES[current]}; the cable is probably USB 2 only. "
            "A USB 3 cable gives 5 or 10 Gbit/s.")


def soft_connect(udc: str, connect: bool, sysfs: str = SYSFS):
    """Switch the port's pull-up on or off: off and on again looks like a replug to the host.
    The gadget stays bound, so /dev/hidgN and the network interface are kept. Raises OSError."""
    write_sysfs(os.path.join(sysfs, "class/udc", udc, "soft_connect"),
                "connect" if connect else "disconnect")


def write_sysfs(path: str, value: str):
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC)  # no O_CREAT: a missing attribute is an error
    try:
        os.write(fd, value.encode())
    finally:
        os.close(fd)


class Gadget:
    def __init__(self, name: str = GADGET_NAME, configfs: str = CONFIGFS, sysfs: str = SYSFS,
                 devfs: str = DEVFS, fs: Fs | None = None, run=_run):
        self.name = name
        self.configfs, self.sysfs, self.devfs = configfs, sysfs, devfs
        self.gadgets = os.path.join(configfs, "usb_gadget")
        self.root = os.path.join(self.gadgets, name)
        self.fs = fs or Fs()
        self.run = run

    def _p(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)

    def exists(self) -> bool:
        return self.fs.exists(self.root)

    # ---- build ---------------------------------------------------------------

    def ensure_configfs(self):
        if not self.fs.exists(self.gadgets):
            self.run("modprobe", "libcomposite")
        if not self.fs.exists(self.gadgets):
            self.run("mount", "-t", "configfs", "none", self.configfs)
        if not self.fs.exists(self.gadgets):
            raise GadgetError(f"{self.gadgets} is missing (no libcomposite/configfs)")

    def build(self, spec: GadgetSpec):
        """Create the gadget (not yet bound to the UDC). Removes an old one of ours first."""
        self.teardown()
        self.ensure_configfs()
        fs, p = self.fs, self._p
        fs.mkdir(self.root)
        fs.write(p("idVendor"), f"0x{spec.vendor_id:04x}")
        fs.write(p("idProduct"), f"0x{spec.product_id:04x}")
        fs.write(p("bcdDevice"), "0x0100")
        fs.write(p("bcdUSB"), f"0x{SPEEDS[spec.speed]:04x}")
        if "ncm" in spec.functions:
            # NCM comes with an interface association descriptor; announce it in the device
            # descriptor (Miscellaneous / Common Class / IAD) as the IAD ECN asks.
            fs.write(p("bDeviceClass"), "0xef")
            fs.write(p("bDeviceSubClass"), "0x02")
            fs.write(p("bDeviceProtocol"), "0x01")
        fs.write(p("max_speed"), spec.speed)
        fs.mkdir(p("strings", LANG))
        fs.write(p("strings", LANG, "manufacturer"), spec.manufacturer)
        fs.write(p("strings", LANG, "product"), spec.product)
        # windows won't start a device whose serial number string is empty
        fs.write(p("strings", LANG, "serialnumber"), spec.serial)
        config = p("configs", CONFIG)
        fs.mkdir(config)
        fs.write(os.path.join(config, "MaxPower"), MAX_POWER_MA)
        fs.mkdir(os.path.join(config, "strings", LANG))
        fs.write(os.path.join(config, "strings", LANG, "configuration"),
                 "+".join(spec.functions))
        for name in LINK_ORDER:
            if name not in spec.functions:
                continue
            fdir = p("functions", FUNCTION_DIRS[name])
            fs.mkdir(fdir)
            if name == "ncm":
                fs.write(os.path.join(fdir, "dev_addr"), spec.dev_mac)
                fs.write(os.path.join(fdir, "host_addr"), spec.host_mac)
            elif name == "dualsense":
                self._hid(fdir, DUALSENSE_REPORT_LENGTH, spec.dualsense_descriptor)
            else:
                self._hid(fdir, spec.mousekbd_report_length, spec.mousekbd_descriptor)
                # Keyboard LED reports then arrive as SET_REPORT on endpoint 0 (read from
                # /dev/hidgN like OUT reports), which saves an endpoint. Older kernels
                # lack the attribute and give the interface an OUT endpoint instead.
                self._optional(os.path.join(fdir, "no_out_endpoint"), 1)
            fs.symlink(fdir, os.path.join(config, FUNCTION_DIRS[name]))
        log.info("USB gadget %s built: %s at %s as %04x:%04x", self.name, "+".join(spec.functions),
                 spec.speed, spec.vendor_id, spec.product_id)

    def _hid(self, fdir: str, report_length: int, descriptor: bytes):
        fs = self.fs
        fs.write(os.path.join(fdir, "protocol"), 0)
        fs.write(os.path.join(fdir, "subclass"), 0)
        fs.write(os.path.join(fdir, "report_length"), report_length)
        fs.write(os.path.join(fdir, "interval"), HID_INTERVAL)
        fs.write(os.path.join(fdir, "report_desc"), descriptor)

    def _optional(self, path: str, value):
        if self.fs.exists(path):
            self.fs.write(path, value)
        else:
            log.info("%s not supported by this kernel", os.path.basename(path))

    # ---- bind ----------------------------------------------------------------

    def bound_udc(self) -> str:
        try:
            return self.fs.read(self._p("UDC"))
        except OSError:
            return ""

    def udc_owner(self, udc: str) -> str | None:
        """The gadget (any name) bound to `udc`, if any."""
        try:
            names = self.fs.listdir(self.gadgets)
        except OSError:
            return None
        for name in names:
            try:
                if self.fs.read(os.path.join(self.gadgets, name, "UDC")) == udc:
                    return name
            except OSError:
                continue
        return None

    def bind(self, udc: str):
        owner = self.udc_owner(udc)
        if owner and owner != self.name:
            hint = " (is Deck as Controller running?)" if owner == "deck_as_controller" else ""
            raise GadgetError(f"the USB port is in use by the gadget {owner!r}{hint}")
        self.fs.write(self._p("UDC"), udc)
        log.info("USB gadget bound to %s", udc)

    def unbind(self):
        if self.bound_udc():
            self.fs.write(self._p("UDC"), "\n")

    # ---- teardown ------------------------------------------------------------

    def teardown(self) -> bool:
        """Remove the gadget, whatever it contains: unbind, unlink every function from every
        configuration, remove configurations, functions and strings, then the gadget."""
        fs, p = self.fs, self._p
        if not fs.exists(self.root):
            return False
        try:
            self.unbind()
        except OSError:
            log.warning("unbinding the USB gadget failed", exc_info=True)
        for cfg in self._children(p("configs")):
            cdir = p("configs", cfg)
            for entry in fs.listdir(cdir):
                if fs.islink(os.path.join(cdir, entry)):
                    fs.unlink(os.path.join(cdir, entry))
            for lang in self._children(os.path.join(cdir, "strings")):
                fs.rmdir(os.path.join(cdir, "strings", lang))
            fs.rmdir(cdir)
        for fn in self._children(p("functions")):
            fs.rmdir(p("functions", fn))
        for lang in self._children(p("strings")):
            fs.rmdir(p("strings", lang))
        if fs.exists(p("os_desc")):
            for entry in fs.listdir(p("os_desc")):
                if fs.islink(p("os_desc", entry)):
                    fs.unlink(p("os_desc", entry))
        fs.rmdir(self.root)
        log.info("USB gadget %s removed", self.name)
        return True

    def _children(self, path: str) -> list[str]:
        """Subdirectories of a configfs group (not attributes, not links)."""
        if not self.fs.exists(path):
            return []
        return [n for n in self.fs.listdir(path) if self.fs.isdir(os.path.join(path, n))]

    # ---- what's there ----------------------------------------------------------

    def linked_functions(self) -> list[str]:
        """The deckwire functions linked into the configuration."""
        cdir = self._p("configs", CONFIG)
        if not self.fs.exists(cdir):
            return []
        return [name for name in FUNCTIONS
                if self.fs.islink(os.path.join(cdir, FUNCTION_DIRS[name]))]

    def hidg_path(self, function: str) -> str:
        """/dev/hidgN of a HID function, from its `dev` attribute (major:minor)."""
        dev = self.fs.read(self._p("functions", FUNCTION_DIRS[function], "dev"))
        major, minor = dev.split(":")
        try:
            with open(os.path.join(self.sysfs, "dev/char", f"{int(major)}:{int(minor)}", "uevent")) as f:
                for line in f:
                    if line.startswith("DEVNAME="):
                        return os.path.join(self.devfs, line.strip().split("=", 1)[1])
        except OSError:
            pass
        return os.path.join(self.devfs, f"hidg{int(minor)}")

    def ncm_ifname(self) -> str | None:
        """The NCM network interface (e.g. usb0), once the gadget is bound."""
        try:
            name = self.fs.read(self._p("functions", FUNCTION_DIRS["ncm"], "ifname"))
        except OSError:
            return None
        # before binding the kernel reports a pattern ("usb%d") or "(unnamed net_device)"
        if not name or "%" in name or name.startswith("("):
            return None
        return name

    def wait_for(self, check, timeout: float = 5.0, step: float = 0.1):
        """Poll `check()` until it returns something truthy, or None after `timeout`."""
        deadline = time.monotonic() + timeout
        while True:
            value = check()
            if value or time.monotonic() >= deadline:
                return value or None
            time.sleep(step)
