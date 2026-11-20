#!/bin/sh
# Idle frequencies, then all 8 cores busy for $1 s with temps/freqs every 10 s, then cool-down.
D=${1:-180}
P=/sys/devices/system/cpu/cpufreq
f() { echo "$(($(cat $P/policy0/scaling_cur_freq)/1000))/$(($(cat $P/policy4/scaling_cur_freq)/1000)) MHz"; }
t() { for z in /sys/class/thermal/thermal_zone*; do case $(cat $z/type) in cpu0-*|cpu4-*|cpu7-*|clust1-mhm*) printf "%s=%s " "$(cat $z/type | cut -d- -f1)" "$(($(cat $z/temp)/1000))";; esac; done; }
cd() { for c in /sys/class/thermal/cooling_device*; do printf "%s:%s/%s " "$(cat $c/type | cut -c1-12)" "$(cat $c/cur_state)" "$(cat $c/max_state)"; done; }
sleep 5
echo "idle: $(f) $(t)"
for i in 1 2 3 4 5 6 7 8; do timeout $D sh -c 'while :; do :; done' & done
s=0
while [ $s -lt $D ]; do sleep 10; s=$((s+10)); echo "load ${s}s: $(f) $(t) $(cd)"; done
wait
for s in 10 20 30; do sleep 10; echo "after ${s}s: $(f) $(t) $(cd)"; done
