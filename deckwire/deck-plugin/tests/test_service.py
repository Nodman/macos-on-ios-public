"""scripts/deckwire-service.py: the boot service's unit, its config file and the code copy;
and `deckwire-gadget down --keep-plugin`, which the unit stops with."""
import importlib.machinery
import importlib.util
import os
import stat

import pytest

from fakes import OtherOwner
from sdcd import wired
from test_cli import cli  # noqa: F401  (fixture)

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "deckwire-service.py")


@pytest.fixture(scope="module")
def svc():
    loader = importlib.machinery.SourceFileLoader("deckwire_service", SCRIPT)
    spec = importlib.util.spec_from_loader("deckwire_service", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_unit_text(svc):
    unit = svc.unit_text()
    lines = unit.splitlines()
    cli_cmd = "/usr/bin/python3 -I -B /var/lib/deckwire/app/bin/deckwire-gadget"
    assert f"ExecStart={cli_cmd} up $DECKWIRE_UP_ARGS" in lines  # unbraced: split into words
    assert f"ExecStop={cli_cmd} down --keep-plugin" in lines
    assert "EnvironmentFile=/etc/deckwire/cable.env" in lines
    assert "Restart=on-failure" in lines and "WantedBy=multi-user.target" in lines
    assert "After=firewalld.service NetworkManager.service" in lines
    assert "/home" not in unit  # nothing runs from the user's folder


def test_config_round_trip(svc):
    text = svc.config_text(svc.DEFAULT_ARGS)
    assert svc.parse_config(text) == ["--functions", "ncm,dualsense", "--shared",
                                      "--mask", "l4,r4,l5,r5"]
    assert svc.parse_config('# x\n\nDECKWIRE_UP_ARGS="--shared --no-net"\n') == ["--shared",
                                                                                 "--no-net"]
    assert svc.parse_config("DECKWIRE_UP_ARGS=\n") == []
    with pytest.raises(ValueError, match="missing"):
        svc.parse_config("OTHER=1\n")


def test_check_args(svc):
    assert svc.check_args(svc.DEFAULT_ARGS.split()) is None
    assert svc.check_args([]) is None
    assert "not valid" in svc.check_args(["--shared", "--mask", "steam"])
    assert "not valid" in svc.check_args(["--grab", "--shared"])
    assert "systemd" in svc.check_args(["--functions", "$HOME"])


def test_copy_app(svc, tmp_path):
    app = tmp_path / "var/lib/deckwire/app"
    svc.copy_app(app_dir=str(app), owner=None)
    assert (app / "bin/deckwire-gadget").is_file()
    assert (app / "py_modules/sdcd/deck.py").is_file()
    assert not list(app.rglob("__pycache__")) and not list(app.rglob("*.pyc"))
    for path in [app, *app.rglob("*")]:
        mode = path.stat().st_mode
        assert not mode & (stat.S_IWGRP | stat.S_IWOTH), path
    assert os.access(app / "bin/deckwire-gadget", os.X_OK)
    (app / "py_modules/stale.py").write_text("")
    svc.copy_app(app_dir=str(app), owner=None)  # a re-install replaces the whole copy
    assert not (app / "py_modules/stale.py").exists()
    assert sorted(os.listdir(app.parent)) == ["app"]


def test_show_and_root_check(svc, monkeypatch, capsys):
    assert svc.main(["show"]) == 0
    assert "deckwire-gadget up" in capsys.readouterr().out
    monkeypatch.setattr(svc.os, "geteuid", lambda: 1000)
    assert svc.main(["install"]) == 1


def test_down_keep_plugin_leaves_the_plugin_alone(cli, monkeypatch):  # noqa: F811
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    restored = []
    monkeypatch.setattr(wired, "restore", lambda **k: restored.append(1))
    with OtherOwner(wired.OWNER_FILE, wired.PLUGIN_WHO) as plugin:
        assert cli.main(["down", "--keep-plugin"]) == 0
        assert plugin.proc.poll() is None and restored == []
        assert wired.live_owner()["pid"] == plugin.pid


def test_down_keep_plugin_still_stops_up(cli, monkeypatch):  # noqa: F811
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(wired, "restore", lambda **k: None)
    with OtherOwner(wired.OWNER_FILE, "deckwire-gadget") as up:
        assert cli.main(["down", "--keep-plugin"]) == 0
        assert up.proc.wait(5) is not None
