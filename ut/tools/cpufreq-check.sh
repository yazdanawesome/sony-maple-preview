#!/bin/sh
# After booting a kernel with CPRh + OSM: driver messages, policies, clock under load, temperatures.
echo "== kernel $(uname -v | cut -c1-40)"
dmesg | grep -iE "cpr|osm|cpufreq|qcom-cpufreq|apc|saw" | grep -v "PM: " | head -30
for p in /sys/devices/system/cpu/cpufreq/policy*; do
	[ -d "$p" ] || continue
	echo "== $(basename $p): cpus $(cat $p/related_cpus) gov $(cat $p/scaling_governor) cur $(cat $p/scaling_cur_freq) min $(cat $p/scaling_min_freq) max $(cat $p/scaling_max_freq)"
	echo "   freqs: $(cat $p/scaling_available_frequencies)"
done
temps() { for z in /sys/class/thermal/thermal_zone*; do case $(cat $z/type) in cpu*|clust*) printf "%s=%s " "$(cat $z/type)" "$(($(cat $z/temp)/1000))";; esac; done; echo; }
echo "== idle temps: $(temps)"
echo "== measured clock (dependent adds), idle governor"
/home/phablet/hz
ls /sys/class/thermal/ | grep -c cooling_device
