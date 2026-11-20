#!/bin/sh
# maple-extras: Ubuntu Touch settings made live on the phone on 2026-11-18 and folded back into the
# image build (customize.sh calls it after direct-session.sh). All user-tested on the phone:
# ambient light + auto-brightness, sensorfwd/repowerd start order, persistent kernel log, the
# repowerd-aware suspend blocker (installed disabled: suspend is allowed), top speaker gain.
# usage (root, build VM): maple-extras.sh <rootfs dir>
set -e
R=${1:?rootfs dir}
T=$(dirname "$0")/tools
S=$R/etc/systemd/system

echo "== ambient light / proximity through sensorfw's IIO adaptor, auto-brightness"
# (accel/gyro/mag/proximity come from /etc/deviceinfo/sensorfw/maple.conf; this adds the light sensor)
install -Dm644 $T/sensord-60-maple-iio-light.conf $R/etc/sensorfw/sensord.conf.d/60-maple-iio-light.conf
# the qcom_smgr IIO devices appear ~10 s after sensorfwd would start; adaptors created earlier
# (light/proximity requested by repowerd at startup) never find their device
install -Dm644 $T/sensorfwd-50-maple-wait-smgr.conf $S/sensorfwd.service.d/50-maple-wait-smgr.conf
install -Dm644 $T/repowerd-50-maple-after-sensorfwd.conf $S/repowerd.service.d/50-maple-after-sensorfwd.conf
python3 $T/mk-repowerd-maple.py $R/usr/share/repowerd/device-configs/config-maple.xml \
	$R/usr/share/repowerd/device-configs/config-default.xml

echo "== read-only health check: sudo maple-selftest"
install -Dm755 $T/maple-selftest.sh $R/usr/local/bin/maple-selftest

echo "== suspend blocker (for long USB sessions: systemctl enable --now maple-no-suspend)"
install -Dm755 $T/maple-no-suspend.py $R/usr/local/bin/maple-no-suspend
install -Dm644 $T/maple-no-suspend.service $S/maple-no-suspend.service
rm -f $S/multi-user.target.wants/maple-no-suspend.service

echo "== top speaker: RX7 (SpkrLeft) digital gain 96 instead of 80 (the top unit is ~10 dB quieter)"
U=$R/usr/share/alsa/ucm2/Sony/maple/HiFi.conf
sed -i "s/'RX7 Digital Volume' 80/'RX7 Digital Volume' 96/" $U
grep -q "'RX7 Digital Volume' 96" $U
