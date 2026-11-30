import json
import os
import subprocess
import threading

import pytest

from fakes import FakeConfigfs, OtherOwner, make_sysfs, set_udc
from sdcd import gadget as g
from sdcd import net, wired
from sdcd.profiles import get_profile

EDGE = get_profile("dualsense_edge")


class Runner:
    """Records commands; `fail` maps a command prefix to (code, output)."""

    def __init__(self, fail=None):
        self.calls: list[tuple] = []
        self.fail = fail or {}

    def __call__(self, *args):
        self.calls.append(args)
        for prefix, result in self.fail.items():
            if args[:len(prefix)] == prefix:
                return result
        return 0, ""


def test_usbnet_up_and_down(tmp_path):
    sysfs = tmp_path / "sys"
    os.makedirs(sysfs / "class/net/usb0")
    (sysfs / "class/net/usb0/carrier").write_text("0\n")
    run = Runner()
    n = net.UsbNet("0A:BB:CC:DD:EE:FF", run=run, sysfs=str(sysfs), nm_conf_dir=str(tmp_path / "nm"))
    n.prepare()
    conf = (tmp_path / "nm" / net.NM_CONF_NAME).read_text()
    assert "[keyfile]\nunmanaged-devices+=mac:0a:bb:cc:dd:ee:ff\n" in conf
    n.up("usb0")
    assert run.calls == [
        ("nmcli", "general", "reload", "conf"),
        ("nmcli", "device", "set", "usb0", "managed", "no"),
        ("ip", "addr", "flush", "dev", "usb0"),
        ("ip", "addr", "add", "10.77.90.1/30", "dev", "usb0"),
        ("ip", "link", "set", "usb0", "up"),
        ("firewall-cmd", "--state"),  # no firewalld here: nothing more
    ]
    assert n.carrier() is False
    (sysfs / "class/net/usb0/carrier").write_text("1\n")
    assert n.carrier() is True
    assert n.status()["mac_ip"] == "10.77.90.2"
    run.calls.clear()
    n.down()
    assert run.calls == [("ip", "addr", "flush", "dev", "usb0"), ("nmcli", "general", "reload", "conf")]
    assert not (tmp_path / "nm" / net.NM_CONF_NAME).exists()
    run.calls.clear()
    n.down()  # twice is fine
    assert run.calls == []


def test_usbnet_without_networkmanager_still_works(tmp_path):
    run = Runner(fail={("nmcli",): (127, "nmcli: not found")})
    n = net.UsbNet("0a:bb:cc:dd:ee:ff", run=run, sysfs=str(tmp_path), nm_conf_dir=str(tmp_path / "nm"))
    n.prepare()
    n.up("usb0")  # nmcli missing is not an error


def test_usbnet_ip_failure_raises(tmp_path):
    run = Runner(fail={("ip", "addr", "add"): (2, "RTNETLINK answers: File exists")})
    n = net.UsbNet("0a:bb:cc:dd:ee:ff", run=run, sysfs=str(tmp_path), nm_conf_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="File exists"):
        n.up("usb0")


def test_subnet_is_a_slash_30_with_both_ends():
    import ipaddress
    network = ipaddress.ip_network(f"{net.DECK_IP}/{net.PREFIX}", strict=False)
    assert network.is_private and network.num_addresses == 4
    assert list(network.hosts()) == [ipaddress.ip_address(net.DECK_IP), ipaddress.ip_address(net.MAC_IP)]


# ---- the wired stack ----------------------------------------------------------------------

class FakeDhcp:
    instances = []

    def __init__(self, ifname, server, on_change=None):
        self.ifname, self.server, self.on_change = ifname, server, on_change
        self.started = self.stopped = False
        FakeDhcp.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


@pytest.fixture
def stack_env(tmp_path):
    FakeDhcp.instances.clear()
    fs = FakeConfigfs(str(tmp_path / "config"), devfs=str(tmp_path / "dev"))
    sysfs = make_sysfs(str(tmp_path / "sys"))
    os.makedirs(os.path.join(sysfs, "class/net/usb0"))
    with open(os.path.join(sysfs, "class/net/usb0/carrier"), "w") as f:
        f.write("0\n")
    gadget = g.Gadget(configfs=fs.configfs, sysfs=sysfs, devfs=str(tmp_path / "dev"), fs=fs,
                      run=lambda *a: None)
    run = Runner()
    nm_dir = str(tmp_path / "nm")

    def make(functions="ncm,dualsense,mousekbd", use_net=True, commands=None):
        spec = g.build_spec(functions, "super-speed-plus", "sony", EDGE, "SERIAL", "FVAA1")
        usbnet = net.UsbNet(spec.dev_mac, run=commands or run, sysfs=sysfs, nm_conf_dir=nm_dir)
        changes = []
        stack = wired.WiredStack(spec, net=use_net, gadget=gadget, usbnet=usbnet,
                                 state_file=str(tmp_path / "run/link.json"), sysfs=sysfs,
                                 on_change=lambda: changes.append(1), dhcp_service=FakeDhcp,
                                 preload=fs.preload)
        return stack, changes
    return fs, sysfs, run, nm_dir, make, tmp_path


def test_stack_start_order_and_status(stack_env):
    fs, sysfs, run, nm_dir, make, tmp_path = stack_env
    seen = {}
    # NetworkManager must be told before the interface exists, i.e. before binding
    fs.on_write = lambda rel, value: seen.setdefault(
        rel, os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME)))
    stack, changes = make()
    stack.start()
    assert seen["deckwire/UDC"] is True
    assert stack.udc == "dwc3.1.auto"
    assert ("ip", "addr", "add", "10.77.90.1/30", "dev", "usb0") in run.calls
    dhcp_svc = FakeDhcp.instances[-1]
    assert dhcp_svc.started and dhcp_svc.ifname == "usb0"
    assert dhcp_svc.server.client_ip == "10.77.90.2"
    status = stack.status()
    assert status["udc_state"] == "not attached" and status["speed"] == "UNKNOWN"
    assert status["udc_max_speed"] == "super-speed-plus"
    assert status["gadget"]["functions"] == ["ncm", "dualsense", "mousekbd"]
    assert status["net"]["ifname"] == "usb0" and status["net"]["up"] is False
    assert status["net"]["deck_ip"] == "10.77.90.1" and status["net"]["leased"] is False
    with open(tmp_path / "run/link.json") as f:
        saved = json.load(f)
    assert saved["pid"] == os.getpid() and saved["net"]["mac_ip"] == "10.77.90.2"
    assert changes


def test_stack_preloads_get_report_answers_right_after_binding(stack_env):
    """Hosts read the DualSense's feature reports while enumerating; f_hid answers zeros after
    2.5 s unless they were loaded (Linux's hid-playstation then rejects the controller: seen
    with dummy_hcd). Loaded by the stack itself, so `deckwire-gadget up` does it too."""
    fs, _, _, _, make, _ = stack_env
    order = []
    stack, _ = make()
    real_preload = stack.preload
    stack.preload = lambda fd, reports: (order.append(("preload", len(fs.log))),
                                         real_preload(fd, reports))
    stack.start()
    ds = os.path.basename(stack.gadget.hidg_path("dualsense"))
    mk = os.path.basename(stack.gadget.hidg_path("mousekbd"))
    assert fs.preloaded[ds] == {rid: EDGE.feature_report(rid, bytes(6)) for rid in (0x05, 0x09, 0x20)}
    assert fs.preloaded[mk] == {0x10: bytes([0x10]) + bytes(9), 0x11: bytes([0x11]) + bytes(8)}
    bind = next(i for i, e in enumerate(fs.log) if e[:2] == ("write", "deckwire/UDC"))
    assert order and all(at > bind for _, at in order)


def test_stack_refuses_a_kernel_without_get_report_preloading(stack_env):
    fs, _, _, nm_dir, make, _ = stack_env
    stack, _ = make()

    def enotty(fd, reports):
        raise OSError(25, "Inappropriate ioctl for device")
    stack.preload = enotty
    with pytest.raises(RuntimeError, match="Linux 6.12"):
        stack.start()
    assert os.listdir(fs.gadgets) == []
    assert not os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))


def test_state_file_not_rewritten_after_stop(stack_env):
    """Review: write_state() from another thread (USB loop, DHCP server) must not recreate
    link.json after stop() removed it."""
    fs, _, _, _, make, tmp_path = stack_env
    stack, _ = make()
    stack.start()
    stack.stop()
    stack.write_state()
    assert not os.path.exists(tmp_path / "run/link.json")


def test_stack_link_up_down_resets_lease(stack_env):
    _, sysfs, _, _, make, _ = stack_env
    stack, changes = make()
    stack.start()
    leases = FakeDhcp.instances[-1].server
    leases.owner, leases.bound, leases.expires = b"\x0a" * 6, True, 1e12
    changes.clear()
    stack.poll()
    assert changes == []  # nothing changed
    with open(os.path.join(sysfs, "class/net/usb0/carrier"), "w") as f:
        f.write("1\n")
    set_udc(sysfs, "state", "configured")
    set_udc(sysfs, "current_speed", "high-speed")
    stack.poll()
    assert changes == [1]
    # kept on link up: a fast client may already hold it (INIT-REBOOT before this poll)
    assert leases.owner == b"\x0a" * 6
    status = stack.status()
    assert status["net"]["up"] is True and status["speed"] == "high-speed"
    assert stack.host_connected()
    with open(os.path.join(sysfs, "class/net/usb0/carrier"), "w") as f:
        f.write("0\n")
    stack.poll()
    assert changes == [1, 1]
    assert leases.owner is None  # link down: the next connection starts over
    assert stack.status()["net"]["up"] is False


def test_stack_stop_cleans_everything(stack_env):
    fs, _, run, nm_dir, make, tmp_path = stack_env
    stack, _ = make()
    stack.start()
    run.calls.clear()
    stack.stop()
    assert FakeDhcp.instances[-1].stopped
    assert ("ip", "addr", "flush", "dev", "usb0") in run.calls
    assert not os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))
    assert os.listdir(fs.gadgets) == []
    assert not os.path.exists(tmp_path / "run/link.json")
    stack.stop()  # idempotent


def test_stack_without_net(stack_env):
    fs, _, run, nm_dir, make, _ = stack_env
    stack, _ = make(use_net=False)
    stack.start()
    assert run.calls == [] and FakeDhcp.instances == []
    assert not os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))
    assert stack.status()["net"] is None
    assert "ncm" in stack.gadget.linked_functions()  # the function is there, just unconfigured


def test_stack_gadget_only_controller(stack_env):
    _, _, run, _, make, _ = stack_env
    stack, _ = make("dualsense")
    stack.start()
    assert run.calls == [] and stack.status()["net"] is None
    assert stack.gadget.linked_functions() == ["dualsense"]


def test_stack_needs_usb_mode(tmp_path):
    fs = FakeConfigfs(str(tmp_path / "config"))
    sysfs = make_sysfs(str(tmp_path / "sys"), udc=None)
    spec = g.build_spec("ncm", "high-speed", "neutral", EDGE, "S", "S")
    stack = wired.WiredStack(spec, gadget=g.Gadget(configfs=fs.configfs, sysfs=sysfs, fs=fs),
                             usbnet=net.UsbNet(spec.dev_mac, run=Runner(), sysfs=sysfs,
                                               nm_conf_dir=str(tmp_path)),
                             state_file=None, sysfs=sysfs, dhcp_service=FakeDhcp)
    with pytest.raises(RuntimeError, match="USB mode is off"):
        stack.start()
    assert fs.log == []  # nothing built


def test_stack_port_taken_cleans_up(stack_env):
    fs, _, _, nm_dir, make, _ = stack_env
    other = os.path.join(fs.gadgets, "deck_as_controller")
    fs.mkdir(other)
    fs.write(os.path.join(other, "UDC"), "dwc3.1.auto")
    stack, _ = make()
    with pytest.raises(g.GadgetError, match="deck_as_controller"):
        stack.start()
    assert os.listdir(fs.gadgets) == ["deck_as_controller"]  # ours removed, theirs untouched
    assert not os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))


def test_stack_interface_never_appears(stack_env, monkeypatch):
    fs, _, _, _, make, _ = stack_env
    fs.ifname = "(unnamed net_device)"
    fs.udev_delay = 0  # the /dev/hidgN wait is real; only the interface wait is cut short
    stack, _ = make()
    real_wait = stack.gadget.wait_for
    monkeypatch.setattr(stack.gadget, "wait_for", lambda check, timeout=5, step=0.1:
                        check() or None if check == stack.gadget.ncm_ifname else real_wait(check))
    with pytest.raises(RuntimeError, match="network interface"):
        stack.start()
    assert os.listdir(fs.gadgets) == []


# ---- ownership: one process owns the cable; nobody tears down a live owner's gadget -------

def write_owner(path, pid, start, who="deckwire-gadget", controller=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"pid": pid, "start": start, "who": who, "controller": controller}, f)


def test_claim_refuses_a_live_owner(tmp_path):
    owner = str(tmp_path / "run/owner.json")
    with OtherOwner(owner) as other:
        with pytest.raises(wired.CableBusy, match=f"deckwire-gadget \\(pid {other.pid}\\)"):
            wired.claim(owner, "the deckwire plugin", True, wait=0.2)
        assert wired.live_owner(owner)["pid"] == other.pid
    # the kernel dropped the lock with the process: nothing stale to guess about
    assert wired.live_owner(owner) is None


def test_a_killed_owner_frees_the_cable(tmp_path):
    """SIGKILL / OOM killer: the owner file stays behind, the lock doesn't."""
    owner = str(tmp_path / "run/owner.json")
    other = OtherOwner(owner, "the deckwire plugin", controller=True)
    other.kill()
    assert wired.read_owner(owner)["pid"] == other.pid  # left behind
    assert wired.live_owner(owner) is None
    wired.claim(owner, "me", False, wait=0)
    assert wired.read_owner(owner)["pid"] == os.getpid()
    wired.unclaim(owner)
    assert not os.path.exists(owner)


def test_owner_file_alone_is_not_an_owner(tmp_path):
    """A leftover owner.json naming a live (reused) pid is not an owner: only the lock counts."""
    owner = str(tmp_path / "run/owner.json")
    write_owner(owner, os.getppid(), wired._start_time(os.getppid()))
    assert wired.live_owner(owner) is None
    wired.claim(owner, "me", False, wait=0)
    assert wired.live_owner(owner)["who"] == "me"
    wired.unclaim(owner)


def test_unclaim_only_by_the_holder(tmp_path):
    owner = str(tmp_path / "run/owner.json")
    with OtherOwner(owner) as other:
        wired.unclaim(owner)  # this process never claimed: the other's file stays
        assert wired.read_owner(owner)["pid"] == other.pid
        assert wired.live_owner(owner)["pid"] == other.pid


def test_claim_is_atomic_between_two_starters(tmp_path, monkeypatch):
    """Review R2a: A has the claim but hasn't written owner.json yet; B must be refused, not
    take an empty file for stale and claim as well."""
    owner = str(tmp_path / "run/owner.json")
    real_dump = wired.json.dump
    a_created, b_done = threading.Event(), threading.Event()

    def slow_dump(obj, f, *a, **k):
        if threading.current_thread().name == "A":
            a_created.set()
            b_done.wait(5)
        return real_dump(obj, f, *a, **k)
    monkeypatch.setattr(wired.json, "dump", slow_dump)
    ta = threading.Thread(target=lambda: wired.claim(owner, "A", True), name="A")
    ta.start()
    assert a_created.wait(5)
    try:
        with pytest.raises(wired.CableBusy):
            wired.claim(owner, "B", True, wait=0.2)
        assert wired.live_owner(owner) is not None  # A, mid-claim
    finally:
        b_done.set()
        ta.join()
    assert wired.read_owner(owner)["who"] == "A"
    wired.unclaim(owner)


def test_two_starters_after_a_crash(tmp_path, monkeypatch):
    """Review R2b: a crash left owner.json; B looks, is descheduled, A claims; B must not delete
    A's fresh claim and take over."""
    owner = str(tmp_path / "run/owner.json")
    dead = subprocess.Popen(["true"])
    dead.wait()
    write_owner(owner, dead.pid, "1", who="crashed")
    real_lock = wired._try_lock
    b_looked, a_done = threading.Event(), threading.Event()

    def try_lock(path):
        if threading.current_thread().name == "B" and not b_looked.is_set():
            b_looked.set()
            a_done.wait(5)  # B is descheduled here
        return real_lock(path)
    monkeypatch.setattr(wired, "_try_lock", try_lock)
    errors = []

    def b():
        try:
            wired.claim(owner, "B", True, wait=0.2)
        except wired.CableBusy as e:
            errors.append(e)
    tb = threading.Thread(target=b, name="B")
    tb.start()
    assert b_looked.wait(5)
    wired.claim(owner, "A", True, wait=0)
    a_done.set()
    tb.join()
    assert errors, "B claimed too"
    assert wired.read_owner(owner)["who"] == "A"
    wired.unclaim(owner)


def test_second_stack_doesnt_touch_the_first(stack_env, tmp_path):
    fs, _, run, nm_dir, make, tmp_path = stack_env
    owner = str(tmp_path / "run/owner.json")
    with OtherOwner(owner, "deckwire-gadget") as other:
        log_len, calls = len(fs.log), list(run.calls)
        second, _ = make()
        second.owner_file = owner
        with pytest.raises(wired.CableBusy):
            second.start()
        second.stop()  # and stopping the refused one undoes nothing
        assert len(fs.log) == log_len and run.calls == calls
        assert wired.read_owner(owner)["pid"] == other.pid


def test_restore_leaves_a_live_owner_alone(stack_env):
    fs, sysfs, run, nm_dir, make, tmp_path = stack_env
    stack, _ = make()
    stack.start()
    owner = stack.owner_file
    # hand the cable over to another process, as if it were the CLI's `up`
    wired.unclaim(owner)
    stack.claimed = False
    usbnet = net.UsbNet("", run=run, sysfs=sysfs, nm_conf_dir=nm_dir)
    rebinds = []
    with OtherOwner(owner, "deckwire-gadget", controller=True):
        assert wired.restore(str(tmp_path / "run/link.json"), owner, stack.gadget, usbnet,
                             rebind=lambda: rebinds.append(1)) is False
        assert os.listdir(fs.gadgets) == ["deckwire"]
        assert os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))
        assert rebinds == []  # that owner holds the controller
    # once that owner is gone, restore cleans up what it left
    assert wired.restore(str(tmp_path / "run/link.json"), owner, stack.gadget, usbnet,
                         rebind=lambda: rebinds.append(1)) is True
    assert rebinds == [1]
    assert os.listdir(fs.gadgets) == []
    assert not os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))
    assert not os.path.exists(owner)


def test_restore_rebinds_while_an_owner_without_the_controller_runs(tmp_path):
    owner = str(tmp_path / "run/owner.json")
    usbnet = net.UsbNet("", run=lambda *a: (0, ""), nm_conf_dir=str(tmp_path / "nm"))
    rebinds = []
    with OtherOwner(owner, "deckwire-gadget", controller=False):
        assert wired.restore(str(tmp_path / "s.json"), owner, NoGadget(), usbnet,
                             rebind=lambda: rebinds.append(1)) is False
    assert rebinds == [1]


class NoGadget:
    def teardown(self):
        return False


def test_restore_never_removes_a_new_owners_claim(tmp_path):
    """Review R3: `down && up` while the plugin's post-exit --restore runs. restore holds the
    cable while it cleans, so the new owner waits for it instead of losing its files."""
    owner = str(tmp_path / "run/owner.json")
    usbnet = net.UsbNet("", run=lambda *a: (0, ""), nm_conf_dir=str(tmp_path / "nm"))
    refused = []

    class Gadget:
        def teardown(self):
            try:  # the new `up` tries to claim half way through the clean-up
                wired.claim(owner, "deckwire-gadget", False, wait=0)
            except wired.CableBusy:
                refused.append(1)
            return False
    assert wired.restore(str(tmp_path / "s.json"), owner, Gadget(), usbnet) is True
    assert refused == [1]
    wired.claim(owner, "deckwire-gadget", False, wait=0)  # and right after, it can
    assert wired.read_owner(owner)["who"] == "deckwire-gadget"
    wired.unclaim(owner)


def test_claim_waits_for_a_short_clean_up(tmp_path):
    owner = str(tmp_path / "run/owner.json")
    fd = wired._try_lock(owner)  # a restore() in progress
    t = threading.Timer(0.3, os.close, (fd,))
    t.start()
    wired.claim(owner, "me", False, wait=3)
    t.join()
    wired.unclaim(owner)


def test_stop_removes_the_gadget_before_releasing_networkmanager(stack_env):
    """Removing the NM file and reloading NM while usb0 still exists lets NM grab it."""
    fs, _, run, nm_dir, make, _ = stack_env
    stack, _ = make()
    stack.start()
    seen = []
    real_run = run.__call__

    def watching(*args):
        if args[:2] == ("nmcli", "general"):
            seen.append(os.path.exists(stack.gadget.root))
        return real_run(*args)
    stack.usbnet.run = watching
    stack.stop()
    assert seen == [False]


def test_failed_build_is_removed(stack_env):
    fs, _, _, nm_dir, make, tmp_path = stack_env
    real_write = fs.write

    def write(path, value):
        if path.endswith("ncm.usb0/host_addr"):
            raise OSError(22, "Invalid argument")
        real_write(path, value)
    fs.write = write
    stack, _ = make()
    with pytest.raises(OSError):
        stack.start()
    assert os.listdir(fs.gadgets) == []
    assert not os.path.exists(os.path.join(nm_dir, net.NM_CONF_NAME))
    assert not os.path.exists(stack.owner_file)
