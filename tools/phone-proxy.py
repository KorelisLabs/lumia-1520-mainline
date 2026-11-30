#!/usr/bin/env python3
"""Minimal HTTP/HTTPS forward proxy for giving the Lumia 1520 internet over USB.

Development helper, standard library only. It listens on 127.0.0.1 only; the
phone reaches it through an SSH reverse tunnel (tools/phone-internet.sh), so
nothing on the PC's own network settings changes and nothing else can use it.

Plain HTTP requests (absolute-URI form) are forwarded with "Connection: close";
CONNECT is tunnelled as-is, so TLS stays end-to-end between the phone and the
server (this proxy never sees decrypted traffic).

Usage: phone-proxy.py [port]   (default 3128)
"""
import select
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

MAX_HEAD = 64 * 1024
DROP = (b"proxy-connection:", b"connection:", b"keep-alive:", b"proxy-authorization:")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def relay(a, b):
    socks = [a, b]
    try:
        while True:
            r, _, x = select.select(socks, [], socks, 300)
            if x or not r:
                return
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except OSError:
        return


def reply(c, code, text):
    try:
        c.sendall(b"HTTP/1.1 %d %s\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % (code, text.encode()))
    except OSError:
        pass


def handle(c, addr):
    u = None
    try:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = c.recv(65536)
            if not chunk:
                return
            data += chunk
            if len(data) > MAX_HEAD:
                return reply(c, 431, "Request Header Fields Too Large")
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.split(b"\r\n")
        try:
            method, target, ver = lines[0].split(b" ", 2)
        except ValueError:
            return reply(c, 400, "Bad Request")
        if method == b"CONNECT":
            host, _, port = target.decode("latin-1").rpartition(":")
            u = socket.create_connection((host.strip("[]"), int(port)), timeout=30)
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if rest:
                u.sendall(rest)
            log("CONNECT %s:%s" % (host, port))
        else:
            s = urlsplit(target.decode("latin-1"))
            if s.scheme != "http" or not s.hostname:
                return reply(c, 400, "Bad Request")
            path = (s.path or "/") + ("?" + s.query if s.query else "")
            hdrs = [l for l in lines[1:] if not l.lower().startswith(DROP)]
            req = b" ".join([method, path.encode("latin-1"), ver]) + b"\r\n"
            req += b"\r\n".join(hdrs + [b"Connection: close"]) + b"\r\n\r\n" + rest
            u = socket.create_connection((s.hostname, s.port or 80), timeout=30)
            u.sendall(req)
            log("%s %s" % (method.decode(), target.decode("latin-1")[:120]))
        u.settimeout(None)
        c.settimeout(None)
        relay(c, u)
    except (OSError, ValueError) as e:
        log("error %s: %s" % (addr, e))
        reply(c, 502, "Bad Gateway")
    finally:
        for s in (c, u):
            if s:
                try:
                    s.close()
                except OSError:
                    pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3128
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(64)
    log("phone proxy listening on 127.0.0.1:%d" % port)
    while True:
        c, addr = srv.accept()
        c.settimeout(30)
        threading.Thread(target=handle, args=(c, addr), daemon=True).start()


if __name__ == "__main__":
    main()