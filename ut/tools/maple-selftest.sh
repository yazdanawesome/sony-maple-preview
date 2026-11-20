#!/bin/sh
# maple-selftest: read-only health check of the phone after a new kernel/image (Ubuntu Touch or pmOS).
# Prints one line per check (OK / FAIL / WARN) and exits non-zero if any check failed. Touches no
# hardware state beyond what reading sysfs does (the SLPI sensors stream briefly on a raw read).
# usage (root on the phone): maple-selftest.sh
fail=0; warn=0
ok()   { echo "OK    $*"; }
bad()  { echo "FAIL  $*"; fail=$((fail + 1)); }
soft() { echo "WARN  $*"; warn=$((warn + 1)); }
iio() { for d in /sys/bus/iio/devices/iio:device*; do [ "$(cat $d/name 2>/dev/null)" = "$1" ] && echo $d; done; }

echo "kernel $(uname -r) $(uname -v | cut -c1-60)"

# remote processors: ADSP (audio), modem, SLPI (sensors)
n=0
for r in /sys/class/remoteproc/remoteproc*; do
	[ -e "$r/name" ] || continue
	n=$((n + 1)); s=$(cat $r/state)
	[ "$s" = running ] && ok "remoteproc $(cat $r/name) $s" || bad "remoteproc $(cat $r/name) $s"
done
[ $n -ge 3 ] || bad "remoteprocs: only $n"

# Wi-Fi
if [ -d /sys/class/net/wlan0 ]; then ok "wlan0 present ($(cat /sys/class/net/wlan0/operstate))"
else bad "wlan0 missing"; fi

# sound card
if grep -q . /proc/asound/cards 2>/dev/null && ! grep -q "no soundcards" /proc/asound/cards; then
	ok "sound card: $(sed -n 's/^ *0 \[\([^]]*\)\].*/\1/p' /proc/asound/cards | tr -d ' ')"
else bad "no sound card"; fi

# SLPI sensors (qcom_smgr IIO): one raw read each
for s in accel:in_accel_x_raw gyro:in_anglvel_x_raw mag:in_magn_x_raw pressure:in_pressure_raw \
	 prox-light:in_proximity_raw prox-light:in_illuminance_raw; do
	d=$(iio qcom-smgr-${s%%:*}); f=${s#*:}
	if [ -z "$d" ]; then bad "sensor qcom-smgr-${s%%:*} missing"; continue; fi
	[ -e "$d/$f" ] || { soft "sensor ${s%%:*}: no $f"; continue; }
	v=$(cat $d/$f 2>/dev/null) && ok "sensor ${s%%:*} $f=$v" || bad "sensor ${s%%:*} $f read failed"
done

# cameras (CAMSS media graph)
if command -v media-ctl >/dev/null && [ -e /dev/media0 ]; then
	g=$(media-ctl -d /dev/media0 -p 2>/dev/null)
	for e in "imx400 0-0010" imx258 bu64747; do
		echo "$g" | grep -q "entity.*$e" && ok "camera entity $e" || bad "camera entity $e missing"
	done
else soft "no media-ctl or /dev/media0"; fi

# GPU: hangs / faults since boot
h=$(dmesg 2>/dev/null | grep -c "hangcheck recover\|gpu fault\|\*ERROR\* .*a5xx")
[ "$h" -eq 0 ] && ok "GPU: no hangs/faults since boot" || soft "GPU: $h hang/fault lines in dmesg"

# kernel warnings since boot
w=$(dmesg 2>/dev/null | grep -c "WARNING: CPU\|BUG:\|Oops")
[ "$w" -eq 0 ] && ok "kernel: no WARN/BUG/Oops" || bad "kernel: $w WARN/BUG/Oops lines"

# suspend statistics
if [ -r /sys/power/suspend_stats/success ]; then
	sf=$(cat /sys/power/suspend_stats/fail); ss=$(cat /sys/power/suspend_stats/success)
	[ "$sf" -eq 0 ] && ok "suspend: $ss ok, 0 failed" || soft "suspend: $ss ok, $sf failed"
fi

# battery / fuel gauge
for b in /sys/class/power_supply/*; do
	[ "$(cat $b/type 2>/dev/null)" = Battery ] || continue
	ok "battery $(basename $b): $(cat $b/capacity 2>/dev/null)% $(cat $b/status 2>/dev/null)"
done

echo "== $fail failed, $warn warnings"
[ $fail -eq 0 ]
