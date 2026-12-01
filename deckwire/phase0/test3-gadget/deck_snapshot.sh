#!/bin/bash
# deck_snapshot.sh - deckwire Phase 0, test 3: record the Deck side of the USB gadget.
#
# Not run by its author on a Steam Deck (no Deck available); shellcheck-clean only.
# Read-only: changes nothing. Run it as root (sudo) so the kernel log is readable.
#
# Usage: sudo ./deck_snapshot.sh LABEL [--out DIR]
#   LABEL  the configuration under test, the same label you give mac_usb_check.sh,
#          e.g. ctrl-high, ctrl-ncm-super
#   --out  results root (default ~/deckwire-phase0/test3, in the desktop user's home)
#
# Records into OUT/<time>-<LABEL>-deck/:
#   gadget_status.txt   deckwire-gadget status (negotiated speed, addresses)
#   gadget_status.json  deckwire-gadget status --json (includes the owner)
#   udc.txt             /sys/class/udc/*: state, current_speed, maximum_speed, ...
#   configfs.txt        the gadget as configured in /sys/kernel/config/usb_gadget
#   net.txt             ip addr / link statistics / routes
#   kernel.txt          last kernel messages (dwc3, gadget, ncm, hid)
#   power.txt           /sys/class/power_supply/* right now
#   summary.txt         the short answer
set -u

label=""
out_root=""
while [ $# -gt 0 ]; do
	case "$1" in
		--out) out_root="${2:-}"; shift 2 ;;
		-h|--help) sed -n '2,22p' "$0"; exit 0 ;;
		-*) echo "error: unknown option $1" >&2; exit 2 ;;
		*) label="$1"; shift ;;
	esac
done
[ -n "$label" ] || { echo "usage: sudo $0 LABEL [--out DIR]" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || echo "note: not root; the kernel log and some gadget files may be unreadable" >&2

here="$(cd "$(dirname "$0")" && pwd)"
# HOME can be unset (a systemd unit, `env -i`, some sudo setups): fall back to the passwd entry
user_home="${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}"
if [ -n "${SUDO_USER:-}" ]; then user_home="$(getent passwd "$SUDO_USER" | cut -d: -f6)"; fi
default_parent=""
[ -n "$out_root" ] || { out_root="$user_home/deckwire-phase0/test3"; default_parent="$user_home/deckwire-phase0"; }
dir="$out_root/$(date +%Y%m%d-%H%M%S)-$label-deck"
mkdir -p "$dir" || exit 1

gadget="${DECKWIRE_GADGET:-$here/../../deck-plugin/bin/deckwire-gadget}"
if [ -f "$gadget" ]; then
	# through python3: a copy that came out of Decky's zip install has lost its executable bit
	{ echo "\$ python3 $gadget status"; python3 "$gadget" status 2>&1; echo "(exit $?)"; } > "$dir/gadget_status.txt"
	# --json includes the "owner" field (which process holds the cable: the plugin or an `up`)
	python3 "$gadget" status --json > "$dir/gadget_status.json" 2>&1
else
	echo "deckwire-gadget not found at $gadget (set DECKWIRE_GADGET)" > "$dir/gadget_status.txt"
fi

dump_dir() { # print every readable regular file directly in a directory
	local f
	for f in "$1"/*; do
		if [ -f "$f" ] && [ -r "$f" ]; then
			if head -c 300 "$f" 2>/dev/null | LC_ALL=C grep -q '[^[:print:][:space:]]'; then
				# binary (a HID report descriptor): hex, so the file stays readable text
				printf '%s: (hex) %s\n' "${f##*/}" "$(head -c 300 "$f" | od -An -tx1 -v | tr -s ' \n' '  ')"
			else
				printf '%s: %s\n' "${f##*/}" "$(head -c 300 "$f" 2>/dev/null | tr '\n' ' ')"
			fi
		fi
	done
}

{
	for u in /sys/class/udc/*; do
		[ -e "$u" ] || { echo "no UDC (is the port in device mode?)"; break; }
		echo "== $u"
		dump_dir "$u"
	done
} > "$dir/udc.txt" 2>&1

{
	for g in /sys/kernel/config/usb_gadget/*; do
		[ -d "$g" ] || { echo "no gadget configured"; break; }
		echo "== $g"
		dump_dir "$g"
		for s in "$g"/strings/*; do [ -d "$s" ] && { echo "-- ${s#"$g"/}"; dump_dir "$s"; }; done
		for c in "$g"/configs/*; do
			[ -d "$c" ] || continue
			echo "-- ${c#"$g"/}"
			dump_dir "$c"
			for l in "$c"/*; do [ -L "$l" ] && echo "   function link: ${l##*/} -> $(readlink "$l")"; done
		done
		for fn in "$g"/functions/*; do [ -d "$fn" ] && { echo "-- ${fn#"$g"/}"; dump_dir "$fn"; }; done
	done
} > "$dir/configfs.txt" 2>&1

{
	echo "\$ ip -br addr"; ip -br addr
	echo; echo "\$ ip -s link"; ip -s link
	echo; echo "\$ ip route"; ip route
	for n in /sys/class/net/*; do
		case "$(readlink -f "$n")" in
			*gadget*|*udc*|*dwc3*) echo; echo "== gadget netdev ${n##*/}"; dump_dir "$n" ;;
		esac
	done
} > "$dir/net.txt" 2>&1

{
	if command -v journalctl >/dev/null 2>&1; then
		journalctl -k -n 400 --no-pager 2>&1 | grep -iE 'dwc3|udc|gadget|ncm|usb_f|hid|configfs|speed|xhci' | tail -150
	else
		dmesg 2>&1 | grep -iE 'dwc3|udc|gadget|ncm|usb_f|hid|configfs|speed' | tail -150
	fi
} > "$dir/kernel.txt" 2>&1

{
	for p in /sys/class/power_supply/*; do
		[ -e "$p/uevent" ] && { echo "== ${p##*/}"; cat "$p/uevent"; }
	done
} > "$dir/power.txt" 2>&1

{
	echo "label: $label"
	for u in /sys/class/udc/*; do
		[ -e "$u" ] || continue
		printf '%s: state=%s current_speed=%s maximum_speed=%s\n' "${u##*/}" \
			"$(cat "$u/state" 2>/dev/null)" "$(cat "$u/current_speed" 2>/dev/null)" \
			"$(cat "$u/maximum_speed" 2>/dev/null)"
	done
	for g in /sys/kernel/config/usb_gadget/*; do
		[ -d "$g" ] || continue
		fns=""
		for fn in "$g"/functions/*; do [ -e "$fn" ] && fns+="${fn##*/} "; done
		printf 'gadget %s: idVendor=%s idProduct=%s max_speed=%s UDC=%s functions=%s\n' "${g##*/}" \
			"$(cat "$g/idVendor" 2>/dev/null)" "$(cat "$g/idProduct" 2>/dev/null)" \
			"$(cat "$g/max_speed" 2>/dev/null)" "$(cat "$g/UDC" 2>/dev/null)" \
			"$fns"
	done
	echo "addresses:"
	ip -br addr | grep -vE '^lo ' | sed 's/^/  /'
	echo "gadget status:"
	sed 's/^/  /' "$dir/gadget_status.txt"
} > "$dir/summary.txt" 2>&1

if [ -n "${SUDO_USER:-}" ]; then chown -R "$SUDO_USER" "$out_root" 2>/dev/null; fi
# under sudo mkdir -p makes the parent root-owned; test 4 writes there as the user
if [ -n "${SUDO_USER:-}" ] && [ -n "$default_parent" ]; then chown "$SUDO_USER" "$default_parent" 2>/dev/null; fi
cat "$dir/summary.txt"
echo "Evidence: $dir"
