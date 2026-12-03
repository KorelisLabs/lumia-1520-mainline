#!/usr/bin/env python3
"""GPU IOMMU isolation test for the Adreno 3xx (msm DRM), raw ioctls only.

Submits three tiny command streams through the render node:

  1. control  : CP_MEM_WRITE of a marker into a buffer we own -> must land
  2. isolation: CP_MEM_WRITE to a GPU address nothing is mapped at -> the
                GPU IOMMU must fault and terminate it (watch dmesg and the
                qcom-iommu-fault interrupt count); RAM must not be touched
  3. control  : the same as 1 again -> the GPU recovered

Run ONLY with the GPU behind its IOMMU (msm without
msm.allow_vram_carveout): without an IOMMU, step 2 writes to *physical*
address TARGET and corrupts whatever lives there.

    python3 gpu-iommu-isolation-test.py [--target 0xdead0000] [--node /dev/dri/renderD128]
"""
import argparse
import fcntl
import mmap
import os
import struct
import sys
import time

DRM_COMMAND_BASE = 0x40
GEM_NEW, GEM_INFO, GEM_SUBMIT, WAIT_FENCE = 0x02, 0x03, 0x06, 0x07
MSM_BO_WC = 0x00020000
MSM_INFO_GET_OFFSET, MSM_INFO_GET_IOVA = 0x00, 0x01
MSM_PIPE_3D0 = 0x10
MSM_SUBMIT_CMD_BUF = 0x0001
MSM_SUBMIT_BO_READ, MSM_SUBMIT_BO_WRITE = 0x1, 0x2
CP_MEM_WRITE = 0x3D
CP_NOP = 0x10
MARK_OK, MARK_BAD = 0xC0FFEE01, 0xBADBAD01


def iowr(nr, size):
    return (3 << 30) | (size << 16) | (ord("d") << 8) | (DRM_COMMAND_BASE + nr)


def ioctl(fd, nr, fmt, *vals):
    buf = bytearray(struct.pack(fmt, *vals))
    fcntl.ioctl(fd, iowr(nr, len(buf)), buf, True)
    return struct.unpack(fmt, buf)


def pkt3(op, *payload):
    return [0xC0000000 | ((len(payload) - 1) << 16) | (op << 8), *payload]


class Bo:
    def __init__(self, fd, size=4096):
        _, _, self.handle = ioctl(fd, GEM_NEW, "<QII", size, MSM_BO_WC, 0)
        self.iova = ioctl(fd, GEM_INFO, "<IIQII", self.handle, MSM_INFO_GET_IOVA, 0, 0, 0)[2]
        off = ioctl(fd, GEM_INFO, "<IIQII", self.handle, MSM_INFO_GET_OFFSET, 0, 0, 0)[2]
        self.map = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=off)

    def word(self, i=0):
        return struct.unpack_from("<I", self.map, 4 * i)[0]


def submit_write(fd, cmd, target_bo, addr, value):
    words = pkt3(CP_MEM_WRITE, addr, value) + pkt3(CP_NOP, 0)
    cmd.map[: 4 * len(words)] = struct.pack(f"<{len(words)}I", *words)
    bos = [(MSM_SUBMIT_BO_READ, cmd.handle, cmd.iova)]
    if target_bo is not None:
        bos.append((MSM_SUBMIT_BO_WRITE, target_bo.handle, target_bo.iova))
    bo_arr = bytearray(b"".join(struct.pack("<IIQ", *b) for b in bos))
    cmd_arr = bytearray(struct.pack("<IIIIIIQ", MSM_SUBMIT_CMD_BUF, 0, 0, 4 * len(words), 0, 0, 0))
    bo_ptr = memoryview_addr(bo_arr)
    cmd_ptr = memoryview_addr(cmd_arr)
    out = ioctl(fd, GEM_SUBMIT, "<IIIIQQiIQQIIII",
                MSM_PIPE_3D0, 0, len(bos), 1, bo_ptr, cmd_ptr, -1, 0, 0, 0, 0, 0, 0, 0)
    return out[1]


def wait(fd, fence, seconds):
    t = time.clock_gettime(time.CLOCK_MONOTONIC) + seconds
    sec = int(t)
    try:
        ioctl(fd, WAIT_FENCE, "<IIqqI4x", fence, 0, sec, int((t - sec) * 1e9), 0)
        return "signalled"
    except OSError as e:
        return f"error {e.errno} ({os.strerror(e.errno)})"


_keep = []


def memoryview_addr(buf):
    import ctypes
    _keep.append(buf)
    return ctypes.addressof((ctypes.c_char * len(buf)).from_buffer(buf))


def irq_count():
    for line in open("/proc/interrupts"):
        if "qcom-iommu-fault" in line:
            return sum(int(x) for x in line.split()[1:5])
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", default="/dev/dri/renderD128")
    ap.add_argument("--target", type=lambda s: int(s, 0), default=0xDEAD0000)
    a = ap.parse_args()
    fd = os.open(a.node, os.O_RDWR)
    cmd, buf = Bo(fd), Bo(fd)
    print(f"cmd bo iova 0x{cmd.iova:08x}, target bo iova 0x{buf.iova:08x}, unmapped target 0x{a.target:08x}")
    if buf.iova <= a.target < buf.iova + 4096 or cmd.iova <= a.target < cmd.iova + 4096:
        sys.exit("target overlaps our own buffers; pick another --target")
    results = []
    for step, (bo, addr, val) in enumerate([(buf, buf.iova, MARK_OK),
                                            (None, a.target, MARK_BAD),
                                            (buf, buf.iova + 4, MARK_OK + 1)], 1):
        before = irq_count()
        fence = submit_write(fd, cmd, bo, addr, val)
        w = wait(fd, fence, 5)
        time.sleep(0.2)
        after = irq_count()
        landed = None
        if bo is not None:
            landed = buf.word((addr - buf.iova) // 4) == val
        print(f"step {step}: write 0x{val:08x} -> 0x{addr:08x}: fence {fence} {w}; "
              f"iommu fault irqs {before} -> {after}" + ("" if landed is None else f"; landed={landed}"))
        results.append((w, before, after, landed))
    ok = (results[0][3] is True and results[2][3] is True
          and results[1][2] is not None and results[1][2] > results[1][1])
    print("RESULT:", "PASS (control writes landed, the unmapped write faulted in the IOMMU)" if ok
          else "CHECK dmesg (see the lines above)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
