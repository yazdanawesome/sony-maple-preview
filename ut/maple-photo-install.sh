#!/bin/sh
# Install the still ISP on a running Maple. Leave the viewfinder setup alone.
# Run as root from a trusted copy: maple-photo-install.sh [private-profile.json]
set -eu
src=$(dirname "$0")
bin=/usr/local/bin
profile=/etc/maple/imx400-still.json
exec 8>/run/maple-photo-install.lock
flock -n 8
install -d /usr/local/libexec
d=$(mktemp -d /usr/local/libexec/maple-photo-previous.XXXXXX)
install -m755 "$bin/maple-still" "$d/maple-still"
install -m755 "$bin/maple-develop" "$d/maple-develop"
if [ -f "$profile" ]; then
    install -m600 "$profile" "$d/imx400-still.json"
fi
ok=0
cleanup() {
    if [ "$ok" = 0 ]; then
        install -m755 "$d/maple-still" "$bin/maple-still"
        install -m755 "$d/maple-develop" "$bin/maple-develop"
        if [ -f "$d/imx400-still.json" ]; then
            install -m600 "$d/imx400-still.json" "$profile"
        else
            rm -f "$profile"
        fi
        echo "maple-photo: restored previous still pipeline" >&2
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
if [ "$#" -gt 0 ]; then
    mkdir -p /etc/maple
    install -m600 "$1" "$profile.next"
    mv -f "$profile.next" "$profile"
fi
install -m755 "$src/maple-develop.py" "$bin/.maple-develop.next"
mv -f "$bin/.maple-develop.next" "$bin/maple-develop"
install -m755 "$src/maple-still.sh" "$bin/.maple-still.next"
mv -f "$bin/.maple-still.next" "$bin/maple-still"
"$bin/maple-still" --mode single --probe
"$bin/maple-still" --mode night --probe
systemctl is-active --quiet v4l2-relayd
ok=1
echo "maple-photo: verified; previous still scripts in $d"
