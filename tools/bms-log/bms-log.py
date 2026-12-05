#!/usr/bin/env python3
"""Read-only battery logger for the PM8941 BMS (Lumia 1520 / MSM8974).

The firmware leaves the PM8941 BMS1 peripheral (SPMI 0x4000, type 0x0d)
enabled and its coulomb counter (CC) running. Mainline has no driver for
it, so this logger reads it through the PMIC regmap in debugfs, together
with the battery voltage from the VADC, and appends one CSV line per
sample. It never writes a PMIC register: no CC hold, no CC clear. The CC
is read twice and must agree, so torn multi-byte reads are rejected.

The data is what a fuel gauge needs: the charge that went in or out
(CC delta), the current, and the voltage at each point of a full
charge/discharge, from which the usable capacity and the OCV curve of this
particular pack can be derived.

CC scaling, from Qualcomm's GPL qpnp-bms.c (msm-3.4/3.10):
    uV  = raw * 542535 / 100000              (CC_READING_RESOLUTION_N/D)
    pVh = uV * 56 * 100000 / (32764 * 3600) * 10
    uAh = pVh / r_sense_uohm                  (positive = discharge)
The IADC gain trim (ideal 3291) is not applied: expect ~1 % error.

Usage (as root):
    bms-log.py [--interval 30] [--out /var/lib/bms-log/bms.csv]
               [--poweroff-below 3.45]   # end a discharge run safely
    bms-log.py --once                     # one human-readable sample
"""
import argparse, glob, os, subprocess, sys, time

REGMAP = "/sys/kernel/debug/regmap/0-00/registers"
LINE = 9            # "XXXX: YY\n"; never read the file head (unowned peripherals)
BMS = 0x4000
CC_DATA0 = 0x8A     # 5 bytes, signed 36-bit
OCV_FOR_SOC = 0x90  # 2 bytes, raw VADC code, latched by hardware at rest
VSENSE_AVG = 0x98   # 2 bytes, signed
IADC_NODE = "/proc/device-tree/soc/spmi@fc4cf000/pm8941@0/adc@3600"
PS = "/sys/class/power_supply"


def regs(addr, n):
    with open(REGMAP, "rb") as f:
        f.seek(addr * LINE)
        lines = f.read(n * LINE).decode().split("\n")[:n]
    out = []
    for i, l in enumerate(lines):
        a, v = l.split(":")
        if int(a, 16) != addr + i:
            raise RuntimeError(f"regmap layout: expected {addr + i:#x}, got {a}")
        out.append(int(v, 16))
    return out


def le(b):
    return sum(x << (8 * i) for i, x in enumerate(b))


def s36(v):
    v &= (1 << 36) - 1
    return v - (1 << 36) if v >> 35 else v


def read_cc():
    for _ in range(5):
        a = s36(le(regs(BMS + CC_DATA0, 5)))
        b = s36(le(regs(BMS + CC_DATA0, 5)))
        if abs(b - a) < 200000:     # a few ms apart: tiny delta, never a carry tear
            return b
    raise RuntimeError("CC reads never agreed")


def cc_to_uah(raw, rsense_uohm):
    uv = raw * 542535 / 100000
    pvh = uv * 56 * 100000 / (32764 * 3600) * 10
    return pvh / rsense_uohm


def rsense():
    with open(f"{IADC_NODE}/qcom,external-resistor-micro-ohms", "rb") as f:
        return int.from_bytes(f.read(4), "big")


def vadc_dir():
    for d in glob.glob("/sys/bus/iio/devices/iio:device*"):
        if open(f"{d}/name").read().strip().endswith("adc@3100"):
            return d
    raise RuntimeError("VADC not found")


def rd(p):
    try:
        return open(p).read().strip()
    except OSError:
        return ""


class Vadc:
    """Two-point calibration against the on-chip 625 mV / 1.25 V references."""

    def __init__(self):
        self.d = vadc_dir()

    def raw(self, ch, kind="voltage"):
        return int(rd(f"{self.d}/in_{kind}{ch}_raw"))

    def calib(self):
        r1, r2 = self.raw(9), self.raw(10)
        i1, i2 = int(rd(f"{self.d}/in_voltage9_input")), int(rd(f"{self.d}/in_voltage10_input"))
        return lambda r: i1 + (i2 - i1) * (r - r1) / (r2 - r1)

    def vbat_uv(self):
        return self.calib()(self.raw(6)) * 3

    def code_to_vbat_uv(self, code):
        return self.calib()(code) * 3

    def die_mc(self):
        v = rd(f"{self.d}/in_temp8_input")
        return int(v) if v else None


def sample(vadc, rs):
    t = time.time()
    cc = read_cc()
    ocv = le(regs(BMS + OCV_FOR_SOC, 2))
    vs = le(regs(BMS + VSENSE_AVG, 2))
    vs = vs - 65536 if vs & 0x8000 else vs
    return {
        "time": int(t),
        "uptime": float(rd("/proc/uptime").split()[0]),
        "cc_raw": cc,
        "cc_uah": round(cc_to_uah(cc, rs)),
        "vbat_uv": round(vadc.vbat_uv()),
        "ocv_latched_uv": round(vadc.code_to_vbat_uv(ocv)),
        "vsense_raw": vs,
        "status": rd(f"{PS}/smbb-bif/status"),
        "usb": rd(f"{PS}/smbb-usbin/online"),
        "die_mc": vadc.die_mc(),
    }


FIELDS = ["time", "uptime", "cc_raw", "cc_uah", "vbat_uv", "ocv_latched_uv",
          "vsense_raw", "status", "usb", "die_mc", "ibat_ma"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--interval", type=float, default=30)
    ap.add_argument("--out", default="/var/lib/bms-log/bms.csv")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--poweroff-below", type=float, metavar="VOLTS",
                    help="power off when VBAT stays below this on battery (3 samples)")
    a = ap.parse_args()

    if not os.path.exists(REGMAP):
        subprocess.run(["mount", "-t", "debugfs", "none", "/sys/kernel/debug"], check=False)
    t = regs(BMS + 0x04, 2)
    if t != [0x0D, 0x01]:
        sys.exit(f"BMS1 type/subtype {t}, expected [0x0d, 0x01]")
    vadc, rs = Vadc(), rsense()

    if a.once:
        s1 = sample(vadc, rs)
        time.sleep(10)
        s2 = sample(vadc, rs)
        ma = (s2["cc_uah"] - s1["cc_uah"]) / 1000 / ((s2["uptime"] - s1["uptime"]) / 3600)
        print(f"VBAT {s2['vbat_uv'] / 1e6:.3f} V, current {ma:+.0f} mA (+ = discharge), "
              f"latched OCV {s2['ocv_latched_uv'] / 1e6:.3f} V, {s2['status']}, "
              f"rsense {rs} uOhm")
        return

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    new = not os.path.exists(a.out)
    low, prev = 0, None
    with open(a.out, "a", buffering=1) as f:
        if new:
            f.write(",".join(FIELDS) + "\n")
        while True:
            s = sample(vadc, rs)
            s["ibat_ma"] = ""
            if prev:
                dt = (s["uptime"] - prev["uptime"]) / 3600
                if dt > 0:
                    s["ibat_ma"] = round((s["cc_uah"] - prev["cc_uah"]) / 1000 / dt, 1)
            f.write(",".join(str(s[k]) for k in FIELDS) + "\n")
            prev = s
            if a.poweroff_below and s["usb"] != "1":
                low = low + 1 if s["vbat_uv"] < a.poweroff_below * 1e6 else 0
                if low >= 3:
                    f.write(f"# VBAT below {a.poweroff_below} V on battery: powering off\n")
                    subprocess.run(["systemctl", "poweroff", "--no-block"])
                    return
            time.sleep(a.interval)


if __name__ == "__main__":
    main()
