#!/bin/sh
# GNSS from the modem: maple-gnss (QMI LOC -> NMEA pty) -> gpsd -> lomiri-location-service (gpsd provider)
R=${1:-}
S=$R/etc/systemd/system
cat > $S/maple-gnss.service <<'X'
[Unit]
Description=Modem GNSS (QMI LOC over QRTR) as an NMEA device for gpsd
After=rmtfs.service
Before=gpsd.service
[Service]
ExecStart=/usr/bin/python3 /usr/libexec/maple/gnss
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
X
mkdir -p $S/multi-user.target.wants
ln -sf ../maple-gnss.service $S/multi-user.target.wants/maple-gnss.service
cat > $R/etc/default/gpsd <<'X'
# maple: NMEA from the modem via maple-gnss; without -n gpsd opens it (and the GNSS
# session runs) only while a client is watching
START_DAEMON="true"
USBAUTO="false"
DEVICES="/run/maple-gnss/nmea"
GPSD_OPTIONS=""
X
mkdir -p $S/gpsd.service.d
printf '[Unit]\nAfter=maple-gnss.service\nWants=maple-gnss.service\n' > $S/gpsd.service.d/maple.conf
mkdir -p $S/lomiri-location-service.service.d
cat > $S/lomiri-location-service.service.d/maple.conf <<'X'
# gps::Provider needs the Android GPS HAL (libhybris) and crashes here: use gpsd
[Unit]
After=gpsd.service
[Service]
ExecStart=
ExecStart=/usr/bin/lomiri-location-serviced --bus system --provider gpsd::Provider --provider remote::Provider
X
# gpsd's AppArmor profile does not cover pseudo terminals
mkdir -p $R/etc/apparmor.d/local
grep -q maple-gnss $R/etc/apparmor.d/local/usr.sbin.gpsd 2>/dev/null || cat >> $R/etc/apparmor.d/local/usr.sbin.gpsd <<'X'
# maple-gnss: NMEA from the modem on a pty
/run/maple-gnss/ r,
/dev/pts/[0-9]* rw,
X
