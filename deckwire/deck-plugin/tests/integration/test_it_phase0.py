"""The Deck-side Phase 0 scripts (phase0/test3-gadget) against a live dummy_hcd gadget.

Proves: deck_snapshot.sh finds and records the gadget, the UDC, the network and the plugin's
status as they really look in sysfs/configfs; deck_power_log.sh runs and summarises with the
power supplies a machine really has (the VM has none, so a fake /sys tree with the Deck's
supply names stands in; the Deck's own readings are not tested).
"""
import glob
import json
import os

import kit


def test_deck_snapshot_records_the_live_gadget(tmp_path):
    script = os.path.join(kit.PHASE0, "deck_snapshot.sh")
    with kit.Up("--functions", "ncm,dualsense,mousekbd", "--identity", "sony") as up:
        up.wait_started()
        assert kit.host_device(0x054C, 0x0DF2)
        r = kit.sh("bash", script, "it-ncm-super", "--out", str(tmp_path), check=False, timeout=120)
        kit.save("deck_snapshot-stdout.txt", r.stdout)
        assert r.returncode == 0, r.stdout
        (run,) = glob.glob(str(tmp_path / "*-it-ncm-super-deck"))
        files = {n: open(os.path.join(run, n), errors="replace").read() for n in os.listdir(run)}
        for name, text in files.items():
            kit.save(f"deck_snapshot-{name}", text)
        summary = files["summary.txt"]
        assert "dummy_udc.0: state=configured current_speed=super-speed maximum_speed=super-speed" in summary
        assert "gadget deckwire: idVendor=0x054c idProduct=0x0df2 max_speed=super-speed-plus UDC=dummy_udc.0" in summary
        assert "hid.dualsense" in summary and "hid.mousekbd" in summary and "ncm.usb0" in summary
        assert "10.77.90.1/30" in summary
        status = json.loads(files["gadget_status.json"])
        assert status["owner"] == "deckwire-gadget" and status["speed"] == "super-speed"
        assert "speed: super-speed" in files["gadget_status.txt"]
        cfg = files["configfs.txt"]
        assert "function link: hid.dualsense" in cfg and "function link: ncm.usb0" in cfg
        assert "ifname: usb0" in cfg and "no_out_endpoint: 1" in cfg
        assert "report_desc: (hex)  05 01" in cfg and "\ufffd" not in cfg  # readable text
        assert "== gadget netdev usb0" in files["net.txt"]
        assert "configfs-gadget" in files["kernel.txt"] or "deckwire" in files["kernel.txt"], \
            files["kernel.txt"][-2000:]


def test_deck_snapshot_without_a_gadget(tmp_path):
    script = os.path.join(kit.PHASE0, "deck_snapshot.sh")
    r = kit.sh("bash", script, "nothing", "--out", str(tmp_path), check=False, timeout=120)
    assert r.returncode == 0, r.stdout
    (run,) = glob.glob(str(tmp_path / "*-nothing-deck"))
    assert "gadget: not present" in open(os.path.join(run, "gadget_status.txt")).read()
    assert "no gadget configured" in open(os.path.join(run, "configfs.txt")).read()


def test_deck_power_log_runs_and_summarises(tmp_path):
    """While the gadget is up, as on the Deck. The supply readings come from a fake tree with
    the Deck's names (BAT1, ADP1); this checks the script, not the Deck's charging."""
    root = tmp_path / "power_supply"
    for name, values in (("BAT1", {"type": "Battery", "status": "Charging", "capacity": "80",
                                   "voltage_now": "8000000", "current_now": "1000000"}),
                         ("ADP1", {"type": "Mains", "online": "1"})):
        d = root / name
        d.mkdir(parents=True)
        for k, v in values.items():
            (d / k).write_text(v + "\n")
    script = os.path.join(kit.PHASE0, "deck_power_log.sh")
    with kit.Up("--functions", "ncm", "--identity", "neutral") as up:
        up.wait_started()
        r = kit.sh("bash", script, "--minutes", "1", "--interval", "5", "--label", "it",
                   "--out", str(tmp_path / "out"), check=False, timeout=150,
                   env={**os.environ, "POWER_SUPPLY_ROOT": str(root)})
    kit.save("deck_power_log-stdout.txt", r.stdout)
    assert r.returncode == 0, r.stdout
    (run,) = glob.glob(str(tmp_path / "out" / "*-power-it"))
    assert open(os.path.join(run, "power.csv")).readline().startswith("time,elapsed_s,")
    summary = open(os.path.join(run, "summary.txt")).read()
    kit.save("deck_power_log-summary.txt", summary)
    assert "BAT1: capacity 80.0% -> 80.0%" in summary and "Charging x" in summary, summary
    assert "ADP1: online values seen" in summary
