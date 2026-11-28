#!/bin/bash
# lid_closed_test.sh - deckwire Phase 0, test 2: does the Mac keep streaming with the lid
# closed when the only other display is virtual?
#
# Built and run on a hosted macOS 26 VM by CI (deckwire-mac-tools workflow); not yet run on real hardware.
# Written for the bash 3.2 that macOS ships.
#
# Usage:
#   sudo ./lid_closed_test.sh                  candidate: pmset -a disablesleep 1, 15 minutes
#   sudo ./lid_closed_test.sh --no-apply       fallback variant (HDMI dummy plug): change nothing,
#                                              just log
# Options: --minutes N (default 15)  --interval S (default 10, at least 1)  --no-powermetrics
#          --out DIR (default ~/deckwire-phase0/test2)  --label TEXT  --no-prompt
#
# What it changes: ONLY the system-wide "disablesleep" power setting (pmset -a disablesleep 1),
# and only after you type "yes". The original value is recorded first and is put back when
# the script exits for any reason it can catch (normal end, Ctrl-C, terminal closed, error).
# The setting survives a reboot: pmset stores it in /Library/Preferences/com.apple.PowerManagement.plist
# (written a few seconds after the change; the restore waits for that). So if the script is killed
# with SIGKILL or the Mac crashes, restore by hand: the exact command is printed at the start and
# saved as RESTORE_COMMANDS.txt.
# After every run, check:  pmset -g | grep SleepDisabled   (expect your original value).
#
# What it records (results folder):
#   pmset_before.txt / pmset_after.txt   settings, assertions, thermal, battery, before and after
#   samples.csv                           every --interval seconds: lid state, power source,
#                                         battery %, thermal pressure level, sleep-preventing
#                                         assertions, whether Punktfunk's virtual display is online
#   powermetrics.txt                      thermal pressure and CPU/GPU power (sudo powermetrics)
#   displays_*.txt                        system_profiler SPDisplaysDataType at start, mid, end
#   pmset_log_window.txt                  pmset -g log lines from the test window (sleep/wake)
#   deck_observations.txt                 the Deck overlay readings you noted on paper
#   summary.txt                           pass/fail inputs in one place
#
# The measurement window runs from the lid closing to the lid opening again (or to Enter).
# Closing the lid takes the built-in panel offline, so the total display count is expected to
# drop; what matters is that the Punktfunk virtual display stays online. That is read with
# ../test1-display/display_probe (run as you, not root) when it is built, else from
# system_profiler.
#
# Fan speed, temperatures and a CPU speed limit are not available on Apple Silicon without
# third-party tools; the thermal pressure level (and powermetrics) is what macOS offers.
set -u

minutes=15
interval=10
apply=1
use_pm=1
prompt=1
label=""
out_root=""
while [ $# -gt 0 ]; do
	case "$1" in
		--minutes) minutes="${2:-}"; shift 2 ;;
		--interval) interval="${2:-}"; shift 2 ;;
		--no-apply) apply=0; shift ;;
		--no-powermetrics) use_pm=0; shift ;;
		--no-prompt) prompt=0; shift ;;
		--label) label="${2:-}"; shift 2 ;;
		--out) out_root="${2:-}"; shift 2 ;;
		-h|--help) sed -n '2,42p' "$0"; exit 0 ;;
		*) echo "error: unknown option $1 (see --help)" >&2; exit 2 ;;
	esac
done
case "$minutes$interval" in *[!0-9]*|"") echo "error: --minutes and --interval take whole numbers" >&2; exit 2 ;; esac
if [ "$interval" -lt 1 ] || [ "$minutes" -lt 1 ]; then echo "error: --minutes and --interval must be at least 1" >&2; exit 2; fi
if [ "$(uname -s)" != "Darwin" ]; then echo "error: run this on the Mac" >&2; exit 1; fi
if [ "$(id -u)" -ne 0 ]; then
	echo "error: run with sudo (pmset changes and powermetrics need root): sudo $0 [options]" >&2
	exit 1
fi

here="$(cd "$(dirname "$0")" && pwd)"
real_user="${SUDO_USER:-root}"
user_home="$(dscl . -read "/Users/$real_user" NFSHomeDirectory 2>/dev/null | awk '{print $2}')"
[ -n "$user_home" ] || user_home="/Users/$real_user"
[ -n "$out_root" ] || out_root="$user_home/deckwire-phase0/test2"
variant="disablesleep"
[ "$apply" -eq 1 ] || variant="no-apply"
dir="$out_root/$(date +%Y%m%d-%H%M%S)-$variant${label:+-$label}"
mkdir -p "$dir" || exit 1
probe="${DISPLAY_PROBE:-$here/../test1-display/display_probe}"

log() { echo "$(date '+%H:%M:%S') $*" | tee -a "$dir/run.log"; }

snapshot() { # snapshot FILE
	{
		echo "### date"; date
		echo "### sw_vers"; sw_vers
		echo "### pmset -g"; pmset -g
		echo "### pmset -g custom"; pmset -g custom
		echo "### pmset -g assertions"; pmset -g assertions
		echo "### pmset -g therm"; pmset -g therm
		echo "### pmset -g batt"; pmset -g batt
		echo "### SleepDisabled stored on disk ($pm_prefs, SystemPowerSettings)"; disk_sleep_disabled
		echo "### clamshell"; ioreg -r -k AppleClamshellState -d 4 | grep -E '"AppleClamshell(State|CausesSleep)"'
		echo "### thermal pressure (0 nominal, 1 moderate, 2 heavy, 3 trapping, 4 sleeping)"
		notifyutil -g com.apple.system.thermalpressurelevel 2>&1
	} > "$1" 2>&1
}

sleep_disabled() { pmset -g | awk '$1 == "SleepDisabled" {print $NF; found=1} END {if (!found) print 0}'; }
# The persisted value: true, false, or absent (never set). pmset -a disablesleep stores it as
# SystemPowerSettings.SleepDisabled in this file (seen on macOS 26), so it survives a reboot.
pm_prefs=/Library/Preferences/com.apple.PowerManagement.plist
disk_sleep_disabled() {
	local v
	v="$(plutil -extract SystemPowerSettings.SleepDisabled raw -o - "$pm_prefs" 2>/dev/null)" || v=""
	case "$v" in true|false) echo "$v" ;; *) echo absent ;; esac
}
# ioreg prints the property with a tree-drawing prefix, e.g. '    |   "AppleClamshellState" = Yes',
# so the value is the LAST field, not a fixed one.
# Prints ? when the key is absent (no lid, e.g. a desktop Mac or a VM).
lid_closed() { ioreg -r -k AppleClamshellState -d 4 | awk '/"AppleClamshellState"/ {v = ($NF == "Yes") ? 1 : 0; exit} END {print (v == "") ? "?" : v}'; }
# 1 if Punktfunk's virtual display is online, 0 if not, ? if it cannot be told.
virtual_online() {
	if [ -x "$probe" ] && [ "$real_user" != "root" ]; then
		# The probe runs as you (it needs your window server session), so it cannot write into
		# the root-owned results folder: give it a file of its own.
		local tmp="$probe_json"
		if [ -n "$tmp" ] && sudo -u "$real_user" "$probe" list --json "$tmp" >/dev/null 2>&1; then
			python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(1 if any(x.get("punktfunk_virtual") for x in d.get("displays", [])) else 0)' "$tmp" 2>/dev/null && return
		fi
	fi
	if system_profiler SPDisplaysDataType 2>/dev/null | grep -qi punktfunk; then echo 1; else echo "?"; fi
}

# --- Record the starting state -------------------------------------------------
probe_json=""
if [ "$real_user" != "root" ]; then
	probe_json="$(mktemp /tmp/deckwire-probe.XXXXXX)" && chown "$real_user" "$probe_json" || probe_json=""
fi
orig="$(sleep_disabled)"
snapshot "$dir/pmset_before.txt"
system_profiler SPDisplaysDataType > "$dir/displays_start.txt" 2>&1
{
	echo "# Restore the power setting this test may have changed:"
	echo "sudo pmset -a disablesleep $orig"
	echo "# Check it (the running value, then the stored one a reboot reads; it can lag by seconds):"
	echo "pmset -g | grep SleepDisabled"
	echo "plutil -p $pm_prefs | grep SleepDisabled"
} > "$dir/RESTORE_COMMANDS.txt"
v_start="$(virtual_online)"

cat <<EOF

=== deckwire Phase 0, test 2: lid closed ($variant) ===
Results: $dir

Safety
  - MacBook on its charger, on a hard flat surface (not a bed, sofa or bag), vents clear.
  - Stay nearby for the whole $minutes minutes. Ctrl-C ends the test early and restores settings.
  - If anything looks wrong (very hot, fans at full for minutes), open the lid and press Ctrl-C.
  - Have paper and a pen ready: with the lid closed you cannot type.

Starting state: SleepDisabled = $orig; Punktfunk virtual display online: $v_start
EOF
if [ "$v_start" != "1" ]; then
	echo "WARNING: the Punktfunk virtual display was not seen. Is the stream running?"
	[ -x "$probe" ] || echo "  (build ../test1-display/display_probe for a reliable check)"
fi
if [ "$apply" -eq 1 ]; then
	cat <<EOF
This script will run:      pmset -a disablesleep 1
and on exit it will run:   pmset -a disablesleep $orig
This setting may survive a reboot. If the restore ever fails to run, type:
    sudo pmset -a disablesleep $orig

EOF
	printf 'Type yes to apply the setting and start: '
	read -r answer
	if [ "$answer" != "yes" ]; then echo "Not applied. Nothing was changed."; exit 0; fi
else
	echo "No settings will be changed (--no-apply). Use this with the HDMI dummy plug in place."
	echo
fi

applied=0
restored=0
pm_pid=""
cleanup() {
	# A second signal (Ctrl-C twice, or a hangup plus a TERM) must not cut the restore short:
	# its trap would call exit in the middle of this function. Ignore them from here on.
	trap '' INT TERM HUP
	if [ -n "$pm_pid" ]; then kill "$pm_pid" 2>/dev/null; wait "$pm_pid" 2>/dev/null; pm_pid=""; fi
	if [ "$applied" -eq 1 ] && [ "$restored" -eq 0 ]; then
		pmset -a disablesleep "$orig"
		restored=1
		now="$(sleep_disabled)"
		if [ "$now" = "$orig" ]; then
			log "restored: SleepDisabled = $now (as before the test)"
		else
			log "RESTORE FAILED: SleepDisabled = $now, expected $orig. Run: sudo pmset -a disablesleep $orig"
		fi
		# pmset changes the running value at once but writes the preferences file (what a
		# reboot reads) up to several seconds later (about 10 s on a macOS 26 VM). Wait for it.
		want=false
		[ "$orig" = "1" ] && want=true
		waited_disk=0
		disk="$(disk_sleep_disabled)"
		while [ "$waited_disk" -lt 60 ] && [ "$disk" != "$want" ] && ! { [ "$want" = false ] && [ "$disk" = absent ]; }; do
			[ "$waited_disk" -eq 0 ] && echo "waiting for macOS to write the restored setting to disk (up to 60 s) ..."
			sleep 1
			waited_disk=$((waited_disk + 1))
			disk="$(disk_sleep_disabled)"
		done
		if [ "$disk" = "$want" ] || { [ "$want" = false ] && [ "$disk" = absent ]; }; then
			log "on disk: SleepDisabled = $disk after ${waited_disk}s ($pm_prefs; a reboot reads this)"
		else
			log "WARNING: on disk SleepDisabled is still '$disk' after ${waited_disk}s ($pm_prefs). Check again with: plutil -p $pm_prefs | grep SleepDisabled"
		fi
		snapshot "$dir/pmset_after.txt"
	fi
	[ -z "$probe_json" ] || rm -f "$probe_json"
	chown -R "$real_user" "$out_root" 2>/dev/null
}
trap 'cleanup' EXIT
trap 'echo; log "interrupted"; exit 130' INT
trap 'log "terminated"; exit 143' TERM HUP

if [ "$apply" -eq 1 ]; then
	applied=1
	pmset -a disablesleep 1
	log "applied: pmset -a disablesleep 1 -> SleepDisabled = $(sleep_disabled)"
fi

# --- Background power and thermal sampling ---------------------------------------
if [ "$use_pm" -eq 1 ]; then
	ms=$((interval * 1000))
	powermetrics --samplers thermal,cpu_power,gpu_power -i "$ms" -o "$dir/powermetrics.txt" >/dev/null 2>"$dir/powermetrics.err" &
	pm_pid=$!
	sleep 2
	if ! kill -0 "$pm_pid" 2>/dev/null; then
		log "powermetrics refused the thermal sampler; retrying with cpu_power,gpu_power"
		powermetrics --samplers cpu_power,gpu_power -i "$ms" -o "$dir/powermetrics.txt" >/dev/null 2>>"$dir/powermetrics.err" &
		pm_pid=$!
		sleep 2
		kill -0 "$pm_pid" 2>/dev/null || { log "powermetrics not running (see powermetrics.err)"; pm_pid=""; }
	fi
fi

# --- Wait for the lid ------------------------------------------------------------
cat <<EOF

Now:
  1. Make sure the Punktfunk stream to the Deck is running, WoW is in the game world,
     and the Deck's stats overlay is set to Detailed.
  2. Write down (on paper) the Deck overlay's first two lines now, lid open.
  3. Press Enter, then close the lid within 60 seconds.
EOF
if [ "$prompt" -eq 1 ]; then read -r _; fi
log "waiting for the lid to close"
closed_at=""
waited=0
while [ "$waited" -lt 60 ]; do
	if [ "$(lid_closed)" = "1" ]; then closed_at="$(date +%s)"; break; fi
	sleep 1
	waited=$((waited + 1))
done
if [ -n "$closed_at" ]; then
	log "lid closed after ${waited}s"
else
	log "lid not seen closing within 60 s (or the clamshell state is unreadable); timing starts anyway"
	closed_at="$(date +%s)"
fi
start_stamp="$(date '+%Y-%m-%d %H:%M:%S')"

# --- Sample until the time is up, then until the lid opens -------------------------
end_epoch=$((closed_at + minutes * 60))
mid_epoch=$((closed_at + minutes * 30))
mid_done=0
beeped=0
next_sample=0
last_sample=0
echo "time,elapsed_s,lid_closed,power_source,battery_pct,thermal_pressure,sleep_assertions,virtual_display_online" > "$dir/samples.csv"
log "sampling every ${interval}s for $minutes minutes, then until the lid opens"
take_sample() {
	local t batt src pct tp asr
	t="$(date +%s)"
	batt="$(pmset -g batt)"
	src="$(echo "$batt" | sed -n "s/.*Now drawing from '\(.*\)'.*/\1/p")"
	pct="$(echo "$batt" | grep -o '[0-9][0-9]*%' | head -1 | tr -d %)"
	tp="$(notifyutil -g com.apple.system.thermalpressurelevel 2>/dev/null | awk '{print $NF}')"
	asr="$(pmset -g assertions 2>/dev/null | awk '$1 == "PreventSystemSleep" || $1 == "PreventUserIdleSystemSleep" {s += $2} END {print s + 0}')"
	last_sample="$t"
	echo "$(date '+%H:%M:%S'),$((t - closed_at)),$1,${src:-?},${pct:-?},${tp:-?},$asr,$(virtual_online)" >> "$dir/samples.csv"
}
while :; do
	t="$(date +%s)"
	lid="$(lid_closed)"
	if [ "$t" -ge "$next_sample" ]; then
		take_sample "$lid"
		next_sample=$((t + interval))
	fi
	if [ "$mid_done" -eq 0 ] && [ "$t" -ge "$mid_epoch" ]; then
		system_profiler SPDisplaysDataType > "$dir/displays_mid.txt" 2>&1
		mid_done=1
	fi
	if [ "$t" -ge "$end_epoch" ]; then
		if [ "$beeped" -eq 0 ]; then
			log "test time over: waiting for the lid to open"
			printf '\a'
			afplay /System/Library/Sounds/Glass.aiff >/dev/null 2>&1 &
			echo
			echo "Time is up. With the lid STILL CLOSED, write on paper what the Deck overlay shows:"
			echo "  line 1 (mode and fps), received / decoded / presented fps, lost frames,"
			echo "  whether the picture kept updating, and any stutter or freeze you saw."
			echo "Then open the lid. (If the lid state cannot be read, press Enter after opening it.)"
			beeped=1
		fi
		[ "$lid" = "1" ] || break
		[ "$prompt" -eq 1 ] || break
		if read -r -t 1 _; then break; fi
		continue
	fi
	sleep 1
done
end_stamp="$(date '+%Y-%m-%d %H:%M:%S')"
log "measurement window closed (lid open or Enter)"
[ "$(date +%s)" = "$last_sample" ] || take_sample "$(lid_closed)"
system_profiler SPDisplaysDataType > "$dir/displays_end.txt" 2>&1

# --- Type in the paper notes, then restore ---------------------------------------------
if [ "$prompt" -eq 1 ]; then
	echo
	echo "Type in what you wrote down:"
	printf '  Overlay line 1 (mode and fps) with the lid closed: '; read -r o_line1
	printf '  received / decoded / presented fps with the lid closed: '; read -r o_rates
	printf '  lost frames shown: '; read -r o_lost
	printf '  Did the picture keep updating the whole time (y/n)? '; read -r o_alive
	printf '  Stutters or freezes seen (describe, or none): '; read -r o_notes
	{
		echo "overlay_line1: $o_line1"
		echo "rates_received_decoded_presented: $o_rates"
		echo "lost: $o_lost"
		echo "kept_updating: $o_alive"
		echo "notes: $o_notes"
	} > "$dir/deck_observations.txt"
fi
cleanup

# --- Sleep/wake events in the window and a summary ------------------------------------
pmset -g log 2>/dev/null | awk -v s="$start_stamp" -v e="$end_stamp" \
	'$1 ~ /^[0-9][0-9][0-9][0-9]-/ { ts = $1 " " $2; if (ts >= s && ts <= e) print }' > "$dir/pmset_log_window.txt"
sleeps="$(grep -cE '[[:space:]](Sleep|DarkWake|Wake)[[:space:]]' "$dir/pmset_log_window.txt")"
pm_pressure=""
if [ -s "$dir/powermetrics.txt" ]; then
	pm_pressure="$(grep -i 'pressure level' "$dir/powermetrics.txt" | sed 's/.*: *//' | sort | uniq -c | tr '\n' ';')"
fi
{
	echo "variant: $variant ${label:+($label)}"
	echo "window: $start_stamp .. $end_stamp (lid closed .. lid opened)"
	echo "SleepDisabled before: $orig; after: $(sleep_disabled)   <- must match; check again with: pmset -g | grep SleepDisabled"
	echo "SleepDisabled stored on disk now: $(disk_sleep_disabled) (absent or false: sleep allowed after a reboot)"
	echo "lid closed samples: $(awk -F, 'NR>1 && $3==1' "$dir/samples.csv" | wc -l | tr -d ' ') of $(($(wc -l < "$dir/samples.csv") - 1))"
	echo "Punktfunk virtual display online in lid-closed samples: $(awk -F, 'NR>1 && $3==1 {print $8}' "$dir/samples.csv" | sort | uniq -c | tr '\n' ';' | tr -s ' ') (1 = online, 0 = gone, ? = unknown)"
	echo "power source seen: $(awk -F, 'NR>1 {print $4}' "$dir/samples.csv" | sort -u | tr '\n' ' ')"
	echo "battery %: first $(awk -F, 'NR==2 {print $5}' "$dir/samples.csv"), last $(tail -1 "$dir/samples.csv" | cut -d, -f5)"
	echo "thermal pressure levels seen: $(awk -F, 'NR>1 {print $6}' "$dir/samples.csv" | sort -u | tr '\n' ' ')(0 nominal, 1 moderate, 2 heavy, 3 trapping, 4 sleeping)"
	[ -n "$pm_pressure" ] && echo "powermetrics pressure levels (count level): $pm_pressure"
	echo "displays listed by system_profiler at start/mid/end: $(grep -c 'Resolution:' "$dir/displays_start.txt")/$(grep -c 'Resolution:' "$dir/displays_mid.txt" 2>/dev/null)/$(grep -c 'Resolution:' "$dir/displays_end.txt") (the built-in panel drops out while the lid is closed; that is expected)"
	echo "sleep/wake log lines in window: $sleeps (see pmset_log_window.txt)"
	[ -f "$dir/deck_observations.txt" ] && cat "$dir/deck_observations.txt"
	echo
	echo "PASS needs: no Sleep/DarkWake in the window, the virtual display online in every lid-closed"
	echo "sample, the picture kept updating, and received fps with the lid closed within 3 fps of the"
	echo "lid-open reading. Thermal pressure 2 (heavy) or more = 'PASS with heat'."
} > "$dir/summary.txt"
chown -R "$real_user" "$out_root" 2>/dev/null
cat "$dir/summary.txt"
echo "Evidence: $dir"
