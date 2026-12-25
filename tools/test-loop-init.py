import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ut/loop-init"


class ParseArgs(unittest.TestCase):
    def run_args(self, args):
        return subprocess.run(["sh", str(SCRIPT), "--validate-args", args],
                              text=True, capture_output=True, timeout=2)

    def test_explicit_sd(self):
        r = self.run_args("quiet sdpart=/dev/mmcblk12p2 loopdir=raven-test")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "/dev/mmcblk12p2 mmcblk12 raven-test")

    def test_reject_unsafe(self):
        for args in ("loopdir=ut", "sdpart=/dev/sda2 loopdir=ut",
                     "sdpart=/dev/mmcblk0p0 loopdir=ut",
                     "sdpart=/dev/mmcblk0 loopdir=ut",
                     "sdpart=/dev/mmcblk0p2 loopdir=../ut",
                     "sdpart=/dev/mmcblk0p2 loopdir=ut loopdir=other",
                     "sdpart= sdpart=/dev/mmcblk0p2 loopdir=ut",
                     "sdpart=/dev/mmcblk0p2 loopdir= loopdir=ut",
                     "sdpart=/dev/mmcblk0p2 sdpart=/dev/mmcblk1p2 loopdir=ut",
                     "sdpart=/dev/mmcblk0p2 loopdir=a*",
                     "sdpart=/dev/mmcblk0p2"):
            with self.subTest(args=args):
                self.assertNotEqual(self.run_args(args).returncode, 0)


if __name__ == "__main__":
    unittest.main()
