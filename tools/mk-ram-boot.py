#!/usr/bin/env python3
"""Build a Maple Android-v0 RAM-boot image from your own pmOS boot template."""
import argparse
import gzip
import importlib.util
from pathlib import Path
import re
import struct


def cpio_entry(name, data, mode, inode):
    name = name.encode() + b"\0"
    values = (inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name), 0)
    header = b"070701" + b"".join(f"{n:08x}".encode() for n in values)
    return align(header + name, 4) + align(data, 4)


def align(data, size):
    return data + bytes(-len(data) % size)


def pack(template, kernel, dtb, init, loopdir, sdpart):
    if not re.fullmatch(r"/dev/mmcblk[0-9]{1,3}p[1-9][0-9]{0,2}", sdpart):
        raise ValueError("sdpart must explicitly name a microSD partition")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", loopdir):
        raise ValueError("loopdir must be a single safe directory name")
    if len(template) < 1632 or template[:8] != b"ANDROID!":
        raise ValueError("expected an Android boot image")
    kernel_size, _, ramdisk_size, _, second, _, _, page, version = struct.unpack_from(
        "<9I", template, 8)
    if version or second or page not in (2048, 4096, 8192, 16384):
        raise ValueError("expected a v0 template with no second stage")
    start = page * (1+(kernel_size+page-1)//page)
    end = start+ramdisk_size
    if not ramdisk_size or end > len(template):
        raise ValueError("truncated template ramdisk")
    if dtb[:4] != bytes.fromhex("d00dfeed"):
        raise ValueError("expected a DTB, not DTS source")
    if kernel[:2] != b"\x1f\x8b":
        kernel = gzip.compress(kernel, compresslevel=6, mtime=0)
    kernel += dtb
    if not init.startswith(b"#!/bin/busybox sh"):
        raise ValueError("expected the Maple loop-init script")
    extra = cpio_entry("loop-init", init, 0o100755, 1) + cpio_entry("TRAILER!!!", b"", 0, 2)
    ramdisk = align(template[start:end], 4) + extra
    cmdline = (
        f"clk_ignore_unused loglevel=4 panic=5 rdinit=/loop-init "
        f"pmos_root=/dev/loop1 pmos_boot=/dev/loop0 pmos_rootfsopts=defaults loopdir={loopdir} sdpart={sdpart} "
        "security=apparmor v4l2loopback.devices=2 v4l2loopback.video_nr=50,51 "
        "v4l2loopback.exclusive_caps=1,1 v4l2loopback.card_label=Camera,Front-Camera"
    ).encode()
    if len(cmdline) >= 512:
        raise ValueError("kernel cmdline exceeds Android v0 primary command-line field")
    # Preserve addressing only. No template command line, board name or image ID.
    header = bytearray(page)
    header[:44] = template[:44]
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 16, len(ramdisk))
    header[64:64+len(cmdline)] = cmdline
    return bytes(header) + align(kernel, page) + align(ramdisk, page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("template", "kernel", "dtb", "output"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--loop-init", type=Path,
                        default=Path(__file__).resolve().parents[1] / "ut/loop-init")
    parser.add_argument("--loopdir", default="ut")
    parser.add_argument("--sdpart", required=True, help="Verified SD partition, no default")
    args = parser.parse_args()
    try:
        dtb = args.dtb.read_bytes()
        spec = importlib.util.spec_from_file_location("maple_gate", Path(__file__).with_name("check-maple-dtb.py"))
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        verdict = gate.audit(dtb)
        if verdict["static_policy"] != "PASS":
            raise ValueError("DTB blocked: " + "; ".join(verdict["errors"]))
        image = pack(args.template.read_bytes(), args.kernel.read_bytes(), dtb,
                     args.loop_init.read_bytes(), args.loopdir, args.sdpart)
        with args.output.open("xb") as out:
            out.write(image)
        print("Experimental image packaged; physical-device boot NOT APPROVED.")
    except (OSError, ValueError, UnicodeError, struct.error) as exc:
        parser.exit(1, f"mk-ram-boot: {exc}\n")


if __name__ == "__main__":
    main()
