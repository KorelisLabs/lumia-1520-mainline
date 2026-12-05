#!/usr/bin/env python3
"""Battery-backed wall clock for the Lumia 1520, from the PM8941 RTC.

The PM8941 RTC keeps counting on the battery while the phone is off, but
Linux cannot set it: the PMIC arbiter denies writes to the RTC control
register (0x6046, "transaction denied"), so the counter only ever holds
seconds since some reset. The real time is that counter plus an offset,
which is what Qualcomm's own Android userspace did on this SoC. This tool
keeps the offset in a file:

  rtc-offset save      after the clock was set from a trusted source (the
                       PC, NTP or the user), store wall time minus the RTC
  rtc-offset restore   at boot, set the clock to the RTC plus the offset
  rtc-offset status    print both and the drift since the last save

Both directions wait for the RTC's seconds to tick over, so the offset and
the restored clock are good to a few milliseconds rather than a second.

If the RTC reads lower than it did when the offset was saved, it was reset
(the battery ran flat) and the offset means nothing: restore then leaves
the clock alone and says the time has to be set again.
"""
import argparse
import os
import sys
import time

RTC = "/sys/class/rtc/rtc0/since_epoch"
STATE = "/var/lib/rtc-offset/offset"
NS = 1_000_000_000


def read_rtc():
    with open(RTC) as f:
        return int(f.read())


def rtc_edge():
    """Wait for the RTC seconds to change; return (new seconds, CLOCK_REALTIME ns,
    CLOCK_MONOTONIC ns) taken right at the edge."""
    first = read_rtc()
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        time.sleep(0.002)
        s = read_rtc()
        if s != first:
            return s, time.clock_gettime_ns(time.CLOCK_REALTIME), time.monotonic_ns()
    raise RuntimeError("the RTC is not ticking")


def load(path):
    with open(path) as f:
        offset_ns, rtc_at_save, saved_wall = (int(x) for x in f.read().split()[:3])
    return offset_ns, rtc_at_save, saved_wall


def cmd_save(args):
    s, wall, _ = rtc_edge()
    if wall < 1_700_000_000 * NS:
        sys.exit("rtc-offset: the system clock is not set (it reads before 2023), not saving")
    offset_ns = wall - s * NS
    os.makedirs(os.path.dirname(args.state), exist_ok=True)
    tmp = args.state + ".tmp"
    with open(tmp, "w") as f:
        f.write(f"{offset_ns} {s} {wall // NS}\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, args.state)
    print(f"rtc-offset: saved offset {offset_ns / NS:.3f} s (rtc {s}, wall {time.strftime('%F %T UTC', time.gmtime(wall // NS))})")


def cmd_restore(args):
    try:
        offset_ns, rtc_at_save, _ = load(args.state)
    except FileNotFoundError:
        print("rtc-offset: no saved offset; the time has to be set once (rtc-offset save)")
        return
    except (ValueError, OSError) as e:
        print(f"rtc-offset: cannot read {args.state}: {e}; leaving the clock alone")
        return
    if read_rtc() < rtc_at_save:
        print(f"rtc-offset: the RTC went backwards (now {read_rtc()}, saved at {rtc_at_save}): "
              "it was reset, the time has to be set again; leaving the clock alone")
        return
    s, before, mono0 = rtc_edge()
    target = s * NS + offset_ns + (time.monotonic_ns() - mono0)
    if args.dry_run:
        print(f"rtc-offset: would set the clock to {time.strftime('%F %T UTC', time.gmtime(target // NS))} "
              f"(step {(target - before) / NS:+.3f} s)")
        return
    time.clock_settime_ns(time.CLOCK_REALTIME, target)
    print(f"rtc-offset: clock set from the PMIC RTC to {time.strftime('%F %T UTC', time.gmtime(target // NS))} "
          f"(step {(target - before) / NS:+.3f} s)")


def cmd_status(args):
    s, wall, _ = rtc_edge()
    print(f"rtc {s}  system {time.strftime('%F %T UTC', time.gmtime(wall // NS))}")
    try:
        offset_ns, rtc_at_save, saved_wall = load(args.state)
    except (FileNotFoundError, ValueError) as e:
        print(f"no usable offset ({e})")
        return
    rtc_wall = s * NS + offset_ns
    print(f"offset {offset_ns / NS:.3f} s, saved {time.strftime('%F %T UTC', time.gmtime(saved_wall))} at rtc {rtc_at_save}")
    print(f"rtc+offset = {time.strftime('%F %T UTC', time.gmtime(rtc_wall // NS))}; "
          f"system minus that = {(wall - rtc_wall) / NS:+.3f} s over {s - rtc_at_save} s since the save")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--state", default=STATE)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("save")
    r = sub.add_parser("restore")
    r.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    args = p.parse_args()
    {"save": cmd_save, "restore": cmd_restore, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    main()
