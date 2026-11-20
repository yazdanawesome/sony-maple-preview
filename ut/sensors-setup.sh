#!/bin/sh
# Ubuntu Touch on the Xperia XZ Premium: motion/proximity sensors from the SLPI Sensor Manager.
# Generate the registry locally from your own device. Keep it private.
# Needs: kernel with CONFIG_IIO_QCOM_SMGR (+ polled raw reads commit), sns-reg built with the MSM8998
# group map (~/sns-reg on the phone), the sns.reg copy at $1.
# Usage (root): sensors-setup.sh /path/to/sns.reg
set -e
REG=${1:?sns.reg path}
B=/home/phablet/sns-reg
install -m 755 $B/sns-reg /usr/local/bin/sns-reg
mkdir -p /etc/sns-reg.d
umask 077
$B/sns-reg-generator "$REG" > /etc/sns-reg.d/registry.conf
chmod 600 /etc/sns-reg.d/registry.conf
umask 022
cat > /etc/systemd/system/sns-reg.service <<'EOF'
[Unit]
Description=Qualcomm Sensor Registry server (SLPI sensors)
After=maple-dsp.service
Wants=maple-dsp.service

[Service]
# A SLPI crash loop (e.g. from a bad registry) corrupted kernel memory in the glink teardown path:
# never auto-recover the SLPI; a crash just stops the sensors until the next boot.
ExecStartPre=/bin/sh -c 'for r in /sys/class/remoteproc/*; do [ "$(cat $r/name)" = slpi ] && echo disabled > $r/recovery; done; true'
ExecStart=/usr/local/bin/sns-reg
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable sns-reg.service >/dev/null 2>&1
# sensorfw: maple config (axes measured on the phone), selected through deviceinfo
install -m 644 /home/phablet/sensorfw-maple.conf /etc/deviceinfo/sensorfw/maple.conf
grep -q SensorfwConfig /etc/deviceinfo/devices/maple.yaml || \
	sed -i "/FlashlightSimpleDisableValue/a\  SensorfwConfig: /etc/deviceinfo/sensorfw/maple.conf" /etc/deviceinfo/devices/maple.yaml
