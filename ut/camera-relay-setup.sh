#!/bin/sh
# Ubuntu Touch on the Xperia XZ Premium: give V4L2-only apps (the stock Camera app, Qt5 camerabin + v4l2src)
# normal webcam-like devices fed from libcamera by v4l2-relayd (the Ubuntu IPU6 laptop setup):
# /dev/video50 "Camera" = rear IMX400 (the app's default), /dev/video51 "Front-Camera" = front IMX258.
# Needs a kernel with CONFIG_V4L2_LOOPBACK=y (branch maple-camera-v3) and camera-setup.sh already run.
# libcamerasrc runs only while a client has the loopback device open (V4L2_EVENT_PRI_CLIENT_USAGE).
# The rear camera also needs /lib/firmware/sony/imx400-2528x1896.bin (vendor registers extracted from
# this phone's own oem partition; private, never packaged).
# Run as root with v4l2-relayd_maple_arm64.deb in the current directory.
set -e
# patched v4l2-relayd (see the drop-in below): upstream 0.1.2 source + v4l2-relayd-appsink-nosync.patch,
# built on the phone into ~/relayd-build (gcc + glib/gio/gstreamer-app/video dev packages)
if [ -x /home/phablet/relayd-build/v4l2-relayd ]; then
	install -m755 /home/phablet/relayd-build/v4l2-relayd /usr/local/bin/v4l2-relayd
fi
[ -x /usr/local/bin/v4l2-relayd ] || { echo "build the patched v4l2-relayd first" >&2; exit 1; }
# v4l2-relayd 0.1.2-0ubuntu3 repacked as +maple1 without the v4l2loopback-dkms dependency
dpkg -i v4l2-relayd_maple_arm64.deb >/dev/null
# built-in v4l2loopback: no modprobe; parameters come from the kernel command line
# (v4l2loopback.devices=2 v4l2loopback.video_nr=50,51 v4l2loopback.exclusive_caps=1,1
#  v4l2loopback.card_label=Camera,Front-Camera)
rm -f /usr/lib/modules-load.d/v4l2-relayd.conf
REAR=/base/soc@0/cci@ca0c000/i2c-bus@0/camera@10
FRONT=/base/soc@0/cci@ca0c000/i2c-bus@1/camera@1a
cat > /etc/default/v4l2-relayd <<EOF
# rear IMX400, mounted rotated (DT rotation=90): sent UNROTATED as I420 (one RGBA->I420 conversion, ~27 fps);
# the camera app rotates the viewfinder itself (maple-orient.py: orientation 270 for /dev/video50).
# A CPU videoflip here cost 30 -> 7 fps.
# + a tee to maple-af: whole frame 2x-decimated to 640x480 I420 over local TCP (contrast AF + tap-to-focus,
#   nothing stored, only the Y plane is used; maple-af reads in its own thread, recover-policy is a safety net)
VIDEOSRC="libcamerasrc camera-name=$REAR ! video/x-raw,width=1280,height=960 ! videoconvert n-threads=4 ! video/x-raw,format=I420 ! tee name=af ! queue max-size-buffers=2 af. ! queue leaky=downstream max-size-buffers=1 ! videoscale method=nearest-neighbour ! video/x-raw,width=640,height=480 ! tcpserversink host=127.0.0.1 port=5747 sync=false async=false recover-policy=1 buffers-soft-max=8"
FORMAT=I420
WIDTH=1280
HEIGHT=960
FRAMERATE=30/1
CARD_LABEL="Camera"
EOF
cat > /etc/default/v4l2-relayd-front <<EOF
# front IMX258, mounted rotated (DT rotation=270): sent unrotated and unmirrored; the app turns it
# (maple-orient.py: 270 for /dev/video51) and mirrors only its viewfinder, so photos are not mirrored
VIDEOSRC="libcamerasrc camera-name=$FRONT ! video/x-raw,width=1280,height=960 ! videoconvert n-threads=4 ! video/x-raw,format=I420 ! queue max-size-buffers=2"
FORMAT=I420
WIDTH=1280
HEIGHT=960
FRAMERATE=30/1
CARD_LABEL="Front-Camera"
EOF
sed "s|^EnvironmentFile=/etc/default/v4l2-relayd$|EnvironmentFile=/etc/default/v4l2-relayd-front|; s|^EnvironmentFile=-/etc/v4l2-relayd$||; s|^Description=.*|Description=v4l2-relay daemon service (front camera)|" \
	/lib/systemd/system/v4l2-relayd.service > /etc/systemd/system/v4l2-relayd-front.service
mkdir -p /etc/systemd/system/v4l2-relayd.service.d
cat > /etc/systemd/system/v4l2-relayd.service.d/maple.conf <<'EOF'
[Unit]
After=
After=systemd-logind.service systemd-udev-settle.service
[Service]
ExecCondition=/bin/sh -c 'grep -qsx "${CARD_LABEL}" /sys/devices/virtual/video4linux/*/name'
RestartSec=3
# safety net: a stuck client must never let the relay eat the phone's RAM
MemoryMax=320M
Environment=GST_PLUGIN_PATH=/usr/local/lib/aarch64-linux-gnu/gstreamer-1.0
# GPU debayer (Mesa freedreno, FD540): 30 fps incl. CCM vs 12 on the CPU. Force Mesa's EGL vendor:
# glvnd would otherwise try libhybris first, which cannot work on mainline.
Environment=LIBCAMERA_SOFTISP_MODE=gpu
Environment=__EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json
Environment=GST_REGISTRY=/var/cache/v4l2-relayd-gst-registry.bin
# stock ExecStart + "sync=false" (with sync the sink waited ~1 s per frame: libcamera timestamps vs pipeline clock)
# + a 2-buffer leaky appsrc (unbounded by default: a slow client gave up to a minute of lag and filled RAM;
#   max-bytes=0: the 200 kB default is smaller than one frame)
# + appsrc caps with the loopback's colorimetry (2:4:7:1), so the output videoconvert is a passthrough
#   (it was a full single-threaded conversion: 100% of a core, 7 fps)
# + /usr/local/bin/v4l2-relayd: 0.1.2 rebuilt with its internal appsink sync=false
#   (v4l2-relayd-appsink-nosync.patch; the clock-synced appsink also held the source at ~7 fps)
ExecStart=
ExecStart=/bin/sh -c 'DEVICE=$(grep -l -m1 -E "^${CARD_LABEL}$" /sys/devices/virtual/video4linux/*/name | cut -d/ -f6); exec /usr/local/bin/v4l2-relayd -i "${VIDEOSRC}" -o "appsrc name=appsrc max-buffers=2 max-bytes=0 max-time=0 leaky-type=downstream caps=video/x-raw,format=${FORMAT},width=${WIDTH},height=${HEIGHT},framerate=${FRAMERATE},colorimetry=(string)2:4:7:1 ! videoconvert n-threads=4 ! v4l2sink name=v4l2sink sync=false device=/dev/$${DEVICE}"'
EOF
mkdir -p /etc/systemd/system/v4l2-relayd-front.service.d
cp /etc/systemd/system/v4l2-relayd.service.d/maple.conf /etc/systemd/system/v4l2-relayd-front.service.d/
systemctl daemon-reload
systemctl enable v4l2-relayd.service v4l2-relayd-front.service >/dev/null 2>&1
# the Camera app must use its default v4l2src again (libcamerasrc inside camerabin gives a black viewfinder)
rm -f /etc/environment.d/60-maple-camera.conf
# Qt lists every /dev/video* and picks the first; hide the raw CAMSS nodes (video0-5) from confined apps
G=/usr/share/apparmor/easyprof/policygroups/ubuntu/16.04/camera
sed -i "/^# maple-v4l2loopback/,+1 d" $G
printf "%s\n" "# maple-v4l2loopback: apps use /dev/video50 (v4l2-relayd); hide the raw CAMSS nodes /dev/video0-5" \
	"deny /dev/video[0-9] rw," >> $G
aa-clickhook -f >/dev/null
# soft ISP tuning (saturation-only CCM, see the file header); the rear starts from the same tuning
install -m644 imx258-softisp.yaml /usr/local/share/libcamera/ipa/softisp/imx258.yaml
install -m644 imx258-softisp.yaml /usr/local/share/libcamera/ipa/softisp/imx400.yaml
# camera app: the loopback cameras report no position (FrontFace/BackFace), so the switch button did
# nothing; make it cycle /dev/video5x by deviceId (tools/maple-camswitch.py, idempotent)
for v in /usr/share/click/preinstalled/camera.ubports/*/qml/Viewfinder/ViewFinderView.qml; do
	[ -f "$v" ] && python3 "$(dirname "$0")"/maple-camswitch.py "$v" >/dev/null
	# tap on the viewfinder -> maple-af focuses there (tools/maple-tapfocus.py, idempotent)
	[ -f "$v" ] && python3 "$(dirname "$0")"/maple-tapfocus.py "$(dirname "$v")" >/dev/null
	# rear relay is unrotated: tell the app the sensor angle (tools/maple-orient.py, idempotent)
	[ -f "$v" ] && python3 "$(dirname "$0")"/maple-orient.py "$(dirname "$v")" >/dev/null
	# flash photos on the rear camera, lit by maple-af (tools/maple-flash.py, idempotent, after tapfocus)
	[ -f "$v" ] && python3 "$(dirname "$0")"/maple-flash.py "$(dirname "$v")" >/dev/null
	# rear photos replaced by full-resolution captures (tools/maple-hires.py, after tapfocus)
	[ -f "$v" ] && python3 "$(dirname "$0")"/maple-hires.py "$(dirname "$v")" >/dev/null
done
# rear contrast autofocus daemon (needs the bu64747 lens driver and /lib/firmware/sony/bu64747-{xfw,xcf}.bin,
# the AF controller program/coefficients from this phone's oem partition: private, never packaged)
install -m755 "$(dirname "$0")"/maple-af.py /usr/local/bin/maple-af
install -m755 "$(dirname "$0")"/maple-still.sh /usr/local/bin/maple-still
install -m755 "$(dirname "$0")"/maple-develop.py /usr/local/bin/maple-develop
# IMX400 only: allow a longer exposure after a short burst at the AE limits.
install -Dm644 /dev/null /etc/maple/night-bracket
cat > /etc/systemd/system/maple-af.service <<'EOF'
[Unit]
Description=Rear camera contrast autofocus (Xperia XZ Premium)
Before=v4l2-relayd.service

[Service]
# The AF controller's logic runs from cam_vio, which the (unused) VL53L0X ToF driver keeps on forever;
# then a servo fault wedges the chip (NACKs everything) until reboot. Unbound, cam_vio drops whenever
# the camera stops and the next start gets a clean chip.
ExecStartPre=-/bin/sh -c 'echo 4-0029 > /sys/bus/i2c/drivers/vl53l0x-i2c/unbind'
ExecStart=/usr/local/bin/maple-af
Restart=on-failure
RestartSec=3
Nice=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable maple-af.service >/dev/null 2>&1
