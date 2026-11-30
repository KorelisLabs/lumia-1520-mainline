# Development: the phone's clock and internet over USB

Two helpers for working with the phone attached to the PC by USB. Both are
development conveniences: a standalone (convention) build needs neither, and
must get its time and network on its own.

## Clock: `tools/phone-set-time.sh`

The PM8941 RTC reads about 1970 and appears to be cleared around reboots
(it read 1007 s at the start of a boot on 2026-11-30), and over USB the phone
has no route to an NTP server. The system clock therefore only moves forward
from systemd-timesyncd's saved clock file, and it had drifted 77 days behind.

`tools/phone-set-time.sh` sets the phone's clock from the PC over SSH (to
about a second) and touches timesyncd's clock file so it survives a reboot
without going backwards. TLS certificate checks need a correct clock.

Standalone time has to come from the network (NITZ from the modem once the
radio is on, or NTP over Wi-Fi/cellular). That is part of the standalone-boot
work.

## Internet: `tools/phone-internet.sh` + `tools/phone-proxy.py`

- `phone-proxy.py`: a standard-library HTTP/HTTPS forward proxy that
  listens on WSL's `127.0.0.1:3128` only. HTTPS goes through `CONNECT`, so TLS
  stays end-to-end and the proxy never sees plaintext.
- `phone-internet.sh`: starts the proxy and opens an SSH reverse tunnel so
  the phone sees it on its own `127.0.0.1:3128`. It runs in the foreground;
  when it stops, the phone has no internet again. Nothing changes in Windows'
  network settings (no Internet Connection Sharing, no firewall rule).
- On the phone:
  `export http_proxy=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128`,
  then `sudo -E apk ...`. busybox `wget` cannot tunnel HTTPS through a proxy;
  apk, curl and Python can.
- The phone's sshd has `AllowTcpForwarding no` (Alpine default). The
  dev-only drop-in `tools/regenx/sshd_config.d/60-regenx-dev-tunnel.conf`
  (installed as `/etc/ssh/sshd_config.d/60-regenx-dev-tunnel.conf`, 0600)
  allows only a remote forward to `127.0.0.1:3128`, only for user `user`
  connecting from the PC's USB address `172.16.42.2`. Checked with
  `sshd.pam -T -C ...`: other addresses and root still get
  `allowtcpforwarding no`. **Leave it out of demo/convention builds.**

Verified 2026-11-30: `200 OK` over HTTP from dl-cdn.alpinelinux.org, and over
HTTPS (certificate verified) from dl-cdn and mirror.postmarketos.org.