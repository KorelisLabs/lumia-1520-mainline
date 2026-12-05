#!/usr/bin/env python3
"""Off-mode charging: hold the boot when only the charger powered the phone on.

The PM8941 powers the phone on when a charger is plugged in (PON trigger
USB_CHG / DC_CHG). On stock firmware the bootloader then showed a charging
screen; with lk booting Linux directly, every plug-in boots the whole
system, so the phone never seems to stay off.

This runs early (before sysinit.target) and reads why the PMIC powered on
(PON_REASON1, 0x808 on SID 0, through the regmap debugfs). If the charger
was the only reason, it holds the boot:

  - "Charging" is shown through Plymouth (the theme decides how it looks);
    the panel is switched off after BLANK_AFTER_S
  - a power key press continues the normal boot
  - unplugging the charger powers the phone off
  - if the charger is already gone when this runs (the cable was still in
    at power-off, so the PMIC switched the phone straight back on, then it
    was unplugged), the phone powers off again

Any other reason (power key, reset/reboot, RTC, ...) or anything unreadable
boots normally. Charging itself is the kernel's job (qcom_smbb); this only
decides whether to boot.

Disable with: touch /etc/offmode-charge.disable

Install:
  install -m 755 offmode-charge.py /usr/local/sbin/offmode-charge
  install -m 644 offmode-charge.service /etc/systemd/system/
  systemctl enable offmode-charge

Test without a real charger-only power-on (reads the given reason instead
of the register, and only reports what it would do on unplug):
  offmode-charge --pon 0x10 --dry-run
"""
import argparse
import glob
import os
import select
import signal
import struct
import subprocess
import sys
import time

PMIC_REGS = "/sys/kernel/debug/regmap/0-00/registers"   # "XXXX: YY\n" per register
PON_REASON1 = 0x808
LINE = 9
KPDPWR, CBLPWR, PON1, USB_CHG, DC_CHG, RTC, SMPL, HARD_RESET = (
    0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01)
CHARGER = USB_CHG | DC_CHG

SUPPLIES = ("/sys/class/power_supply/smbb-usbin/online",
            "/sys/class/power_supply/smbb-dcin/online")
POWER_KEY_NAME = "pm8941_pwrkey"
FB_BLANK = "/sys/class/graphics/fb0/blank"
DISABLE_FLAG = "/etc/offmode-charge.disable"
EV_KEY, KEY_POWER = 0x01, 116
EVENT = struct.Struct("llHHi")
BLANK_AFTER_S = 30
UNPLUG_CONFIRM_S = 2
MESSAGE = "Charging. Press power to start."


def log(msg):
    print(msg, flush=True)


def pon_reason():
    """PON_REASON1, or None if it cannot be read."""
    try:
        with open(PMIC_REGS, "rb") as f:
            f.seek(PON_REASON1 * LINE)         # never read from the start: see README
            line = f.read(LINE).decode()
        addr, val = line.split(":")
        if int(addr, 16) != PON_REASON1:
            return None
        return int(val, 16)
    except (OSError, ValueError):
        return None


def boot_finished():
    """True once sysinit.target is active. The service is ordered before it,
    so at boot it is never active yet. (is-system-running is no use here:
    it can stay "starting" long after boot while some job is queued.)"""
    try:
        state = subprocess.run(["systemctl", "is-active", "sysinit.target"],
                               timeout=5, capture_output=True,
                               text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return state == "active"


def charger_present():
    """True/False, or None if no supply could be read."""
    seen = False
    for path in SUPPLIES:
        try:
            with open(path) as f:
                seen = True
                if f.read().strip() == "1":
                    return True
        except OSError:
            pass
    return False if seen else None


def plymouth(*args):
    try:
        subprocess.run(["plymouth", *args], timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


def set_panel(on):
    try:
        with open(FB_BLANK, "w") as f:
            f.write("0" if on else "4")
    except OSError as e:
        log(f"panel {'on' if on else 'off'} failed: {e}")


def power_key_fd(wait_s=10):
    subprocess.run(["modprobe", "pm8941_pwrkey"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        for name_file in glob.glob("/sys/class/input/event*/device/name"):
            try:
                with open(name_file) as f:
                    if f.read().strip() == POWER_KEY_NAME:
                        dev = "/dev/input/" + name_file.split("/")[4]
                        return os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                pass
        time.sleep(0.2)
    return None


def power_pressed(fd):
    try:
        data = os.read(fd, EVENT.size * 64)
    except BlockingIOError:
        return False
    for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
        _, _, etype, code, value = EVENT.unpack_from(data, i)
        if etype == EV_KEY and code == KEY_POWER and value == 1:
            return True
    return False


def main():
    # The unplug path powers off while this is still holding the boot; the
    # shutdown then stops us with SIGTERM, which is the expected end.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    ap = argparse.ArgumentParser()
    ap.add_argument("--pon", type=lambda s: int(s, 0), help="use this PON_REASON1 value")
    ap.add_argument("--dry-run", action="store_true", help="never power off")
    args = ap.parse_args()

    if os.path.exists(DISABLE_FLAG):
        log(f"{DISABLE_FLAG} present: normal boot")
        return 0

    if args.pon is None and boot_finished():
        # PON_REASON1 describes this whole power-on: run by hand later it
        # would still read "charger only" and hold a running system.
        log("the boot has already finished: nothing to hold (use --pon to test)")
        return 0

    reason = args.pon if args.pon is not None else pon_reason()
    if reason is None:
        log("PON_REASON1 unreadable: normal boot")
        return 0
    if not (reason & CHARGER) or (reason & ~CHARGER):
        log(f"PON_REASON1 {reason:#04x}: normal boot")
        return 0
    if charger_present() is False:
        # Usually the cable was still in when the phone powered off, so the
        # PMIC switched it straight back on, and it was unplugged since.
        # Nobody asked for a boot: power off again (re-checked after
        # UNPLUG_CONFIRM_S so a wobbling connector does not count).
        time.sleep(UNPLUG_CONFIRM_S)
        if charger_present() is False:
            if args.dry_run:
                log(f"PON_REASON1 {reason:#04x} but the charger is already gone: "
                    "would power off (dry run), continuing the boot")
                return 0
            log(f"PON_REASON1 {reason:#04x} but the charger is already gone: powering off")
            subprocess.run(["systemctl", "poweroff", "--no-block"])
            while True:                         # hold the boot until shutdown stops us
                time.sleep(60)

    fd = power_key_fd()
    if fd is None:
        log(f"no {POWER_KEY_NAME} input device: normal boot")
        return 0

    log(f"PON_REASON1 {reason:#04x}: charger-only power-on, holding the boot "
        f"(power key continues, unplug powers off)")
    plymouth("display-message", f"--text={MESSAGE}")

    start = time.monotonic()
    panel_on = True
    unplugged_at = None
    while True:
        ready, _, _ = select.select([fd], [], [], 1.0)
        if ready and power_pressed(fd):
            if not panel_on:
                set_panel(True)
            plymouth("hide-message", f"--text={MESSAGE}")
            log("power key: continuing the boot")
            return 0

        present = charger_present()
        if present is False:
            if unplugged_at is None:
                unplugged_at = time.monotonic()
            elif time.monotonic() - unplugged_at >= UNPLUG_CONFIRM_S:
                if args.dry_run:
                    log("charger unplugged: would power off (dry run), continuing the boot")
                    plymouth("hide-message", f"--text={MESSAGE}")
                    if not panel_on:
                        set_panel(True)
                    return 0
                log("charger unplugged: powering off")
                if not panel_on:
                    set_panel(True)
                subprocess.run(["systemctl", "poweroff", "--no-block"])
                while True:                     # hold the boot until shutdown stops us
                    time.sleep(60)
        else:
            unplugged_at = None

        if panel_on and time.monotonic() - start >= BLANK_AFTER_S:
            set_panel(False)
            panel_on = False
            log("panel off while charging")


if __name__ == "__main__":
    sys.exit(main())
