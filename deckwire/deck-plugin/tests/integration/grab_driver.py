"""Runs bin/deckwire-gadget unchanged, with ONE test-only difference: the Deck controller's
gamepad endpoint (sdcd.deck.GAMEPAD_EP, 0x83 on a real Steam Deck) is set from the
environment variable DECKWIRE_IT_DECK_EP, because the stand-in controller (fakedeck.py) is
a dummy_hcd gadget whose endpoint numbers dummy_hcd assigns. Everything else (usbhid unbind
and rebind, usbfs claim, control transfers, interrupt reads) is the plugin's own code.

Usage: DECKWIRE_IT_DECK_EP=0x85 python3 grab_driver.py up --grab ...
"""
import importlib.machinery
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(PLUGIN, "py_modules"))

from sdcd import deck  # noqa: E402

deck.GAMEPAD_EP = int(os.environ["DECKWIRE_IT_DECK_EP"], 0)
loader = importlib.machinery.SourceFileLoader("deckwire_gadget",
                                              os.path.join(PLUGIN, "bin", "deckwire-gadget"))
spec = importlib.util.spec_from_loader("deckwire_gadget", loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
sys.exit(cli.main(sys.argv[1:]))
