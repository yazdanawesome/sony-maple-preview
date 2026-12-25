#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$ROOT/virtual/work"
OUT="$ROOT/virtual/out"
JOBS="${JOBS:-1}"
LINUX_VER="6.12.30"
BUSYBOX_VER="1.36.1"
mkdir -p "$WORK" "$OUT"
need(){ command -v "$1" >/dev/null 2>&1 || { echo "Missing tool: $1" >&2; exit 2; }; }
for x in make gcc wget tar gzip cpio bc bison flex perl python3; do need "$x"; done
need qemu-system-x86_64
cd "$WORK"
fetch(){ local url="$1" file="$2"; [ -f "$file" ] || wget -O "$file" "$url"; }
fetch "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-${LINUX_VER}.tar.xz" "linux-${LINUX_VER}.tar.xz"
fetch "https://busybox.net/downloads/busybox-${BUSYBOX_VER}.tar.bz2" "busybox-${BUSYBOX_VER}.tar.bz2"
[ -d "linux-${LINUX_VER}" ] || tar -xf "linux-${LINUX_VER}.tar.xz"
[ -d "busybox-${BUSYBOX_VER}" ] || tar -xf "busybox-${BUSYBOX_VER}.tar.bz2"
cd "$WORK/linux-${LINUX_VER}"
make x86_64_defconfig
scripts/config --enable CONFIG_BLK_DEV_INITRD --enable CONFIG_RD_GZIP --enable CONFIG_SERIAL_8250 --enable CONFIG_SERIAL_8250_CONSOLE --enable CONFIG_DEVTMPFS --enable CONFIG_DEVTMPFS_MOUNT
make olddefconfig
make -j"$JOBS" bzImage
KERNEL="$WORK/linux-${LINUX_VER}/arch/x86/boot/bzImage"
cd "$WORK/busybox-${BUSYBOX_VER}"
make defconfig
# Prefer a static BusyBox so the initramfs has no external shared-library dependency.
sed -i 's/^# CONFIG_STATIC is not set/CONFIG_STATIC=y/' .config
make oldconfig </dev/null
make -j"$JOBS"
make CONFIG_PREFIX="$OUT/rootfs" install
mkdir -p "$OUT/rootfs"/{proc,sys,dev,run,tmp,etc/raven,usr/sbin}
cp "$ROOT/virtual/init" "$OUT/rootfs/init"
cp "$ROOT/virtual/services.conf" "$OUT/rootfs/etc/raven/services.conf"
# Build the Raven supervisor against the BusyBox initramfs userspace.
${CC:-gcc} -static -std=c11 -O2 -Wall -Wextra -Wpedantic -D_POSIX_C_SOURCE=200809L "$ROOT/core/raven-supervisor.c" -o "$OUT/rootfs/usr/sbin/raven-supervisor"
chmod +x "$OUT/rootfs/init"
cd "$OUT/rootfs"
find . -print0 | sort -z | cpio --null -ov --format=newc 2>"$OUT/cpio.log" | gzip -9 > "$OUT/initramfs.cpio.gz"
cp "$KERNEL" "$OUT/bzImage"
printf 'Built virtual kernel and initramfs in %s\n' "$OUT"
printf 'Next: cd %s/virtual && ./run.sh\n' "$ROOT"
