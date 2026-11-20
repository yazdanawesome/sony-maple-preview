#!/bin/sh
# suspend-stress: N cycles of screen off (via repowerd) -> s2idle with RTC wake -> screen on.
# Logs each step to a persistent file with sync, so after a hang + forced reboot the last line
# shows where it stopped.  usage (root): suspend-stress.sh [N] [secs] [log]
N=${1:-15}; S=${2:-8}; LOG=${3:-/home/phablet/suspend-stress.log}
scr() { gdbus call --system -d com.canonical.Unity.Screen -o /com/canonical/Unity/Screen \
        -m com.canonical.Unity.Screen.setScreenPowerMode "$1" 0 >/dev/null 2>&1; }
log() { echo "$(date +%T) $*" >> "$LOG"; sync; }
echo 1 > /sys/power/pm_print_times; echo 1 > /sys/power/pm_debug_messages
log "start N=$N S=$S"
for i in $(seq 1 $N); do
    scr off; sleep 2
    log "cycle $i: suspend"
    rtcwake -m freeze -s $S >/dev/null 2>&1
    log "cycle $i: resumed, wakeup irq $(cat /sys/power/pm_wakeup_irq 2>/dev/null)"
    scr on; sleep 3
done
log "done"
