#!/usr/bin/env python3
"""Read-only 32-bit MMIO reads through /dev/mem (BusyBox here has no devmem).

Usage (root): python3 -I mmio-read.py ADDR [ADDR ...]   or   NAME=ADDR ...
Each read is one aligned 32-bit load from a PROT_READ mapping; nothing is
written. Only read registers whose block is clocked and powered: an access to
an unclocked block can hang the bus and reset the phone.
"""
import ctypes
import os
import sys

PROT_READ, MAP_SHARED, PAGE = 1, 1, 4096
libc = ctypes.CDLL(None, use_errno=True)
libc.mmap.restype = ctypes.c_void_p
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int,
                      ctypes.c_int, ctypes.c_int, ctypes.c_longlong]  # musl: 64-bit off_t
MAP_FAILED = ctypes.c_void_p(-1).value


def main(args):
    fd = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    maps = {}
    for a in args:
        name, _, val = a.rpartition("=")
        addr = int(val, 0)
        if addr & 3:
            sys.exit(f"{a}: not 32-bit aligned")
        page = addr & ~(PAGE - 1)
        if page not in maps:
            p = libc.mmap(None, PAGE, PROT_READ, MAP_SHARED, fd, page)
            if p in (None, MAP_FAILED):
                sys.exit(f"mmap 0x{page:08x} failed: {os.strerror(ctypes.get_errno())}")
            maps[page] = p
        v = ctypes.c_uint32.from_address(maps[page] + addr - page).value
        print(f"{name or '-':30s} 0x{addr:08x} = 0x{v:08x}")


if __name__ == "__main__":
    main(sys.argv[1:])
