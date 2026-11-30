"""Helpers for the real-kernel integration tests (see conftest.py for when they run).

Both ends of the cable live in one Linux kernel: dummy_hcd gives a device controller
(dummy_udc.0, where deckwire's gadget binds, exactly as on the Deck's dwc3) and a host
controller whose bus enumerates whatever is bound there, with the kernel's own host drivers
(usbhid, hid-playstation, cdc_ncm). The "host side" below is that USB host stack, standing in
for the Mac; it is Linux, not macOS.
"""
import contextlib
import fcntl
import glob
import json
import os
import select
import signal
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.abspath(os.path.join(HERE, "..", ".."))
CLI = os.path.join(PLUGIN, "bin", "deckwire-gadget")
PHASE0 = os.path.abspath(os.path.join(PLUGIN, "..", "phase0", "test3-gadget"))
CONFIGFS = "/sys/kernel/config/usb_gadget"
UDC = "dummy_udc.0"        # deckwire's gadget (the plugin takes the first UDC, sorted)
DECK_UDC = "dummy_udc.1"   # the stand-in Steam Deck controller (fakedeck.py)
RUN_DIR = "/run/deckwire"
NM_CONF = "/run/NetworkManager/conf.d/90-deckwire-usb.conf"
ARTIFACTS = os.environ.get("DECKWIRE_IT_ARTIFACTS", "/tmp/deckwire-it-artifacts")


def wait_for(check, timeout: float = 10.0, step: float = 0.05):
    """Poll check() until it returns something truthy; that value, or None after timeout."""
    deadline = time.monotonic() + timeout
    while True:
        value = check()
        if value or time.monotonic() >= deadline:
            return value or None
        time.sleep(step)


def sh(*args, check=True, timeout=60, **kw) -> subprocess.CompletedProcess:
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       timeout=timeout, **kw)
    if check and p.returncode:
        raise AssertionError(f"`{' '.join(args)}` exited {p.returncode}:\n{p.stdout}")
    return p


def read(path: str, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def write(path: str, value: str):
    with open(path, "w") as f:
        f.write(value)


def save(name: str, text: str):
    """Keep evidence for the run's artifacts (lsusb output, dmesg, ...)."""
    os.makedirs(ARTIFACTS, exist_ok=True)
    with open(os.path.join(ARTIFACTS, name), "w") as f:
        f.write(text)


def kmsg_mark(text: str) -> str:
    """Put a marker into the kernel log; dmesg_since() returns what came after it."""
    mark = f"deckwire-it: {text} {time.monotonic_ns()}"
    with open("/dev/kmsg", "w") as f:
        f.write(mark + "\n")
    return mark


def dmesg_since(mark: str) -> str:
    out = sh("dmesg", check=False).stdout
    i = out.rfind(mark)
    return out[i + len(mark):] if i >= 0 else out


# ---- the plugin's CLI ----------------------------------------------------------------------

def cli(*args, timeout=60, check=False) -> subprocess.CompletedProcess:
    return sh(sys.executable, CLI, *args, timeout=timeout, check=check)


def status() -> dict:
    return json.loads(cli("status", "--json", check=True).stdout)


class Up:
    """`deckwire-gadget up ...` running in the background, as the owner would in Konsole.
    Its stdout carries one JSON status line at start and one per change."""

    def __init__(self, *args, driver=None, env=None):
        cmd = [sys.executable, driver or CLI, "up", *args]
        self.log_path = os.path.join(ARTIFACTS, f"up-{time.monotonic_ns()}.log")
        os.makedirs(ARTIFACTS, exist_ok=True)
        self.err = open(self.log_path, "w+")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=self.err, text=True,
                                     env={**os.environ, **(env or {})})
        os.set_blocking(self.proc.stdout.fileno(), False)
        self.lines: list[dict] = []
        self._buf = ""

    def poll_lines(self) -> list[dict]:
        try:
            chunk = self.proc.stdout.read() or ""
        except (OSError, ValueError, TypeError):
            chunk = ""
        self._buf += chunk
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            try:
                self.lines.append(json.loads(line))
            except ValueError:
                pass
        return self.lines

    def wait_started(self, timeout=30) -> dict:
        """The first status line (the gadget is bound and the network is up)."""
        ok = wait_for(lambda: self.poll_lines() or self.proc.poll() is not None, timeout)
        assert ok, f"`up` printed nothing in {timeout} s:\n{self.stderr()}"
        assert self.lines, f"`up` exited {self.proc.returncode}:\n{self.stderr()}"
        return self.lines[0]

    def stderr(self) -> str:
        self.err.flush()
        self.err.seek(0)
        return self.err.read()

    def stop(self, sig=signal.SIGTERM, timeout=20) -> int:
        if self.proc.poll() is None:
            self.proc.send_signal(sig)
        try:
            return self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise AssertionError(f"`up` didn't stop on {sig!r}:\n{self.stderr()}")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.proc.poll() is None:
            self.stop()
        self.poll_lines()
        self.err.close()


def assert_clean():
    """Nothing of deckwire's is left: configfs, address, NetworkManager file, owner, state."""
    leftovers = []
    if os.path.exists(os.path.join(CONFIGFS, "deckwire")):
        leftovers.append("configfs gadget")
    if os.path.exists(NM_CONF):
        leftovers.append(NM_CONF)
    for name in ("owner.json", "link.json", "firewall.json"):
        if os.path.exists(os.path.join(RUN_DIR, name)):
            leftovers.append(os.path.join(RUN_DIR, name))
    addrs = sh("ip", "-br", "addr", check=False).stdout
    if "10.77.90.1" in addrs:
        leftovers.append("10.77.90.1 still assigned")
    if glob.glob("/dev/hidg*") and not os.path.exists(os.path.join(CONFIGFS, "deckwire_it_deck")):
        leftovers.append("hidg nodes: " + " ".join(glob.glob("/dev/hidg*")))
    assert not leftovers, f"left behind: {leftovers}"


def firewall_zone(ifname: str) -> str | None:
    """The firewalld zone `ifname` is bound to (runtime), None if none."""
    out = sh("firewall-cmd", f"--get-zone-of-interface={ifname}", check=False).stdout.strip()
    return None if out == "no zone" else out


# ---- the host side: what the USB host stack enumerated ---------------------------------

def host_device(vid: int, pid: int, timeout: float = 15.0, bus_udc: str = UDC) -> str | None:
    """sysfs path of the enumerated device (e.g. /sys/bus/usb/devices/2-1) on the dummy host
    bus that belongs to `bus_udc`."""
    index = bus_udc.rsplit(".", 1)[1]

    def find():
        for dev in glob.glob("/sys/bus/usb/devices/*-*"):
            if ":" in os.path.basename(dev):
                continue
            if (read(os.path.join(dev, "idVendor")) == f"{vid:04x}"
                    and read(os.path.join(dev, "idProduct")) == f"{pid:04x}"
                    and f"dummy_hcd.{index}" in os.path.realpath(dev)):
                return dev
        return None
    return wait_for(find, timeout)


def host_gone(dev: str, timeout: float = 15.0) -> bool:
    return bool(wait_for(lambda: not os.path.exists(dev), timeout))


def parse_descriptors(dev: str) -> dict:
    """The device's raw descriptors as the host read them (sysfs `descriptors`: the device
    descriptor followed by every configuration's full descriptor set)."""
    with open(os.path.join(dev, "descriptors"), "rb") as f:
        raw = f.read()
    d = raw[:18]
    out = {"bcdUSB": struct.unpack_from("<H", d, 2)[0], "class": d[4], "subclass": d[5],
           "protocol": d[6], "maxpacket0": d[7], "idVendor": struct.unpack_from("<H", d, 8)[0],
           "idProduct": struct.unpack_from("<H", d, 10)[0], "configs": []}
    i = 18
    cur_if = None
    while i < len(raw):
        length, kind = raw[i], raw[i + 1]
        body = raw[i:i + length]
        if length == 0:
            break
        if kind == 2:  # configuration
            cfg = {"num_interfaces": body[4], "value": body[5], "attributes": body[7],
                   "max_power": body[8], "interfaces": [], "iads": []}
            out["configs"].append(cfg)
        elif kind == 11:  # interface association
            out["configs"][-1]["iads"].append({"first": body[2], "count": body[3],
                                               "class": body[4], "subclass": body[5],
                                               "protocol": body[6]})
        elif kind == 4:  # interface
            cur_if = {"number": body[2], "alt": body[3], "num_endpoints": body[4],
                      "class": body[5], "subclass": body[6], "protocol": body[7],
                      "endpoints": [], "extra": []}
            out["configs"][-1]["interfaces"].append(cur_if)
        elif kind == 5:  # endpoint
            cur_if["endpoints"].append({"address": body[2], "attributes": body[3],
                                        "max_packet": struct.unpack_from("<H", body, 4)[0],
                                        "interval": body[6]})
        elif cur_if is not None:
            cur_if["extra"].append((kind, bytes(body)))
        i += length
    return out


def interfaces(desc: dict, alt: int | None = 0) -> list[dict]:
    """Interfaces of the first configuration (alternate setting `alt`, or all if None)."""
    return [i for i in desc["configs"][0]["interfaces"] if alt is None or i["alt"] == alt]


def usb_strings(dev: str) -> dict:
    return {k: read(os.path.join(dev, k)) for k in ("manufacturer", "product", "serial", "speed",
                                                     "version", "bMaxPower")}


def interface_driver(dev: str, number: int) -> str | None:
    link = os.path.join(f"{dev}:1.{number}", "driver")
    return os.path.basename(os.path.realpath(link)) if os.path.exists(link) else None


def host_netdev(dev: str, timeout: float = 15.0) -> str | None:
    """The host-side (cdc_ncm) network interface of the enumerated device."""
    def find():
        for path in glob.glob(f"{dev}:1.*/net/*"):
            return os.path.basename(path)
        return None
    if not wait_for(find, timeout):
        return None
    sh("udevadm", "settle", "-t", "10", check=False)  # udev renames it (usb1 -> enu1i1)
    return find()


def unplug(dev: str):
    """The host lets go of the device (it deconfigures it: SET_CONFIGURATION 0, all its
    drivers unbind), as when the Mac sleeps or the cable is pulled, as far as the gadget's
    functions can tell. A real cable pull can't be simulated here: dummy_hcd's soft_connect
    leaves the host unable to enumerate the device again (Linux 7.2)."""
    write(os.path.join(dev, "authorized"), "0")


def replug(dev: str):
    """The host takes the device again: configuration, drivers, a new network interface."""
    write(os.path.join(dev, "authorized"), "1")


# ---- evdev, the host's input devices ------------------------------------------------------

EV_SYN, EV_KEY, EV_REL, EV_ABS, EV_LED = 0x00, 0x01, 0x02, 0x03, 0x11
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08
REL_WHEEL_HI_RES, REL_HWHEEL_HI_RES = 0x0B, 0x0C
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE, BTN_EXTRA = 0x110, 0x111, 0x112, 0x113, 0x114
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x133, 0x134
KEY_A, KEY_LEFTSHIFT, KEY_LEFTCTRL, KEY_RIGHTALT = 30, 42, 29, 100
LED_NUML, LED_CAPSL, LED_SCROLLL = 0, 1, 2
ABS_X, ABS_Y = 0x00, 0x01
EVENT = struct.Struct("llHHi")


def input_devices(dev: str) -> list[dict]:
    """Input devices created for the USB device: name, event node, capabilities (sysfs)."""
    out = []
    # {dev}:1.N/0003:VVVV:PPPP.NNNN/input/inputK (no recursive glob: sysfs links loop)
    for inp in sorted(glob.glob(f"{dev}:1.*/0003:*/input/input*")):
        caps = {}
        for k in ("ev", "key", "rel", "abs", "led"):
            words = (read(os.path.join(inp, "capabilities", k), "0") or "0").split()
            value = 0
            for w in words:  # most significant word first
                value = (value << 64) | int(w, 16)
            caps[k] = value
        events = glob.glob(os.path.join(inp, "event*"))
        iface = os.path.realpath(inp).split("/")
        number = next((int(p.rsplit(".", 1)[1]) for p in iface if ":1." in p), None)
        out.append({"name": read(os.path.join(inp, "name")), "caps": caps, "interface": number,
                    "event": "/dev/input/" + os.path.basename(events[0]) if events else None})
    return out


def has(caps: dict, kind: str, code: int) -> bool:
    return bool(caps.get(kind, 0) >> code & 1)


class Evdev:
    """An open /dev/input/eventN (opening it makes usbhid poll the interface)."""

    EVIOCGRAB = 0x40044590

    def __init__(self, path: str):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def events(self, timeout: float = 1.0, until=None) -> list[tuple[int, int, int]]:
        """(type, code, value) read for up to `timeout` s, or until until(events) is true."""
        out = []
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or (until and until(out)):
                return out
            if not select.select([self.fd], [], [], min(left, 0.1))[0]:
                continue
            try:
                data = os.read(self.fd, EVENT.size * 64)
            except BlockingIOError:
                continue
            for i in range(0, len(data), EVENT.size):
                _, _, kind, code, value = EVENT.unpack_from(data, i)
                if kind != EV_SYN:
                    out.append((kind, code, value))

    def drain(self):
        self.events(0.2)

    def set_led(self, code: int, on: bool):
        os.write(self.fd, EVENT.pack(0, 0, EV_LED, code, 1 if on else 0)
                 + EVENT.pack(0, 0, EV_SYN, 0, 0))

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---- network namespaces (the "Mac" end of the link) --------------------------------------

@contextlib.contextmanager
def netns(name: str = "mac"):
    sh("ip", "netns", "add", name)
    try:
        sh("ip", "-n", name, "link", "set", "lo", "up")
        yield name
    finally:
        sh("ip", "netns", "pids", name, check=False)
        for pid in sh("ip", "netns", "pids", name, check=False).stdout.split():
            with contextlib.suppress(OSError):
                os.kill(int(pid), signal.SIGKILL)
        sh("ip", "netns", "del", name, check=False)


def ns(name: str, *args, **kw) -> subprocess.CompletedProcess:
    return sh("ip", "netns", "exec", name, *args, **kw)


def move_to_ns(ifname: str, name: str):
    sh("ip", "link", "set", ifname, "netns", name)
    sh("ip", "-n", name, "link", "set", ifname, "up")


def ns_addrs(name: str, ifname: str) -> str:
    return sh("ip", "-n", name, "-4", "-br", "addr", "show", "dev", ifname, check=False).stdout


# ---- f_hid from the plugin's side ----------------------------------------------------------

def hidg_for(function: str) -> str:
    """/dev/hidgN of a deckwire HID function, from configfs (as the plugin resolves it)."""
    sys.path.insert(0, os.path.join(PLUGIN, "py_modules"))
    from sdcd import gadget as g
    return g.Gadget().hidg_path(function)


def flags_nonblock(fd: int):
    fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) | os.O_NONBLOCK)
