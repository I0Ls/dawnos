# -*- coding: utf-8 -*-
"""切换 DawnOS 启动器：已运行就发 socket，没运行就拉起。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtNetwork import QLocalSocket

SESSION = os.environ.get("DAWN_SESSION", "default")
SOCKET = f"dawn-launcher-{SESSION}"
HERE = Path(__file__).resolve().parent


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "toggle-launcher"
    sock = QLocalSocket()
    sock.connectToServer(SOCKET)
    if sock.waitForConnected(200):
        sock.write((cmd + "\n").encode())
        sock.waitForBytesWritten(200)
        sock.disconnectFromServer()
        return 0

    # 没在跑：拉起启动器并直接显示
    try:
        subprocess.Popen(
            ["/usr/bin/python3", str(HERE / "launcher.py"), "--show"],
            env=os.environ.copy(), start_new_session=True,
        )
        return 0
    except Exception:  # noqa: BLE001
        return 1


if __name__ == "__main__":
    sys.exit(main())
