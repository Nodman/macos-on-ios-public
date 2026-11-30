#!/bin/bash
# Build the throwaway Arch Linux VM the real-kernel integration tests run in.
#
#   sudo tests/integration/vm/build-rootfs.sh OUT_DIR
#
# Produces OUT_DIR/rootfs.qcow2 (ext4), OUT_DIR/vmlinuz and OUT_DIR/initramfs.img. Needs root
# (chroot, mounts), curl, zstd, tar, mkfs.ext4 (e2fsprogs >= 1.43 for `-d`) and qemu-img.
#
# Why Arch: it is what SteamOS is built from, and its stock kernel ships dummy_hcd (the
# kernel's loopback USB device controller) together with libcomposite, usb_f_hid, usb_f_ncm,
# usbhid, hid-playstation and cdc_ncm, so a gadget built inside the VM is enumerated by the
# same kernel's USB host stack. Everything is pinned to one day of the Arch Linux Archive:
# the bootstrap tarball by SHA-256, the packages by the archive's dated repository (pacman
# verifies every package signature against the archlinux-keyring in that tarball).
set -euo pipefail

ARCHIVE_DATE="2026.11.01"
BOOTSTRAP="archlinux-bootstrap-${ARCHIVE_DATE}-x86_64.tar.zst"
BOOTSTRAP_URL="https://archive.archlinux.org/iso/${ARCHIVE_DATE}/${BOOTSTRAP}"
BOOTSTRAP_SHA256="655bc99849b80859173fa39338a6c910185e952173f6a1a61526cfa34ab8339c"
REPO_URL="https://archive.archlinux.org/repos/${ARCHIVE_DATE//.//}/\$repo/os/\$arch"
# base: systemd, iproute2, util-linux, ... ; the rest is what the tests drive or read.
# firewalld (with nftables) as on SteamOS: not enabled at boot, the firewall tests start it.
PACKAGES=(base linux mkinitcpio python python-pytest python-dbus python-gobject
          networkmanager dhcpcd usbutils iputils iproute2 kmod procps-ng firewalld)
IMAGE_SIZE="2G"

out="${1:?usage: build-rootfs.sh OUT_DIR}"
[ "$(id -u)" -eq 0 ] || { echo "build-rootfs.sh: run as root" >&2; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
work="$out/work"
root="$work/root.x86_64"

cleanup() {
	for m in "$root/dev/pts" "$root/dev" "$root/sys" "$root/proc" "$root"; do
		mountpoint -q "$m" 2>/dev/null && umount -l "$m" || true
	done
}
trap cleanup EXIT

if [ ! -f "$out/$BOOTSTRAP" ]; then
	curl -fsSL --retry 3 -o "$out/$BOOTSTRAP.part" "$BOOTSTRAP_URL"
	mv "$out/$BOOTSTRAP.part" "$out/$BOOTSTRAP"
fi
echo "$BOOTSTRAP_SHA256  $out/$BOOTSTRAP" | sha256sum -c -

rm -rf "$work"
mkdir -p "$work"
tar --zstd -xf "$out/$BOOTSTRAP" -C "$work" --numeric-owner 2>/dev/null || \
	tar --zstd -xf "$out/$BOOTSTRAP" -C "$work" --numeric-owner
mount --bind "$root" "$root"
mount -t proc proc "$root/proc"
mount -t sysfs sys "$root/sys"
mount --bind /dev "$root/dev"
mount --bind /dev/pts "$root/dev/pts"
cp -L /etc/resolv.conf "$root/etc/resolv.conf"
# A TLS-intercepting proxy on the build machine (not on CI) needs its CA inside the chroot too.
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then cp "$BUILD_CA_BUNDLE" "$root/etc/ssl/certs/ca-certificates.crt"; fi
echo "Server = $REPO_URL" > "$root/etc/pacman.d/mirrorlist"
sed -i 's/^#\?ParallelDownloads.*/ParallelDownloads = 8/; s/^CheckSpace/#CheckSpace/' "$root/etc/pacman.conf"
# The initramfs only has to find a virtio disk; no autodetect (that would look at the build host).
cat > "$root/etc/mkinitcpio.conf" <<'EOF'
MODULES=(virtio_pci virtio_blk ext4 9p 9pnet_virtio)
BINARIES=()
FILES=()
HOOKS=(base udev modconf block filesystems)
COMPRESSION="zstd"
EOF
chroot "$root" /bin/bash -euc '
	pacman-key --init >/dev/null
	pacman-key --populate archlinux >/dev/null
	pacman -Sy --noconfirm --needed '"${PACKAGES[*]}"' >/dev/null
	pacman -Q linux python systemd networkmanager dhcpcd python-pytest firewalld
'

# ---- configure the guest ------------------------------------------------------------------
install -m 0644 "$here/guest/deckwire-it.service" "$root/etc/systemd/system/deckwire-it.service"
install -m 0644 "$here/guest/90-deckwire-it.conf" "$root/etc/NetworkManager/conf.d/90-deckwire-it.conf"
ln -sf /etc/systemd/system/deckwire-it.service "$root/etc/systemd/system/multi-user.target.wants/deckwire-it.service"
ln -sf /usr/lib/systemd/system/NetworkManager.service "$root/etc/systemd/system/multi-user.target.wants/NetworkManager.service"
# NetworkManager runs as on SteamOS; systemd-networkd is started by the tests in their own
# network namespace only, so its socket units must not start it in the root namespace.
for u in systemd-networkd.service systemd-networkd.socket systemd-networkd-varlink.socket \
	systemd-networkd-resolve-hook.socket systemd-networkd-varlink-metadata.socket \
	systemd-network-generator.service systemd-resolved.service; do
	rm -f "$root/etc/systemd/system/"*.wants/"$u"
done
mkdir -p "$root/src" "$root/out"
cat > "$root/etc/fstab" <<'EOF'
/dev/vda  /     ext4  rw,noatime  0 1
src       /src  9p    trans=virtio,version=9p2000.L,ro,msize=262144,nofail  0 0
out       /out  9p    trans=virtio,version=9p2000.L,rw,msize=262144,nofail  0 0
EOF
echo "deckwire-it" > "$root/etc/hostname"
# no first-boot questions on the serial console
ln -sf /dev/null "$root/etc/systemd/system/systemd-firstboot.service"
ln -sf /usr/share/zoneinfo/UTC "$root/etc/localtime"
echo "LANG=C.UTF-8" > "$root/etc/locale.conf"
# This marker is what tests/integration/conftest.py takes as "inside the throwaway VM".
echo "deckwire integration-test VM, built $(date -u +%Y-%m-%dT%H:%MZ) from Arch Linux Archive $ARCHIVE_DATE" \
	> "$root/etc/deckwire-it-vm"
systemd-machine-id-setup --root="$root" >/dev/null 2>&1 || true
# ... and if systemd applies its presets anyway (first boot), they say the same
mkdir -p "$root/etc/systemd/system-preset"
printf '%s\n' "disable systemd-networkd.service" "disable systemd-networkd.socket" \
	"disable systemd-networkd-varlink.socket" "disable systemd-resolved.service" \
	"disable firewalld.service" \
	"enable NetworkManager.service" "enable deckwire-it.service" \
	> "$root/etc/systemd/system-preset/10-deckwire-it.preset"
rm -rf "$root/var/cache/pacman/pkg/"* "$root/etc/resolv.conf"

cp "$root/boot/vmlinuz-linux" "$out/vmlinuz"
cp "$root/boot/initramfs-linux.img" "$out/initramfs.img"
cleanup
trap - EXIT
rm -f "$out/rootfs.img" "$out/rootfs.qcow2"
mkfs.ext4 -q -L deckwire-it -d "$root" "$out/rootfs.img" "$IMAGE_SIZE"
qemu-img convert -c -O qcow2 -o compression_type=zstd "$out/rootfs.img" "$out/rootfs.qcow2"
chroot "$root" pacman -Q > "$out/packages.txt"
chmod 0644 "$out/vmlinuz" "$out/initramfs.img" "$out/rootfs.qcow2" "$out/packages.txt"
rm -rf "$work" "$out/rootfs.img" "$out/$BOOTSTRAP"
echo "built $out/rootfs.qcow2 ($(grep '^linux ' "$out/packages.txt"))"
