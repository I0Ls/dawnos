#!/usr/bin/env python3
"""向运行中的 QEMU 发送按键（QEMU monitor sendkey）。
    python3 qemu-sendkey.py d a w n tab t e s t 1 2 3 ret
"""
import socket
import sys
import time

MON = "/tmp/dawnos-qemu-mon.sock"
keys = sys.argv[1:] or ["ret"]

s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(MON)
time.sleep(0.2)
try:
    s.recv(4096)
except OSError:
    pass
for k in keys:
    s.sendall(f"sendkey {k}\n".encode())
    time.sleep(0.15)
time.sleep(0.3)
try:
    print(s.recv(4096).decode(errors="ignore").strip())
except OSError:
    pass
s.close()
