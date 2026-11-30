#!/bin/bash
# Give the Lumia 1520 internet through this PC, over the USB SSH link.
#
# Starts tools/phone-proxy.py on 127.0.0.1:PORT (WSL side) and opens an SSH
# reverse tunnel so the phone sees the same proxy on ITS 127.0.0.1:PORT.
# No Windows network settings change (no Internet Connection Sharing), and
# nothing works once this script stops. Runs in the foreground; Ctrl-C ends it.
#
# On the phone:
#   export http_proxy=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128
#   sudo -E apk update        (sudo needs -E to keep the proxy variables)
#
# Usage: tools/phone-internet.sh [ssh-host] [port]   (defaults: lumia 3128)
set -eu
H="${1:-lumia}"
P="${2:-3128}"
here=$(cd "$(dirname "$0")" && pwd)
python3 -I "$here/phone-proxy.py" "$P" &
PROXY=$!
trap 'kill $PROXY 2>/dev/null' EXIT
sleep 1
kill -0 $PROXY || { echo "proxy failed to start (port $P in use?)"; exit 1; }
for i in 1 2 3 4 5; do timeout 12 ssh -o ConnectTimeout=8 "$H" true && break; sleep 1; done
echo "tunnel up: phone 127.0.0.1:$P -> PC proxy (Ctrl-C to stop)"
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=4 \
	-R "127.0.0.1:$P:127.0.0.1:$P" "$H"