import importlib
import signal
import sys

import pytest

import rig as rig_mod


TEST_TIME_LIMIT = 30  # seconds; the whole suite takes a few


@pytest.fixture(autouse=True)
def _time_limit(request):
    """Every test is bounded: a hang (a thread waiting forever, a busy loop) fails the test
    with a traceback instead of blocking the suite. @pytest.mark.time_limit(s) changes it."""
    marker = request.node.get_closest_marker("time_limit")
    limit = marker.args[0] if marker else TEST_TIME_LIMIT

    def expired(signum, frame):
        raise TimeoutError(f"test ran over {limit} s")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(limit)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


@pytest.fixture(autouse=True)
def _no_real_run_dir(tmp_path, monkeypatch):
    """No test may claim or write the real /run/deckwire files."""
    from sdcd import firewall, wired
    monkeypatch.setattr(wired, "OWNER_FILE", str(tmp_path / "default-run/owner.json"))
    monkeypatch.setattr(wired, "STATE_FILE", str(tmp_path / "default-run/link.json"))
    monkeypatch.setattr(firewall, "RECORD_FILE", str(tmp_path / "default-run/firewall.json"))


@pytest.fixture
def daemon_mod(monkeypatch):
    """sdcd.daemon imported with dbus and gi stubbed (they exist only on the Deck)."""
    for name, mod in rig_mod.stub_modules().items():
        monkeypatch.setitem(sys.modules, name, mod)
    for name in ("sdcd.daemon", "sdcd.bluez"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    mod = importlib.import_module("sdcd.daemon")
    yield mod
    for name in ("sdcd.daemon", "sdcd.bluez"):
        sys.modules.pop(name, None)


@pytest.fixture
def rig(tmp_path):
    return rig_mod.Rig(str(tmp_path / "deck"))
