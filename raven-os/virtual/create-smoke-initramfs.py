#!/usr/bin/env python3
"""Rootless newc writer for a small, isolated x86-64 test guest."""
import gzip
from pathlib import Path
import stat
import struct
import sys


def entry(name, data, mode, ino, major=0, minor=0):
    name = name.encode() + b"\0"
    align = lambda b: b + bytes(-len(b) % 4)
    values = (ino, mode, 0, 0, 1, 0, len(data), 0, 0, major, minor, len(name), 0)
    return align(b"070701"+b"".join(f"{n:08x}".encode() for n in values)+name)+align(data)


def require_static_x86_64(path):
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", data, 18)[0] != 62:
        raise ValueError(f"{path}: expected little-endian x86-64 ELF")
    phoff, = struct.unpack_from("<Q", data, 32)
    phsize, phnum = struct.unpack_from("<HH", data, 54)
    if phsize < 56 or phoff + phsize * phnum > len(data):
        raise ValueError(f"{path}: invalid ELF program header")
    if any(struct.unpack_from("<I", data, phoff+i*phsize)[0] == 3 for i in range(phnum)):
        raise ValueError(f"{path}: dynamically linked ELF; need static binary")
    return data


def build(busybox, supervisor, output):
    here = Path(__file__).resolve().parent
    records = []
    def add(name, mode, data=b"", major=0, minor=0):
        records.append(entry(name, data, mode, len(records)+1, major, minor))
    for directory in ("bin", "dev", "proc", "sys", "run", "tmp", "etc", "etc/raven", "usr", "usr/sbin"):
        add(directory, stat.S_IFDIR | 0o755)
    add("dev/console", stat.S_IFCHR | 0o600, major=5, minor=1)
    add("dev/null", stat.S_IFCHR | 0o666, major=1, minor=3)
    add("bin/busybox", stat.S_IFREG | 0o755, require_static_x86_64(busybox))
    for applet in ("sh", "mount", "mkdir", "cat", "sleep", "poweroff"):
        add("bin/"+applet, stat.S_IFLNK | 0o777, b"busybox")
    add("init", stat.S_IFREG | 0o755, (here/"init").read_bytes())
    add("usr/sbin/raven-supervisor", stat.S_IFREG | 0o755, require_static_x86_64(supervisor))
    add("etc/raven/services.conf", stat.S_IFREG | 0o644, (here/"services.conf").read_bytes())
    add("TRAILER!!!", 0)
    output.write_bytes(gzip.compress(b"".join(records), mtime=0))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: create-smoke-initramfs.py BUSYBOX SUPERVISOR OUTPUT")
    build(*map(Path, sys.argv[1:]))
