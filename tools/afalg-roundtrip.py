#!/usr/bin/env python3
"""AF_ALG skcipher encrypt + decrypt round trip: name keylen size [cpu].

Run on the phone as root (python3 -I afalg-roundtrip.py ...). Reference: xts with
a 64-byte key gives 8b15091413196e6d... for every driver (also on x86).

Key/data/IV pattern (key (i*7+1)&0xFF, data i&0xFF,
IV 0..n-1), so outputs compare across runs and machines. IV length follows the
algorithm: none for ecb, 32 bytes for xchacha* and adiantum*, else 16.
Prints the first 16 ciphertext bytes and whether decrypt restored the input.
"""
import os, socket, sys

if len(sys.argv) > 4:
    os.sched_setaffinity(0, {int(sys.argv[4])})
name, keylen, size = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
base = name.split("(")[0].split("-")[0]
if name.startswith("ecb"):
    ivlen = 0
elif base in ("xchacha12", "xchacha20", "adiantum"):
    ivlen = 32
else:
    ivlen = 16

s = socket.socket(socket.AF_ALG, socket.SOCK_SEQPACKET, 0)
s.bind(("skcipher", name))
s.setsockopt(socket.SOL_ALG, socket.ALG_SET_KEY, bytes((i * 7 + 1) & 0xFF for i in range(keylen)))
kw = {"iv": bytes(range(ivlen))} if ivlen else {}


def run(op_code, data):
    op, _ = s.accept()
    op.sendmsg_afalg([data], op=op_code, **kw)
    out = b""
    while len(out) < len(data):
        out += op.recv(len(data) - len(out))
    op.close()
    return out


data = bytes(i & 0xFF for i in range(size))
ct = run(socket.ALG_OP_ENCRYPT, data)
pt = run(socket.ALG_OP_DECRYPT, ct)
print("%-46s key %3d iv %2d size %6d cpu %s -> %s roundtrip %s" % (
    name, keylen, ivlen, size, sorted(os.sched_getaffinity(0)), ct[:16].hex(),
    "OK" if pt == data and ct != data else "FAIL"))
