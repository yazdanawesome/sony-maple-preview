"""Host tests. No root privileges or hardware operations."""
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

BIN = Path(__file__).resolve().parents[1] / "build/raven-supervisor"


class Supervisor(unittest.TestCase):
    def run_config(self, config, delay=1.5):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "services.conf"
            p.write_text(config)
            proc = subprocess.Popen([str(BIN), str(p)], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            try:
                time.sleep(delay)
                if proc.poll() is None:
                    proc.terminate()
                out, _ = proc.communicate(timeout=6)
                return proc.returncode, out
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

    def test_restart_budget(self):
        rc, output = self.run_config("crash|exit 9|1|2\n")
        self.assertEqual(rc, 0, output)
        self.assertEqual(output.count("started pid="), 3, output)
        self.assertIn("restart budget exhausted", output)

    def test_invalid_config(self):
        for config in ("", "a||1|2\n", "a|true|1|2|extra\n",
                       "same|true|0|0\nsame|false|0|0\n", "x|true|1|+1\n",
                       "x|"+"a"*600+"|0|0\n"):
            with self.subTest(config=config[:30]):
                rc, out = self.run_config(config, 0.03)
                self.assertEqual(rc, 2, out)
                self.assertNotIn("started pid=", out)

    def test_bounded_shutdown_and_descendant(self):
        with tempfile.TemporaryDirectory() as d:
            pidfile = Path(d) / "pid"
            # Child ignores TERM; the supervisor must stop its whole group with KILL.
            cmd = f"trap '' TERM; sleep 60 & echo $! > {pidfile}; wait"
            start = time.monotonic()
            rc, output = self.run_config(f"stubborn|{cmd}|0|0\n", 0.35)
            self.assertEqual(rc, 0, output)
            self.assertIn("shutdown grace expired", output)
            self.assertLess(time.monotonic() - start, 5)
            pid = int(pidfile.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()
