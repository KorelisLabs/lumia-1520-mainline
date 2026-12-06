#!/usr/bin/env python3
"""Turn the screen off and on with a short press of the power key.

For the console stage, before a desktop is installed. postmarketOS sets
logind's HandlePowerKey=ignore because a desktop (Phosh etc.) normally owns
the key; with no desktop, a press does nothing. This fills that gap:

  short press (< 1 s)   panel off / on (fbdev blank -> DRM DPMS; the
                        backlight follows)
  longer press          ignored (left free for a power menu later)

How waking works: writing /sys/class/graphics/fb0/blank also marks the VT
console blanked, and the kernel unblanks the console itself on the next
key-down from any keyboard-type device, the power key included. Reading the
panel state on key-up therefore races that unblank and toggles it straight
back off (seen as a flicker). Instead the state is tracked here: what
matters is whether the screen was on when the key went down. Key-downs on
the other keys (volume) also wake the console, so they mark the screen on.

When a Wayland compositor is running, or any program has switched the
active VT to graphics mode (a compositor or a full-screen EGLFS/KMS app that
owns the display), it does nothing: the fbdev blank would not reach the
panel then, and that program handles the key itself. Runs as root (writes
/sys/class/graphics/fb0/blank, reads the VT mode).

Install:
  install -m 755 powerkey-blank.py /usr/local/sbin/powerkey-blank
  install -m 644 powerkey-blank.service /etc/systemd/system/
  systemctl enable --now powerkey-blank
"""
import fcntl
import glob
import os
import select
import struct
import sys
import time

POWER_KEY_NAME = "pm8941_pwrkey"
OTHER_KEY_NAMES = {"pm8941_resin", "gpio-keys"}   # volume keys: also wake the console
FB_BLANK = "/sys/class/graphics/fb0/blank"
EV_KEY, KEY_POWER = 0x01, 116
FB_BLANK_UNBLANK, FB_BLANK_POWERDOWN = 0, 4
SHORT_PRESS_S = 1.0
COMPOSITORS = {"phoc", "phosh", "gnome-shell", "kwin_wayland", "sway", "weston", "labwc", "cage"}
KDGETMODE, KD_GRAPHICS = 0x4B3B, 0x01

# struct input_event: two longs (time) + u16 type + u16 code + s32 value
EVENT = struct.Struct("llHHi")


def log(msg):
    print(msg, flush=True)


def input_devices():
    """{name: /dev/input/eventN} for every input device."""
    out = {}
    for name_file in sorted(glob.glob("/sys/class/input/event*/device/name")):
        with open(name_file) as f:
            out.setdefault(f.read().strip(), "/dev/input/" + name_file.split("/")[4])
    return out


def vt_in_graphics_mode():
    """True if the active VT is in KD_GRAPHICS (someone else owns the display)."""
    try:
        fd = os.open("/dev/tty0", os.O_RDONLY | os.O_NOCTTY)
    except OSError:
        return False
    try:
        mode = bytearray(4)
        fcntl.ioctl(fd, KDGETMODE, mode)
        return struct.unpack("i", mode)[0] == KD_GRAPHICS
    except OSError:
        return False
    finally:
        os.close(fd)


def compositor_running():
    if vt_in_graphics_mode():
        return True
    for comm in glob.glob("/proc/[0-9]*/comm"):
        try:
            with open(comm) as f:
                if f.read().strip() in COMPOSITORS:
                    return True
        except OSError:
            pass
    return False


def set_panel(on):
    with open(FB_BLANK, "w") as f:
        f.write(str(FB_BLANK_UNBLANK if on else FB_BLANK_POWERDOWN))


def key_events(fd):
    """Yield (code, value) for EV_KEY events available on fd."""
    data = os.read(fd, EVENT.size * 64)
    for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
        _, _, etype, code, value = EVENT.unpack_from(data, i)
        if etype == EV_KEY:
            yield code, value


def main():
    devs = input_devices()
    if POWER_KEY_NAME not in devs:
        log(f"no input device named {POWER_KEY_NAME}")
        return 1
    power_fd = os.open(devs[POWER_KEY_NAME], os.O_RDONLY | os.O_NONBLOCK)
    other_fds = [os.open(p, os.O_RDONLY | os.O_NONBLOCK)
                 for n, p in devs.items() if n in OTHER_KEY_NAMES]
    log(f"watching {devs[POWER_KEY_NAME]} ({POWER_KEY_NAME}), "
        f"{len(other_fds)} other key device(s) for wake tracking")

    screen_on = True        # boot leaves the panel on
    pressed_at = None
    on_at_press = True
    while True:
        ready, _, _ = select.select([power_fd] + other_fds, [], [])
        for fd in ready:
            try:
                events = list(key_events(fd))
            except BlockingIOError:
                continue
            for code, value in events:
                if fd != power_fd:
                    if value == 1 and not screen_on:
                        screen_on = True        # the kernel woke the console
                        log("woken by another key")
                    continue
                if code != KEY_POWER:
                    continue
                if value == 1:
                    pressed_at = time.monotonic()
                    on_at_press = screen_on
                    if not screen_on:
                        screen_on = True        # the kernel is waking the console
                elif value == 0 and pressed_at is not None:
                    held = time.monotonic() - pressed_at
                    pressed_at = None
                    if held >= SHORT_PRESS_S:
                        log(f"long press ({held:.1f} s): ignored")
                        continue
                    if compositor_running():
                        log("compositor running: leaving the panel to it")
                        continue
                    try:
                        if on_at_press:
                            set_panel(False)
                            screen_on = False
                            log("panel off")
                        else:
                            set_panel(True)     # no-op if the kernel already woke it
                            screen_on = True
                            log("panel on")
                    except OSError as e:
                        log(f"blank write failed: {e}")


if __name__ == "__main__":
    sys.exit(main())
