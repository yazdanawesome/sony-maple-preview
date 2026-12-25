"""Check Android boot v0 layout and that template metadata is never inherited."""
import gzip
import importlib.util
from pathlib import Path
import struct
import unittest


spec = importlib.util.spec_from_file_location("mk_ram_boot", Path(__file__).with_name("mk-ram-boot.py"))
mkboot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mkboot)


class RamBoot(unittest.TestCase):
    def test_layout_and_fresh_cmdline(self):
        page = 4096
        ramdisk = b"vendor initramfs goes here"
        header = bytearray(page)
        header[:8] = b"ANDROID!"
        struct.pack_into("<9I", header, 8, 32, 0x8000, len(ramdisk), 0x1000000,
                         0, 0, 0xF00000, page, 0)
        header[48:59] = b"legacy name"
        header[64:79] = b"legacy=cmdline!"
        kernel = b"fake ARM64 kernel"
        dtb = bytes.fromhex("d00dfeed") + b"a fake DTB"
        script = b"#!/bin/busybox sh\nexit 0\n"
        template = bytes(header) + bytes(page) + ramdisk
        new = mkboot.pack(template, kernel, dtb, script, "maple_test", "/dev/mmcblk0p2")
        ks, ka, rs, ra, _, _, ta, ps, v = struct.unpack_from("<9I", new, 8)
        self.assertEqual((ka, ra, ta, ps, v), (0x8000, 0x1000000, 0xF00000, page, 0))
        self.assertNotIn(b"legacy", new)
        self.assertIn(b"loopdir=maple_test", new[:page])
        self.assertIn(b"rdinit=/loop-init", new[:page])
        self.assertIn(b"sdpart=/dev/mmcblk0p2", new[:page])
        with self.assertRaisesRegex(ValueError, "sdpart"):
            mkboot.pack(template, kernel, dtb, script, "ut", "/dev/sda2")
        self.assertEqual(new[page+ks-len(dtb):page+ks], dtb)
        self.assertEqual(gzip.decompress(new[page:page+ks-len(dtb)]), kernel)
        disk = new[2*page:2*page+rs]
        self.assertTrue(disk.startswith(ramdisk))
        offset = (len(ramdisk) + 3) & ~3
        self.assertEqual(disk[offset:offset+6], b"070701")
        self.assertEqual(int(disk[offset+14:offset+22], 16), 0o100755)
        self.assertIn(b"loop-init\0", disk)
        self.assertIn(script, disk)
        self.assertIn(b"TRAILER!!!\0", disk)
        with self.assertRaisesRegex(ValueError, "directory"):
            mkboot.pack(template, kernel, dtb, script, "../ut", "/dev/mmcblk0p2")
        with self.assertRaisesRegex(ValueError, "truncated"):
            mkboot.pack(template[:-1], kernel, dtb, script, "ut", "/dev/mmcblk0p2")


if __name__ == "__main__":
    unittest.main()
