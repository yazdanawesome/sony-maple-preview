#!/usr/bin/env python3
"""Report aggregate luma from the existing rear viewfinder tee; save no frames."""
import argparse
import json
import socket
import subprocess
import time

import numpy as np


Y_SIZE = 640*480
FRAME_SIZE = Y_SIZE*3//2


def summarize(luma):
    # The tee negotiates limited-range I420. Keep encoded values in the
    # report so a signal pinned to the nominal code 16 is identifiable.
    return np.quantile(luma, [.01, .50, .90, .99, .999]).tolist()


def connect_until(deadline):
    while True:
        try:
            return socket.create_connection(("127.0.0.1", 5747), timeout=1)
        except OSError:
            if time.monotonic() >= deadline:
                raise TimeoutError("rear viewfinder tee never started")
            time.sleep(.1)


def collect(seconds):
    deadline = time.monotonic()+seconds
    frame = memoryview(bytearray(FRAME_SIZE))
    with connect_until(deadline) as sock:
        n = 0
        luma = None
        while True:
            pos = 0
            while pos < len(frame):
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    if luma is None:
                        raise TimeoutError("viewfinder did not deliver a complete frame")
                    return {"frames_sampled": n, "y_p01_p50_p90_p99_p999": luma}
                sock.settimeout(min(remaining, 2.))
                try:
                    received = sock.recv_into(frame[pos:])
                except socket.timeout:
                    if luma is not None:
                        return {"frames_sampled": n, "y_p01_p50_p90_p99_p999": luma}
                    raise TimeoutError("viewfinder client received no frames") from None
                if not received:
                    raise ConnectionError("viewfinder stream stopped")
                pos += received
            n += 1
            # Sample periodically; retain only the last complete frame's stats.
            if n == 1 or n % 5 == 0:
                luma = summarize(np.frombuffer(frame, dtype=np.uint8, count=Y_SIZE))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--activate", action="store_true", help="hold a rear loopback reader while measuring")
    parser.add_argument("--seconds", type=float, default=5.)
    opt = parser.parse_args()
    if not 1 <= opt.seconds <= 15:
        parser.error("--seconds must be between 1 and 15")
    reader = None
    try:
        if opt.activate:
            reader = subprocess.Popen(["gst-launch-1.0", "-q", "v4l2src", "device=/dev/video50",
                                       "!", "fakesink", "sync=false"], stdout=subprocess.DEVNULL)
        print(json.dumps(collect(opt.seconds)))
    except OSError as exc:
        parser.exit(1, f"maple-viewfinder-stats: {exc}\n")
    finally:
        if reader is not None and reader.poll() is None:
            reader.terminate()
            try:
                reader.wait(2)
            except subprocess.TimeoutExpired:
                reader.kill()
                reader.wait()


if __name__ == "__main__":
    main()
