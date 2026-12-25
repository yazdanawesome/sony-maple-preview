# Engineering notes / validation status

## What was tested in this package

- C supervisor compiles with strict warnings (`-Wall -Wextra -Wpedantic -Werror`).
- Smoke test starts a child process, receives termination, and exits cleanly.
- Scripts were checked for syntax where the build host provides Bash; full kernel downloads/builds are intentionally deferred to the user's Linux/WSL environment.

## Known gaps

- Supervisor is not a production init system: no privilege separation, dependency graph, readiness protocol, cgroups, watchdog, structured IPC, or PID 1 signal semantics yet.
- The virtual kernel and initramfs must be built on a Linux/WSL host; no prebuilt binary is claimed here.
- Maple kernel build is not equivalent to a complete G8142 boot image. The rootfs and firmware pipeline still needs exact reproducible packaging.
- No backup script copies raw partitions. The first preflight only inventories names and properties. TWRP backup selection must be reviewed against actual partition layout before any backup/restore operation.

## Validation commands

```sh
make clean all test
bash -n virtual/build.sh virtual/run.sh maple/fetch-sources.sh
```
