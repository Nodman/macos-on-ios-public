"""bin/deckwire-gadget: argument interface (the hardware test kit depends on these names) and
`up` without the controller, run against a fake configfs."""
import importlib.machinery
import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading

import pytest

from fakes import OtherOwner
from rig import Rig, wait_for
from sdcd import wired

CLI = os.path.join(os.path.dirname(__file__), "..", "bin", "deckwire-gadget")
DRIVER = os.path.join(os.path.dirname(__file__), "cli_driver.py")


@pytest.fixture(autouse=True)
def _as_root(monkeypatch):
    """`up` and `down` refuse without root; these tests run against fakes, as any user (CI)."""
    monkeypatch.setattr(os, "geteuid", lambda: 0)


@pytest.fixture(scope="module")
def cli():
    loader = importlib.machinery.SourceFileLoader("deckwire_gadget", CLI)
    spec = importlib.util.spec_from_loader("deckwire_gadget", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_executable():
    assert os.access(CLI, os.X_OK)


def test_up_defaults(cli):
    a = cli.parse_args(["up"])
    assert (a.functions, a.speed, a.identity, a.net, a.grab) == \
        ("ncm,dualsense,mousekbd", "super-speed-plus", "sony", True, False)


def test_up_flags(cli):
    a = cli.parse_args(["up", "--functions", "mousekbd,ncm", "--speed", "high-speed",
                        "--identity", "neutral", "--no-net"])
    assert (a.functions, a.speed, a.identity, a.net) == ("ncm,mousekbd", "high-speed", "neutral", False)
    assert cli.parse_args(["up", "--no-net", "--net"]).net is True
    assert cli.parse_args(["up", "--functions", "dualsense", "--grab", "--pad-mode", "mouse"]).grab


@pytest.mark.parametrize("argv", [["up", "--functions", "rndis"], ["up", "--speed", "full-speed"],
                                  ["up", "--identity", "apple"], ["sideways"], []])
def test_bad_arguments_exit_2(cli, argv):
    with pytest.raises(SystemExit) as e:
        cli.parse_args(argv)
    assert e.value.code == 2


def test_down_and_status_parse(cli):
    assert cli.parse_args(["down"]).command == "down"
    assert cli.parse_args(["status", "--json"]).json is True


def test_up_gadget_only_against_fake_tree(cli, tmp_path, monkeypatch, capsys):
    rig = Rig(str(tmp_path / "deck"))
    monkeypatch.setattr(cli.wired, "WiredStack", rig.stack_class())
    handlers = {}
    monkeypatch.setattr(cli.signal, "signal", lambda sig, h: handlers.__setitem__(sig, h))
    built = threading.Event()
    rig.fs.on_write = lambda rel, value: rel.endswith("UDC") and value != "\n" and built.set()

    def hang_up():
        built.wait(5)
        if signal.SIGHUP in handlers:
            handlers[signal.SIGHUP](signal.SIGHUP, None)
        else:  # no SIGHUP handler: end `up` another way (it stops when its gadget
            threading.Timer(1, _remove_gadget, args=(rig,)).start()  # vanishes), so the test fails, not hangs
    threading.Thread(target=hang_up).start()
    code = cli.main(["up", "--functions", "ncm,dualsense", "--speed", "super-speed",
                     "--identity", "neutral", "--no-net"])
    assert code == 0
    assert set(handlers) == {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
    first = json.loads(capsys.readouterr().out.splitlines()[0])
    assert first["gadget"]["functions"] == ["ncm", "dualsense"]
    assert first["gadget"]["vendor_id"] == "1d6b" and first["gadget"]["speed"] == "super-speed"
    assert first["udc"] == "dwc3.1.auto" and first["net"] is None
    writes = {p: v for op, p, v in rig.fs.log if op == "write"}
    assert writes["deckwire/max_speed"] == "super-speed" and writes["deckwire/bcdUSB"] == "0x0300"
    assert os.listdir(rig.fs.gadgets) == []
    assert not os.path.exists(rig.owner_file)


def test_up_reports_a_link_that_came_and_went_around_start(cli, monkeypatch, capsys):
    """CI run 46730398309: the host's link came up during start() and went down before the
    first poll. The first line said "down" and the loop dropped its first change, so the
    test waiting for "down" after the first line saw nothing."""
    handlers = {}
    monkeypatch.setattr(cli.signal, "signal", lambda sig, h: handlers.__setitem__(sig, h))

    class Stack:
        def __init__(self, *a, **k):
            self.polls, self.up = 0, False
            self.gadget = type("G", (), {"exists": lambda _: True})()

        def start(self):
            pass

        def poll(self):
            self.polls += 1
            self.up = self.polls == 1  # up when start() ends, gone by the next poll
            if self.polls == 3:
                handlers[signal.SIGTERM](signal.SIGTERM, None)

        def status(self):
            return {"net": {"up": self.up}}

        def write_state(self):
            pass

        def stop(self):
            pass
    monkeypatch.setattr(cli.wired, "WiredStack", Stack)
    assert cli.main(["up", "--functions", "ncm"]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [x["net"]["up"] for x in lines] == [True, False]


def _remove_gadget(rig):
    from sdcd import gadget as g
    g.Gadget(configfs=rig.fs.configfs, fs=rig.fs).teardown()


def test_up_refuses_without_usb_mode(cli, tmp_path, monkeypatch, capsys):
    rig = Rig(str(tmp_path / "deck"), udc=False)
    monkeypatch.setattr(cli.wired, "WiredStack", rig.stack_class())
    monkeypatch.setattr(cli.signal, "signal", lambda *a: None)
    assert cli.main(["up", "--no-net"]) == 1
    assert "USB mode is off" in capsys.readouterr().err
    assert rig.fs.log == [] and not os.path.exists(rig.owner_file)


def test_up_failed_build_leaves_nothing(cli, tmp_path, monkeypatch, capsys):
    """A failure half way through building (here: the kernel refuses a HID descriptor)."""
    rig = Rig(str(tmp_path / "deck"))
    real_write = rig.fs.write

    def write(path, value):
        if path.endswith("hid.mousekbd/report_desc"):
            raise OSError(22, "Invalid argument")
        real_write(path, value)
    rig.fs.write = write
    monkeypatch.setattr(cli.wired, "WiredStack", rig.stack_class())
    monkeypatch.setattr(cli.signal, "signal", lambda *a: None)
    assert cli.main(["up"]) == 1
    assert "Invalid argument" in capsys.readouterr().err
    assert os.listdir(rig.fs.gadgets) == []
    assert not os.path.exists(os.path.join(rig.nm_dir, "90-deckwire-usb.conf"))
    assert not os.path.exists(rig.owner_file)


def test_up_refuses_while_another_owner_is_alive(cli, tmp_path, monkeypatch, capsys):
    with OtherOwner(wired.OWNER_FILE, "the deckwire plugin", controller=True):
        assert cli.main(["up", "--no-net"]) == 1
        assert "in use by the deckwire plugin" in capsys.readouterr().err


# ---- real signals, in a separate process -----------------------------------------------------

@pytest.fixture
def spawn(tmp_path):
    procs = []

    def run(*args):
        root = str(tmp_path / "deck")
        proc = subprocess.Popen([sys.executable, DRIVER, root, *args],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        procs.append(proc)
        return root, proc
    yield run
    for proc in procs:  # a failing test must not leave it running
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGTERM, signal.SIGINT])
def test_up_gadget_only_real_signal(spawn, sig):
    root, proc = spawn("up")
    assert wait_for(lambda: ("dhcp", "start", "usb0") in Rig.read_events(root), 10), proc.stderr
    proc.send_signal(sig)
    try:
        code = proc.wait(10)
    except subprocess.TimeoutExpired:
        pytest.fail(f"{sig.name} didn't stop it")
    assert code == 0
    events = Rig.read_events(root)
    assert ("dhcp", "stop") in events and ("run", "ip", "addr", "flush", "dev", "usb0") in events
    assert os.listdir(os.path.join(root, "config/usb_gadget")) == []
    assert not os.path.exists(os.path.join(root, "nm/90-deckwire-usb.conf"))
    assert not os.path.exists(os.path.join(root, "run/owner.json"))


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGTERM])
def test_up_grab_real_signal_gives_controller_back(spawn, sig):
    """Closing Konsole / losing ssh during `up --grab`: the controller goes back to usbhid and
    Bluetooth is never touched."""
    root, proc = spawn("up", "--grab")
    assert wait_for(lambda: ("grab",) in Rig.read_events(root), 10), proc.stderr
    proc.send_signal(sig)
    try:
        code = proc.wait(10)
    except subprocess.TimeoutExpired:
        pytest.fail(f"{sig.name} didn't stop it")
    assert code == 0
    events = Rig.read_events(root)
    kinds = [e[0] for e in events]
    assert "release" in kinds[kinds.index("grab"):] and "rebind" in kinds
    assert not [e for e in events if e[0] == "bluez"], events
    assert os.listdir(os.path.join(root, "config/usb_gadget")) == []
    assert not os.path.exists(os.path.join(root, "nm/90-deckwire-usb.conf"))
    assert not os.path.exists(os.path.join(root, "run/owner.json"))


# ---- `status` text and `usb-mode` ------------------------------------------------------------

def status_dict(**over):
    s = {"gadget": True, "functions": ["ncm"], "udc": "dwc3.1.auto", "udc_state": "configured",
         "speed": "high-speed", "max_speed": "super-speed-plus", "udc_max_speed": "super-speed-plus",
         "speed_warning": "The cable link is high-speed ...", "ncm_ifname": "usb0",
         "net": {"ifname": "usb0", "up": True, "deck_ip": "10.77.90.1", "mac_ip": "10.77.90.2",
                 "leased": False, "firewall": {"firewalld": "running", "zone": "trusted",
                                               "opened": True, "error": None}},
         "owner_pid": 1, "owner": "deckwire-gadget", "usb_mode": True,
         "warnings": ["The cable link is high-speed ..."]}
    return {**s, **over}


def test_status_prints_the_firewall_and_warnings(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "link_status", status_dict)
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "firewall: usb0 in zone trusted (opened by deckwire)" in out
    assert "WARNING: The cable link is high-speed ..." in out


def test_status_names_the_usb_mode_command(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "link_status", lambda: status_dict(usb_mode=False, gadget=False))
    cli.main(["status"])
    out = capsys.readouterr().out
    assert "usb-mode on" in out and "restart" in out


def test_link_status_warns_about_a_usb2_link(cli, monkeypatch):
    """`status` reads sysfs itself (another process may own the cable)."""
    class G:
        root = "/nonexistent"

        def exists(self):
            return True

        def bound_udc(self):
            return "u"

        def linked_functions(self):
            return ["ncm"]

        def ncm_ifname(self):
            return None
    attrs = {"state": "configured", "current_speed": "high-speed",
             "maximum_speed": "super-speed-plus"}
    monkeypatch.setattr(cli.gadget_mod, "Gadget", G)
    monkeypatch.setattr(cli.gadget_mod, "udc_attr", lambda udc, name, *a: attrs.get(name))
    monkeypatch.setattr(cli.gadget_mod, "udc_name", lambda *a: "u")
    monkeypatch.setattr(cli, "_read", lambda path: "super-speed-plus")
    s = cli.link_status()
    assert "USB 2 only" in s["speed_warning"] and s["warnings"] == [s["speed_warning"]]
    attrs["current_speed"] = "super-speed-plus"
    assert cli.link_status()["speed_warning"] is None


def test_usb_mode_parse(cli):
    assert cli.parse_args(["usb-mode"]).action == "status"
    assert cli.parse_args(["usb-mode", "on"]).action == "on"
    with pytest.raises(SystemExit):
        cli.parse_args(["usb-mode", "sideways"])


def test_usb_mode_on_keeps_the_backup_where_a_reboot_does_not_delete_it(cli, monkeypatch, capsys):
    from sdcd import usb
    seen = []
    monkeypatch.setattr(usb, "default_backup_dir", lambda: "/home/deck/homebrew/settings/deckwire")
    monkeypatch.setattr(usb, "set_drd", lambda on, d: seen.append((on, d)) or {
        "bios": "F7G0114", "active": False, "configured": True,
        "backup": d + "/AmdSetup.original"})
    assert cli.main(["usb-mode", "on"]) == 0
    assert seen == [(True, "/home/deck/homebrew/settings/deckwire")]
    out = capsys.readouterr().out
    assert "at the next boot: on" in out and "Restart the Deck" in out
    assert "/home/deck/homebrew/settings/deckwire/AmdSetup.original" in out


def test_usb_mode_on_needs_root_and_a_known_bios(cli, monkeypatch, capsys):
    from sdcd import usb
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    assert cli.main(["usb-mode", "on"]) == 1
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    def unknown(on, d):
        raise RuntimeError("switching USB mode isn't supported on BIOS F7G0999")
    monkeypatch.setattr(usb, "set_drd", unknown)
    assert cli.main(["usb-mode", "on"]) == 1
    assert "F7G0999" in capsys.readouterr().err
