#!/bin/bash
# mac_usb_check.sh - deckwire Phase 0, test 3: record what macOS sees of the Deck's USB gadget.
#
# Built and run on a hosted macOS 26 VM by CI (deckwire-mac-tools workflow); not yet run on real hardware.
# Read-only: changes nothing on the Mac. Written for the bash 3.2 that macOS ships.
#
# Usage: mac_usb_check.sh LABEL [--deck-ip ADDR] [--vid 0x054c] [--out DIR]
#   LABEL     what is plugged in, e.g. baseline, ctrl-high, ctrl-ncm-super, all-superplus
#   --deck-ip the Deck's USB network address (from 'deckwire-gadget status'); pinged if given
#   --vid     USB vendor id of the gadget to highlight (default 0x054c, Sony; use the neutral
#             identity's id when testing --identity neutral)
#   --out     results root (default ~/deckwire-phase0/test3)
#
# Run it once with the cable unplugged and LABEL=baseline first: later runs list the
# network interfaces that are new compared with the baseline.
#
# Records into OUT/<time>-<LABEL>/:
#   summary.txt            the short answer (device, link speed, network, HID, controllers)
#   usb_*.json             system_profiler USB data (all USB data types this macOS offers)
#   ioreg_usb.plist        ioreg IOUSBHostDevice objects (link speed lives here)
#   ioreg_hid.plist        ioreg IOHIDDevice objects (gamepad / mouse / keyboard interfaces)
#   hidutil.txt            hidutil list
#   net_*.txt              networksetup, ifconfig, routes, DHCP packets, ping
#   gc_list.txt/.json      GameController framework view (if gc_list is built)
set -u

label=""
deck_ip=""
vid="0x054c"
out_root="$HOME/deckwire-phase0/test3"
while [ $# -gt 0 ]; do
	case "$1" in
		--deck-ip) deck_ip="${2:-}"; shift 2 ;;
		--vid) vid="${2:-}"; shift 2 ;;
		--out) out_root="${2:-}"; shift 2 ;;
		-h|--help) sed -n '2,27p' "$0"; exit 0 ;;
		-*) echo "error: unknown option $1" >&2; exit 2 ;;
		*) if [ -z "$label" ]; then label="$1"; shift; else echo "error: one LABEL only" >&2; exit 2; fi ;;
	esac
done
if [ -z "$label" ]; then
	echo "usage: $0 LABEL [--deck-ip ADDR] [--vid 0x054c] [--out DIR]   (--help for more)" >&2
	exit 2
fi
if [ "$(uname -s)" != "Darwin" ]; then
	echo "error: run this on the Mac" >&2
	exit 1
fi
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import plistlib' >/dev/null 2>&1; then
	echo "error: python3 not available. Install the Xcode Command Line Tools: xcode-select --install" >&2
	exit 1
fi

here="$(cd "$(dirname "$0")" && pwd)"
stamp="$(date +%Y%m%d-%H%M%S)"
dir="$out_root/$stamp-$label"
mkdir -p "$dir"
echo "recording into $dir"

run() { # run NAME CMD...  -> $dir/NAME, never fails the script
	local name="$1"; shift
	{ echo "\$ $*"; "$@" 2>&1; echo "(exit $?)"; } > "$dir/$name"
}

# --- USB ---------------------------------------------------------------------
types="$(system_profiler -listDataTypes 2>/dev/null | grep -i usb | tr '\n' ' ')"
[ -n "$types" ] || types="SPUSBDataType"
for t in $types; do
	system_profiler "$t" -json > "$dir/usb_$t.json" 2>/dev/null
done
ioreg -a -r -c IOUSBHostDevice -l > "$dir/ioreg_usb.plist" 2>/dev/null
ioreg -p IOUSB -l -w0 > "$dir/ioreg_iousb_plane.txt" 2>/dev/null

# --- HID ---------------------------------------------------------------------
ioreg -a -r -c IOHIDDevice -l > "$dir/ioreg_hid.plist" 2>/dev/null
run hidutil.txt hidutil list

# --- Network -----------------------------------------------------------------
if [ -n "$deck_ip" ]; then
	# DHCP from the Deck can take a few seconds after the gadget appears; until then macOS
	# shows a 169.254 link-local address. Wait up to 20 s for an address in the Deck's subnet.
	prefix="${deck_ip%.*}."
	waited=0
	while [ "$waited" -lt 20 ] && ! ifconfig | grep -qF "inet $prefix"; do
		[ "$waited" -eq 0 ] && echo "waiting up to 20 s for a DHCP address in ${prefix}0/24 ..."
		sleep 1
		waited=$((waited + 1))
	done
fi
run net_hardwareports.txt networksetup -listallhardwareports
run net_serviceorder.txt networksetup -listnetworkserviceorder
run net_ifconfig.txt ifconfig -a
run net_routes.txt netstat -rn -f inet
ifconfig -l > "$dir/net_interfaces.txt" 2>/dev/null
: > "$dir/net_dhcp.txt"
for i in $(ifconfig -l); do
	case "$i" in
		en*)
			addr="$(ipconfig getifaddr "$i" 2>/dev/null)"
			if [ -n "$addr" ]; then
				{ echo "== $i $addr"; ipconfig getpacket "$i" 2>&1; echo; } >> "$dir/net_dhcp.txt"
			fi
			;;
	esac
done
if [ -n "$deck_ip" ]; then
	run net_ping.txt ping -c 10 -i 1 "$deck_ip"
	run net_route_to_deck.txt route -n get "$deck_ip"
fi
baseline=""
for b in "$out_root"/*-baseline; do # timestamped names sort by time; keep the newest
	[ -d "$b" ] && baseline="$b"
done

# --- GameController ----------------------------------------------------------
gc="${GC_LIST:-$here/gc_list}"
if [ -x "$gc" ]; then
	"$gc" --seconds 4 --json "$dir/gc_list.json" > "$dir/gc_list.txt" 2>&1
else
	echo "gc_list not built (swiftc -O -target arm64-apple-macos14 gc_list.swift -o gc_list)" > "$dir/gc_list.txt"
fi

# --- Summary -----------------------------------------------------------------
python3 - "$dir" "$vid" "$deck_ip" "$baseline" > "$dir/summary.txt" <<'PY'
import glob, json, os, plistlib, re, sys

d, vid_s, deck_ip, baseline = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
try:
    vid = int(vid_s, 16) if vid_s.lower().startswith("0x") else int(vid_s)
except ValueError:
    vid = 0x054C
names_re = re.compile(r"deck|dualsense|wireless controller|gadget|deckwire|valve|sony", re.I)
SPEEDS = {0: "low (1.5 Mbit/s)", 1: "full (12 Mbit/s)", 2: "high (480 Mbit/s, USB 2.0)",
          3: "SuperSpeed (5 Gbit/s)", 4: "SuperSpeed+ (10 Gbit/s)", 5: "SuperSpeed+ 2x2 (20 Gbit/s)"}
USBSPEED_TO_DEVICE_SPEED = {2: 0, 1: 1, 3: 2, 4: 3, 5: 4, 6: 5}
BPS_TO_DEVICE_SPEED = {1500000: 0, 12000000: 1, 480000000: 2, 5000000000: 3,
                       10000000000: 4, 20000000000: 5}

def load_plist(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
        return plistlib.loads(data) if data.strip() else []
    except Exception as e:
        print("  (could not parse %s: %s)" % (os.path.basename(path), e))
        return []

print("Label: %s" % os.path.basename(d))
print("Highlighting vendor id 0x%04x and names matching %s" % (vid, names_re.pattern))

print("\n== USB devices (ioreg IOUSBHostDevice) ==")
found_usb = False
speeds = []
objs = load_plist(os.path.join(d, "ioreg_usb.plist"))
if isinstance(objs, dict):
    objs = [objs]
for o in objs:
    v = o.get("idVendor")
    name = o.get("USB Product Name") or o.get("kUSBProductString") or o.get("IORegistryEntryName", "?")
    vendor_name = o.get("USB Vendor Name") or o.get("kUSBVendorString") or ""
    if v != vid and not names_re.search("%s %s" % (name, vendor_name)):
        continue
    found_usb = True
    # "Device Speed" counts from low = 0; "USBSpeed" is tIOUSBHostConnectionSpeed (high = 3).
    bps = o.get("UsbLinkSpeed")
    if "Device Speed" in o:
        spd = o["Device Speed"]
    elif "USBSpeed" in o:
        spd = USBSPEED_TO_DEVICE_SPEED.get(o["USBSpeed"])
    else:
        spd = BPS_TO_DEVICE_SPEED.get(bps)
    print("  %s / %s  VID:PID %04x:%04x" % (name, vendor_name, v or 0, o.get("idProduct") or 0))
    print("    link: %s (Device Speed %s, USBSpeed %s, UsbLinkSpeed %s bit/s)" % (
        SPEEDS.get(spd, "?"), o.get("Device Speed"), o.get("USBSpeed"), bps))
    if bps and BPS_TO_DEVICE_SPEED.get(bps) not in (None, spd):
        print("    WARNING: UsbLinkSpeed disagrees with the speed code; trust UsbLinkSpeed")
        spd = BPS_TO_DEVICE_SPEED[bps]
    speeds.append(SPEEDS.get(spd, "unknown (%s)" % spd))
    for k in sorted(o):
        if "speed" in k.lower() and k not in ("USBSpeed", "Device Speed", "UsbLinkSpeed"):
            print("    %s: %s" % (k, o[k]))
    for k in ("locationID", "kUSBCurrentConfiguration", "bcdUSB", "UsbPowerSinkAllocation",
              "kUSBMaxPower", "USB Serial Number"):
        if k in o:
            print("    %s: %s" % (k, o[k]))
if not found_usb:
    print("  no matching USB device. Is the cable a data cable, and did you click Allow if macOS")
    print("  asked whether to allow the accessory to connect?")

print("\n== USB devices (system_profiler) ==")
def walk(node, depth=0):
    if isinstance(node, dict):
        name = node.get("_name", "")
        scal = {k: v for k, v in node.items() if not isinstance(v, (list, dict))}
        blob = " ".join("%s" % v for v in scal.values())
        if name and (names_re.search(blob) or ("0x%04x" % vid) in blob.lower()):
            print("  %s" % name)
            for k in sorted(scal):
                if k != "_name":
                    print("    %s: %s" % (k, scal[k]))
        for v in node.values():
            walk(v, depth + 1)
    elif isinstance(node, list):
        for v in node:
            walk(v, depth + 1)
for path in sorted(glob.glob(os.path.join(d, "usb_*.json"))):
    try:
        with open(path) as f:
            walk(json.load(f))
    except Exception as e:
        print("  (could not parse %s: %s)" % (os.path.basename(path), e))

print("\n== HID interfaces of the gadget (ioreg IOHIDDevice) ==")
USAGE = {(1, 2): "mouse", (1, 6): "keyboard", (1, 5): "gamepad", (1, 4): "joystick",
         (1, 1): "pointer", (12, 1): "consumer control"}
kinds = {}
hids = load_plist(os.path.join(d, "ioreg_hid.plist"))
if isinstance(hids, dict):
    hids = [hids]
for o in hids:
    v = o.get("VendorID")
    prod = o.get("Product", "?")
    if v != vid and not names_re.search("%s %s" % (prod, o.get("Manufacturer", ""))):
        continue
    pairs = o.get("DeviceUsagePairs") or [{"DeviceUsagePage": o.get("PrimaryUsagePage"),
                                           "DeviceUsage": o.get("PrimaryUsage")}]
    labels = []
    for p in pairs:
        k = USAGE.get((p.get("DeviceUsagePage"), p.get("DeviceUsage")),
                      "page %s usage %s" % (p.get("DeviceUsagePage"), p.get("DeviceUsage")))
        labels.append(k)
        kinds[k] = kinds.get(k, 0) + 1
    print("  %s  VID:PID %04x:%04x  transport %s  -> %s" % (prod, v or 0, o.get("ProductID") or 0,
                                                            o.get("Transport", "?"), ", ".join(labels)))
print("  gadget HID kinds seen: %s" % (", ".join("%s x%d" % kv for kv in sorted(kinds.items())) or "none"))

print("\n== Network ==")
ifaces = open(os.path.join(d, "net_interfaces.txt")).read().split()
if baseline and os.path.isdir(baseline) and os.path.realpath(baseline) != os.path.realpath(d):
    try:
        base = open(os.path.join(baseline, "net_interfaces.txt")).read().split()
        new = [i for i in ifaces if i not in base]
        print("  interfaces new since %s: %s" % (os.path.basename(baseline), " ".join(new) or "none"))
    except IOError:
        print("  (baseline has no interface list)")
else:
    print("  no baseline run found (run with LABEL=baseline, cable unplugged, first)")
ifc = open(os.path.join(d, "net_ifconfig.txt")).read()
cur = None
for line in ifc.splitlines():
    m = re.match(r"^(\w+): flags", line)
    if m:
        cur = m.group(1)
    elif cur and re.search(r"inet 169\.254\.", line):
        print("  %s has only a link-local 169.254 address: DHCP has not finished (or failed)."
              " Wait 10 s and run this again before calling the network missing." % cur)
dhcp = open(os.path.join(d, "net_dhcp.txt")).read()
for block in dhcp.split("== ")[1:]:
    lines = block.splitlines()
    sid = [l for l in lines if "server_identifier" in l]
    ip = re.search(r"(\d+\.\d+\.\d+\.\d+)", sid[0]) if sid else None
    print("  %s  DHCP server: %s" % (lines[0], ip.group(1) if ip else "none (static or link-local)"))
ports = open(os.path.join(d, "net_hardwareports.txt")).read()
for blk in ports.split("\n\n"):
    if "Hardware Port" in blk and (names_re.search(blk) or "USB" in blk):
        print("  " + " | ".join(l.strip() for l in blk.strip().splitlines() if l.strip()))
if deck_ip:
    ping = open(os.path.join(d, "net_ping.txt")).read()
    m = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received.*", ping)
    rtt = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)", ping)
    print("  ping %s: %s%s" % (deck_ip, m.group(0) if m else "no reply",
                               ("; rtt min/avg/max %s/%s/%s ms" % rtt.groups()) if rtt else ""))

print("\n== GameController framework ==")
gcj = os.path.join(d, "gc_list.json")
if os.path.exists(gcj):
    g = json.load(open(gcj))
    for c in g.get("controllers", []):
        print("  controller: %s [%s] DualSense profile: %s" % (c.get("vendor_name"), c.get("product_category"),
                                                               c.get("dualsense")))
    if not g.get("controllers"):
        print("  no game controllers. Before concluding 'controller missing', check the HID section")
        print("  above for a gamepad interface and run gc_list again: discovery can be slow.")
    mice = ", ".join("%s [%s]" % (m.get("vendor_name"), m.get("product_category")) for m in g.get("mice", []))
    print("  mice: %s" % (mice or "none"))
else:
    print("  " + open(os.path.join(d, "gc_list.txt")).read().strip())

print("\n== Result ==")
if found_usb:
    print("  gadget found: USB link %s; gadget HID kinds: %s" % (
        ", ".join(speeds), ", ".join(sorted(kinds)) or "none"))
else:
    print("  GADGET NOT FOUND: no USB device with vendor id 0x%04x or a matching name." % vid)
    print("  (Expected for the baseline run with the cable unplugged.)")
PY

cat "$dir/summary.txt"
echo
echo "Full evidence: $dir"
