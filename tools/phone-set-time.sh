#!/bin/bash
# Set the Lumia 1520's clock from this PC over SSH (development helper).
#
# The PM8941 RTC keeps counting on the battery while the phone is off, but
# Linux cannot write it (the PMIC arbiter denies the RTC control register),
# so it holds seconds since some reset and reads ~1970. tools/rtc-offset
# turns it into a real clock: it stores wall time minus the RTC and adds it
# back at boot. This helper sets the system clock from the PC (to about a
# second) and then saves that offset, so the phone keeps the right time
# through power-offs with no network. NTP, when there is a route, saves a
# fresh offset by itself (rtc-offset-ntp.path).
#
# Usage: tools/phone-set-time.sh [ssh-host]   (default: lumia)
set -eu
H="${1:-lumia}"
for i in 1 2 3 4 5; do timeout 12 ssh -o ConnectTimeout=8 "$H" true && break; sleep 1; done
before=$(timeout 20 ssh "$H" 'date -u +%s')
now=$(date -u +%s)
timeout 30 ssh "$H" "sudo date -u -s @$(date -u +%s) >/dev/null && sudo touch /var/lib/systemd/timesync/clock && date -u '+phone now %F %T UTC'"
echo "PC    now $(date -u '+%F %T') UTC (phone was off by $((now - before)) s)"
if timeout 10 ssh "$H" 'command -v rtc-offset >/dev/null'; then
	timeout 30 ssh "$H" 'sudo rtc-offset save'
else
	echo "rtc-offset is not installed: the time will be lost at the next boot"
fi
