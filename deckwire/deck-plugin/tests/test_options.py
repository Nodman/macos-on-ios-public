"""Options are validated wherever they enter (options.json, the panel, the daemon's stdin),
so a malformed value falls back to its default instead of raising later, e.g. in the Deck
reader thread."""
import asyncio
import importlib
import json
import sys
import types

import pytest

from sdcd.options import DEFAULT_OPTIONS, validate


def test_defaults_are_valid():
    assert validate(DEFAULT_OPTIONS) == DEFAULT_OPTIONS
    assert DEFAULT_OPTIONS["mouse_back_buttons"] is False  # paddles stay controller buttons


@pytest.mark.parametrize("key,bad", [
    ("pointer_speed", "fast"), ("pointer_speed", None), ("pointer_speed", float("nan")),
    ("pointer_speed", True), ("scroll_invert", 1), ("scroll_invert", "yes"),
    ("pad_mode", "trackball"), ("toggle_chord", "steam"), ("usb_speed", "full-speed"),
    ("usb_identity", "apple"), ("usb_functions", "rndis"), ("usb_functions", 3),
    ("connection", "wifi"), ("profile", 7), ("usb_net", "no"),
])
def test_malformed_values_fall_back(key, bad):
    assert validate({key: bad}) == {key: DEFAULT_OPTIONS[key]}


def test_good_values_kept_and_unknown_dropped():
    out = validate({"pointer_speed": 2, "pad_mode": "mouse", "usb_functions": "mousekbd,ncm",
                    "toggle_chord": "off", "nonsense": 1})
    assert out == {"pointer_speed": 2.0, "pad_mode": "mouse", "usb_functions": "ncm,mousekbd",
                   "toggle_chord": "off"}


# ---- the Decky backend ------------------------------------------------------------------

@pytest.fixture
def plugin(tmp_path, monkeypatch):
    emitted = []

    async def emit(*a):
        emitted.append(a)
    decky = types.SimpleNamespace(DECKY_PLUGIN_SETTINGS_DIR=str(tmp_path), DECKY_PLUGIN_DIR=str(tmp_path),
                                  emit=emit, logger=types.SimpleNamespace(info=print, warning=print,
                                                                          error=print))
    monkeypatch.setitem(sys.modules, "decky", decky)
    monkeypatch.syspath_prepend(str(__import__("pathlib").Path(__file__).parent.parent))
    monkeypatch.delitem(sys.modules, "main", raising=False)
    main = importlib.import_module("main")
    p = main.Plugin()
    p.emitted = emitted
    yield p
    sys.modules.pop("main", None)


def test_backend_loads_a_corrupt_options_file(plugin, tmp_path):
    (tmp_path / "options.json").write_text(json.dumps(
        {"pointer_speed": "very", "pad_mode": "mouse", "toggle_chord": 5, "usb_speed": "warp"}))
    options = plugin._load_options()
    assert options["pointer_speed"] == DEFAULT_OPTIONS["pointer_speed"]
    assert options["pad_mode"] == "mouse"
    assert options["toggle_chord"] == DEFAULT_OPTIONS["toggle_chord"]
    assert options["usb_speed"] == DEFAULT_OPTIONS["usb_speed"]
    (tmp_path / "options.json").write_text("[1, 2]")
    assert plugin._load_options() == DEFAULT_OPTIONS


def test_backend_rejects_a_malformed_set_option(plugin):
    plugin.options = dict(DEFAULT_OPTIONS)
    plugin.state = plugin._idle_state()
    asyncio.run(plugin.set_option("pointer_speed", "warp"))
    assert plugin.options["pointer_speed"] == DEFAULT_OPTIONS["pointer_speed"]
    assert plugin.emitted and plugin.emitted[-1][0] == "error"
    asyncio.run(plugin.set_option("pointer_speed", 2))
    assert plugin.options["pointer_speed"] == 2
    asyncio.run(plugin.set_option("usb_speed", "high-speed"))  # saved for the next start
    assert plugin.options["usb_speed"] == "high-speed"
