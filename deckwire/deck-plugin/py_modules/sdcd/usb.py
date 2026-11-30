"""Wired mode: the Deck as a USB controller (USB gadget) instead of Bluetooth.

The Deck's USB-C port can only act as a USB device when the BIOS option "USB Dual
Role Device" is DRD. That option's form value (variable `Setup`) is write-protected,
but the firmware applies the copy in `AmdSetup` at boot, which is writable from the
OS. So the switch is: change one byte there, then restart. The byte's position is
specific to each BIOS version, so only known versions can be switched from here.
"""
import fcntl
import logging
import os
import select
import shutil
import struct
import threading
from pathlib import Path
from typing import Callable

from .profiles import Profile

log = logging.getLogger("sdcd.usb")

# ---- the DRD switch -------------------------------------------------------

AMDSETUP = Path("/sys/firmware/efi/efivars/AmdSetup-3a997502-647a-4c82-998e-52ef9486a247")
AMDSETUP_SIZE = 1474  # 4 attribute bytes + data
# "USB Dual Role Device" in AmdSetup's data, by BIOS version (0 = XHCI, 1 = DRD).
# Found by comparing the variable with the option set each way in the BIOS.
DRD_OFFSETS = {"F7G0114": 224}
BIOS_VERSION = Path("/sys/class/dmi/id/bios_version")
UDC = Path("/sys/class/udc")
BACKUP_NAME = "AmdSetup.original"
FALLBACK_BACKUP_DIR = "/var/lib/deckwire"  # not on a Deck (no /home/deck)

FS_IOC_GETFLAGS, FS_IOC_SETFLAGS, FS_IMMUTABLE_FL = 0x80086601, 0x40086602, 0x10


def bios_version() -> str:
    try:
        return BIOS_VERSION.read_text().strip()
    except OSError:
        return ""


def udc_name() -> str | None:
    """The USB device controller, present only while the port is in DRD mode."""
    try:
        return next(iter(sorted(os.listdir(UDC))), None)
    except OSError:
        return None


def _drd_byte() -> tuple[bytes, int] | None:
    """(AmdSetup contents, index of the DRD byte), if this BIOS is known and the variable looks right."""
    offset = DRD_OFFSETS.get(bios_version())
    if offset is None:
        return None
    try:
        data = AMDSETUP.read_bytes()
    except OSError:
        return None
    index = 4 + offset
    if len(data) != AMDSETUP_SIZE or data[index] not in (0, 1):
        return None
    return data, index


def drd_status() -> dict:
    """active: the port is in DRD mode now. configured: what the next boot uses (None if unknown)."""
    found = _drd_byte()
    return {"bios": bios_version(), "active": udc_name() is not None,
            "configured": bool(found[0][found[1]]) if found else None}


def default_backup_dir() -> str:
    """Where the AmdSetup backup goes when no dir is given: the plugin's Decky settings dir
    (what the plugin passes too, so both use one copy). /home survives reboots and updates."""
    user = os.environ.get("SUDO_USER")
    for home in (os.path.expanduser(f"~{user}") if user and user != "root" else None, "/home/deck"):
        if home and os.path.isdir(home):
            return os.path.join(home, "homebrew", "settings", "deckwire")
    return FALLBACK_BACKUP_DIR


def set_drd(enabled: bool, backup_dir: str) -> dict:
    """Set the DRD byte for the next boot. Keeps a copy of the original variable in backup_dir."""
    found = _drd_byte()
    if not found:
        raise RuntimeError(f"switching USB mode isn't supported on BIOS {bios_version() or 'unknown'}")
    data, index = found
    os.makedirs(backup_dir, exist_ok=True)
    backup = os.path.join(backup_dir, BACKUP_NAME)
    if not os.path.exists(backup):
        shutil.copyfile(AMDSETUP, backup)
    new = bytearray(data)
    new[index] = 1 if enabled else 0
    if new != data:
        # efivarfs marks variables immutable; lift that for the write, then put it back.
        fd = os.open(AMDSETUP, os.O_RDONLY)
        try:
            flags = struct.unpack("i", fcntl.ioctl(fd, FS_IOC_GETFLAGS, b"\0" * 8)[:4])[0]
            fcntl.ioctl(fd, FS_IOC_SETFLAGS, struct.pack("i4x", flags & ~FS_IMMUTABLE_FL))
            try:
                with open(AMDSETUP, "wb", buffering=0) as f:
                    f.write(bytes(new))  # one write: efivarfs takes attributes + data at once
            finally:
                fcntl.ioctl(fd, FS_IOC_SETFLAGS, struct.pack("i4x", flags))
        finally:
            os.close(fd)
        log.info("USB mode %s for the next boot", "on" if enabled else "off")
    status = drd_status()
    if status["configured"] != enabled:
        raise RuntimeError("the firmware didn't keep the change")
    return {**status, "backup": backup}


# ---- the DualSense function ------------------------------------------------
# The gadget itself is built by gadget.py (deckwire: a composite of network, DualSense and
# mouse/keyboard); this part talks to the DualSense function's /dev/hidgN.

REPORT_LENGTH = 64
# f_hid (Linux 6.12+): preload GET_REPORT answers. struct usb_hidg_report is report_id u8,
# userspace_req u8 (0 = answer every future request), length u16, data[64], pad[4].
GADGET_HID_WRITE_GET_REPORT = 0x40000000 | (72 << 16) | (ord("g") << 8) | 0x42
FEATURE_REPORTS = (0x05, 0x09, 0x20)


def usb_serial(mac: bytes) -> str:
    if any(mac):
        return mac.hex().upper()
    try:
        with open("/sys/class/dmi/id/product_uuid") as f:
            value = f.read().strip().replace("-", "").upper()
        if value:
            return value[:16]
    except OSError:
        pass
    return "DECKWIRE"


def host_connected() -> bool:
    """A host has enumerated and configured the gadget."""
    name = udc_name()
    try:
        return name is not None and (UDC / name / "state").read_text().strip() == "configured"
    except OSError:
        return False


def open_hidg(path: str, profile: Profile, mac: bytes) -> int:
    """Open the DualSense function's /dev/hidgN and preload its feature reports."""
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    try:
        for report_id in FEATURE_REPORTS:
            data = profile.feature_report(report_id, mac)
            if data:
                fcntl.ioctl(fd, GADGET_HID_WRITE_GET_REPORT,
                            struct.pack("<BBH64s4x", report_id, 0, len(data), data))
    except BaseException:
        os.close(fd)  # e.g. ENOTTY on a kernel without the ioctl: don't leak the fd
        raise
    return fd


class Link:
    """The USB host, with the same interface as hid.Link. run() blocks until it goes away.

    fd is the DualSense function's /dev/hidgN, or None when the gadget has no DualSense
    (then the session only lasts as long as the host stays connected)."""

    address = "usb"
    unplugged = False
    closed_by_host = False

    def __init__(self, fd: int | None, profile: Profile, get_report: Callable[[], bytes],
                 on_rumble: Callable[[int, int, float | None], None]):
        self.fd, self.profile = fd, profile
        self.get_report, self.on_rumble = get_report, on_rumble
        self.alive = threading.Event()
        self.alive.set()
        self.new_input = threading.Condition()
        self.sent = self.skipped = 0

    def notify_input(self):
        with self.new_input:
            self.new_input.notify()

    def close(self):
        self.alive.clear()
        self.notify_input()

    def send_extra(self, report: bytes):
        pass  # the USB types have no side reports

    def run(self):
        if self.fd is None:
            try:
                while self.alive.is_set() and host_connected():
                    with self.new_input:
                        self.new_input.wait(timeout=0.5)
            finally:
                self.close()
            return
        rx = threading.Thread(target=self._rx_loop, daemon=True, name="usb-rx")
        rx.start()
        try:
            self._send_loop()
        finally:
            self.close()
            rx.join(timeout=1)  # done with the fd before the daemon may close it

    def _send_loop(self):
        # USB has no queue to keep short: the host polls every 1 ms and f_hid holds one
        # report, so send each new Deck report (and the IMU at least every report_interval).
        while self.alive.is_set():
            with self.new_input:
                self.new_input.wait(timeout=self.profile.report_interval)
            if not self.alive.is_set():
                break
            _, writable, _ = select.select([], [self.fd], [], 0.5)
            if not writable:
                self.skipped += 1
                if not host_connected():
                    break
                continue
            try:
                os.write(self.fd, self.profile.usb_report(self.get_report()))
                self.sent += 1
            except BlockingIOError:
                self.skipped += 1
            except OSError as e:  # host gone (cable out, host asleep)
                log.info("USB host went away: %s", e)
                break

    def _rx_loop(self):
        while self.alive.is_set():
            readable, _, _ = select.select([self.fd], [], [], 0.2)
            if not readable:
                continue
            try:
                msg = os.read(self.fd, REPORT_LENGTH)
            except BlockingIOError:
                continue
            except OSError:
                break
            rumble = self.profile.parse_usb_rumble(msg)
            if rumble:
                self.on_rumble(*rumble)
