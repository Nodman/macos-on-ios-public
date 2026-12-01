"""Test doubles: a configfs that behaves like the kernel's, and a raw Deck report builder."""
import errno
import fcntl
import os
import struct
import sys

from sdcd.deck import _H, _L, DeckInput
from sdcd.gadget import Fs

F_GETPATH = 50  # macOS fcntl


def _fd_path(fd: int) -> str:
    """The path an fd was opened with: /proc on Linux, F_GETPATH on macOS."""
    if sys.platform == "darwin":
        return fcntl.fcntl(fd, F_GETPATH, bytes(1024)).split(b"\0", 1)[0].decode()
    return os.readlink(f"/proc/self/fd/{fd}")

GADGET_ATTRS = ("UDC", "bcdDevice", "bcdUSB", "bDeviceClass", "bDeviceProtocol", "bDeviceSubClass",
                "bMaxPacketSize0", "idProduct", "idVendor", "max_speed")
GADGET_GROUPS = ("configs", "functions", "strings", "os_desc")
STRING_ATTRS = ("manufacturer", "product", "serialnumber")
CONFIG_ATTRS = ("MaxPower", "bmAttributes")
HID_ATTRS = ("protocol", "subclass", "report_length", "report_desc", "interval", "no_out_endpoint")
NCM_ATTRS = ("dev_addr", "host_addr", "qmult")
HIDG_MAJOR = 236


class FakeConfigfs(Fs):
    """A temp directory that follows configfs rules closely enough to catch ordering bugs:

    - mkdir creates the attributes and default groups the kernel would create
    - writing a file that isn't an attribute fails (configfs can't create files)
    - rmdir removes a directory with its attributes and default groups, but fails while it
      has user-made subdirectories or links, while a function is still linked from a
      configuration, or for a default group itself
    - binding (writing a name to UDC) names the NCM interface, as the kernel does
    - with `devfs`: binding creates /dev/hidgN for each HID function a moment later (udev),
      unbinding removes them, as f_hid creates its char device at bind and removes it at
      unbind (checked against Linux 7.2 with dummy_hcd, tests/integration). They are FIFOs,
      so they don't model f_hid's one-report-in-flight back-pressure (test_mousekbd.FHid does).
    Every change is recorded in `log` as (op, path relative to usb_gadget, value).
    GET_REPORT answers preloaded through preload() are recorded in `preloaded` by node.
    """

    def __init__(self, configfs: str, ifname: str = "usb0", hid_attrs=HID_ATTRS,
                 devfs: str | None = None, udev_delay: float = 0.05):
        self.configfs = configfs
        self.gadgets = os.path.join(configfs, "usb_gadget")
        os.makedirs(self.gadgets)
        self.log: list[tuple] = []
        self.defaults: set[str] = set()  # default groups (kernel-made directories)
        self.next_minor = 0
        self.ifname = ifname
        self.hid_attrs = hid_attrs
        self.on_write = None  # hook(rel, value) for tests that check timing
        self.devfs, self.udev_delay = devfs, udev_delay
        self.preloaded: dict[str, dict] = {}
        if devfs:
            os.makedirs(devfs, exist_ok=True)

    def preload(self, fd: int, reports: dict):
        """Stands in for the GADGET_HID_WRITE_GET_REPORT ioctl."""
        node = os.path.basename(_fd_path(fd))
        self.preloaded.setdefault(node, {}).update(reports)

    def _hidg_nodes(self, gadget: str) -> list[str]:
        nodes = []
        for fn in os.listdir(os.path.join(gadget, "functions")):
            if fn.startswith("hid."):
                with open(os.path.join(gadget, "functions", fn, "dev")) as f:
                    nodes.append(os.path.join(self.devfs, f"hidg{f.read().split(':')[1].strip()}"))
        return nodes

    def _udev_add(self, nodes: list[str]):
        for node in nodes:
            if not os.path.exists(node):
                os.mkfifo(node)

    def rel(self, path: str) -> str:
        return os.path.relpath(path, self.gadgets)

    def _attrs(self, path: str, names, values=None):
        for n in names:
            with open(os.path.join(path, n), "w") as f:
                f.write((values or {}).get(n, ""))

    def _group(self, path: str):
        os.mkdir(path)
        self.defaults.add(path)

    def mkdir(self, path: str):
        parts = self.rel(path).split(os.sep)
        if os.path.lexists(path):
            raise FileExistsError(errno.EEXIST, "exists", path)
        if len(parts) == 1:
            os.mkdir(path)
            self._attrs(path, GADGET_ATTRS)
            for g in GADGET_GROUPS:
                self._group(os.path.join(path, g))
        elif len(parts) == 3 and parts[1] == "strings":
            os.mkdir(path)
            self._attrs(path, STRING_ATTRS)
        elif len(parts) == 3 and parts[1] == "configs" and "." in parts[2]:
            os.mkdir(path)
            self._attrs(path, CONFIG_ATTRS)
            self._group(os.path.join(path, "strings"))
        elif len(parts) == 5 and parts[1] == "configs" and parts[3] == "strings":
            os.mkdir(path)
            self._attrs(path, ("configuration",))
        elif len(parts) == 3 and parts[1] == "functions" and parts[2].startswith("hid."):
            os.mkdir(path)
            self._attrs(path, self.hid_attrs)
            self._attrs(path, ("dev",), {"dev": f"{HIDG_MAJOR}:{self.next_minor}"})
            self.next_minor += 1
        elif len(parts) == 3 and parts[1] == "functions" and parts[2].startswith("ncm."):
            os.mkdir(path)
            self._attrs(path, NCM_ATTRS + ("ifname",), {"ifname": "(unnamed net_device)"})
            self._group(os.path.join(path, "os_desc"))
        else:
            raise PermissionError(errno.EPERM, "configfs: can't mkdir here", path)
        self.log.append(("mkdir", self.rel(path), None))

    def write(self, path: str, value):
        if not os.path.isfile(path):
            raise PermissionError(errno.EACCES, "not an attribute", path)
        data = value if isinstance(value, bytes) else str(value).encode()
        with open(path, "wb") as f:
            f.write(data)
        rel = self.rel(path)
        self.log.append(("write", rel, value))
        if self.on_write:
            self.on_write(rel, value)
        if rel.endswith(os.sep + "UDC") and self.devfs:
            import threading
            nodes = self._hidg_nodes(os.path.dirname(path))
            if data.strip():
                timer = threading.Timer(self.udev_delay, self._udev_add, (nodes,))
                timer.daemon = True
                timer.start()
            else:
                for node in nodes:
                    if os.path.exists(node):
                        os.remove(node)
        if rel.endswith(os.sep + "UDC"):
            gadget = os.path.dirname(path)
            for fn in os.listdir(os.path.join(gadget, "functions")):
                if fn.startswith("ncm."):
                    name = self.ifname if data.strip() else "(unnamed net_device)"
                    with open(os.path.join(gadget, "functions", fn, "ifname"), "w") as f:
                        f.write(name)

    def symlink(self, target: str, link: str):
        os.symlink(target, link)
        self.log.append(("symlink", self.rel(link), self.rel(target)))

    def unlink(self, path: str):
        if not os.path.islink(path):
            raise PermissionError(errno.EPERM, "configfs: only links can be removed", path)
        os.unlink(path)
        self.log.append(("unlink", self.rel(path), None))

    def _linked(self, function_dir: str) -> bool:
        for root, _dirs, files in os.walk(self.gadgets):
            for name in files + _dirs:
                p = os.path.join(root, name)
                if os.path.islink(p) and os.path.realpath(p) == os.path.realpath(function_dir):
                    return True
        return False

    def rmdir(self, path: str):
        if path in self.defaults:
            raise PermissionError(errno.EPERM, "default group", path)
        for name in os.listdir(path):
            p = os.path.join(path, name)
            if os.path.islink(p):
                raise OSError(errno.ENOTEMPTY, "has links", path)
            if os.path.isdir(p) and p not in self.defaults:
                raise OSError(errno.ENOTEMPTY, "has subdirectories", path)
            if os.path.isdir(p):
                for sub in os.listdir(p):
                    if os.path.islink(os.path.join(p, sub)) or os.path.isdir(os.path.join(p, sub)):
                        raise OSError(errno.ENOTEMPTY, "default group not empty", p)
        if os.sep + "functions" + os.sep in path and self._linked(path):
            raise OSError(errno.EBUSY, "function still linked", path)
        if os.path.isfile(os.path.join(path, "UDC")):
            with open(os.path.join(path, "UDC")) as f:
                if f.read().strip():
                    raise OSError(errno.EBUSY, "gadget still bound", path)
        for root, dirs, files in os.walk(path, topdown=False):
            for f in files:
                os.remove(os.path.join(root, f))
            for d in dirs:
                os.rmdir(os.path.join(root, d))
                self.defaults.discard(os.path.join(root, d))
        os.rmdir(path)
        self.log.append(("rmdir", self.rel(path), None))


class OtherOwner:
    """Another live process that owns the cable: it really holds the claim (the flock), as the
    plugin's daemon or a running `deckwire-gadget up` would. Use as a context manager; kill()
    ends it as abruptly as SIGKILL or the OOM killer would."""

    CODE = ("import signal, sys, time; sys.path.insert(0, sys.argv[1]); from sdcd import wired; "
            "sys.argv[5] == '1' and signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "wired.claim(sys.argv[2], sys.argv[3], sys.argv[4] == '1'); print('ready', flush=True); "
            "time.sleep(60)")

    def __init__(self, owner_file: str, who: str = "deckwire-gadget", controller: bool = False,
                 ignore_term: bool = False):
        import subprocess
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        self.proc = subprocess.Popen(
            [sys.executable, "-c", self.CODE, os.path.join(here, "..", "py_modules"), owner_file,
             who, "1" if controller else "0", "1" if ignore_term else "0"],
            stdout=subprocess.PIPE, text=True)
        if self.proc.stdout.readline().strip() != "ready":
            self.kill()
            raise RuntimeError("the other owner didn't start")
        self.pid = self.proc.pid

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.kill()


def make_sysfs(root: str, udc: str | None = "dwc3.1.auto", state: str = "not attached",
               speed: str = "UNKNOWN", maximum: str = "super-speed-plus") -> str:
    if udc:
        d = os.path.join(root, "class/udc", udc)
        os.makedirs(d)
        for name, value in (("state", state), ("current_speed", speed), ("maximum_speed", maximum)):
            with open(os.path.join(d, name), "w") as f:
                f.write(value + "\n")
    else:
        os.makedirs(os.path.join(root, "class/udc"))
    return root


def set_udc(sysfs: str, name: str, value: str, udc: str = "dwc3.1.auto"):
    with open(os.path.join(sysfs, "class/udc", udc, name), "w") as f:
        f.write(value + "\n")


def raw_report(**fields) -> bytes:
    """A 64-byte Deck 0x09 state report (the inverse of DeckInput.parse)."""
    d = DeckInput(**fields)
    data = bytearray(64)
    data[0], data[2] = 0x01, 0x09
    bl = sum(m for k, m in _L.items() if getattr(d, k))
    bh = sum(m for k, m in _H.items() if getattr(d, k))
    struct.pack_into("<II", data, 8, bl, bh)
    struct.pack_into("<4h", data, 16, d.lpad_x, d.lpad_y, d.rpad_x, d.rpad_y)
    struct.pack_into("<6h", data, 24, d.ax, d.ay, d.az, d.gx, d.gy, d.gz)
    struct.pack_into("<HH", data, 44, d.lt, d.rt)
    struct.pack_into("<4h", data, 48, d.lx, d.ly, d.rx, d.ry)
    struct.pack_into("<HH", data, 56, d.lpad_pressure, d.rpad_pressure)
    return bytes(data)
