#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
[ -s "$HERE/out/bzImage" ] && [ -s "$HERE/out/initramfs.cpio.gz" ] || { echo 'Build first: ./build.sh' >&2; exit 2; }
exec qemu-system-x86_64 -machine q35 -m 1024 -smp 2 -kernel "$HERE/out/bzImage" -initrd "$HERE/out/initramfs.cpio.gz" -append 'console=ttyS0 rdinit=/init panic=10' -nographic -no-reboot
