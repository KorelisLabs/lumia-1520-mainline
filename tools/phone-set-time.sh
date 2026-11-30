#!/bin/bash
# Set the Lumia 1520's clock from this PC over SSH (development helper).
#
# The phone has no usable clock of its own: the PM8941 RTC reads ~1970 and
# appears to be cleared around reboots, and over USB it has no route to an
# NTP server. So set the system clock from the PC (to about a second) and
# save it in timesyncd's clock file, which systemd-timesyncd uses at the
# next boot so the clock at least never goes backwards.
# Standalone time (no PC) has to come from the network: NITZ from the modem
# or NTP over Wi-Fi/cellular. See docs/regenx-kernel-features.md.
#
# Usage: tools/phone-set-time.sh [ssh-host]   (default: lumia)
set -eu
H="${1:-lumia}"
for i in 1 2 3 4 5; do timeout 12 ssh -o ConnectTimeout=8 "$H" true && break; sleep 1; done
before=$(timeout 20 ssh "$H" 'date -u +%s')
now=$(date -u +%s)
timeout 30 ssh "$H" "sudo date -u -s @$(date -u +%s) >/dev/null && sudo touch /var/lib/systemd/timesync/clock && date -u '+phone now %F %T UTC'"
echo "PC    now $(date -u '+%F %T') UTC (phone was off by $((now - before)) s)"