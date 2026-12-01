#!/usr/bin/env python3
"""Install deckwire's cable as a system service that starts at boot, or remove it.

  sudo python3 scripts/deckwire-service.py install [--args "UP ARGS"]
  sudo python3 scripts/deckwire-service.py uninstall [--purge]
  python3 scripts/deckwire-service.py show

install copies bin/ and py_modules/ to APP_DIR (root-owned, survives SteamOS updates), writes
the unit and, if missing, the config file, then enables and starts the unit. Run it again to
update the copy. Change the `up` arguments in CONFIG_FILE, then
`sudo systemctl restart deckwire-cable`. uninstall stops and removes the unit and the copy;
--purge also removes the config file.
"""
import argparse
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys

UNIT_NAME = "deckwire-cable.service"
UNIT_FILE = f"/etc/systemd/system/{UNIT_NAME}"
CONFIG_DIR = "/etc/deckwire"
CONFIG_FILE = f"{CONFIG_DIR}/cable.env"
VAR_DIR = "/var/lib/deckwire"
APP_DIR = f"{VAR_DIR}/app"
PYTHON = "/usr/bin/python3"
ARGS_KEY = "DECKWIRE_UP_ARGS"
DEFAULT_ARGS = "--functions ncm,dualsense --shared --mask l4,r4,l5,r5"
# The transient unit of the manual `sudo systemd-run --unit=deckwire-gadget ...` line.
OLD_UNIT = "deckwire-gadget.service"
SOURCE = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def unit_text(app_dir: str = APP_DIR, config_file: str = CONFIG_FILE,
              python: str = PYTHON) -> str:
    cli = f"{python} -I -B {app_dir}/bin/deckwire-gadget"
    return f"""[Unit]
Description=deckwire: USB cable to the Mac (network and controller)
# The firewall and NetworkManager must be up first: the cable's interface is set up once.
After=firewalld.service NetworkManager.service

[Service]
Type=simple
EnvironmentFile={config_file}
ExecStart={cli} up ${ARGS_KEY}
ExecStop={cli} down --keep-plugin
# A refused start (USB mode off, the Decky plugin owns the cable) is retried.
Restart=on-failure
RestartSec=10
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
"""


def config_text(args: str) -> str:
    return (f"# deckwire cable service: arguments for `deckwire-gadget up`.\n"
            f"# After a change: sudo systemctl restart {UNIT_NAME.removesuffix('.service')}\n"
            f"{ARGS_KEY}={args}\n")


def parse_config(text: str) -> list[str]:
    """The `up` arguments in a config file, split as systemd splits an unbraced $VAR.
    Raises ValueError if the key is missing."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key != ARGS_KEY:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value.split()
    raise ValueError(f"{ARGS_KEY}= is missing")


def load_cli(source: str = SOURCE):
    path = os.path.join(source, "bin", "deckwire-gadget")
    loader = importlib.machinery.SourceFileLoader("deckwire_gadget", path)
    spec = importlib.util.spec_from_loader("deckwire_gadget", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def check_args(args: list[str], source: str = SOURCE) -> str | None:
    """None if `deckwire-gadget up ARGS` parses, else why not."""
    if any("$" in a or "\\" in a for a in args):
        return "no $ or \\ in the arguments (systemd would expand them)"
    try:
        load_cli(source).parse_args(["up", *args])
    except SystemExit:
        return f"`deckwire-gadget up {' '.join(args)}` is not valid (see the message above)"
    return None


def _ignore(_dir, names):
    return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]


def copy_app(source: str = SOURCE, app_dir: str = APP_DIR, owner: tuple | None = (0, 0)):
    """Replace app_dir with bin/ and py_modules/ from source: root-owned, nothing writable by
    group or others. owner None (tests) skips chown."""
    parent = os.path.dirname(app_dir)
    os.makedirs(parent, mode=0o755, exist_ok=True)
    _secure(parent, 0o755, owner)
    stage, old = f"{app_dir}.new", f"{app_dir}.old"
    for path in (stage, old):
        shutil.rmtree(path, ignore_errors=True)
    os.mkdir(stage, 0o755)
    for name in ("bin", "py_modules"):
        shutil.copytree(os.path.join(source, name), os.path.join(stage, name), ignore=_ignore,
                        symlinks=False)
    for root, dirs, files in os.walk(stage):
        _secure(root, 0o755, owner)
        for f in files:
            path = os.path.join(root, f)
            _secure(path, 0o755 if root.endswith(os.sep + "bin") else 0o644, owner)
    if os.path.exists(app_dir):
        os.rename(app_dir, old)
    os.rename(stage, app_dir)
    shutil.rmtree(old, ignore_errors=True)


def _secure(path: str, mode: int, owner: tuple | None):
    if owner is not None:
        os.chown(path, *owner, follow_symlinks=False)
    os.chmod(path, mode)


def _write(path: str, text: str, mode: int = 0o644):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _systemctl(*args, check: bool = True):
    print("+ systemctl", *args)
    subprocess.run(["systemctl", *args], check=check)


def install(args_override: str | None) -> int:
    if args_override is not None:
        args = args_override.split()
    elif os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            args = parse_config(f.read())
    else:
        args = DEFAULT_ARGS.split()
    problem = check_args(args)
    if problem:
        print(f"deckwire-service: {problem}", file=sys.stderr)
        return 2
    copy_app()
    if args_override is not None or not os.path.exists(CONFIG_FILE):
        _write(CONFIG_FILE, config_text(" ".join(args)))
    _write(UNIT_FILE, unit_text())
    _systemctl("stop", OLD_UNIT, check=False)  # the manual systemd-run line, if it still runs
    _systemctl("daemon-reload")
    _systemctl("enable", UNIT_NAME)
    _systemctl("restart", UNIT_NAME)  # restart: picks up a new copy on a re-install
    print(f"installed: {UNIT_NAME} runs `deckwire-gadget up {' '.join(args)}` at every boot")
    print(f"  code {APP_DIR}, settings {CONFIG_FILE}")
    print(f"  log: journalctl -u {UNIT_NAME} -f")
    return 0


def uninstall(purge: bool) -> int:
    if os.path.exists(UNIT_FILE):
        _systemctl("disable", "--now", UNIT_NAME, check=False)
        os.remove(UNIT_FILE)
        _systemctl("daemon-reload")
    shutil.rmtree(APP_DIR, ignore_errors=True)
    if purge:
        shutil.rmtree(CONFIG_DIR, ignore_errors=True)
    print(f"removed {UNIT_NAME} and {APP_DIR}" + (f" and {CONFIG_DIR}" if purge else ""))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="deckwire-service", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    ins = sub.add_parser("install", help="install or update, enable at boot and start")
    ins.add_argument("--args", help=f"arguments for `up` (default: the config file's, else "
                                    f"{DEFAULT_ARGS!r})")
    un = sub.add_parser("uninstall", help="stop and remove the service")
    un.add_argument("--purge", action="store_true", help=f"also remove {CONFIG_DIR}")
    sub.add_parser("show", help="print the unit and the config this would write")
    a = p.parse_args(argv)
    if a.command == "show":
        print(unit_text(), config_text(DEFAULT_ARGS), sep="\n")
        return 0
    if os.geteuid() != 0:
        print("deckwire-service: run as root (sudo)", file=sys.stderr)
        return 1
    return install(a.args) if a.command == "install" else uninstall(a.purge)


if __name__ == "__main__":
    sys.exit(main())
