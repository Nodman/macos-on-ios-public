#!/bin/bash
# Boot the integration-test VM built by build-rootfs.sh, run the suite in it, report.
#
#   tests/integration/vm/run-vm.sh IMAGE_DIR RESULTS_DIR [pytest args...]
#
# The repository is shared into the VM read-only; the VM has no network card. Uses KVM when
# /dev/kvm is usable, plain emulation (slower, a few minutes) otherwise. The root filesystem
# is used through a throwaway overlay, so the image stays clean. Exit code: the suite's.
set -euo pipefail

images="$(cd "${1:?usage: run-vm.sh IMAGE_DIR RESULTS_DIR [pytest args...]}" && pwd)"
results="${2:?usage: run-vm.sh IMAGE_DIR RESULTS_DIR [pytest args...]}"
shift 2
repo="$(cd "$(dirname "$0")/../../../../.." && pwd)"
[ -d "$repo/deckwire/deck-plugin" ] || { echo "run-vm.sh: can't find the repository" >&2; exit 1; }
mkdir -p "$results"
results="$(cd "$results" && pwd)"
rm -rf "${results:?}/"*
: > "$results/pytest-args"
if [ $# -gt 0 ]; then printf '%s\n' "$@" > "$results/pytest-args"; fi
# development aid: VM_SCRIPT=file runs that script in the VM instead of the suite
if [ -n "${VM_SCRIPT:-}" ]; then cp "$VM_SCRIPT" "$results/script.sh"; fi
qemu-img create -q -f qcow2 -F qcow2 -b "$images/rootfs.qcow2" "$results/overlay.qcow2"

if [ -w /dev/kvm ]; then
	accel=(-accel kvm -cpu host)
else
	echo "run-vm.sh: no usable /dev/kvm, emulating (slow)" >&2
	accel=(-accel tcg,thread=multi -cpu max)
fi
timeout "${VM_TIMEOUT:-2400}" qemu-system-x86_64 "${accel[@]}" -machine q35 -smp 4 -m 3072 \
	-kernel "$images/vmlinuz" -initrd "$images/initramfs.img" \
	-append "root=/dev/vda rw console=ttyS0 loglevel=4 systemd.show_status=0 panic=-1" \
	-drive "file=$results/overlay.qcow2,if=virtio,format=qcow2" \
	-virtfs "local,path=$repo,mount_tag=src,security_model=none,readonly=on" \
	-virtfs "local,path=$results,mount_tag=out,security_model=none" \
	-nic none -display none -serial "file:$results/console.log" -no-reboot || true
rm -f "$results/overlay.qcow2"

if [ ! -s "$results/result" ]; then
	echo "run-vm.sh: the VM produced no result; last console lines:" >&2
	tail -40 "$results/console.log" >&2 || true
	exit 1
fi
rc="$(cat "$results/result")"
tail -60 "$results/guest.log" || true
exit "$rc"
