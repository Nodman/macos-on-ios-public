"""Real-kernel integration tests: the plugin's own code driving a real Linux USB gadget stack.

They run as root, build USB gadgets, reconfigure networking and load nothing themselves, so
they are skipped unless ALL of these hold:

- DECKWIRE_IT=1 is set (tests/integration/vm/run-vm.sh sets it inside its VM);
- the process runs as root;
- it is inside the throwaway test VM (/etc/deckwire-it-vm, written by build-rootfs.sh), or
  DECKWIRE_IT_ALLOW_HOST=1 says the machine may be reconfigured;
- dummy_hcd is loaded with two controllers (`modprobe dummy_hcd is_super_speed=1 num=2`),
  no other USB device controller exists (the plugin binds to the first one it finds), and
  no other gadget is configured;
- without DECKWIRE_IT_ALLOW_HOST=1: no USB device is attached to a real host controller,
  i.e. nothing a test could disturb.

The normal `pytest` run therefore stays hardware-free: everything here is skipped.
"""
import glob
import os
import subprocess

import pytest

import kit

TIME_LIMIT = 300  # seconds per test; emulated (TCG) VMs are slow


def _refusal() -> str | None:
    if os.environ.get("DECKWIRE_IT") != "1":
        return "real-kernel integration tests: set DECKWIRE_IT=1 (tests/integration/vm/run-vm.sh does)"
    if os.geteuid() != 0:
        return "real-kernel integration tests need root"
    allow_host = os.environ.get("DECKWIRE_IT_ALLOW_HOST") == "1"
    if not os.path.exists("/etc/deckwire-it-vm") and not allow_host:
        return ("refusing to reconfigure USB and networking outside the deckwire test VM "
                "(set DECKWIRE_IT_ALLOW_HOST=1 to run on this machine anyway)")
    udcs = sorted(os.listdir("/sys/class/udc")) if os.path.isdir("/sys/class/udc") else []
    if udcs[:2] != [kit.UDC, kit.DECK_UDC]:
        return f"needs `modprobe dummy_hcd is_super_speed=1 num=2` (UDCs now: {udcs or 'none'})"
    others = [u for u in udcs if not u.startswith("dummy_udc.")]
    if others:
        return f"a real USB device controller is present ({others}); the plugin would bind it"
    if os.path.isdir(kit.CONFIGFS) and [g for g in os.listdir(kit.CONFIGFS)
                                        if g not in ("deckwire", "deckwire_it_deck")]:
        return f"other USB gadgets are configured: {os.listdir(kit.CONFIGFS)}"
    if not allow_host:
        real = [d for d in glob.glob("/sys/bus/usb/devices/*-*")
                if ":" not in os.path.basename(d) and "dummy_hcd" not in os.path.realpath(d)]
        if real:
            return f"real USB devices are attached ({real}); set DECKWIRE_IT_ALLOW_HOST=1"
    return None


REFUSAL = _refusal()


def pytest_collection_modifyitems(config, items):
    here = os.path.dirname(os.path.abspath(__file__))
    for item in items:
        if not str(item.fspath).startswith(here):
            continue
        if REFUSAL:
            item.add_marker(pytest.mark.skip(reason=REFUSAL))
        else:
            item.add_marker(pytest.mark.time_limit(TIME_LIMIT))


@pytest.fixture(autouse=True)
def _real_run_dir(monkeypatch):
    """The suite's top conftest points the plugin's /run files at a temp dir for in-process
    unit tests; here the plugin runs for real, so put them back."""
    from sdcd import firewall, wired
    monkeypatch.setattr(wired, "OWNER_FILE", os.path.join(wired.STATE_DIR, "owner.json"))
    monkeypatch.setattr(wired, "STATE_FILE", os.path.join(wired.STATE_DIR, "link.json"))
    monkeypatch.setattr(firewall, "RECORD_FILE", os.path.join(wired.STATE_DIR, "firewall.json"))


@pytest.fixture(autouse=True)
def clean_slate(request):
    """Every test starts and must end with nothing of deckwire's around."""
    _force_clean()
    mark = kit.kmsg_mark(f"start {request.node.name}")
    yield
    kit.save(f"dmesg-{request.node.name}.txt", kit.dmesg_since(mark))
    leftovers = None
    try:
        kit.assert_clean()
    except AssertionError as e:
        leftovers = str(e)
    _force_clean()
    if leftovers:
        pytest.fail(f"the test left state behind: {leftovers}")


def _force_clean():
    subprocess.run(["pkill", "-f", "deckwire-gadget"], check=False)
    subprocess.run(["pkill", "-f", "grab_driver.py"], check=False)
    subprocess.run(["pkill", "-x", "dhcpcd"], check=False)
    kit.cli("down", timeout=60)
    from fakedeck import FakeDeckController
    FakeDeckController.remove_leftover()
    for name in ("mac",):
        subprocess.run(["ip", "netns", "del", name], check=False, capture_output=True)
    # a test that stopped half way may have left its systemd-networkd running
    subprocess.run(["pkill", "-f", "ip netns exec mac /usr/lib/systemd/systemd-networkd"],
                   check=False)
