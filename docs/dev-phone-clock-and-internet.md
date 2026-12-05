# Development: the phone's clock and internet over USB

Two helpers for working with the phone attached to the PC by USB. Both are
development conveniences: a standalone (convention) build needs neither, and
must get its time and network on its own.

## Clock: `tools/rtc-offset` + `tools/phone-set-time.sh`

The PM8941 RTC runs from the battery and keeps counting while the phone is
off, but Linux cannot set it. With `allow-set-time` in the device tree,
every write to the RTC control register (0x6046) comes back from the PMIC
arbiter as `transaction denied (0x5)`, so the counter only ever holds seconds
since its last reset and reads about 1970. Without the property the driver
wants an nvmem cell or a UEFI variable for an offset, and this board has
neither.

`tools/rtc-offset` keeps that offset in userspace instead, the way
Qualcomm's Android userspace did on this SoC:

- `rtc-offset save` stores wall time minus the RTC in
  `/var/lib/rtc-offset/offset`, timed on the RTC's seconds edge (good to a
  few ms);
- `rtc-offset.service` (early, before `time-set.target` and timesyncd) sets
  the clock to RTC + offset at boot;
- `rtc-offset-ntp.path` saves a new offset whenever systemd-timesyncd
  synchronizes;
- `rtc-offset status` prints the drift since the last save.

If the RTC reads lower than it did at the save, it was reset and the offset
is meaningless: restore leaves the clock alone (systemd's timesyncd clock
file still keeps it from going backwards) and the time has to be set again.

Tested 2026-12-05: offset saved, the phone was powered off with the cable
out for ~10 min and came back within a second of the PC with nobody setting
it. Install:

    install -m 0755 rtc-offset.py /usr/local/sbin/rtc-offset
    install -m 0644 rtc-offset.service rtc-offset-save.service \
        rtc-offset-ntp.path /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now rtc-offset-ntp.path
    systemctl enable rtc-offset.service

**RTC resets.** Until 2026-12-03 the RTC restarted from ~30 s at most
boots (a clean power-off sometimes kept it, sometimes not). Since then it
has counted straight through 33 boots: power-offs, reboots, forced
power-key resets and hangs. No boot-chain change lines up with that; the
likeliest cause is the PMIC losing power completely while the battery was
flat (Linux could not charge before kernel r219). Not proven.

`tools/phone-set-time.sh` sets the phone's clock from the PC over SSH (to
about a second), touches timesyncd's clock file, and runs `rtc-offset save`
when the tool is installed. TLS certificate checks need a correct clock.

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
  dev-only drop-in `tools/rootfs/sshd_config.d/60-dev-usb-tunnel.conf`
  (installed as `/etc/ssh/sshd_config.d/60-dev-usb-tunnel.conf`, 0600)
  allows only a remote forward to `127.0.0.1:3128`, only for user `user`
  connecting from the PC's USB address `172.16.42.2`. Checked with
  `sshd.pam -T -C ...`: other addresses and root still get
  `allowtcpforwarding no`. **Leave it out of demo/convention builds.**

Verified 2026-11-30: `200 OK` over HTTP from dl-cdn.alpinelinux.org, and over
HTTPS (certificate verified) from dl-cdn and mirror.postmarketos.org.