#!/usr/bin/python3
# maple-af: contrast autofocus + tap-to-focus for the Xperia XZ Premium rear camera
# (IMX400 + ROHM BU64747GWZ). libcamera's soft ISP has no AF, so v4l2-relayd tees every unrotated
# frame, 2x-decimated to 640x480 I420, to tcpserversink 127.0.0.1:5747 (local only, nothing is stored;
# only the Y plane is used). While frames arrive this daemon keeps the lens subdev open (that powers
# the AF controller; its servo only runs while the sensor streams), searches the lens position with
# the highest contrast, then watches the scene and refocuses when it changed and holds still again.
# The patched camera app stores a tapped point (normalised sensor coordinates: the app rotates the
# viewfinder itself) in its own cache dir; a new point moves the focus window there. The same file
# carries flash requests for still photos ("on"/"auto"/"off"): the app is confined and cannot drive
# the LED, so this daemon lights white:flash in torch mode (auto: only in a dark scene) and the app
# shoots ~1.4 s later, once auto-exposure has adapted.
import subprocess
import fcntl, glob, os, re, socket, struct, threading, time
import numpy as np

PORT = 5747
FW, FH = 640, 480                 # decimated sensor-orientation frame (I420: Y plane first)
FRAME_BYTES = FW * FH * 3 // 2
VIDIOC_S_CTRL = 0xc008561c
CID_FOCUS_ABSOLUTE = 0x009a090a
POS_MIN, POS_MAX = 340, 1000      # usable lens range; 300 faulted the servo with the phone held upright
POS_FLAT = 380                    # no clear contrast peak: near-hyperfocal
SETTLE = 0.20                     # s from a lens move to a frame that shows it (servo + pipeline)
RAMP = 0.004 / 60                 # extra s per code moved (driver ramps in 60-code steps of ~4 ms)
TAP_FILE = "/home/phablet/.cache/camera.ubports/maple-focus.ini"
LENS_DELAY = 1.0                  # s after the first frame before the lens is powered
LENS_RETRY = 2.0                  # s between attempts when the lens does not answer
LED = "/sys/class/leds/white:flash"
FLASH_MAX_ON = 4.0                # s: safety, the app normally switches it off after the shot
DARK = 45                         # mean luma (0..255) below which "auto" fires

def log(*a):
    print(*a, flush=True)

def lens_path():
    for d in glob.glob("/sys/class/video4linux/v4l-subdev*"):
        try:
            if open(d + "/name").read().startswith("bu64747"):
                return "/dev/" + os.path.basename(d)
        except OSError:
            pass
    return None

class Lens:
    def __init__(self):
        self.fd = None
        self.pos = None
    def open(self):
        p = lens_path()
        if p:
            try:
                self.fd = os.open(p, os.O_RDWR)
            except OSError as e:
                log("lens open:", e)
    def close(self):
        if self.fd is not None:
            os.close(self.fd)
        self.fd, self.pos = None, None
    def set(self, pos):
        """move; returns the time the new position shows up in frames"""
        global POS_MIN
        pos = int(min(POS_MAX, max(POS_MIN, pos)))
        dist = abs(pos - self.pos) if self.pos is not None else POS_MAX - POS_MIN
        if self.fd is not None and pos != self.pos:
            try:
                fcntl.ioctl(self.fd, VIDIOC_S_CTRL, struct.pack("<Ii", CID_FOCUS_ABSOLUTE, pos))
                self.pos = pos
            except OSError as e:
                log("lens: move %s -> %d failed: %s" % (self.pos, pos, e))
                # a low position that faulted the servo is unsafe from now on (the chip
                # only recovers when the camera stops and its power drops)
                if self.pos is not None and self.pos < 450 and self.pos + 30 > POS_MIN:
                    POS_MIN = self.pos + 30
                    log("lens: lower limit raised to %d" % POS_MIN)
                self.close()
        return time.monotonic() + SETTLE + dist * RAMP

class Reader(threading.Thread):
    """reads frames as fast as the relay sends them and keeps only the latest one"""
    def __init__(self, sock):
        super().__init__(daemon=True)
        self.sock = sock
        self.cond = threading.Condition()
        self.frame, self.t, self.seq, self.alive = None, 0.0, 0, True
    def run(self):
        buf = bytearray(FRAME_BYTES)
        view = memoryview(buf)
        try:
            while True:
                got = 0
                while got < FRAME_BYTES:
                    n = self.sock.recv_into(view[got:])
                    if not n:
                        raise ConnectionError
                    got += n
                y = np.frombuffer(buf, np.uint8, FW * FH).reshape(FH, FW).copy()
                with self.cond:
                    self.frame, self.t, self.seq = y, time.monotonic(), self.seq + 1
                    self.cond.notify()
        except (OSError, ConnectionError):
            pass
        with self.cond:
            self.alive = False
            self.cond.notify()
    def next(self, after_seq, timeout=2.0):
        with self.cond:
            self.cond.wait_for(lambda: self.seq > after_seq or not self.alive, timeout)
            if not self.alive or self.seq <= after_seq:
                return None
            return self.frame, self.t, self.seq

def sharpness(frame, cx, cy, ww, wh, bin2):
    x0 = int(min(FW - ww, max(0, cx * FW - ww / 2)))
    y0 = int(min(FH - wh, max(0, cy * FH - wh / 2)))
    a = frame[y0:y0 + wh, x0:x0 + ww].astype(np.float32)
    if bin2:      # coarse: 2x2 binning keeps defocused edges and averages noise away
        a = a.reshape(wh // 2, 2, ww // 2, 2).mean(axis=(1, 3))
    m = a.mean()
    dx = np.diff(a, axis=1)[:-1, :]
    dy = np.diff(a, axis=0)[:, :-1]
    return float((dx * dx + dy * dy).mean()) / ((m + 8.0) ** 2)

def thumb(frame):
    return frame[::20, ::20].astype(np.float32)     # 24x32 scene signature

class AF:
    COARSE = (212, 160, True)     # ~1/3 of the frame
    FINE = (128, 96, False)
    def __init__(self, lens):
        self.lens = lens
        self.cx, self.cy = 0.5, 0.5
        self.ready = 0.0
        self.start()
    def start(self, near=None):
        """near=None: full sweep; else hill-climb around the current position"""
        self.scores = {}
        if near is None:
            self.state, self.plan = "coarse", list(range(POS_MIN, POS_MAX + 1, 70))
        else:
            self.state = "climb"
            self.plan = [near - 40, near, near + 40]
        self.goto(self.plan.pop(0))
    def goto(self, pos):
        self.cur = int(min(POS_MAX, max(POS_MIN, pos)))
        self.ready = self.lens.set(self.cur)
    def frame(self, frame, t):
        if t < self.ready:
            return
        if self.state in ("coarse", "fine", "climb"):
            win = self.COARSE if self.state == "coarse" else self.FINE
            self.scores[self.cur] = sharpness(frame, self.cx, self.cy, *win)
            if self.plan and not self.past_peak():
                self.goto(self.plan.pop(0))
                return
            self.finish_phase()
        elif self.state == "settle":
            self.ref = (sharpness(frame, self.cx, self.cy, *self.FINE), thumb(frame))
            self.prev, self.still = self.ref[1], 0
            self.state = "track"
        elif self.state == "track":
            # the picture moved away from the focused one or got much less sharp:
            # refocus once it holds still for a few frames
            th = thumb(frame)
            rs, rt = self.ref
            moved = float(np.abs(th - rt).mean()) > 10 or \
                sharpness(frame, self.cx, self.cy, *self.FINE) < 0.6 * rs
            self.still = self.still + 1 if float(np.abs(th - self.prev).mean()) < 2.5 else 0
            self.prev = th
            if moved and self.still >= 6:
                log("scene changed, refocus")
                self.cx, self.cy = 0.5, 0.5      # a tapped point is only kept for its scene
                self.start(near=self.cur)
    def past_peak(self):
        if self.state != "coarse" or len(self.scores) < 4:
            return False
        best = max(self.scores.values())
        return all(self.scores[p] < 0.6 * best for p in sorted(self.scores)[-2:])
    def finish_phase(self):
        sc = self.scores
        best = max(sc, key=sc.get)
        if self.state == "coarse":
            if sc[best] < 1.3 * float(np.median(list(sc.values()))):
                self.done(POS_FLAT, "flat scene")
                return
            self.state, self.scores = "fine", {}
            self.plan = list(range(best - 35, best + 36, 14))
            self.goto(self.plan.pop(0))
        elif self.state == "climb":
            ps = sorted(sc)
            if best == ps[0] and best > POS_MIN:          # still rising downwards
                self.plan = [best - 40]
            elif best == ps[-1] and best < POS_MAX:       # still rising upwards
                self.plan = [best + 40]
            elif len(ps) >= 3:
                self.done(self.parabola(best), "climb")
                return
            if len(sc) > 10 or not self.plan:
                self.start()                               # lost: full sweep
                return
            self.goto(self.plan.pop(0))
        else:
            self.done(self.parabola(best), "sweep")
    def parabola(self, best):
        ps = sorted(self.scores)
        i = ps.index(best)
        if 0 < i < len(ps) - 1:
            (x0, x1, x2) = ps[i - 1:i + 2]
            y0, y1, y2 = (self.scores[x] for x in (x0, x1, x2))
            den = y0 - 2 * y1 + y2
            if den < 0 and x1 - x0 == x2 - x1:
                return int(round(x1 + 0.5 * (x1 - x0) * (y0 - y2) / den))
        return best
    def done(self, pos, how):
        self.goto(pos)
        self.state = "settle"
        log("focus %d (%s) at (%.2f, %.2f)" % (self.cur, how, self.cx, self.cy))
    def tap(self, u, v):
        self.cx, self.cy = min(1, max(0, u)), min(1, max(0, v))
        log("tap at (%.2f, %.2f)" % (self.cx, self.cy))
        self.start()

class Flash:
    def __init__(self):
        self.until = 0.0
        self.fired = 0.0              # last time the LED was lit for a photo
    def set(self, on):
        try:
            mx = open(LED + "/max_brightness").read().strip() if on else "0"
            with open(LED + "/brightness", "w") as f:
                f.write(mx)
        except OSError as e:
            log("flash:", e)
            return
        self.until = time.monotonic() + FLASH_MAX_ON if on else 0.0
        if on:
            self.fired = time.monotonic()
    def request(self, mode, frame):
        if mode == "off":
            if self.until:
                self.set(False)
            return
        mean = float(frame[::8, ::8].mean())
        fire = mode == "on" or (mode == "auto" and mean < DARK)
        log("flash %s (scene luma %.0f): %s" % (mode, mean, "on" if fire else "not needed"))
        if fire:
            self.set(True)
    def tick(self):
        if self.until and time.monotonic() > self.until:
            log("flash: safety off")
            self.set(False)

def tap_mtime():
    try:
        return os.stat(TAP_FILE).st_mtime
    except OSError:
        return None

def read_requests():
    """-> (point, flash, still) lines as raw strings, so a change in each can be told apart"""
    try:
        txt = open(TAP_FILE).read()
    except OSError:
        return None, None, None
    p = re.search(r"^point=(.*)$", txt, re.M)
    f = re.search(r"^flash=(.*)$", txt, re.M)
    st = re.search(r"^still=(.*)$", txt, re.M)
    return (p.group(1) if p else None), (f.group(1) if f else None), (st.group(1) if st else None)

PICTURES = "/home/phablet/Pictures/"

def start_still(v):
    """the app saved a photo (still=<path>|<ms>): replace it by a full-resolution capture.
    Runs as its own transient unit because maple-still stops the relay (and this daemon)."""
    path = (v or "").strip().strip('"').rsplit("|", 1)[0]
    real = os.path.realpath(path)
    if not real.startswith(PICTURES) or not real.lower().endswith(".jpg") or not os.path.isfile(real):
        log("still: ignoring %r" % path)
        return
    log("still: full-resolution capture for %s" % os.path.basename(real))
    subprocess.Popen(["systemd-run", "--no-block", "--collect", "--quiet",
                      "/usr/local/bin/maple-still", "--replace", real])

def parse_point(v):
    m = re.match(r"\"?([0-9.]+)[ ,_]+([0-9.]+)", v or "")
    return (float(m.group(1)), float(m.group(2))) if m else None

def session(sock, lens):
    reader = Reader(sock)
    reader.start()
    got = reader.next(0)
    if not got:
        return
    log("camera running")
    af = None
    # the lens servo only works once the sensor streams: a move right at the first frame was
    # NACKed (ENXIO); open the lens a moment later and retry calmly if it still fails
    lens_at = got[1] + LENS_DELAY
    flash = Flash()
    last_mtime = tap_mtime()          # ignore requests from before this session
    last_point, last_flash, last_still = read_requests()
    seq, n = got[2], 0
    try:
        while True:
            got = reader.next(seq)
            if not got:
                break
            frame, t, seq = got
            n += 1
            if af is None and t >= lens_at:
                lens.open()
                if lens.fd is not None:
                    af = AF(lens)          # its first move fails and closes the lens if not ready
                if lens.fd is None:
                    af, lens_at = None, t + LENS_RETRY
                else:
                    log("lens on")
            elif af is not None and lens.fd is None:
                log("lens lost, retrying")
                af, lens_at = None, t + LENS_RETRY
            if n % 2 == 0:
                m = tap_mtime()
                if m != last_mtime:
                    last_mtime = m
                    point, fl, still = read_requests()
                    if still != last_still:
                        last_still = still
                        if still and time.monotonic() - flash.fired < 15:
                            log("still: flash photo, keeping the app's image")
                        elif still:
                            start_still(still)
                    if fl != last_flash:
                        last_flash = fl
                        if fl:
                            flash.request(fl.split()[0], frame)
                    if point != last_point:
                        last_point = point
                        p = parse_point(point)
                        if p and af is not None:
                            af.tap(*p)
                flash.tick()
            if af is not None:
                af.frame(frame, t)
    finally:
        if flash.until:
            flash.set(False)

def main():
    lens = Lens()
    while True:
        try:
            sock = socket.create_connection(("127.0.0.1", PORT), timeout=3)
        except OSError:
            time.sleep(0.5)           # relay idle: camera not in use
            continue
        try:
            session(sock, lens)
        finally:
            sock.close()
            if lens.fd is not None:
                log("camera stopped, lens released")
                lens.close()

if __name__ == "__main__":
    main()
