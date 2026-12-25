"""Test deterministic archive format and reject dynamic executables; no boot."""
import gzip
import importlib.util
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("mk", ROOT/"virtual/create-smoke-initramfs.py")
mk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mk)


class Initramfs(unittest.TestCase):
    def test_archive_layout(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root/"dummy.c"
            src.write_text("int main(void) { return 0; }\n")
            binary = root/"static"
            subprocess.run(["cc", "-static", str(src), "-o", str(binary)], check=True)
            out = root/"smoke.cpio.gz"
            # Deliberately use a static stub for BusyBox; this validates packaging ONLY.
            mk.build(binary, binary, out)
            first = out.read_bytes()
            mk.build(binary, binary, out)
            self.assertEqual(out.read_bytes(), first)
            data = gzip.decompress(first)
            entries = {}
            pos = 0
            while pos < len(data):
                header = data[pos:pos+110]
                self.assertEqual(header[:6], b"070701")
                v = [int(header[i:i+8], 16) for i in range(6,110,8)]
                pos += 110
                name = data[pos:pos+v[11]-1].decode()
                pos = (pos+v[11]+3)&~3
                payload = data[pos:pos+v[6]]
                pos = (pos+v[6]+3)&~3
                entries[name] = (v, payload)
            self.assertEqual(pos, len(data))
            self.assertIn("TRAILER!!!", entries)
            v, _ = entries["dev/console"]
            self.assertEqual((v[1] & stat.S_IFMT(v[1]), v[9], v[10]), (stat.S_IFCHR,5,1))
            self.assertEqual(entries["bin/sh"][1], b"busybox")
            self.assertTrue(entries["init"][1].startswith(b"#!/bin/sh"))
            self.assertIn("usr/sbin/raven-supervisor", entries)
            self.assertIn("etc/raven/services.conf", entries)

    def test_dynamic_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            p = root/"dummy.c"
            p.write_text("int main(void) { return 0; }\n")
            subprocess.run(["cc", str(p), "-o", str(root/"dynamic")], check=True)
            with self.assertRaisesRegex(ValueError, "dynamically linked"):
                mk.require_static_x86_64(root/"dynamic")


if __name__ == "__main__":
    unittest.main()
