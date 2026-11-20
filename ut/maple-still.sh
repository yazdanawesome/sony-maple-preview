#!/bin/sh
# maple-still: full-resolution (2528x1896, 4.8 MP) still from the rear IMX400 WITHOUT libcamera's
# soft ISP and without the GPU: RAW10 frames straight from CAMSS (media-ctl + v4l2-ctl), developed
# on the CPU by maple-develop. (The earlier soft-ISP version at 2520x1888 led to hard hangs.)
# Flow: read the viewfinder's exposure/gain/focus -> stop the relay -> RAW grab with the same
# exposure and the lens held at the focus position -> start the relay (viewfinder pause ~2 s)
# -> develop in the background (nice) -> replace the photo the app saved, keeping its EXIF.
# usage (root): maple-still [--mode auto|single|night] [--night-bracket] [--replace] <photo.jpg>
#               maple-still [--mode auto|night] [--night-bracket|--long-ms 20..140] --probe
#               maple-still --measure request.json  (aggregate RAW statistics only)
set -u
export LC_ALL=C
W=2528; H=1896
LOCK=/run/maple-still.lock
subdev() { for d in /sys/class/video4linux/v4l-subdev*; do grep -q "^$1" $d/name && echo /dev/$(basename $d); done; }

stop_lens() {
    if [ -n "$lp" ]; then
        kill "$lp" 2>/dev/null || :
        wait "$lp" 2>/dev/null || :
        lp=
    fi
}

restore() {
    stop_lens
    status=0
    if [ "$graph" = 1 ]; then
        if media-ctl -d /dev/media0 -r; then graph=0; else status=1; fi
    fi
    if [ "$long_changed" = 1 ]; then
        # Restore shutter before reducing the frame-length limit.
        if v4l2-ctl -d "$S" -c exposure="$exp" && v4l2-ctl -d "$S" -c vertical_blanking="$vb"; then
            long_changed=0
        else
            echo "maple-still: could not restore sensor timing" >&2
            status=1
        fi
    fi
    if [ "$was" = 1 ]; then
        if systemctl start v4l2-relayd; then was=0; else status=1; fi
    fi
    return "$status"
}

wait_idle() {
    i=0; while [ "$(cat /sys/bus/i2c/devices/0-0010/power/runtime_status)" != suspended ] && [ $i -lt 30 ]; do
        sleep 0.1; i=$((i + 1)); done
    [ $i -lt 30 ] || { echo "maple-still: sensor still busy" >&2; return 1; }
}

capture() {
    # lens: it only moves while the sensor streams; ramp to the focus position after STREAMON
    if [ -n "$L" ] && [ -n "$focus" ]; then
        python3 - "$L" "$focus" 9>&- <<'PY' &
import fcntl, os, struct, sys, time
fd = os.open(sys.argv[1], os.O_RDWR); target = int(sys.argv[2])
time.sleep(0.35)
pos = 512
for _ in range(40):
    step = max(-60, min(60, target - pos)); pos += step
    try: fcntl.ioctl(fd, 0xc008561c, struct.pack("<Ii", 0x009a090a, pos))
    except OSError: time.sleep(0.05); continue
    time.sleep(0.004)
    if pos == target: break
time.sleep(30)          # keep the lens powered/held until killed
PY
        lp=$!
    fi
    if ! timeout -k 2 20 v4l2-ctl -d /dev/video0 --stream-mmap=6 --stream-skip=13 --stream-count="$2" \
        --stream-to="$1" >/dev/null 2>&1; then
        stop_lens
        echo "maple-still: RAW capture failed" >&2
        return 1
    fi
    stop_lens
    bytes=$(stat -c %s "$1") || return 1
    [ "$bytes" -eq $(($2 * FB)) ] ||
        { echo "maple-still: truncated or inconsistent RAW frames" >&2; return 1; }
    echo "maple-still: $2 frames ${W}x${H} stride=$stride size=$FB"
}

grab_long() {
    # 5744 clocks/line at 2666666667 Hz. Automatic mode stops at ~69 ms;
    # the longer trial is explicit. Keep gain fixed so RAW can be rescaled.
    if [ -n "$long_ms" ]; then
        next_exp=$((long_ms * 2666666667 / 1000 / 5744))
    else
        next_exp=$((exp * 4))
        [ "$next_exp" -le 32000 ] || next_exp=32000
    fi
    if ! { [ "$next_exp" -ge $(((exp * 3 + 1) / 2)) ] &&
            [ "$next_exp" -le $((exp * 8)) ] && [ "$exp" -ge 1000 ]; }; then
        echo "maple-still: long/short ratio outside 1.5..8" >&2
        return 1
    fi
    next_vb=$((next_exp + 48 - H))
    [ "$next_vb" -ge "$vb" ] || next_vb=$vb
    wait_idle || return 1
    long_changed=1
    v4l2-ctl -d "$S" -c vertical_blanking="$next_vb" &&
        v4l2-ctl -d "$S" -c exposure="$next_exp" || return 1
    actual_exp=$(v4l2-ctl -d "$S" -C exposure | awk '{print $2}')
    [ "$actual_exp" = "$next_exp" ] || return 1
    capture "$tmp/long" 1 || return 1
    long_ratio=$(awk -v long="$next_exp" -v short="$exp" 'BEGIN{printf "%.5f", long / short}')
    echo "maple-still: exposure bracket short=$exp long=$next_exp ratio=$long_ratio"
}

grab() {
    S=$(subdev imx400); L=$(subdev bu64747)
    [ -n "$S" ] || return 1
    front=$(subdev imx258)
    if [ -n "$front" ] && [ "$(cat "/sys/class/video4linux/${front##*/}/device/power/runtime_status" 2>/dev/null)" = active ]; then
        echo "maple-still: front sensor busy; keeping the viewfinder JPEG" >&2
        return 1
    fi
    exp=$(v4l2-ctl -d "$S" -C exposure | awk '{print $2}')
    ag=$(v4l2-ctl -d "$S" -C analogue_gain | awk '{print $2}')
    dg=$(v4l2-ctl -d "$S" -C digital_gain | awk '{print $2}')
    vb=$(v4l2-ctl -d "$S" -C vertical_blanking | awk '{print $2}')
    focus=
    if [ -n "$L" ]; then focus=$(v4l2-ctl -d "$L" -C focus_absolute 2>/dev/null | awk '{print $2}'); fi
    for value in "$exp" "$ag" "$dg"; do
        case $value in ""|*[!0-9]*) echo "maple-still: invalid exposure or gain" >&2; return 1;; esac
    done
    case $vb in ""|*[!0-9]*) vb=0;; esac
    echo "maple-still: exposure=$exp again=$ag dgain=$dg vblank=$vb focus=${focus:-?}"
    if systemctl is-active -q v4l2-relayd; then
        was=1
        systemctl stop v4l2-relayd || return 1
    fi
    wait_idle || return 1
    M="media-ctl -d /dev/media0"
    graph=1
    $M -r || return 1
    $M -l '"msm_csiphy0":1->"msm_csid0":0[1],"msm_csid0":1->"msm_ispif0":0[1],"msm_ispif0":1->"msm_vfe0_rdi0":0[1]' || return 1
    F="fmt:SRGGB10_1X10/${W}x${H} field:none"
    $M -V "\"imx400 0-0010\":0[$F],\"msm_csiphy0\":0[$F],\"msm_csid0\":0[$F],\"msm_ispif0\":0[$F],\"msm_vfe0_rdi0\":0[$F]" || return 1
    # IMX400 S_FMT resets VBLANK to its mode default. Reapply the captured
    # frame length before exposure, otherwise a longer exposure is clamped.
    if [ "$vb" -ge 48 ]; then v4l2-ctl -d "$S" -c vertical_blanking="$vb" || return 1; fi
    v4l2-ctl -d "$S" -c exposure="$exp" -c analogue_gain="$ag" -c digital_gain="$dg" || return 1
    fmt=$(v4l2-ctl -d /dev/video0 --set-fmt-video=width=$W,height=$H,pixelformat=pRAA --get-fmt-video) || return 1
    stride=$(printf '%s\n' "$fmt" | awk '/Bytes per Line/{print $NF; exit}')
    FB=$(printf '%s\n' "$fmt" | awk '/Size Image/{print $NF; exit}')
    read_size=$(printf '%s\n' "$fmt" | awk '/Width\/Height/{print $NF; exit}')
    planes=$(printf '%s\n' "$fmt" | awk '/Number of planes/{print $NF; exit}')
    [ "$read_size" = "$W/$H" ] && [ "${planes:-1}" = 1 ] &&
        printf '%s\n' "$fmt" | grep -q "Pixel Format.*'pRAA'" &&
        [ "${stride:-0}" -ge $((W * 5 / 4)) ] && [ "${FB:-0}" -ge $((stride * H)) ] ||
        { echo "maple-still: unexpected RAW10 format" >&2; return 1; }
    capture "$tmp/capture" 3 || return 1
    if [ "$mode" != single ] && [ -z "$measure" ] && [ "$vb" -ge 48 ]; then
        if [ "$bracket" = 1 ] || { [ -e /etc/maple/night-bracket ] &&
                [ "$ag" -ge 900 ] && [ "$exp" -ge $(((H + vb - 48) * 9 / 10)) ]; }; then
            grab_long || echo "maple-still: long capture unavailable; using short burst" >&2
        fi
    fi
    restore
}

mode=auto
if [ "${1:-}" = --mode ]; then
    mode=${2:?missing mode}; shift 2
fi
case $mode in auto|single|night) ;; *) echo "maple-still: invalid mode" >&2; exit 2;; esac
bracket=0
if [ "${1:-}" = --night-bracket ]; then bracket=1; shift; fi
long_ms=
if [ "${1:-}" = --long-ms ]; then
    long_ms=${2:?missing exposure in milliseconds}; shift 2
    case $long_ms in [2-9][0-9]|1[0-3][0-9]|140) ;; *)
        echo "maple-still: --long-ms must be an integer between 20 and 140" >&2; exit 2;;
    esac
    if [ "$mode" = single ] || [ "${1:-}" != --probe ]; then
        echo "maple-still: use --long-ms with --probe in night or auto mode" >&2; exit 2
    fi
    bracket=1
fi
measure=
case ${1:-} in
    --replace) photo=${2:?missing photo}; out= ;;
    --probe) photo=; out=/dev/null ;;
    --measure) measure=${2:?missing statistics request}; photo=; out=/dev/null ;;
    *) photo=; out=${1:?usage: maple-still [--mode auto|single|night] [--replace] photo.jpg} ;;
esac
exec 9>"$LOCK"
flock -n 9 || { echo "maple-still: busy" >&2; exit 1; }
tmp=$(mktemp -d /run/maple-still.XXXXXX) || exit 1
was=0; graph=0; lp=; long_changed=0; long_ratio=
trap 'restore; rm -f "$tmp/capture" "$tmp/long" "$tmp/developed.jpg"; rmdir "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
start=$(date +%s%3N)
grab || exit 1
capture_ms=$(( $(date +%s%3N) - start ))
echo "maple-still: capture=${capture_ms}ms"

develop() {
    dest=$1; shift
    if [ -n "$long_ratio" ]; then set -- "$@" --long-raw "$tmp/long" --long-ratio "$long_ratio"; fi
    nice -n 8 python3 "${MAPLE_DEVELOP:-/usr/local/bin/maple-develop}" "$tmp/capture" "$dest" "$W" "$H" \
        --mode "$mode" --stride "$stride" --frame-size "$FB" --again "$ag" --dgain "$dg" "$@"
}
if [ -n "$photo" ]; then
    develop "$tmp/developed.jpg" --exif-from "$photo" || exit 1
    # Atomic rename on the destination filesystem, even though capture is on tmpfs.
    python3 - "$photo" "$tmp/developed.jpg" <<'PY' || exit 1
import os, shutil, stat, sys, tempfile
photo, developed = sys.argv[1:]
old = os.stat(photo, follow_symlinks=False)
if not stat.S_ISREG(old.st_mode):
    sys.exit("maple-still: refusing to replace non-regular file")
fd, temp = tempfile.mkstemp(prefix=".maple-still-", dir=os.path.dirname(os.path.abspath(photo)))
try:
    with os.fdopen(fd, "wb") as dst, open(developed, "rb") as src:
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fchown(dst.fileno(), old.st_uid, old.st_gid)
        os.fchmod(dst.fileno(), stat.S_IMODE(old.st_mode) & 0o777)
        os.fsync(dst.fileno())
    current = os.stat(photo, follow_symlinks=False)
    if (old.st_dev, old.st_ino, old.st_mtime_ns) != (current.st_dev, current.st_ino, current.st_mtime_ns):
        sys.exit("maple-still: photo changed, keeping original")
    os.replace(temp, photo)
finally:
    if os.path.exists(temp):
        os.unlink(temp)
PY
elif [ -n "$measure" ]; then
    develop "$out" --measure "$measure" || exit 1
else
    if [ "$out" = /dev/null ]; then
        develop "$out" --report-levels || exit 1
    else
        develop "$out" || exit 1
    fi
fi
echo "maple-still: complete=$(( $(date +%s%3N) - start ))ms"
