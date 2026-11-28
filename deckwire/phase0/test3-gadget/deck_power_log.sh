#!/bin/bash
# deck_power_log.sh - deckwire Phase 0, test 3 (power): does the Deck charge or drain while
# it is connected to the Mac as a USB device?
#
# Tested by its author only against a fake /sys tree in a Linux container (no Deck).
# Read-only: changes nothing, needs no root.
#
# Usage: ./deck_power_log.sh [--minutes 15] [--interval 10] [--label TEXT] [--out DIR]
#   Run it on the Deck (Desktop Mode, Konsole) while a stream is running over the cable.
#
# Records into OUT/<time>-power[-LABEL]/:
#   power.csv     every --interval seconds, for every /sys/class/power_supply entry:
#                 online, status, capacity (%), voltage_now (uV), current_now (uA),
#                 power_now (uW) where the driver provides them
#   summary.txt   battery % at start and end, % per hour, the statuses seen, and the mean
#                 battery power (V x I) with its direction
set -u

minutes=15
interval=10
label=""
out_root="${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}/deckwire-phase0/test3"
sysfs="${POWER_SUPPLY_ROOT:-/sys/class/power_supply}"
while [ $# -gt 0 ]; do
	case "$1" in
		--minutes) minutes="${2:-}"; shift 2 ;;
		--interval) interval="${2:-}"; shift 2 ;;
		--label) label="${2:-}"; shift 2 ;;
		--out) out_root="${2:-}"; shift 2 ;;
		-h|--help) sed -n '2,18p' "$0"; exit 0 ;;
		*) echo "error: unknown option $1 (see --help)" >&2; exit 2 ;;
	esac
done
case "$minutes$interval" in *[!0-9]*|"") echo "error: --minutes and --interval take whole numbers" >&2; exit 2 ;; esac

supplies=()
for p in "$sysfs"/*; do [ -e "$p/type" ] && supplies+=("${p##*/}"); done
if [ "${#supplies[@]}" -eq 0 ]; then echo "error: no power supplies under $sysfs" >&2; exit 1; fi

dir="$out_root/$(date +%Y%m%d-%H%M%S)-power${label:+-$label}"
mkdir -p "$dir" || exit 1
fields=(online status capacity voltage_now current_now power_now)

rd() { local v; v="$(cat "$1" 2>/dev/null)"; printf '%s' "${v//,/;}"; }

header="time,elapsed_s"
for s in "${supplies[@]}"; do
	for f in "${fields[@]}"; do header+=",$s.$f"; done
done
echo "$header" > "$dir/power.csv"
{
	echo "supplies:"
	for s in "${supplies[@]}"; do echo "  $s: type=$(rd "$sysfs/$s/type") $(rd "$sysfs/$s/usb_type")"; done
} > "$dir/supplies.txt"
cat "$dir/supplies.txt"

echo "logging every ${interval}s for $minutes minutes into $dir/power.csv (Ctrl-C stops early; the summary is still written)"
start="$(date +%s)"
end=$((start + minutes * 60))
summarize() {
	python3 - "$dir/power.csv" "$minutes" > "$dir/summary.txt" <<'PY'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
print("samples: %d" % len(rows))
if not rows:
    sys.exit(0)
bats = sorted({k.split(".")[0] for k in rows[0] if k.endswith(".capacity") and rows[0][k] != ""})
def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
for b in bats:
    caps = [num(r[b + ".capacity"]) for r in rows if num(r[b + ".capacity"]) is not None]
    secs = num(rows[-1]["elapsed_s"]) or 0
    statuses = {}
    for r in rows:
        statuses[r.get(b + ".status", "?")] = statuses.get(r.get(b + ".status", "?"), 0) + 1
    print("%s: capacity %s%% -> %s%% over %.1f min%s" % (
        b, caps[0] if caps else "?", caps[-1] if caps else "?", secs / 60.0,
        (", %.1f %%/hour" % ((caps[-1] - caps[0]) / (secs / 3600.0))) if caps and secs > 0 else ""))
    print("  status counts: %s" % ", ".join("%s x%d" % kv for kv in sorted(statuses.items())))
    watts = []
    for r in rows:
        v, i, p = num(r.get(b + ".voltage_now")), num(r.get(b + ".current_now")), num(r.get(b + ".power_now"))
        if p is not None:
            watts.append(p / 1e6)
        elif v is not None and i is not None:
            watts.append(v * i / 1e12)
    if watts:
        mean = sum(watts) / len(watts)
        print("  mean |V x I| = %.2f W (min %.2f, max %.2f); sign convention is driver specific, use the status"
              % (abs(mean), min(watts), max(watts)))
others = sorted({k.split(".")[0] for k in rows[0] if k.endswith(".online")} - set(bats))
for o in others:
    vals = sorted({r[o + ".online"] for r in rows})
    print("%s: online values seen %s" % (o, vals))
print("\nVerdict input: 'Charging' most of the time and capacity rising = the Mac powers the Deck;")
print("'Discharging' and capacity falling = the Deck drains while streaming (note the %/hour).")
PY
	cat "$dir/summary.txt"
}
trap 'echo; summarize; exit 130' INT
while [ "$(date +%s)" -lt "$end" ]; do
	t="$(date +%s)"
	line="$(date '+%H:%M:%S'),$((t - start))"
	for s in "${supplies[@]}"; do
		for f in "${fields[@]}"; do line+=",$(rd "$sysfs/$s/$f")"; done
	done
	echo "$line" >> "$dir/power.csv"
	sleep "$interval"
done
summarize
echo "Evidence: $dir"
