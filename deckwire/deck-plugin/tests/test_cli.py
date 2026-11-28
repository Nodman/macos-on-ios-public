"""bin/deckwire-gadget: argument interface (the hardware test kit depends on these names) and
`up` without the controller, run against a fake configfs."""
import importlib.machinery
import importlib.util
import json
import os
import threading

import pytest

from fakes import FakeConfigfs, make_sysfs
from sdcd import gadget as g
from sdcd import wired

CLI = os.path.join(os.path.dirname(__file__), "..", "bin", "deckwire-gadget")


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
    fs = FakeConfigfs(str(tmp_path / "config"))
    sysfs = make_sysfs(str(tmp_path / "sys"))
    built = {}

    class Stack(wired.WiredStack):
        def __init__(self, spec, net=True):
            gadget = g.Gadget(configfs=fs.configfs, sysfs=sysfs, fs=fs, run=lambda *a: None)
            usbnet = wired.UsbNet(spec.dev_mac, run=lambda *a: (0, ""), sysfs=sysfs,
                                  nm_conf_dir=str(tmp_path / "nm"))
            super().__init__(spec, net=net, gadget=gadget, usbnet=usbnet,
                             state_file=str(tmp_path / "link.json"), sysfs=sysfs)
            built["stack"] = self

    monkeypatch.setattr(cli.wired, "WiredStack", Stack)
    monkeypatch.setattr(cli, "PID_FILE", str(tmp_path / "gadget.pid"))
    monkeypatch.setattr(cli.signal, "signal", lambda *a: None)
    # remove the gadget from "another shell" shortly after it's up, like `down` would
    threading.Timer(0.7, lambda: built["stack"].gadget.teardown()).start()
    code = cli.main(["up", "--functions", "ncm,dualsense", "--speed", "super-speed",
                     "--identity", "neutral", "--no-net"])
    assert code == 0
    first = json.loads(capsys.readouterr().out.splitlines()[0])
    assert first["gadget"]["functions"] == ["ncm", "dualsense"]
    assert first["gadget"]["vendor_id"] == "1d6b" and first["gadget"]["speed"] == "super-speed"
    assert first["udc"] == "dwc3.1.auto" and first["net"] is None
    writes = {p: v for op, p, v in fs.log if op == "write"}
    assert writes["deckwire/max_speed"] == "super-speed" and writes["deckwire/bcdUSB"] == "0x0300"
    assert os.listdir(fs.gadgets) == []
    assert not os.path.exists(tmp_path / "gadget.pid")


def test_up_refuses_without_usb_mode(cli, tmp_path, monkeypatch, capsys):
    sysfs = make_sysfs(str(tmp_path / "sys"), udc=None)
    real = wired.WiredStack
    monkeypatch.setattr(cli.wired, "WiredStack",
                        lambda spec, net=True: real(spec, net=net, sysfs=sysfs, state_file=None))
    monkeypatch.setattr(cli, "PID_FILE", str(tmp_path / "gadget.pid"))
    monkeypatch.setattr(cli.signal, "signal", lambda *a: None)
    assert cli.main(["up", "--no-net"]) == 1
    assert "USB mode is off" in capsys.readouterr().err
