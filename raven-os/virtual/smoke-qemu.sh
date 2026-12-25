#!/usr/bin/env bash
# Test a guest using an explicitly provided x86-64 kernel and static BusyBox.
# Does not change the host bootloader, mount disks, or need VT-x/KVM.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
KERNEL="${1:?Usage: ./smoke-qemu.sh /path/to/x86_64/bzImage [static-busybox]}"
BUSYBOX="${2:-/usr/bin/busybox}"
test -s "$KERNEL" && test -x "$BUSYBOX"
for cmd in gcc python3 qemu-system-x86_64 timeout; do command -v "$cmd" >/dev/null; done
OUT="$HERE/out/smoke"
mkdir -p "$OUT"
gcc -static -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror "$ROOT/core/raven-supervisor.c" -o "$OUT/raven-supervisor"
python3 "$HERE/create-smoke-initramfs.py" "$BUSYBOX" "$OUT/raven-supervisor" "$OUT/initramfs.cpio.gz"
set +e
timeout 90 qemu-system-x86_64 -accel tcg -machine q35 -m 768 -smp 2 \
  -kernel "$KERNEL" -initrd "$OUT/initramfs.cpio.gz" \
  -append 'console=ttyS0 rdinit=/init panic=3 raven.smoketest=1' \
  -display none -serial stdio -monitor none -no-reboot >"$OUT/console.log" 2>&1
rc=$?
set -e
cat "$OUT/console.log"
test "$rc" -eq 0
grep -Fq '=== RAVEN OS VIRTUAL 0.3 ===' "$OUT/console.log"
grep -Fq 'Raven userspace supervisor 0.3 starting' "$OUT/console.log"
grep -Fq '[raven] heartbeat' "$OUT/console.log"
grep -Fq 'shutdown complete' "$OUT/console.log"
! grep -Eq 'Kernel panic|ERROR: raven-supervisor missing' "$OUT/console.log"
echo "PASS: QEMU boot, Raven service and graceful shutdown"
