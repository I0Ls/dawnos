# -*- coding: utf-8 -*-
"""
DawnOS 壁纸客户端。

app_id = dawn-wallpaper；合成器把它铺满输出并压到最底层。
风格：深蓝底 + 两团低饱和光晕 + 轻噪点（不依赖任何图片资源）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
SESSION = os.environ.get("DAWN_SESSION", "default")
SINGLETON = f"dawn-wallpaper-{SESSION}"

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QRadialGradient
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QWidget

from dawnos_common import config


class Wallpaper(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("DawnOS Wallpaper")
        self.server = QLocalServer(self)
        QLocalServer.removeServer(SINGLETON)
        self.server.listen(SINGLETON)
        self.cfg = config.load()
        self._mtime = config.mtime()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(1500)

    def _poll(self):
        m = config.mtime()
        if m != self._mtime:
            self._mtime = m
            self.cfg = config.load()
            self.update()

    def showEvent(self, e):
        super().showEvent(e)
        # 让合成器给它全屏尺寸；先铺满兜底
        screen = self.screen()
        if screen is not None:
            self.resize(screen.geometry().size())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if os.environ.get("DAWN_DEBUG"):
            print(f"[wallpaper] resize {self.width()}x{self.height()}", flush=True)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        rect = QRectF(0, 0, w, h)

        top = QColor(self.cfg["wallpaper"]["top"])
        bottom = QColor(self.cfg["wallpaper"]["bottom"])
        accent = QColor(self.cfg["wallpaper"]["accent"])

        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, top)
        g.setColorAt(1.0, bottom)
        p.fillRect(rect, g)

        # 左上冷光
        glow = QRadialGradient(QPointF(w * 0.22, h * 0.10), max(w, h) * 0.55)
        c = QColor(accent)
        c.setAlpha(46)
        glow.setColorAt(0.0, c)
        c2 = QColor(accent)
        c2.setAlpha(0)
        glow.setColorAt(1.0, c2)
        p.fillRect(rect, glow)

        # 右下暖紫光
        glow2 = QRadialGradient(QPointF(w * 0.82, h * 0.92), max(w, h) * 0.50)
        c = QColor("#7a5cff")
        c.setAlpha(34)
        glow2.setColorAt(0.0, c)
        c3 = QColor("#7a5cff")
        c3.setAlpha(0)
        glow2.setColorAt(1.0, c3)
        p.fillRect(rect, glow2)

        # 四周轻微压暗，让面板和岛更突出
        vign = QRadialGradient(QPointF(w / 2, h * 0.45), max(w, h) * 0.75)
        vign.setColorAt(0.0, QColor(0, 0, 0, 0))
        vign.setColorAt(0.72, QColor(0, 0, 0, 0))
        vign.setColorAt(1.0, QColor(0, 0, 0, 70))
        p.fillRect(rect, vign)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("DawnOS Wallpaper")
    app.setDesktopFileName("dawn-wallpaper")
    app.setQuitOnLastWindowClosed(False)

    probe = QLocalSocket()
    probe.connectToServer(SINGLETON)
    if probe.waitForConnected(150):
        return 0                 # 已有壁纸在跑

    w = Wallpaper()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
