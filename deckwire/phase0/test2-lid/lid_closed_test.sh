#!/bin/bash
# lid_closed_test.sh - deckwire Phase 0, test 2: does the Mac keep streaming with the lid
# closed when the only other display is virtual?
#
# NOT RUN BY ITS AUTHOR (written without a Mac). Expect first-run fixes.
# Written for the bash 3.2 that macOS ships.
#
# Usage:
#   sudo ./lid_closed_test.sh                  candidate: pmset -a disablesleep 1, 15 minutes
#   sudo ./lid_closed_test.sh --no-apply       fallback variant (HDMI dummy plug): change nothing,
#                                              just log
# Options: --minutes N (default 15)  --interval S (default 10)  --no-powermetrics
#          --out DIR (default ~/deckwire-phase0/test2)  --label TEXT  --no-prompt
#
# What it changes: ONLY the system-wide "disablesleep" power setting (pmset -a disablesleep 1),
# and only after you type "yes". The original value is recorded first and is put back when
# the script exits for any reason it can catch (normal end, Ctrl-C, terminal closed, error).
# If the script is killed with SIGKILL or the Mac crashes, restore by hand; the exact command
# is printed at the start and saved as RESTORE_COMMANDS.txt in the results folder.
#
# What it records (results folder):
#   pmset_before.txt / pmset_after.txt   settings, assertions, thermal, battery, before and after
#   samples.csv                           every --interval seconds: lid state, power source,
#                                         battery %, thermal pressure level, CPU speed limit,
#                                         sleep-preventing assertions, online display count
#   powermetrics.txt                      thermal pressure and CPU/GPU power (sudo powermetrics)
#   displays_*.txt                        system_profiler SPDisplaysDataType at start, mid, end
#   pmset_log_window.txt                  pmset -g log lines from the test window (sleep/wake)
#   deck_observations.txt                 what you read on the Deck overlay (asked at the end)
#   summary.txt                           pass/fail inputs in one place
#
# Fan speed and temperatures are not available on Apple Silicon without third-party tools;
# the thermal pressure level and power figures are what macOS offers out of the box.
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
		-h|--help) sed -n '2,35p' "$0"; exit 0 ;;
		*) echo "error: unknown option $1 (see --help)" >&2; exit 2 ;;
	esac
done
case "$minutes$interval" in *[!0-9]*|"") echo "error: --minutes and --interval take whole numbers" >&2; exit 2 ;; esac
if [ "$(uname -s)" != "Darwin" ]; then echo "error: run this on the Mac" >&2; exit 1; fi
if [ "$(id -u)" -ne 0 ]; then
	echo "error: run with sudo (pmset changes and powermetrics need root): sudo $0 [options]" >&2
	exit 1
fi

real_user="${SUDO_USER:-root}"
user_home="$(dscl . -read "/Users/$real_user" NFSHomeDirectory 2>/dev/null | awk '{print $2}')"
[ -n "$user_home" ] || user_home="/Users/$real_user"
[ -n "$out_root" ] || out_root="$user_home/deckwire-phase0/test2"
variant="disablesleep"
[ "$apply" -eq 1 ] || variant="no-apply"
dir="$out_root/$(date +%Y%m%d-%H%M%S)-$variant${label:+-$label}"
mkdir -p "$dir" || exit 1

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
		echo "### clamshell"; ioreg -r -k AppleClamshellState -d 4 | grep -E '"AppleClamshell(State|CausesSleep)"'
		echo "### thermal pressure (0 nominal, 1 moderate, 2 heavy, 3 trapping, 4 sleeping)"
		notifyutil -g com.apple.system.thermalpressurelevel 2>&1
	} > "$1" 2>&1
}

sleep_disabled() { pmset -g | awk '/SleepDisabled/ {print $2; found=1} END {if (!found) print 0}'; }
lid_closed() { ioreg -r -k AppleClamshellState -d 4 | awk '/"AppleClamshellState"/ {print ($3 == "Yes") ? 1 : 0; exit}'; }

# --- Record the starting state -------------------------------------------------
orig="$(sleep_disabled)"
snapshot "$dir/pmset_before.txt"
system_profiler SPDisplaysDataType > "$dir/displays_start.txt" 2>&1
{
	echo "# Restore the power setting this test may have changed:"
	echo "sudo pmset -a disablesleep $orig"
} > "$dir/RESTORE_COMMANDS.txt"

cat <<EOF

=== deckwire Phase 0, test 2: lid closed ($variant) ===
Results: $dir

Safety
  - MacBook on its charger, on a hard flat surface (not a bed, sofa or bag), vents clear.
  - Stay nearby for the whole $minutes minutes. Ctrl-C ends the test early and restores settings.
  - If anything looks wrong (very hot, fans at full for minutes), open the lid and press Ctrl-C.

Starting state: SleepDisabled = $orig
EOF
if [ "$apply" -eq 1 ]; then
	cat <<EOF
This script will run:      pmset -a disablesleep 1
and on exit it will run:   pmset -a disablesleep $orig
If the restore ever fails to run, type:  sudo pmset -a disablesleep $orig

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
		snapshot "$dir/pmset_after.txt"
	fi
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
  2. Write down the Deck overlay's first line now (mode and fps), lid open.
  3. Press Enter, then close the lid within 60 seconds.
EOF
if [ "$prompt" -eq 1 ]; then read -r _; fi
start_stamp="$(date '+%Y-%m-%d %H:%M:%S')"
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
	log "lid did not close within 60 s (or the clamshell state is unreadable); timing starts anyway"
	closed_at="$(date +%s)"
fi

# --- Sample for the test duration -------------------------------------------------
end_epoch=$((closed_at + minutes * 60))
mid_epoch=$((closed_at + minutes * 30))
mid_done=0
echo "time,elapsed_s,lid_closed,power_source,battery_pct,thermal_pressure,cpu_speed_limit,sleep_assertions,displays" > "$dir/samples.csv"
log "sampling every ${interval}s for $minutes minutes"
while [ "$(date +%s)" -lt "$end_epoch" ]; do
	t="$(date +%s)"
	batt="$(pmset -g batt)"
	src="$(echo "$batt" | sed -n "s/.*Now drawing from '\(.*\)'.*/\1/p")"
	pct="$(echo "$batt" | grep -o '[0-9][0-9]*%' | head -1 | tr -d %)"
	tp="$(notifyutil -g com.apple.system.thermalpressurelevel 2>/dev/null | awk '{print $2}')"
	csl="$(pmset -g therm 2>/dev/null | awk -F= '/CPU_Speed_Limit/ {gsub(/ /,"",$2); print $2}')"
	asr="$(pmset -g assertions 2>/dev/null | awk '$1 == "PreventSystemSleep" || $1 == "PreventUserIdleSystemSleep" {s += $2} END {print s + 0}')"
	nd=""
	if [ "$mid_done" -eq 0 ] && [ "$t" -ge "$mid_epoch" ]; then
		system_profiler SPDisplaysDataType > "$dir/displays_mid.txt" 2>&1
		nd="$(grep -c 'Resolution:' "$dir/displays_mid.txt")"
		mid_done=1
	fi
	echo "$(date '+%H:%M:%S'),$((t - closed_at)),$(lid_closed),${src:-?},${pct:-?},${tp:-?},${csl:-?},$asr,$nd" >> "$dir/samples.csv"
	sleep "$interval"
done
end_stamp="$(date '+%Y-%m-%d %H:%M:%S')"
log "test time over"
system_profiler SPDisplaysDataType > "$dir/displays_end.txt" 2>&1
printf '\a'
afplay /System/Library/Sounds/Glass.aiff >/dev/null 2>&1 &

# --- Read the Deck, then restore -----------------------------------------------------
if [ "$prompt" -eq 1 ]; then
	echo
	echo "Time is up. Before opening the lid, read the Deck overlay (Detailed) and answer:"
	printf '  Overlay line 1 now (mode and fps), as shown: '; read -r o_line1
	printf '  received / decoded / presented fps now: '; read -r o_rates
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
	echo "Now open the lid and press Enter."
	read -r _
fi
cleanup

# --- Sleep/wake events in the window and a summary ------------------------------------
pmset -g log 2>/dev/null | awk -v s="$start_stamp" -v e="$end_stamp" \
	'$1 ~ /^[0-9][0-9][0-9][0-9]-/ { ts = $1 " " $2; if (ts >= s && ts <= e) print }' > "$dir/pmset_log_window.txt"
sleeps="$(grep -cE '[[:space:]](Sleep|DarkWake|Wake)[[:space:]]' "$dir/pmset_log_window.txt")"
{
	echo "variant: $variant ${label:+($label)}"
	echo "window: $start_stamp .. $end_stamp (lid timing from first closed sample)"
	echo "SleepDisabled before: $orig; after: $(sleep_disabled)"
	echo "lid closed samples: $(awk -F, 'NR>1 && $3==1' "$dir/samples.csv" | wc -l | tr -d ' ') of $(($(wc -l < "$dir/samples.csv") - 1))"
	echo "power source seen: $(awk -F, 'NR>1 {print $4}' "$dir/samples.csv" | sort -u | tr '\n' ' ')"
	echo "battery %: first $(awk -F, 'NR==2 {print $5}' "$dir/samples.csv"), last $(tail -1 "$dir/samples.csv" | cut -d, -f5)"
	echo "thermal pressure levels seen: $(awk -F, 'NR>1 {print $6}' "$dir/samples.csv" | sort -u | tr '\n' ' ')(0 nominal .. 4 sleeping)"
	echo "CPU speed limits seen: $(awk -F, 'NR>1 {print $7}' "$dir/samples.csv" | sort -u | tr '\n' ' ')"
	echo "displays online at start/mid/end: $(grep -c 'Resolution:' "$dir/displays_start.txt")/$(grep -c 'Resolution:' "$dir/displays_mid.txt" 2>/dev/null)/$(grep -c 'Resolution:' "$dir/displays_end.txt")"
	echo "sleep/wake log lines in window: $sleeps (see pmset_log_window.txt)"
	[ -f "$dir/deck_observations.txt" ] && cat "$dir/deck_observations.txt"
	echo
	echo "PASS needs: no Sleep/DarkWake in the window, the picture kept updating, and the received"
	echo "fps with the lid closed within a few fps of the lid-open reading."
} > "$dir/summary.txt"
chown -R "$real_user" "$out_root" 2>/dev/null
cat "$dir/summary.txt"
echo "Evidence: $dir"
