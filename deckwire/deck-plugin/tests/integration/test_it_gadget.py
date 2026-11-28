"""The composite gadget on a real kernel: build, bind, what the host enumerates, status, down.

Proves: configfs accepts the plugin's attributes in the plugin's order; libcomposite binds the
gadget to a UDC; Linux's USB host stack enumerates it with the descriptors asserted below at
the negotiated speed; `status` reports what sysfs says; teardown leaves nothing; failures and
signals clean up. dummy_hcd is not the Deck's dwc3: endpoint budget, SuperSpeed link training
and a macOS host are not tested here.
"""
import json
import os
import signal

import pytest

import kit

SETS = ["dualsense", "ncm,dualsense", "ncm,dualsense,mousekbd", "ncm"]
EDGE_VID, EDGE_PID = 0x054C, 0x0DF2
NEUTRAL_VID, NEUTRAL_PID = 0x1D6B, 0x0104
# speed option -> (sysfs `speed` on the host side, UDC current_speed, bcdUSB the host sees)
# The bcdUSB the plugin writes is not what the host sees: composite.c sets it from the speed
# actually connected at, on a SuperSpeed-capable controller (dummy_hcd here, dwc3 on the Deck)
# 0x0320 at SuperSpeed and 0x0210 at high speed (0x0200/0x0201 only on USB 2 controllers).
# dummy_hcd stops at SuperSpeed (5 Gb/s), so super-speed-plus connects at super-speed.
SPEEDS = {"high-speed": ("480", "high-speed", 0x0210),
          "super-speed": ("5000", "super-speed", 0x0320),
          "super-speed-plus": ("5000", "super-speed", 0x0320)}
HID, CDC, CDC_DATA = 3, 2, 10


def expected_interfaces(functions: str) -> list[tuple]:
    out = []
    names = functions.split(",")
    if "dualsense" in names:
        out.append(("dualsense", HID))
    if "mousekbd" in names:
        out.append(("mousekbd", HID))
    if "ncm" in names:
        out += [("ncm", CDC), ("ncm-data", CDC_DATA)]
    return out


@pytest.mark.parametrize("speed", list(SPEEDS))
@pytest.mark.parametrize("identity", ["sony", "neutral"])
@pytest.mark.parametrize("functions", SETS)
def test_up_enumerates_and_down_leaves_nothing(functions, identity, speed):
    vid, pid = (EDGE_VID, EDGE_PID) if identity == "sony" else (NEUTRAL_VID, NEUTRAL_PID)
    tag = f"{functions.replace(',', '+')}-{identity}-{speed}"
    with kit.Up("--functions", functions, "--identity", identity, "--speed", speed) as up:
        first = up.wait_started()
        dev = kit.host_device(vid, pid)
        assert dev, f"the host never enumerated {vid:04x}:{pid:04x}:\n{up.stderr()}"
        host_speed, udc_speed, bcd = SPEEDS[speed]

        # --- the host's view: descriptors as enumerated ---------------------------------
        desc = kit.parse_descriptors(dev)
        kit.save(f"lsusb-{tag}.txt", kit.sh("lsusb", "-v", "-d", f"{vid:04x}:{pid:04x}",
                                            check=False).stdout)
        strings = kit.usb_strings(dev)
        assert strings["speed"] == host_speed
        assert desc["bcdUSB"] == bcd
        assert (desc["idVendor"], desc["idProduct"]) == (vid, pid)
        if "ncm" in functions:
            assert (desc["class"], desc["subclass"], desc["protocol"]) == (0xEF, 0x02, 0x01)
            iads = desc["configs"][0]["iads"]
            ncm_first = len(expected_interfaces(functions)) - 2
            assert [(i["first"], i["count"], i["class"], i["subclass"]) for i in iads] == \
                [(ncm_first, 2, CDC, 0x0D)], iads
        else:
            assert desc["class"] == 0 and desc["configs"][0]["iads"] == []
        if identity == "sony":
            assert strings["manufacturer"] == "Sony Interactive Entertainment"
            assert strings["product"] == "DualSense Edge Wireless Controller"
        else:
            assert strings["manufacturer"] == "deckwire"
            assert strings["product"] == "deckwire composite device"
        assert strings["serial"]  # empty serial numbers upset Windows
        assert len(desc["configs"]) == 1

        # interfaces, in order: the DualSense stays interface 0, as upstream
        want = expected_interfaces(functions)
        got = kit.interfaces(desc)
        assert [i["class"] for i in got] == [c for _, c in want]
        by_name = dict(zip([n for n, _ in want], got))
        frame_us = 125  # high speed and SuperSpeed count bInterval in 125 us microframes
        if "dualsense" in by_name:
            ds = by_name["dualsense"]
            eps = ds["endpoints"]
            assert [(e["address"] & 0x80, e["attributes"] & 3) for e in eps] == [(0x80, 3), (0, 3)]
            assert all(e["max_packet"] == 64 for e in eps)
            assert all(2 ** (e["interval"] - 1) * frame_us == 1000 for e in eps)  # 1 ms
        if "mousekbd" in by_name:
            mk = by_name["mousekbd"]
            # no_out_endpoint: one interrupt IN endpoint only; LEDs come over endpoint 0
            assert [(e["address"] & 0x80, e["attributes"] & 3) for e in mk["endpoints"]] == [(0x80, 3)]
            assert mk["endpoints"][0]["max_packet"] == 10
            assert 2 ** (mk["endpoints"][0]["interval"] - 1) * frame_us == 1000
        if "ncm" in by_name:
            assert by_name["ncm"]["subclass"] == 0x0D  # NCM
            data_alts = [i for i in kit.interfaces(desc, alt=None) if i["class"] == CDC_DATA]
            assert [i["num_endpoints"] for i in data_alts] == [0, 2]  # alt 0 idle, alt 1 bulk
            bulk = data_alts[1]["endpoints"]
            assert {e["attributes"] & 3 for e in bulk} == {2}
            assert {e["max_packet"] for e in bulk} == {1024 if host_speed == "5000" else 512}
            assert kit.wait_for(lambda: kit.interface_driver(dev, len(want) - 2) == "cdc_ncm", 10)

        # --- the plugin's view -------------------------------------------------------------
        st = kit.status()
        kit.save(f"status-{tag}.json", json.dumps(st, indent=2))
        assert st["gadget"] is True and st["udc"] == kit.UDC
        assert st["functions"] == [f for f in ("ncm", "dualsense", "mousekbd") if f in functions]
        assert st["udc_state"] == "configured"
        assert st["speed"] == udc_speed and st["max_speed"] == speed
        assert st["udc_max_speed"] == "super-speed"
        assert st["owner"] == "deckwire-gadget" and st["owner_pid"] == up.proc.pid
        assert first["speed"] == udc_speed and first["udc_state"] == "configured"
        assert first["gadget"]["vendor_id"] == f"{vid:04x}"
        if "ncm" in functions:
            assert st["ncm_ifname"] == "usb0"  # nothing renamed the gadget's interface
            assert st["net"]["deck_ip"] == "10.77.90.1" and st["net"]["mac_ip"] == "10.77.90.2"
            assert "10.77.90.1/30" in kit.sh("ip", "-br", "addr", "show", "usb0").stdout
            assert os.path.exists(kit.NM_CONF)
        human = kit.cli("status", check=True).stdout
        assert udc_speed in human
        # every HID function's /dev/hidgN exists and is the one configfs names
        for fn in ("dualsense", "mousekbd"):
            if fn in functions:
                assert os.path.exists(kit.hidg_for(fn))

        assert kit.cli("down", check=True).returncode == 0
        assert up.proc.wait(20) == 0  # `down` stopped the owner, which cleaned up
    assert kit.host_gone(dev)
    kit.assert_clean()
    assert kit.status()["gadget"] is False


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_signal_cleans_up(sig):
    with kit.Up() as up:
        up.wait_started()
        dev = kit.host_device(EDGE_VID, EDGE_PID)
        assert dev
        assert up.stop(sig) == 0
    assert kit.host_gone(dev)
    kit.assert_clean()


def test_second_instance_is_refused_and_the_first_keeps_working():
    with kit.Up("--functions", "ncm,dualsense") as first:
        first.wait_started()
        dev = kit.host_device(EDGE_VID, EDGE_PID)
        second = kit.cli("up", "--functions", "ncm", timeout=60)
        assert second.returncode == 1
        assert "in use by deckwire-gadget" in second.stdout
        assert first.proc.poll() is None
        st = kit.status()
        assert st["udc_state"] == "configured" and st["owner_pid"] == first.proc.pid
        assert os.path.exists(dev) and os.path.exists(kit.NM_CONF)
        assert first.stop() == 0
    kit.assert_clean()


def test_build_failing_half_way_leaves_nothing():
    """Binding fails after the gadget is built, its NetworkManager file written and the
    network prepared: another gadget holds the UDC (as Deck as Controller's would)."""
    blocker = kit.CONFIGFS + "/deckwire_it_blocker"
    os.mkdir(blocker)
    try:
        os.mkdir(blocker + "/configs/c.1")
        os.mkdir(blocker + "/functions/hid.x")
        kit.write(blocker + "/functions/hid.x/report_length", "8")
        with open(blocker + "/functions/hid.x/report_desc", "wb") as f:
            f.write(bytes([0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0xC0]))
        os.symlink(blocker + "/functions/hid.x", blocker + "/configs/c.1/hid.x")
        kit.write(blocker + "/UDC", kit.UDC)
        r = kit.cli("up", timeout=60)
        assert r.returncode == 1
        assert "in use by the gadget 'deckwire_it_blocker'" in r.stdout
        assert os.listdir(kit.CONFIGFS) == ["deckwire_it_blocker"]  # theirs is untouched
        assert kit.read(blocker + "/UDC") == kit.UDC
    finally:
        from sdcd import gadget as g
        g.Gadget(name="deckwire_it_blocker").teardown()
    kit.assert_clean()


def test_kernel_refusing_a_value_cleans_up(tmp_path):
    """configfs refuses a write half way through the build (an NCM address the kernel can't
    parse, injected by a wrapper): everything built before it is removed."""
    driver = tmp_path / "bad_mac.py"
    driver.write_text(
        "import sys, importlib.machinery, importlib.util\n"
        f"sys.path.insert(0, {os.path.join(kit.PLUGIN, 'py_modules')!r})\n"
        "from sdcd import gadget\n"
        "real = gadget.ncm_macs\n"
        "gadget.ncm_macs = lambda serial: ('zz:not:a:mac', real(serial)[1])\n"
        f"loader = importlib.machinery.SourceFileLoader('cli', {kit.CLI!r})\n"
        "spec = importlib.util.spec_from_loader('cli', loader)\n"
        "cli = importlib.util.module_from_spec(spec)\n"
        "loader.exec_module(cli)\n"
        "sys.exit(cli.main(sys.argv[1:]))\n")
    r = kit.sh("python3", str(driver), "up", check=False, timeout=60)
    assert r.returncode == 1, r.stdout
    assert "Invalid argument" in r.stdout
    kit.assert_clean()
