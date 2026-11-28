"""Daemon.run() end to end on the fake Deck (tests/rig.py), for every way it can end.

Invariant after any exit path (Rig.assert_clean): the controller was given back to usbhid
and released, the gadget is gone, the address and NetworkManager file are removed, the
cable is no longer claimed, and in USB mode Bluetooth was never touched.
"""
import io
import json
import os
import signal
import subprocess
import threading

import pytest

from fakes import raw_report
from rig import Rig, wait_for
from sdcd import wired


class Running:
    def __init__(self, daemon, thread, handlers, stdin_w):
        self.daemon, self.thread, self.handlers, self.stdin_w = daemon, thread, handlers, stdin_w

    def join(self):
        self.thread.join(timeout=10)
        assert not self.thread.is_alive(), "the daemon didn't stop"


def start(daemon_mod, rig, monkeypatch, tmp_path, commands=False, grab=True, stdout=None, **options):
    rig.patch_daemon(daemon_mod, monkeypatch.setattr)
    handlers = {}
    monkeypatch.setattr(daemon_mod.signal, "signal", lambda sig, h: handlers.__setitem__(sig, h))
    monkeypatch.setattr(daemon_mod.sys, "stdout", stdout or io.StringIO())
    r, w = os.pipe()
    monkeypatch.setattr(daemon_mod.sys, "stdin", os.fdopen(r))
    d = daemon_mod.Daemon(str(tmp_path / "settings"), {"connection": "usb", **options},
                          commands=commands, grab=grab)
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    return Running(d, t, handlers, w)


def names(rig):
    return [e[0] for e in rig.events()]


def session_up(rig):
    assert wait_for(lambda: "grab" in names(rig)), rig.events()


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
@pytest.mark.parametrize("commands", [False, True])
def test_signals_clean_up(daemon_mod, rig, monkeypatch, tmp_path, sig, commands):
    run = start(daemon_mod, rig, monkeypatch, tmp_path, commands=commands)
    session_up(rig)
    assert os.path.exists(rig.owner_file) and os.listdir(rig.fs.gadgets) == ["deckwire"]
    assert set(run.handlers) >= {signal.SIGTERM, signal.SIGINT, signal.SIGHUP}
    run.handlers[sig](sig, None)
    run.join()
    rig.assert_clean()
    assert run.daemon.stop_reason in ("terminated", "interrupted", "hangup")


def test_stop_command_and_plugin_gone(daemon_mod, rig, monkeypatch, tmp_path):
    run = start(daemon_mod, rig, monkeypatch, tmp_path, commands=True)
    session_up(rig)
    os.write(run.stdin_w, b'{"cmd": "stop"}\n')
    run.join()
    rig.assert_clean()
    assert run.daemon.stop_reason == "stopped"


def test_plugin_gone_stdin_eof(daemon_mod, rig, monkeypatch, tmp_path):
    run = start(daemon_mod, rig, monkeypatch, tmp_path, commands=True)
    session_up(rig)
    os.close(run.stdin_w)
    run.join()
    rig.assert_clean()
    assert run.daemon.stop_reason == "plugin went away"


def test_hold_qam_escape(daemon_mod, rig, monkeypatch, tmp_path):
    monkeypatch.setattr(daemon_mod, "QAM_HOLD_STOP", 0.1)
    rig.deck_script = [raw_report(qam=True)] * 200
    run = start(daemon_mod, rig, monkeypatch, tmp_path)
    run.join()
    rig.assert_clean()
    assert run.daemon.stop_reason == "stopped from the Deck"


class BrokenStdout:
    def write(self, s):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        raise BrokenPipeError(32, "Broken pipe")


def test_broken_stdout_does_not_kill_the_reader(daemon_mod, rig, monkeypatch, tmp_path):
    """ssh dropped / plugin pipe gone: emit() fails on every call, yet the Deck reader keeps
    running, so hold-⋯ still stops and everything is cleaned up."""
    monkeypatch.setattr(daemon_mod, "QAM_HOLD_STOP", 0.1)
    rig.deck_script = [raw_report()] * 20 + [raw_report(qam=True)] * 200
    run = start(daemon_mod, rig, monkeypatch, tmp_path, stdout=BrokenStdout())
    run.join()
    rig.assert_clean()
    assert run.daemon.stop_reason == "stopped from the Deck"


def test_reader_crash_gives_the_controller_back(daemon_mod, rig, monkeypatch, tmp_path):
    rig.deck_script = [None] * 5 + ["crash"]
    run = start(daemon_mod, rig, monkeypatch, tmp_path)
    assert wait_for(lambda: "crash" in names(rig))
    # the session ends at once and releases the controller (then reconnects: the host is still there)
    assert wait_for(lambda: "release" in names(rig)[names(rig).index("crash"):]), rig.events()
    run.handlers[signal.SIGTERM](signal.SIGTERM, None)
    run.join()
    rig.assert_clean()


def test_startup_failure_cleans_up(daemon_mod, tmp_path, monkeypatch):
    rig = Rig(str(tmp_path / "deck"), udc=False)  # USB mode off
    run = start(daemon_mod, rig, monkeypatch, tmp_path)
    run.join()
    assert run.daemon.stop_reason.startswith("error: USB mode is off")
    rig.assert_clean(grabbed=False)
    assert rig.fs.log == []


def test_without_grab_never_touches_the_controller(daemon_mod, rig, monkeypatch, tmp_path):
    run = start(daemon_mod, rig, monkeypatch, tmp_path, grab=False)
    assert wait_for(lambda: ("dhcp", "start", "usb0") in rig.events())
    run.handlers[signal.SIGHUP](signal.SIGHUP, None)
    run.join()
    assert "grab" not in names(rig)
    rig.assert_clean(grabbed=False)


def test_second_instance_refused_and_leaves_the_first_alone(daemon_mod, rig, monkeypatch, tmp_path):
    """Another deckwire process owns the cable: this one must not build, bind or clean up."""
    other = subprocess.Popen(["sleep", "30"])
    try:
        os.makedirs(os.path.dirname(rig.owner_file))
        with open(rig.owner_file, "w") as f:
            json.dump({"pid": other.pid, "start": wired._start_time(other.pid),
                       "who": "deckwire-gadget", "controller": True}, f)
        nm_conf = os.path.join(rig.nm_dir, "90-deckwire-usb.conf")
        os.makedirs(rig.nm_dir)
        with open(nm_conf, "w") as f:
            f.write("theirs")
        run = start(daemon_mod, rig, monkeypatch, tmp_path)
        run.join()
        assert "in use by deckwire-gadget" in run.daemon.stop_reason
        assert rig.fs.log == []  # nothing built or torn down
        assert open(nm_conf).read() == "theirs"
        assert wired.read_owner(rig.owner_file)["pid"] == other.pid
    finally:
        other.kill()
        other.wait()


def test_bluetooth_mode_sets_up_and_restores_bluez(daemon_mod, rig, monkeypatch, tmp_path):
    """The regression: Bluetooth setup belongs to the Bluetooth branch of run()."""
    rig.patch_daemon(daemon_mod, monkeypatch.setattr)
    monkeypatch.setattr(daemon_mod.signal, "signal", lambda *a: None)
    monkeypatch.setattr(daemon_mod.sys, "stdout", io.StringIO())
    r, w = os.pipe()
    monkeypatch.setattr(daemon_mod.sys, "stdin", os.fdopen(r))
    d = daemon_mod.Daemon(str(tmp_path / "settings"), {"connection": "bluetooth"})
    d._listen_loop = d._reconnect_loop = lambda: None  # no L2CAP sockets in a container
    t = threading.Thread(target=d.run, daemon=True)
    t.start()
    assert wait_for(lambda: ("bluez", "open_pairing") in rig.events())
    assert d.adapter is not None
    os.write(w, b'{"cmd": "stop"}\n')
    t.join(timeout=10)
    assert [e for e in rig.events() if e[0] == "bluez"] == [
        ("bluez", "enter_gamepad_mode"), ("bluez", "Adapter"), ("bluez", "open_pairing"),
        ("bluez", "restore_stock")]
    assert rig.fs.log == []  # no gadget in Bluetooth mode
