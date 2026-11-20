#!/bin/sh
# Turn the UBports PDK (mainline) rootfs into an image for the Xperia XZ Premium.
# Run as root in the build VM: customize.sh <rootfs dir> <pmaports dir> <packages dir> <ssh pubkey file>
set -e
R=${1:?rootfs}; PMA=${2:?pmaports}; PKG=${3:?local packages}; KEY=${4:?SSH public key}
[ "$(id -u)" -eq 0 ] && [ -d "$R/etc" ] && [ "$(realpath "$R")" != / ]
ssh-keygen -l -f "$KEY" >/dev/null
[ "$(wc -l < "$KEY")" -eq 1 ]
DEV=$PMA/device/testing/device-sony-maple
T=$(mktemp -d)

echo "== firmware"
tar xzf "$PKG"/firmware-sony-maple-1-r2.apk -C "$T" lib/firmware 2>/dev/null
cp -a "$T"/lib/firmware/. "$R"/usr/lib/firmware/
rm -rf "$T"

echo "== packages and Qualcomm helpers"
mount -t proc proc "$R"/proc; mount -t sysfs sys "$R"/sys; mount --bind /dev "$R"/dev; mount -t devpts pts "$R"/dev/pts
trap 'umount "$R"/dev/pts "$R"/dev "$R"/sys "$R"/proc 2>/dev/null' EXIT
mv "$R"/etc/resolv.conf "$R"/etc/resolv.conf.ut 2>/dev/null || true
cat /etc/resolv.conf > "$R"/etc/resolv.conf
mkdir -p "$R"/root/ta-service
cp "$(dirname "$0")"/tools/maple-dragdist.c "$R"/root/
cp "$PMA"/device/testing/ta-service-yoshino/*.[ch] "$PMA"/device/testing/ta-service-yoshino/Makefile "$R"/root/ta-service/
cat > "$R"/root/build.sh <<'EOF'
#!/bin/sh
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends rmtfs tqftpserv qrtr-tools libqrtr-dev libudev-dev alsa-ucm-conf alsa-utils \
	gpsd libqmi-utils gir1.2-qmi-1.0 gir1.2-qrtr-1.0 python3-numpy python3-pil
cd /root/ta-service && make && install -m755 ta-service /usr/bin/ta-service
cd /root && rm -rf diag && git clone -q https://github.com/linux-msm/diag && cd diag
make HAVE_LIBUDEV=1 HAVE_LIBQRTR=1 && install -m755 diag-router /usr/bin/diag-router
# Ubuntu's rmtfs 1.0 / tqftpserv 1.0 leave the modem crashing ~40 s after boot (fatal
# error, then Wi-Fi is gone too); postmarketOS runs 1.3 of both without crashes
cd /root && rm -rf rmtfs tqftpserv
git clone -q --depth 1 -b v1.3 https://github.com/linux-msm/rmtfs
git clone -q --depth 1 -b v1.3 https://github.com/linux-msm/tqftpserv
# qmi_rmtfs.c is shipped pre-generated; keep make from wanting qmic
find rmtfs -exec touch -d "2020-01-01" {} + && touch rmtfs/qmi_rmtfs.[ch]
make -C rmtfs rmtfs && install -m755 rmtfs/rmtfs /usr/bin/rmtfs
gcc -O2 -o /usr/bin/tqftpserv tqftpserv/translate.c tqftpserv/tqftpserv.c -lqrtr
apt-mark hold rmtfs tqftpserv
rm -rf rmtfs tqftpserv
cd /root && gcc -O2 -shared -fPIC -o /usr/lib/aarch64-linux-gnu/libmaple-dragdist.so maple-dragdist.c
rm -rf diag ta-service maple-dragdist.c
apt-get clean; rm -rf /var/lib/apt/lists/*
EOF
chmod +x "$R"/root/build.sh
chroot "$R" /root/build.sh
rm "$R"/root/build.sh "$R"/etc/resolv.conf
mv "$R"/etc/resolv.conf.ut "$R"/etc/resolv.conf 2>/dev/null || true

echo "== services"
S=$R/etc/systemd/system
W=$S/multi-user.target.wants
mkdir -p "$R"/var/lib/ta "$R"/var/lib/rmtfs "$R"/usr/libexec/maple
cat > "$S"/ta-service.service <<'EOF'
[Unit]
Description=Sony Trim Area service (QMI 227-230 for the modem)
Before=rmtfs.service
ConditionPathExists=/var/lib/ta/TA.img
[Service]
ExecStart=/usr/bin/ta-service /var/lib/ta/TA.img
Restart=on-failure
RestartSec=2
[Install]
WantedBy=multi-user.target
EOF
cat > "$S"/diag-router.service <<'EOF'
[Unit]
Description=Qualcomm DIAG router
[Service]
ExecStart=/usr/bin/diag-router
Restart=on-failure
RestartSec=2
[Install]
WantedBy=multi-user.target
EOF
mkdir -p "$S"/rmtfs.service.d
cat > "$S"/rmtfs.service.d/maple.conf <<'EOF'
# UFS stays disabled in the kernel: serve the modem NV data from file copies
[Service]
ExecStart=
ExecStart=/usr/bin/rmtfs -s -o /var/lib/rmtfs -r
EOF
install -m755 "$DEV"/maple-dsp.start "$R"/usr/libexec/maple/dsp-start
cat > "$R"/usr/libexec/maple/bt-start <<'EOF'
#!/bin/sh
# The Bluetooth firmware is requested before the root filesystem is mounted: rebind once.
drv=/sys/bus/serial/drivers/hci_uart_qca
dev=serial0-0
[ -e $drv/$dev ] && echo $dev > $drv/unbind
sleep 1
echo $dev > $drv/bind
# WCN3990 has no BD address of its own: the controller stays "unconfigured" (invisible to
# bluetoothd) until one is set. Derive a stable one from the locally generated machine-id.
i=0; while [ ! -e /sys/class/bluetooth/hci0 ] && [ $i -lt 20 ]; do sleep 0.5; i=$((i+1)); done
sleep 1
if timeout 5 btmgmt -i hci0 config 2>/dev/null | grep -q "missing options: public-address"; then
	seed=$(cat /etc/machine-id)
	[ -n "$seed" ] || exit 1
	h=$(printf 'maple-bt-%s' "$seed" | sha256sum | cut -c1-12)
	# first octet: unicast, locally administered
	b0=$(printf '%02X' $(( (0x${h%??????????} & 0xFC) | 0x02 )))
	addr=$(echo "$b0${h#??}" | sed 's/../&:/g; s/:$//' | tr a-f A-F)
	timeout 5 btmgmt -i hci0 public-addr "$addr" >/dev/null
fi
exit 0
EOF
cat > "$R"/usr/libexec/maple/usbnet-start <<'EOF'
#!/bin/sh
# Keep the USB network set up by the initramfs reachable (ssh for bring-up)
ip link set usb0 up
ip addr add 172.16.42.1/24 dev usb0 2>/dev/null
exit 0
EOF
chmod 755 "$R"/usr/libexec/maple/*
for u in dsp bt usbnet; do
	case $u in
	dsp) d="Start ADSP/SLPI and the audio channel"; o="After=local-fs.target" ;;
	bt) d="Rebind the WCN3990 Bluetooth driver"; o="Before=bluetooth.service" ;;
	usbnet) d="USB network address"; o="Before=ssh.service" ;;
	esac
	cat > "$S"/maple-$u.service <<EOF
[Unit]
Description=$d
$o
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/libexec/maple/$u-start
[Install]
WantedBy=multi-user.target
EOF
done
for u in ta-service diag-router maple-dsp maple-bt maple-usbnet; do ln -sf ../$u.service "$W"/$u.service; done
for u in rmtfs tqftpserv ssh; do ln -sf /usr/lib/systemd/system/$u.service "$W"/$u.service; done
# PDK/VM-only pieces; adbd would also replace the USB gadget set up by the initramfs
rm -f "$W"/adbd.service "$W"/ubports-pdk-mount.service "$W"/grub-common.service "$W"/grub-initrd-fallback.service \
	"$W"/isc-dhcp-server.service "$W"/isc-dhcp-server6.service
# no suspend during bring-up: it drops the USB network
for t in sleep.target suspend.target hibernate.target hybrid-sleep.target; do ln -sf /dev/null "$S"/$t; done

echo "== system config"
# lomiri links libhybris; without hybris graphics its linker fails with
# "cannot allocate memory in static TLS block" unless glibc reserves more static TLS
mkdir -p "$R"/etc/systemd/user.conf.d
printf '[Manager]\nDefaultEnvironment=GLIBC_TUNABLES=glibc.rtld.optional_static_tls=16384\n' \
	> "$R"/etc/systemd/user.conf.d/maple-tls.conf
printf '/dev/loop1\t/\text4\tdefaults\t0\t1\n' > "$R"/etc/fstab
rm -f "$R"/etc/profile.d/ubuntu-touch-pdk.sh
cat > "$R"/etc/ubuntu-touch-session.d/maple.conf <<'EOF'
GRID_UNIT_PX=21
QTWEBKIT_DPR=2.5
NATIVE_ORIENTATION=portrait
FORM_FACTOR=handset
EOF
cp "$R"/etc/ubuntu-touch-session.d/maple.conf "$R"/etc/ubuntu-touch-session.d/android.conf
cat > "$R"/etc/deviceinfo/devices/maple.yaml <<'EOF'
maple:
  Names:
    - Sony Xperia XZ Premium
    - "Sony Xperia XZ Premium "
    - sony,xperia-maple
  PrettyName: Sony Xperia XZ Premium
  DeviceType: phone
  GridUnit: 21
  WebkitDpr: 2.5
  PrimaryOrientation: Portrait
  # hfd-service: one multicolor LED (colour set by the udev rule below) instead of red/green/blue LEDs
  SingleColorLedSysfsPath: /sys/class/leds/rgb:status
  # power indicator flashlight: torch current = value/255 * 500 mA (default value 1 is barely visible)
  FlashlightSysfsPath: /sys/class/leds/white:flash/brightness
  FlashlightSimpleEnableValue: 128
  FlashlightSimpleDisableValue: 0
  # SLPI sensors (qcom-smgr IIO) for sensorfw; the sns-reg service itself is set up by sensors-setup.sh
  # on the phone, because its registry comes from the device-unique persist sns.reg
  SensorfwConfig: /etc/deviceinfo/sensorfw/maple.conf
EOF
mkdir -p "$R"/etc/deviceinfo/sensorfw
install -m 644 "$(dirname "$0")"/sensorfw-maple.conf "$R"/etc/deviceinfo/sensorfw/maple.conf
mkdir -p "$R"/etc/udev/rules.d
cat > "$R"/etc/udev/rules.d/90-maple-leds.rules <<'EOF'
# flashlight toggle in the power indicator runs as the session user
SUBSYSTEM=="leds", KERNEL=="white:flash", RUN+="/bin/chgrp video /sys%p/brightness", RUN+="/bin/chmod 0664 /sys%p/brightness"
# notification LED: hfd-service only sets brightness/blinking; give it a colour (order: blue green red)
SUBSYSTEM=="leds", KERNEL=="rgb:status", ATTR{multi_intensity}="0 255 0"
EOF
install -Dm644 "$DEV"/maple-HiFi.conf "$R"/usr/share/alsa/ucm2/Sony/maple/HiFi.conf
install -Dm644 "$DEV"/maple-ucm.conf "$R"/usr/share/alsa/ucm2/conf.d/apq8096/Xperia-XZ-Premium.conf
install -Dm644 "$DEV"/10-wifi-powersave-off.conf "$R"/etc/NetworkManager/conf.d/10-wifi-powersave-off.conf
cat > "$R"/etc/NetworkManager/conf.d/20-maple-usb0.conf <<'EOF'
[keyfile]
unmanaged-devices=interface-name:usb0
EOF

echo "== direct Lomiri session (no lightdm / system compositor)"
install -Dm755 "$(dirname "$0")"/tools/maple-lsc-shim.py "$R"/usr/libexec/maple/lsc-shim
install -Dm755 "$(dirname "$0")"/tools/maple-mir-flip.py "$R"/usr/libexec/maple/mir-flip
sh "$(dirname "$0")"/direct-session.sh "$R"

echo "== settings made live on the phone 2026-11-18 (light sensor, auto-brightness, kmsg, speaker)"
sh "$(dirname "$0")"/maple-extras.sh "$R"

echo "== GNSS (modem QMI LOC -> gpsd -> location service)"
install -Dm755 "$(dirname "$0")"/tools/maple-gnss.py "$R"/usr/libexec/maple/gnss
sh "$(dirname "$0")"/gnss-setup.sh "$R"

echo "== ssh access"
install -d -m700 -o 32011 -g 32011 "$R"/home/phablet/.ssh
install -m600 -o 32011 -g 32011 "$KEY" "$R"/home/phablet/.ssh/authorized_keys
install -d -m755 "$R"/etc/ssh/sshd_config.d
printf "PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n" > "$R"/etc/ssh/sshd_config.d/00-maple-key-only.conf
echo done
