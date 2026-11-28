import json
import os

import pytest

from fakes import FakeConfigfs, make_sysfs, set_udc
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
    fs = FakeConfigfs(str(tmp_path / "config"))
    sysfs = make_sysfs(str(tmp_path / "sys"))
    os.makedirs(os.path.join(sysfs, "class/net/usb0"))
    with open(os.path.join(sysfs, "class/net/usb0/carrier"), "w") as f:
        f.write("0\n")
    gadget = g.Gadget(configfs=fs.configfs, sysfs=sysfs, devfs=str(tmp_path / "dev"), fs=fs,
                      run=lambda *a: None)
    run = Runner()
    nm_dir = str(tmp_path / "nm")

    def make(functions="ncm,dualsense,mousekbd", use_net=True):
        spec = g.build_spec(functions, "super-speed-plus", "sony", EDGE, "SERIAL", "FVAA1")
        usbnet = net.UsbNet(spec.dev_mac, run=run, sysfs=sysfs, nm_conf_dir=nm_dir)
        changes = []
        stack = wired.WiredStack(spec, net=use_net, gadget=gadget, usbnet=usbnet,
                                 state_file=str(tmp_path / "run/link.json"), sysfs=sysfs,
                                 on_change=lambda: changes.append(1), dhcp_service=FakeDhcp)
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
    assert leases.owner is None  # new connection: the lease starts over
    status = stack.status()
    assert status["net"]["up"] is True and status["speed"] == "high-speed"
    assert stack.host_connected()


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
    stack, _ = make()
    monkeypatch.setattr(stack.gadget, "wait_for", lambda check, timeout=5, step=0.1: check() or None)
    with pytest.raises(RuntimeError, match="network interface"):
        stack.start()
    assert os.listdir(fs.gadgets) == []
