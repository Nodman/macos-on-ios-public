#!/bin/bash
# Inside the throwaway VM (started by deckwire-it.service): load dummy_hcd, run the
# integration suite against the real kernel, leave the evidence in /out, power off.
# /src is the repository (read-only 9p), /out the results directory on the host.
set -u
out=/out
exec > >(tee -a "$out/guest.log") 2>&1
finish() {
	sync
	systemctl poweroff --no-block
}
trap finish EXIT

echo "== deckwire integration VM: $(uname -r), $(nproc) CPUs"
cat /etc/deckwire-it-vm
if ! mountpoint -q /src || ! mountpoint -q "$out"; then
	echo "9p shares missing"; echo 1 > "$out/result" 2>/dev/null; exit 1
fi

# Two dummy controllers: dummy_udc.0 for deckwire's gadget, dummy_udc.1 for the stand-in
# Steam Deck controller some tests plug in. is_super_speed lets a gadget connect at
# SuperSpeed or high speed, whichever its max_speed allows.
modprobe dummy_hcd is_super_speed=1 num=2 || { echo 1 > "$out/result"; exit 1; }
modprobe libcomposite
mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config
ls /sys/class/udc

# The plugin is copied, as onto a Deck; tests write their artefacts to /out/artifacts.
rm -rf /opt/deckwire && mkdir -p /opt/deckwire
cp -a /src/deckwire/deck-plugin /src/deckwire/phase0 /opt/deckwire/
mkdir -p "$out/artifacts"
args=()
if [ -s "$out/pytest-args" ]; then mapfile -t args < "$out/pytest-args"; fi
cd /opt/deckwire/deck-plugin
export DECKWIRE_IT=1 DECKWIRE_IT_ARTIFACTS="$out/artifacts" PYTHONDONTWRITEBYTECODE=1
if [ -f "$out/script.sh" ]; then
	# development aid: run a script dropped into the results directory instead of the suite
	bash "$out/script.sh"
else
	# with arguments, they name what to run (paths, -k ...); without, the whole suite
	if [ ${#args[@]} -eq 0 ]; then args=(tests/integration); fi
	python3 -m pytest -v -rs --junitxml="$out/junit.xml" "${args[@]}"
fi
rc=$?
dmesg > "$out/dmesg.txt"
journalctl -b --no-pager > "$out/journal.txt" 2>&1
echo "$rc" > "$out/result"
echo "== pytest exit code $rc"
