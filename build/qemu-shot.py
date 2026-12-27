#!/usr/bin/env python3
"""对运行中的 QEMU 发 screendump，并转成 PNG。
    python3 qemu-shot.py [monitor.sock] [out.ppm]
"""
import os
import socket
import subprocess
import sys
import time

MON = sys.argv[1] if len(sys.argv) > 1 else "/tmp/dawnos-qemu-mon.sock"
PPM = sys.argv[2] if len(sys.argv) > 2 else "/tmp/dawnos-screen.ppm"

for _ in range(20):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(MON)
        break
    except OSError:
        time.sleep(0.3)
else:
    sys.exit("连接 QEMU monitor 失败")

time.sleep(0.2)
try:
    s.recv(4096)
except OSError:
    pass
s.sendall(f"screendump {PPM}\n".encode())
time.sleep(0.6)
try:
    print(s.recv(4096).decode(errors="ignore").strip())
except OSError:
    pass
s.close()

png = os.path.splitext(PPM)[0] + ".png"
for tool in ("convert", "magick"):
    try:
        subprocess.run([tool, PPM, png], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(png)
        break
    except Exception:
        continue
else:
    print(PPM)
