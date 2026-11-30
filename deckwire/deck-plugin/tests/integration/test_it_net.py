"""The NCM link on a real kernel, with real DHCP clients on the far end.

The gadget's interface (usb0, the Deck's end) stays in the root network namespace, where
NetworkManager runs as on SteamOS. The host's end (cdc_ncm, standing in for the Mac's NCM
interface) is moved into the namespace "mac", so traffic really crosses the USB link instead
of being short-circuited by one kernel. The DHCP clients are Linux's (dhcpcd, systemd-networkd);
macOS's own client can't be tested here.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import time

import pytest

import kit

NEUTRAL = (0x1D6B, 0x0104)

DHCPCD_CONF = """\
# deckwire integration test: a plain DHCPv4 client that asks for a router and DNS too
ipv4only
noipv4ll
noarp
nohook resolv.conf, timesyncd, hostname, ntp.conf, yp.conf
option subnet_mask, routers, domain_name_servers, domain_name
"""


@pytest.fixture
def link(tmp_path):
    """`up` with the network; the host's end of the link moved into namespace "mac"."""
    with kit.Up("--functions", "ncm,mousekbd", "--identity", "neutral") as up:
        first = up.wait_started()
        dev = kit.host_device(*NEUTRAL)
        assert dev
        hif = kit.host_netdev(dev)
        assert hif, "cdc_ncm made no interface"
        with kit.netns("mac") as ns:
            kit.move_to_ns(hif, ns)
            yield {"up": up, "dev": dev, "if": hif, "ns": ns, "status": first, "tmp": tmp_path}


def leases_served(up) -> list[str]:
    return re.findall(r"lease (\S+) to (\S+)", up.stderr())


def test_interface_names_and_addresses(link):
    st = kit.status()
    assert st["ncm_ifname"] == "usb0" and st["net"]["ifname"] == "usb0"
    # the host end is renamed by udev (e.g. enu1i2); the gadget end is not
    assert link["if"] != "usb0"
    host_mac = kit.read("/sys/class/net/usb0/address")
    assert host_mac == link["status"]["gadget"]["dev_mac"]
    peer = kit.sh("ip", "-n", "mac", "-br", "link", "show", link["if"]).stdout
    assert link["status"]["gadget"]["host_mac"] in peer


class Dhcpcd:
    """dhcpcd as a running client (it answers -U and -N only while it runs) in namespace "mac"."""

    def __init__(self, link, ifname):
        conf = link["tmp"] / "dhcpcd.conf"
        conf.write_text(DHCPCD_CONF)
        self.ifname, self.conf = ifname, str(conf)
        self.log = open(link["tmp"] / f"dhcpcd-{ifname}.log", "w+")
        self.proc = subprocess.Popen(["ip", "netns", "exec", "mac", "dhcpcd", "-B", "-d", "-f",
                                      self.conf, "-t", "30", ifname],
                                     stdout=self.log, stderr=subprocess.STDOUT, text=True)

    def leased(self, timeout=40) -> bool:
        return bool(kit.wait_for(lambda: "10.77.90.2/30" in kit.ns_addrs("mac", self.ifname), timeout))

    def ctl(self, *args) -> str:
        return kit.ns("mac", "dhcpcd", *args, self.ifname, check=False).stdout

    def output(self) -> str:
        self.log.flush()
        self.log.seek(0)
        return self.log.read()

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        kit.save(f"dhcpcd-{self.ifname}.log", self.output())
        self.log.close()


def test_dhcpcd_gets_the_lease_with_no_router_or_dns_then_ping_and_renew(link):
    client = Dhcpcd(link, link["if"])
    try:
        assert client.leased(), client.output()
        routes = kit.sh("ip", "-n", "mac", "route").stdout
        assert "default" not in routes, routes  # the Mac keeps its own internet connection
        lease = client.ctl("-4", "-U")
        kit.save("dhcpcd-lease.txt", lease)
        assert "ip_address=10.77.90.2" in lease and "subnet_mask=255.255.255.252" in lease, lease
        assert "routers=" not in lease and "domain_name_servers=" not in lease, lease
        assert "dhcp_lease_time=86400" in lease and "dhcp_renewal_time=43200" in lease, lease
        assert kit.wait_for(lambda: (kit.status()["net"] or {}).get("leased"), 10)
        assert kit.status()["net"]["client_mac"] == link["status"]["gadget"]["host_mac"]
        # traffic crosses the USB link both ways
        kit.ns("mac", "ping", "-c", "3", "-W", "2", "10.77.90.1")
        kit.sh("ping", "-c", "3", "-W", "2", "10.77.90.2")
        # renewal: a REQUEST for the same address is ACKed again
        served = len(leases_served(link["up"]))
        client.ctl("-N")
        assert kit.wait_for(lambda: len(leases_served(link["up"])) > served, 15), \
            (link["up"].stderr(), client.output())
        assert "10.77.90.2/30" in kit.ns_addrs("mac", link["if"])
    finally:
        client.stop()


def test_replug_gets_the_same_lease(link):
    """The host goes away and comes back (see kit.unplug: dummy_hcd can't pull a cable, the
    host deconfigures the device instead): the link goes down and up on the Deck, the host
    gets a new interface, and its DHCP client the same address."""
    client = Dhcpcd(link, link["if"])
    assert client.leased(), client.output()
    client.stop()
    up = link["up"]
    kit.unplug(link["dev"])
    try:
        assert kit.wait_for(lambda: any(s.get("net") and s["net"]["up"] is False
                                        for s in up.poll_lines()[1:]), 10), up.lines
        assert kit.read("/sys/class/net/usb0/carrier") == "0"
    finally:
        kit.replug(link["dev"])
    hif = kit.host_netdev(link["dev"])
    assert hif
    kit.move_to_ns(hif, "mac")
    client = Dhcpcd(link, hif)
    try:
        assert client.leased(), client.output()
        assert kit.wait_for(lambda: up.poll_lines()[-1]["net"]["up"] is True, 10)
        kit.ns("mac", "ping", "-c", "2", "-W", "2", "10.77.90.1")
        assert kit.status()["net"]["leased"] is True
    finally:
        client.stop()


def test_systemd_networkd_gets_the_lease(link, tmp_path):
    """systemd-networkd as the client, run inside namespace "mac" with `ip netns exec` (which
    also gives it that namespace's /sys). The system's own networkd units are masked meanwhile
    so nothing starts one in the root namespace or holds its sockets."""
    mac = link["status"]["gadget"]["host_mac"]
    network = "/run/systemd/network/50-deckwire-it.network"
    units = ("systemd-networkd.service", "systemd-networkd.socket", "systemd-networkd-varlink.socket",
             "systemd-networkd-varlink-metadata.socket", "systemd-networkd-resolve-hook.socket")
    kit.sh("systemctl", "mask", "--runtime", "--now", *units, check=False)
    os.makedirs(os.path.dirname(network), exist_ok=True)
    kit.write(network, f"[Match]\nMACAddress={mac}\n[Network]\nDHCP=ipv4\nLinkLocalAddressing=no\n"
                       "IPv6AcceptRA=no\n[DHCPv4]\nUseDNS=yes\nUseRoutes=yes\n")
    log = open(tmp_path / "networkd.log", "w+")
    # /sys read-only in that namespace's private mounts: networkd then doesn't wait for udev,
    # which never sees interfaces outside the root namespace
    proc = subprocess.Popen(["ip", "netns", "exec", "mac", "sh", "-c",
                             "mount -o remount,ro /sys && exec /usr/lib/systemd/systemd-networkd"],
                            stdout=log, stderr=subprocess.STDOUT,
                            env={**os.environ, "SYSTEMD_LOG_LEVEL": "debug"})

    def output(tail=6000):
        log.flush()
        log.seek(0)
        return log.read()[-tail:]
    try:
        assert kit.wait_for(lambda: "10.77.90.2/30" in kit.ns_addrs("mac", link["if"]), 30), output()
        ifindex = kit.sh("ip", "-n", "mac", "-o", "link", "show", link["if"]).stdout.split(":")[0]
        # its own account (debug log): offered, acked, 24 h lease, renewal at 12 h, no router
        # (it doesn't write its lease file when run like this; dhcpcd's test checks the options)
        log_text = output(10 ** 7)
        for line in ("Received DHCPOFFER from 10.77.90.1", "Received DHCPACK from 10.77.90.1",
                     "DHCPv4 address 10.77.90.2/30 acquired from 10.77.90.1",
                     "No valid router address received from DHCP server"):
            assert line in log_text, line
        # networkd prints the time left; CI run 46522158999 had no "T1 expires in 11h 59min"
        for pattern in (r"lease expires in (23h 5\dmin|24h|1d)", r"T1 expires in (11h 5\dmin|12h)"):
            assert re.search(pattern, log_text), (pattern, re.findall(r"\S+ expires in [^\n]*", log_text))
        assert "default" not in kit.sh("ip", "-n", "mac", "route").stdout
        kit.ns("mac", "ping", "-c", "2", "-W", "2", "10.77.90.1")
        served = len(leases_served(link["up"]))
        # renew through its D-Bus API (Manager.RenewLink), as networkctl renew does
        kit.sh("busctl", "call", "org.freedesktop.network1", "/org/freedesktop/network1",
               "org.freedesktop.network1.Manager", "RenewLink", "i", ifindex.strip())
        assert kit.wait_for(lambda: len(leases_served(link["up"])) > served, 15), output()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        kit.save("networkd.log", output(10 ** 7))
        log.close()
        os.remove(network)
        kit.sh("systemctl", "unmask", "--runtime", *units, check=False)


def test_nettest_across_the_link(link, tmp_path):
    client = Dhcpcd(link, link["if"])
    try:
        assert client.leased(), client.output()
        tool = os.path.join(kit.PHASE0, "nettest.py")
        server = subprocess.Popen(["python3", tool, "server", "--bind", "10.77.90.1", "--once"],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            time.sleep(1)
            out = tmp_path / "nettest.json"
            r = kit.ns("mac", "python3", tool, "client", "10.77.90.1", "--duration", "2",
                       "--udp-rates", "20", "--udp-pattern", "smooth,frames", "--json", str(out),
                       "--label", "dummy_hcd functional check", check=False, timeout=180)
            kit.save("nettest-client.txt", r.stdout)
            assert r.returncode == 0, r.stdout
            result = json.loads(out.read_text())
            kit.save("nettest.json", json.dumps(result, indent=2))
        finally:
            try:
                server.wait(30)
            except subprocess.TimeoutExpired:
                server.kill()
            kit.save("nettest-server.txt", server.stdout.read() if server.stdout else "")
    finally:
        client.stop()


# ---- NetworkManager and the Deck's end ----------------------------------------------------
# NetworkManager runs as on SteamOS. Its own udev rules (85-nm-unmanaged.rules) already mark
# USB gadget interfaces unmanaged (DEVTYPE=gadget -> NM_UNMANAGED=1), so with a stock setup it
# leaves usb0 alone with or without deckwire. deckwire's file and `nmcli device set ... managed
# no` are a second line; the last two tests take NetworkManager's rule away to show that they
# work on their own.

NM_OVERRIDE = "/run/udev/rules.d/99-deckwire-it-manage-gadgets.rules"


def nm_state(ifname: str) -> str | None:
    out = kit.sh("nmcli", "-t", "-f", "DEVICE,STATE", "device", check=False).stdout
    for line in out.splitlines():
        dev, _, state = line.partition(":")
        if dev == ifname:
            return state
    return None


def udev_props(ifname: str) -> str:
    return kit.sh("udevadm", "info", "-q", "property", f"/sys/class/net/{ifname}", check=False).stdout


@pytest.fixture
def nm_rule_overridden():
    """A udev rule that undoes NetworkManager's "gadget interfaces are unmanaged" default."""
    os.makedirs(os.path.dirname(NM_OVERRIDE), exist_ok=True)
    kit.write(NM_OVERRIDE, '# test only\nSUBSYSTEM=="net", ENV{DEVTYPE}=="gadget", ENV{NM_UNMANAGED}="0"\n')
    kit.sh("udevadm", "control", "--reload")
    try:
        yield
    finally:
        os.remove(NM_OVERRIDE)
        kit.sh("udevadm", "control", "--reload")


def test_networkmanager_leaves_the_gadget_interface_alone():
    with kit.Up("--functions", "ncm", "--identity", "neutral") as up:
        first = up.wait_started()
        assert kit.wait_for(lambda: nm_state("usb0"), 10)
        time.sleep(2)  # give NetworkManager time to act on it, if it were going to
        assert nm_state("usb0") == "unmanaged"
        props = udev_props("usb0")
        kit.save("udev-usb0.txt", props)
        assert "DEVTYPE=gadget" in props and "NM_UNMANAGED=1" in props  # NetworkManager's own rule
        conf = kit.sh("NetworkManager", "--print-config").stdout
        kit.save("nm-print-config.txt", conf)
        # NetworkManager reads deckwire's file, and its += adds to what other files set
        assert kit.NM_CONF in conf.splitlines()[0]
        assert f"mac:{first['gadget']['dev_mac']}" in conf and "driver:cdc_ncm" in conf, conf
        assert kit.sh("ip", "-br", "-4", "addr", "show", "usb0").stdout.count("/") == 1
    assert not os.path.exists(kit.NM_CONF)
    assert f"mac:{first['gadget']['dev_mac']}" not in kit.sh("NetworkManager", "--print-config").stdout


def test_deckwire_keeps_networkmanager_off_on_its_own(nm_rule_overridden):
    with kit.Up("--functions", "ncm", "--identity", "neutral") as up:
        up.wait_started()
        assert "NM_UNMANAGED=0" in udev_props("usb0")
        assert kit.wait_for(lambda: nm_state("usb0"), 10)
        time.sleep(3)
        assert nm_state("usb0") == "unmanaged"
        assert "10.77.90.1/30" in kit.sh("ip", "-br", "-4", "addr", "show", "usb0").stdout


def test_control_without_deckwire_networkmanager_takes_the_interface(nm_rule_overridden):
    """The control for the test above: same override, no deckwire network setup (--no-net),
    and NetworkManager manages usb0 like any Ethernet port."""
    with kit.Up("--functions", "ncm", "--identity", "neutral", "--no-net") as up:
        up.wait_started()
        assert kit.wait_for(lambda: nm_state("usb0") not in (None, "unmanaged"), 15), nm_state("usb0")
        kit.save("nm-control.txt", kit.sh("nmcli", "device", "show", "usb0", check=False).stdout)


# ---- firewalld, as on SteamOS (product item 2) ---------------------------------------------
# Found on the Deck: firewalld's default zone rejects what it doesn't allow (the input chain
# ends in `reject with icmpx admin-prohibited`), DHCP server traffic included, so the Mac got
# no address. `up` must put usb0 in the trusted zone and take it out again.

@pytest.fixture
def firewalld():
    """firewalld started for one test (the image has it, not enabled at boot)."""
    assert shutil.which("firewall-cmd"), \
        "firewalld is missing from the VM image (build-rootfs.sh installs it)"
    kit.sh("systemctl", "start", "firewalld")
    try:
        assert kit.wait_for(lambda: kit.sh("firewall-cmd", "--state", check=False)
                            .stdout.strip() == "running", 60), "firewalld didn't start"
        kit.save("firewalld-ruleset.txt", kit.sh("nft", "list", "ruleset", check=False).stdout)
        default = kit.sh("firewall-cmd", "--get-default-zone").stdout.strip()
        services = kit.sh("firewall-cmd", f"--zone={default}", "--list-services").stdout
        assert "dhcp" not in services.split(), f"zone {default} allows DHCP: no test"
        yield
    finally:
        kit.sh("systemctl", "stop", "firewalld", check=False)


def test_firewalld_up_opens_the_interface_and_dhcp_works(firewalld, link):
    assert kit.firewall_zone("usb0") == "trusted"
    fw = link["status"]["net"]["firewall"]
    assert fw == {"firewalld": "running", "zone": "trusted", "opened": True, "error": None}, fw
    assert "firewall.json" in os.listdir(kit.RUN_DIR)
    client = Dhcpcd(link, link["if"])
    try:
        assert client.leased(), client.output()
        kit.ns("mac", "ping", "-c", "2", "-W", "2", "10.77.90.1")
    finally:
        client.stop()
    assert link["up"].stop() == 0
    assert kit.firewall_zone("usb0") is None  # undone, also with usb0 gone


def test_firewalld_control_rejects_dhcp_then_deckwire_puts_usb0_back(firewalld, link):
    """The control for the test above: usb0 taken out of the trusted zone again (as on the
    Deck before the fix; a `firewall-cmd --reload` can do the same). No lease. After
    DHCP_QUIET without a request deckwire checks the zone, puts usb0 back and says so in
    the warning, and a client gets its lease again."""
    kit.sh("firewall-cmd", "--zone=trusted", "--remove-interface=usb0")
    assert kit.firewall_zone("usb0") is None
    up = link["up"]
    client = Dhcpcd(link, link["if"])
    try:
        assert not client.leased(timeout=10), "the firewall let DHCP through: control failed"
    finally:
        client.stop()
    hint = "had left the Deck's trusted firewall zone"
    try:
        assert kit.wait_for(lambda: any(hint in w for line in up.poll_lines()
                                        for w in line.get("warnings", [])), 40), up.lines[-1]
        assert kit.firewall_zone("usb0") == "trusted"
        assert "opening it again" in up.stderr()
        warnings = kit.status()["warnings"]
        assert any(hint in w for w in warnings), warnings
    finally:
        kit.save("firewalld-control-up.log", up.stderr())
    client = Dhcpcd(link, link["if"])
    try:
        assert client.leased(), client.output()
    finally:
        client.stop()


def test_firewalld_down_restores_the_zone_after_a_killed_up(firewalld):
    """A zone the interface had before comes back, also when `up` was killed and `down`
    cleans up after it."""
    kit.sh("firewall-cmd", "--zone=home", "--change-interface=usb0")
    try:
        with kit.Up("--functions", "ncm", "--identity", "neutral") as up:
            up.wait_started()
            assert kit.firewall_zone("usb0") == "trusted"
            up.stop(signal.SIGKILL)
        assert kit.firewall_zone("usb0") == "trusted"  # nobody cleaned up yet
        assert kit.cli("down").returncode == 0
        assert kit.firewall_zone("usb0") == "home"
        assert not os.path.exists(os.path.join(kit.RUN_DIR, "firewall.json"))
    finally:
        kit.sh("firewall-cmd", "--zone=home", "--remove-interface=usb0", check=False)
