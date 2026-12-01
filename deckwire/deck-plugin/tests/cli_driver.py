"""Runs bin/deckwire-gadget in its own process against the fake Deck (rig.py), so tests can
send it real signals. Usage: python3 cli_driver.py <rig root> <deckwire-gadget args...>"""
import importlib.machinery
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "py_modules")]

import rig as rig_mod  # noqa: E402


def main():
    root, argv = sys.argv[1], sys.argv[2:]
    rig = rig_mod.Rig(root)
    sys.modules.update(rig_mod.stub_modules())
    from sdcd import wired
    wired.OWNER_FILE, wired.STATE_FILE = rig.owner_file, rig.state_file
    loader = importlib.machinery.SourceFileLoader(
        "deckwire_gadget", os.path.join(HERE, "..", "bin", "deckwire-gadget"))
    spec = importlib.util.spec_from_loader("deckwire_gadget", loader)
    cli = importlib.util.module_from_spec(spec)
    loader.exec_module(cli)
    os.geteuid = lambda: 0  # this process only: lets the tests run unprivileged too
    if "--grab" in argv or "--shared" in argv:
        from sdcd import daemon
        rig.patch_daemon(daemon, setattr)
    else:
        wired.WiredStack = rig.stack_class()
    rig.event("ready")
    code = cli.main(argv)
    rig.event("exit", code)
    sys.exit(code)


if __name__ == "__main__":
    main()
