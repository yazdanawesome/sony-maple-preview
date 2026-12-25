# Raven OS 0.3 — Platform userspace engineering candidate

This extends dual-track 0.2. The Raven-owned supervisor now strictly validates service config, controls process groups, adopts orphan children, bounds restart attempts and performs a bounded shutdown. The guest init wrapper remains PID 1; the supervisor itself is not a complete init system, sandbox or AI core. Services are **trusted shell commands**, not untrusted input. Services that create new sessions/process groups may escape group control; a future cgroup-based implementation is required.

## Local tests on Ubuntu

```sh
sudo apt install build-essential python3
make clean test
```

## QEMU test with an already available x86-64 kernel

```sh
sudo apt install qemu-system-x86 busybox-static build-essential python3
# Copy the installed, readable virtual/generic kernel to a test directory if necessary.
bash virtual/smoke-qemu.sh /path/to/x86_64/vmlinuz /usr/bin/busybox
```

QEMU uses TCG software emulation, not KVM; it works without VT-x, but may be slow. The rootless packaging script uses a static BusyBox and static Raven supervisor. It requires a compatible kernel with initramfs and serial console support. The test guest boots, emits a heartbeat, terminates the supervisor, and powers off; the script checks the real console. This is a generic x86-64 runtime test, **not Maple hardware emulation**. The kernel used here is a test dependency, not Raven's final kernel.

The existing `virtual/build.sh` is retained from 0.2 as an alternate source-build route; it downloads versioned upstream archives and builds a Linux kernel and BusyBox. It is not executed in this session. The source-built kernel and its downloaded archives still need separate integrity and version review.

No device boot image is approved or included. See the parent README for the Maple track.
