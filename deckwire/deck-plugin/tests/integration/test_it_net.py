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
import subprocess
import time

import pytest

import kit
from sdcd import gadget as g

NEUTRAL = (0x1D6B, 0x0104)
HOST_MAC = None  # filled per test from status (derived from the machine's serial)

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


def dhcpcd(link, *args, timeout=60) -> subprocess.CompletedProcess:
    conf = link["tmp"] / "dhcpcd.conf"
    conf.write_text(DHCPCD_CONF)
    return kit.ns(link["ns"], "dhcpcd", "-f", str(conf), *args, check=False, timeout=timeout)


def leases_served(up) -> list[str]:
    return re.findall(r"lease (\S+) to (\S+)", up.stderr())


def test_interface_names_and_addresses(link):
    st = kit.status()
    assert st["ncm_ifname"] == "usb0" and st["net"]["ifname"] == "usb0"
    # the host end is renamed by udev (e.g. enu1i2); the gadget end is not
    assert link["if"] != "usb0"
    host_mac = kit.read(f"/sys/class/net/usb0/address")
    assert host_mac == link["status"]["gadget"]["dev_mac"]
    peer = kit.sh("ip", "-n", "mac", "-br", "link", "show", link["if"]).stdout
    assert link["status"]["gadget"]["host_mac"] in peer


def test_dhcpcd_gets_the_lease_with_no_router_or_dns_then_ping_and_renew(link):
    r = dhcpcd(link, "-1", "-t", "30", link["if"])
    kit.save("dhcpcd-oneshot.txt", r.stdout)
    assert r.returncode == 0, r.stdout
    assert "10.77.90.2/30" in kit.ns_addrs("mac", link["if"])
    routes = kit.sh("ip", "-n", "mac", "route").stdout
    assert "default" not in routes, routes  # the Mac keeps its own internet connection
    lease = kit.ns("mac", "dhcpcd", "-4", "-U", link["if"], check=False).stdout
    kit.save("dhcpcd-lease.txt", lease)
    assert "ip_address=10.77.90.2" in lease and "subnet_mask=255.255.255.252" in lease
    assert "routers=" not in lease and "domain_name_servers=" not in lease
    assert "dhcp_lease_time=86400" in lease and "dhcp_renewal_time=43200" in lease
    assert kit.wait_for(lambda: kit.status()["net"] and kit.status()["net"]["leased"], 10)
    assert kit.status()["net"]["client_mac"] == link["status"]["gadget"]["host_mac"]
    # traffic crosses the USB link both ways
    kit.ns("mac", "ping", "-c", "3", "-W", "2", "10.77.90.1")
    kit.sh("ping", "-c", "3", "-W", "2", "10.77.90.2")
    # renewal: a REQUEST for the same address is ACKed again
    served = len(leases_served(link["up"]))
    r = dhcpcd(link, "-4", "-1", "-n", "-t", "30", link["if"])  # rebind: REQUEST again
    kit.save("dhcpcd-renew.txt", r.stdout)
    assert kit.wait_for(lambda: len(leases_served(link["up"])) > served, 15), link["up"].stderr()
    assert "10.77.90.2/30" in kit.ns_addrs("mac", link["if"])


def test_replug_gets_the_same_lease(link):
    r = dhcpcd(link, "-1", "-t", "30", link["if"])
    assert r.returncode == 0, r.stdout
    up = link["up"]
    kit.soft_connect(False)
    assert kit.host_gone(link["dev"])
    assert kit.wait_for(lambda: any(s.get("net") and s["net"]["up"] is False
                                    for s in up.poll_lines()[1:]), 10), up.lines
    kit.soft_connect(True)
    dev = kit.host_device(*NEUTRAL)
    hif = kit.host_netdev(dev)
    kit.move_to_ns(hif, "mac")
    r = dhcpcd(link, "-1", "-t", "30", hif)
    kit.save("dhcpcd-replug.txt", r.stdout)
    assert r.returncode == 0, r.stdout
    assert "10.77.90.2/30" in kit.ns_addrs("mac", hif)
    assert kit.wait_for(lambda: up.poll_lines()[-1]["net"]["up"] is True, 10)
    kit.ns("mac", "ping", "-c", "2", "-W", "2", "10.77.90.1")


def test_systemd_networkd_gets_the_lease(link):
    """systemd-networkd, run as its normal service but inside namespace "mac"."""
    mac = link["status"]["gadget"]["host_mac"]
    dropin = "/run/systemd/system/systemd-networkd.service.d/deckwire-it.conf"
    network = "/run/systemd/network/50-deckwire-it.network"
    sockets = ("systemd-networkd.socket", "systemd-networkd-varlink.socket",
               "systemd-networkd-varlink-metadata.socket", "systemd-networkd-resolve-hook.socket")
    os.makedirs(os.path.dirname(dropin), exist_ok=True)
    os.makedirs(os.path.dirname(network), exist_ok=True)
    kit.write(dropin, "[Service]\nNetworkNamespacePath=/run/netns/mac\n")
    kit.write(network, f"[Match]\nMACAddress={mac}\n[Network]\nDHCP=ipv4\nLinkLocalAddressing=no\n"
                       "IPv6AcceptRA=no\n[DHCPv4]\nUseDNS=yes\nUseRoutes=yes\n")
    kit.sh("systemctl", "mask", "--runtime", *sockets)
    try:
        kit.sh("systemctl", "daemon-reload")
        kit.sh("systemctl", "start", "systemd-networkd.service")
        assert kit.wait_for(lambda: "10.77.90.2/30" in kit.ns_addrs("mac", link["if"]), 30), \
            kit.sh("journalctl", "-u", "systemd-networkd", "--no-pager", "-n", "50").stdout
        ifindex = kit.sh("ip", "-n", "mac", "-o", "link", "show", link["if"]).stdout.split(":")[0]
        lease = kit.read(f"/run/systemd/netif/leases/{ifindex}", "")
        kit.save("networkd-lease.txt", lease)
        assert "ADDRESS=10.77.90.2" in lease
        assert "ROUTER=" not in lease and "DNS=" not in lease, lease
        assert "default" not in kit.sh("ip", "-n", "mac", "route").stdout
        kit.ns("mac", "ping", "-c", "2", "-W", "2", "10.77.90.1")
        served = len(leases_served(link["up"]))
        kit.ns("mac", "networkctl", "renew", link["if"])
        assert kit.wait_for(lambda: len(leases_served(link["up"])) > served, 15), \
            kit.sh("journalctl", "-u", "systemd-networkd", "--no-pager", "-n", "30").stdout
    finally:
        kit.save("networkd-journal.txt", kit.sh("journalctl", "-u", "systemd-networkd", "--no-pager",
                                                "-n", "200", check=False).stdout)
        kit.sh("systemctl", "stop", "systemd-networkd.service", check=False)
        kit.sh("systemctl", "unmask", "--runtime", *sockets, check=False)
        for path in (dropin, network):
            if os.path.exists(path):
                os.remove(path)
        kit.sh("systemctl", "daemon-reload", check=False)


def test_nettest_across_the_link(link, tmp_path):
    r = dhcpcd(link, "-1", "-t", "30", link["if"])
    assert r.returncode == 0, r.stdout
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
        text = json.dumps(result)
        assert "mbit" in text.lower() or "bps" in text.lower(), text[:500]
    finally:
        try:
            server.wait(30)
        except subprocess.TimeoutExpired:
            server.kill()
        kit.save("nettest-server.txt", server.stdout.read() if server.stdout else "")


# ---- NetworkManager and the Deck's end ----------------------------------------------------

def nm_state(ifname: str) -> str | None:
    out = kit.sh("nmcli", "-t", "-f", "DEVICE,STATE", "device", check=False).stdout
    for line in out.splitlines():
        dev, _, state = line.partition(":")
        if dev == ifname:
            return state
    return None


def test_networkmanager_leaves_the_gadget_interface_alone():
    with kit.Up("--functions", "ncm", "--identity", "neutral") as up:
        first = up.wait_started()
        assert kit.wait_for(lambda: nm_state("usb0"), 10)
        time.sleep(2)  # give NetworkManager time to act on it, if it were going to
        assert nm_state("usb0") == "unmanaged"
        conf = kit.sh("NetworkManager", "--print-config").stdout
        kit.save("nm-print-config.txt", conf)
        # the += in deckwire's file adds to, not replaces, what other files set
        assert f"mac:{first['gadget']['dev_mac']}" in conf and "driver:cdc_ncm" in conf
        # NetworkManager put no address of its own and no connection on it
        assert kit.sh("ip", "-br", "-4", "addr", "show", "usb0").stdout.count("/") == 1
        assert "usb0" not in kit.sh("nmcli", "-t", "-f", "DEVICE", "connection", "show",
                                    "--active").stdout
    assert not os.path.exists(kit.NM_CONF)
    assert f"mac:{first['gadget']['dev_mac']}" not in kit.sh("NetworkManager", "--print-config").stdout


def test_without_the_plugin_networkmanager_would_take_it():
    """The control for the test above: with --no-net (no NetworkManager file) NetworkManager
    manages the gadget's interface like any Ethernet port, so the file is what keeps it off."""
    with kit.Up("--functions", "ncm", "--identity", "neutral", "--no-net") as up:
        up.wait_started()
        assert kit.wait_for(lambda: nm_state("usb0") not in (None, "unmanaged"), 15), nm_state("usb0")
        kit.save("nm-control.txt", kit.sh("nmcli", "device", "show", "usb0", check=False).stdout)
    # NetworkManager may have made an in-memory "Wired connection" for it; it goes with usb0
