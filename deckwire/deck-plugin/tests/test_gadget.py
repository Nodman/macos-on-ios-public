import os

import pytest

from fakes import FakeConfigfs, make_sysfs
from sdcd import gadget as g
from sdcd import mousekbd
from sdcd.profiles import get_profile

EDGE = get_profile("dualsense_edge")
SERIAL = "AABBCCDDEEFF"
HOST_MAC, DEV_MAC = g.ncm_macs("FVAA12345678")


def spec(functions="ncm,dualsense,mousekbd", speed="super-speed-plus", identity="sony"):
    return g.build_spec(functions, speed, identity, EDGE, SERIAL, "FVAA12345678")


@pytest.fixture
def tree(tmp_path):
    fs = FakeConfigfs(str(tmp_path / "config"))
    sysfs = make_sysfs(str(tmp_path / "sys"))
    devfs = str(tmp_path / "dev")
    os.makedirs(devfs)
    runs = []
    gadget = g.Gadget(configfs=fs.configfs, sysfs=sysfs, devfs=devfs, fs=fs,
                      run=lambda *a: runs.append(a))
    return fs, gadget, runs, sysfs, devfs


def test_build_all_functions_exact(tree):
    fs, gadget, runs, _, _ = tree
    gadget.build(spec())
    assert runs == []  # configfs present: no modprobe, no mount
    assert fs.log == [
        ("mkdir", "deckwire", None),
        ("write", "deckwire/idVendor", "0x054c"),
        ("write", "deckwire/idProduct", "0x0df2"),
        ("write", "deckwire/bcdDevice", "0x0100"),
        ("write", "deckwire/bcdUSB", "0x0320"),
        ("write", "deckwire/bDeviceClass", "0xef"),
        ("write", "deckwire/bDeviceSubClass", "0x02"),
        ("write", "deckwire/bDeviceProtocol", "0x01"),
        ("write", "deckwire/max_speed", "super-speed-plus"),
        ("mkdir", "deckwire/strings/0x409", None),
        ("write", "deckwire/strings/0x409/manufacturer", "Sony Interactive Entertainment"),
        ("write", "deckwire/strings/0x409/product", "DualSense Edge Wireless Controller"),
        ("write", "deckwire/strings/0x409/serialnumber", SERIAL),
        ("mkdir", "deckwire/configs/c.1", None),
        ("write", "deckwire/configs/c.1/MaxPower", 500),
        ("mkdir", "deckwire/configs/c.1/strings/0x409", None),
        ("write", "deckwire/configs/c.1/strings/0x409/configuration", "ncm+dualsense+mousekbd"),
        ("mkdir", "deckwire/functions/hid.dualsense", None),
        ("write", "deckwire/functions/hid.dualsense/protocol", 0),
        ("write", "deckwire/functions/hid.dualsense/subclass", 0),
        ("write", "deckwire/functions/hid.dualsense/report_length", 64),
        ("write", "deckwire/functions/hid.dualsense/interval", 4),
        ("write", "deckwire/functions/hid.dualsense/report_desc", EDGE.usb_descriptor),
        ("symlink", "deckwire/configs/c.1/hid.dualsense", "deckwire/functions/hid.dualsense"),
        ("mkdir", "deckwire/functions/hid.mousekbd", None),
        ("write", "deckwire/functions/hid.mousekbd/protocol", 0),
        ("write", "deckwire/functions/hid.mousekbd/subclass", 0),
        ("write", "deckwire/functions/hid.mousekbd/report_length", mousekbd.REPORT_LENGTH),
        ("write", "deckwire/functions/hid.mousekbd/interval", 4),
        ("write", "deckwire/functions/hid.mousekbd/report_desc", mousekbd.DESCRIPTOR),
        ("write", "deckwire/functions/hid.mousekbd/no_out_endpoint", 1),
        ("symlink", "deckwire/configs/c.1/hid.mousekbd", "deckwire/functions/hid.mousekbd"),
        ("mkdir", "deckwire/functions/ncm.usb0", None),
        ("write", "deckwire/functions/ncm.usb0/dev_addr", DEV_MAC),
        ("write", "deckwire/functions/ncm.usb0/host_addr", HOST_MAC),
        ("symlink", "deckwire/configs/c.1/ncm.usb0", "deckwire/functions/ncm.usb0"),
    ]
    assert mousekbd.REPORT_LENGTH == 10
    assert gadget.linked_functions() == ["ncm", "dualsense", "mousekbd"]
    # the bytes really landed in the attribute files
    with open(os.path.join(gadget.root, "functions/hid.dualsense/report_desc"), "rb") as f:
        assert f.read() == EDGE.usb_descriptor


def test_controller_only_matches_upstream_shape(tree):
    """dualsense alone at high speed: what Deck as Controller builds (one HID, bcdUSB 2.0)."""
    fs, gadget, _, _, _ = tree
    gadget.build(spec("dualsense", "high-speed"))
    writes = {path: value for op, path, value in fs.log if op == "write"}
    assert writes["deckwire/bcdUSB"] == "0x0200"
    assert writes["deckwire/max_speed"] == "high-speed"
    assert "deckwire/bDeviceClass" not in writes  # no IAD without NCM: device class stays 0
    assert [e for e in fs.log if e[0] == "symlink"] == [
        ("symlink", "deckwire/configs/c.1/hid.dualsense", "deckwire/functions/hid.dualsense")]
    assert sorted(os.listdir(os.path.join(gadget.root, "functions"))) == ["hid.dualsense"]


@pytest.mark.parametrize("speed,bcd", [("high-speed", "0x0200"), ("super-speed", "0x0300"),
                                       ("super-speed-plus", "0x0320")])
def test_speed_sets_bcdusb(tree, speed, bcd):
    fs, gadget, _, _, _ = tree
    gadget.build(spec("ncm", speed))
    writes = {path: value for op, path, value in fs.log if op == "write"}
    assert (writes["deckwire/max_speed"], writes["deckwire/bcdUSB"]) == (speed, bcd)


def test_neutral_identity(tree):
    fs, gadget, _, _, _ = tree
    gadget.build(spec(identity="neutral"))
    writes = {path: value for op, path, value in fs.log if op == "write"}
    assert writes["deckwire/idVendor"] == "0x1d6b"
    assert writes["deckwire/idProduct"] == "0x0104"
    assert writes["deckwire/strings/0x409/manufacturer"] == "deckwire"
    # the DualSense function itself is unchanged
    assert writes["deckwire/functions/hid.dualsense/report_desc"] == EDGE.usb_descriptor


def test_teardown_order(tree):
    fs, gadget, _, _, _ = tree
    gadget.build(spec())
    gadget.bind("dwc3.1.auto")
    fs.log.clear()
    assert gadget.teardown() is True
    assert fs.log == [
        ("write", "deckwire/UDC", "\n"),
        ("unlink", "deckwire/configs/c.1/hid.dualsense", None),
        ("unlink", "deckwire/configs/c.1/hid.mousekbd", None),
        ("unlink", "deckwire/configs/c.1/ncm.usb0", None),
        ("rmdir", "deckwire/configs/c.1/strings/0x409", None),
        ("rmdir", "deckwire/configs/c.1", None),
        ("rmdir", "deckwire/functions/hid.dualsense", None),
        ("rmdir", "deckwire/functions/hid.mousekbd", None),
        ("rmdir", "deckwire/functions/ncm.usb0", None),
        ("rmdir", "deckwire/strings/0x409", None),
        ("rmdir", "deckwire", None),
    ]
    assert os.listdir(fs.gadgets) == []
    assert gadget.teardown() is False  # nothing left: a no-op


def test_teardown_is_generic(tree):
    """Functions, configurations and links it didn't make itself are removed too."""
    fs, gadget, _, _, _ = tree
    gadget.build(spec("dualsense"))
    fs.mkdir(os.path.join(gadget.root, "functions", "hid.extra"))
    fs.mkdir(os.path.join(gadget.root, "configs", "c.2"))
    fs.mkdir(os.path.join(gadget.root, "configs", "c.2", "strings", "0x409"))
    fs.symlink(os.path.join(gadget.root, "functions", "hid.extra"),
               os.path.join(gadget.root, "configs", "c.2", "hid.extra"))
    fs.symlink(os.path.join(gadget.root, "configs", "c.1"), os.path.join(gadget.root, "os_desc", "c.1"))
    gadget.teardown()
    assert os.listdir(fs.gadgets) == []


def test_build_replaces_an_old_gadget(tree):
    fs, gadget, _, _, _ = tree
    gadget.build(spec())
    gadget.bind("dwc3.1.auto")
    gadget.build(spec("dualsense"))
    assert gadget.linked_functions() == ["dualsense"]
    assert gadget.bound_udc() == ""


def test_kernel_without_no_out_endpoint(tmp_path):
    fs = FakeConfigfs(str(tmp_path / "config"),
                      hid_attrs=("protocol", "subclass", "report_length", "report_desc", "interval"))
    gadget = g.Gadget(configfs=fs.configfs, sysfs=str(tmp_path), fs=fs, run=lambda *a: None)
    gadget.build(spec("mousekbd"))  # still builds; the interface gets an OUT endpoint instead
    assert gadget.linked_functions() == ["mousekbd"]


def test_ensure_configfs_loads_and_mounts(tmp_path):
    runs = []
    gadget = g.Gadget(configfs=str(tmp_path / "config"), sysfs=str(tmp_path),
                      run=lambda *a: runs.append(a))
    with pytest.raises(g.GadgetError):
        gadget.ensure_configfs()
    assert runs == [("modprobe", "libcomposite"),
                    ("mount", "-t", "configfs", "none", str(tmp_path / "config"))]


def test_bind_refuses_a_port_in_use(tree):
    fs, gadget, _, _, _ = tree
    other = g.Gadget(name="deck_as_controller", configfs=fs.configfs, fs=fs)
    fs.mkdir(other.root)
    fs.write(os.path.join(other.root, "UDC"), "dwc3.1.auto")
    gadget.build(spec())
    with pytest.raises(g.GadgetError, match="Deck as Controller"):
        gadget.bind("dwc3.1.auto")
    assert gadget.udc_owner("dwc3.1.auto") == "deck_as_controller"


def test_hidg_from_dev_attribute(tree):
    fs, gadget, _, sysfs, devfs = tree
    gadget.build(spec())
    # dualsense was made first (minor 0), mousekbd second (minor 1); udev named minor 1 "hidg1"
    os.makedirs(os.path.join(sysfs, "dev/char/236:1"))
    with open(os.path.join(sysfs, "dev/char/236:1/uevent"), "w") as f:
        f.write("MAJOR=236\nMINOR=1\nDEVNAME=hidg1\n")
    assert gadget.hidg_path("mousekbd") == os.path.join(devfs, "hidg1")
    assert gadget.hidg_path("dualsense") == os.path.join(devfs, "hidg0")  # fallback: the minor


def test_hidg_not_assumed_zero(tmp_path):
    """Another gadget's HID function took minor 0: ours must not open /dev/hidg0."""
    fs = FakeConfigfs(str(tmp_path / "config"))
    fs.next_minor = 3
    gadget = g.Gadget(configfs=fs.configfs, sysfs=str(tmp_path), devfs="/dev", fs=fs,
                      run=lambda *a: None)
    gadget.build(spec("dualsense"))
    assert gadget.hidg_path("dualsense") == "/dev/hidg3"


def test_ncm_ifname_only_after_bind(tree):
    _, gadget, _, _, _ = tree
    gadget.build(spec())
    assert gadget.ncm_ifname() is None
    gadget.bind("dwc3.1.auto")
    assert gadget.ncm_ifname() == "usb0"


def test_udc_helpers(tmp_path):
    sysfs = make_sysfs(str(tmp_path), state="configured", speed="high-speed")
    assert g.udc_name(sysfs) == "dwc3.1.auto"
    assert g.udc_attr("dwc3.1.auto", "state", sysfs) == "configured"
    assert g.udc_attr("dwc3.1.auto", "current_speed", sysfs) == "high-speed"
    assert g.udc_attr("dwc3.1.auto", "maximum_speed", sysfs) == "super-speed-plus"
    assert g.udc_attr(None, "state", sysfs) is None
    assert g.udc_name(str(tmp_path / "nothing")) is None


def test_parse_functions():
    assert g.parse_functions("mousekbd,ncm") == ("ncm", "mousekbd")
    assert g.parse_functions(" dualsense , ncm ") == ("ncm", "dualsense")
    assert g.parse_functions(["dualsense"]) == ("dualsense",)
    assert g.parse_functions("dualsense_mousekbd") == ("dualsense", "mousekbd")  # preset
    for bad in ("", "rndis", "ncm,ecm"):
        with pytest.raises(g.GadgetError):
            g.parse_functions(bad)


def test_build_spec_rejects_bad_values():
    with pytest.raises(g.GadgetError):
        g.build_spec("ncm", "full-speed", "sony", EDGE, SERIAL, "x")
    with pytest.raises(g.GadgetError):
        g.build_spec("ncm", "high-speed", "microsoft", EDGE, SERIAL, "x")
    with pytest.raises(g.GadgetError):
        g.build_spec("dualsense", "high-speed", "sony", get_profile("xbox_elite"), SERIAL, "x")
