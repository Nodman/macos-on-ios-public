#!/bin/sh
# Loopback session on one Mac: the patched host (`punktfunk1-host --source virtual`: virtual
# display, ScreenCaptureKit, this host's encoder) and Punktfunk's reference client
# (`punktfunk-probe`) on 127.0.0.1 with PyroWave asked for. The probe dumps the AUs it receives;
# decode_check decodes them with upstream's Metal decoder.
#
#   sh loopback.sh <punktfunk-host> <punktfunk-probe> <decode_check> <out dir>
#
# Needs Screen Recording permission for the host; on a hosted CI runner that is whatever the
# image grants. Prints where it stops. Exit status: 0 only if PyroWave frames arrived and decoded.
set -u
host=$1 probe=$2 decode=$3 out=$4
port=19777
mkdir -p "$out/home/.config"

echo "== host: punktfunk1-host --source virtual on 127.0.0.1:$port"
HOME="$out/home" XDG_CONFIG_HOME="$out/home/.config" RUST_LOG=info,pf_encode=debug,pf_capture=debug \
    PUNKTFUNK_PERF=1 PUNKTFUNK_ENCODER=pyrowave \
    "$host" punktfunk1-host --port "$port" --source virtual --allow-tofu --no-mdns \
    >"$out/host.log" 2>&1 &
host_pid=$!
trap 'kill "$host_pid" 2>/dev/null || true' EXIT
sleep 5
if ! kill -0 "$host_pid" 2>/dev/null; then
    echo "the host exited before a client connected:"
    tail -n 60 "$out/host.log"
    exit 1
fi

echo "== probe: --codec pyrowave --mode 1280x800x60 for 20 s"
RUST_LOG=info "$probe" --connect "127.0.0.1:$port" --codec pyrowave --mode 1280x800x60 \
    --seconds 20 --out "$out/loopback.pyrowave" >"$out/probe.log" 2>&1
probe_status=$?
kill "$host_pid" 2>/dev/null || true
sleep 2

echo "== host log, PyroWave and capture lines"
grep -iE 'pyrowave|capture|virtual display|screen ?capture|codec|error|warn' "$out/host.log" | head -n 80
echo "== probe log (tail)"
tail -n 40 "$out/probe.log"
echo "== probe exit status $probe_status"

if [ ! -s "$out/loopback.pyrowave" ]; then
    echo "no video reached the probe"
    exit 1
fi
if ! grep -q 'codec.*pyrowave\|pyrowave.*codec' "$out/probe.log"; then
    echo "note: the probe log does not name PyroWave as the session's codec"
fi
echo "== PyroWave on both ends?"
grep -q 'video codec negotiated codec=PyroWave' "$out/host.log" || { echo "the session did not negotiate PyroWave"; exit 1; }
grep -q 'pyrowave-metal encoder open' "$out/host.log" || { echo "the PyroWave encoder never opened"; exit 1; }
# Datagram-aligned AUs (the host's `shard_payload`) are whole windows; the decode removes them.
window=$(sed -n 's/.*datagram-aligned packetization on.*shard_payload=\([0-9]*\).*/\1/p' "$out/host.log" | head -n 1)
echo "== decode the received stream with upstream's Metal decoder (windows: ${window:-none})"
"$decode" --stream "$out/loopback.pyrowave" 600 ${window:-0}
