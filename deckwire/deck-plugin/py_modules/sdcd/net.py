"""The Deck's end of the USB network link (the gadget's NCM interface).

Addresses: 10.77.90.0/30, a fixed, deliberately odd corner of private space. The Deck is
10.77.90.1, the Mac 10.77.90.2 (handed out by dhcp.py). Why this subnet:
- 192.168.0.0/16 and 172.16.0.0/12 are what home routers, hotspots and Docker's default
  address pools use; 10.0.x, 10.1.x and 10.10.x are common router and VPN defaults.
- A /30 is the smallest subnet with two hosts, so it overlaps as little as possible.
- A VPN on the Mac that routes all of 10.0.0.0/8 still loses to this more specific,
  directly connected /30.

NetworkManager would otherwise treat the interface as new Ethernet and start its own DHCP
client on it. It's told to leave the interface alone twice: a runtime-only config file
(/run, gone after a reboot) matching the interface's MAC address, written before the
gadget is bound so the interface is unmanaged from the moment it appears, and
`nmcli device set <if> managed no` once it exists. Both are best effort: without
NetworkManager there's nothing to keep away.

The interface is also opened in firewalld (firewall.py) once it is up, and closed in down().
"""
import logging
import os
import subprocess

from .firewall import Firewall

log = logging.getLogger("sdcd.net")

DECK_IP = "10.77.90.1"
MAC_IP = "10.77.90.2"
PREFIX = 30
NM_CONF_DIR = "/run/NetworkManager/conf.d"
NM_CONF_NAME = "90-deckwire-usb.conf"
SYSFS = "/sys"


def run_command(*args: str) -> tuple[int, str]:
    """Run a command; (exit code, output). A missing program is exit code 127."""
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           timeout=10, check=False)
    except FileNotFoundError:
        return 127, f"{args[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, f"{args[0]}: timed out"
    return p.returncode, p.stdout.strip()


class UsbNet:
    def __init__(self, dev_mac: str, deck_ip: str = DECK_IP, mac_ip: str = MAC_IP,
                 prefix: int = PREFIX, run=run_command, sysfs: str = SYSFS,
                 nm_conf_dir: str = NM_CONF_DIR, firewall: Firewall | None = None):
        self.dev_mac = dev_mac.lower()
        self.deck_ip, self.mac_ip, self.prefix = deck_ip, mac_ip, prefix
        self.run = run
        self.sysfs = sysfs
        self.nm_conf = os.path.join(nm_conf_dir, NM_CONF_NAME)
        self.firewall = firewall or Firewall(run)
        self.ifname: str | None = None

    def nm_conf_text(self) -> str:
        return ("# deckwire: the USB network link to the Mac is configured by deckwire\n"
                "[keyfile]\n"
                f"unmanaged-devices+=mac:{self.dev_mac}\n")

    def prepare(self):
        """Before binding the gadget: keep NetworkManager off the interface to come."""
        try:
            os.makedirs(os.path.dirname(self.nm_conf), exist_ok=True)
            with open(self.nm_conf, "w") as f:
                f.write(self.nm_conf_text())
        except OSError as e:
            log.warning("couldn't write %s: %s", self.nm_conf, e)
            return
        self._nmcli("general", "reload", "conf")

    def up(self, ifname: str):
        """Give the interface the Deck's address and bring it up."""
        self.ifname = ifname
        self._nmcli("device", "set", ifname, "managed", "no")
        for args in (("ip", "addr", "flush", "dev", ifname),
                     ("ip", "addr", "add", f"{self.deck_ip}/{self.prefix}", "dev", ifname),
                     ("ip", "link", "set", ifname, "up")):
            code, out = self.run(*args)
            if code:
                raise RuntimeError(f"`{' '.join(args)}` failed: {out}")
        log.info("%s is %s/%s", ifname, self.deck_ip, self.prefix)
        self.firewall.open(ifname)

    def down(self):
        """Undo prepare() and up(). Safe to call when they never ran."""
        if self.ifname and os.path.exists(os.path.join(self.sysfs, "class/net", self.ifname)):
            self.run("ip", "addr", "flush", "dev", self.ifname)
        self.ifname = None
        self.firewall.close()
        if os.path.exists(self.nm_conf):
            try:
                os.remove(self.nm_conf)
            except OSError as e:
                log.warning("couldn't remove %s: %s", self.nm_conf, e)
            self._nmcli("general", "reload", "conf")

    def _nmcli(self, *args: str):
        code, out = self.run("nmcli", *args)
        if code:
            log.info("nmcli %s: %s (code %d)", " ".join(args), out, code)

    def _read(self, name: str) -> str | None:
        if not self.ifname:
            return None
        try:
            with open(os.path.join(self.sysfs, "class/net", self.ifname, name)) as f:
                return f.read().strip()
        except OSError:
            return None

    def carrier(self) -> bool:
        """The Mac has the link up (it selected the NCM data interface)."""
        return self._read("carrier") == "1"

    def status(self) -> dict:
        return {"ifname": self.ifname, "carrier": self.carrier(),
                "operstate": self._read("operstate"),
                "deck_ip": self.deck_ip, "mac_ip": self.mac_ip, "prefix": self.prefix,
                "firewall": dict(self.firewall.state)}
