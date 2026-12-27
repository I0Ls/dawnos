#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 DawnOS 默认壁纸（与 desktop/wallpaper/wallpaper.py 同一套画法）。

用法：
    QT_QPA_PLATFORM=offscreen /usr/bin/python3 make_wallpaper.py [输出.png] [宽] [高]
"""

from __future__ import annotations

import sys

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRadialGradient

OUT = sys.argv[1] if len(sys.argv) > 1 else "wallpaper.png"
W = int(sys.argv[2]) if len(sys.argv) > 2 else 1920
H = int(sys.argv[3]) if len(sys.argv) > 3 else 1080

TOP = "#080d1a"
BOTTOM = "#172340"
ACCENT = "#4fd1ff"
PURPLE = "#7a5cff"


def main() -> int:
    img = QImage(W, H, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(0, 0, W, H)

    g = QLinearGradient(0, 0, 0, H)
    g.setColorAt(0.0, QColor(TOP))
    g.setColorAt(1.0, QColor(BOTTOM))
    p.fillRect(rect, g)

    # 左上冷光
    glow = QRadialGradient(QPointF(W * 0.22, H * 0.10), max(W, H) * 0.55)
    c = QColor(ACCENT)
    c.setAlpha(46)
    glow.setColorAt(0.0, c)
    c2 = QColor(ACCENT)
    c2.setAlpha(0)
    glow.setColorAt(1.0, c2)
    p.fillRect(rect, glow)

    # 右下暖紫光
    glow2 = QRadialGradient(QPointF(W * 0.82, H * 0.92), max(W, H) * 0.50)
    c = QColor(PURPLE)
    c.setAlpha(34)
    glow2.setColorAt(0.0, c)
    c3 = QColor(PURPLE)
    c3.setAlpha(0)
    glow2.setColorAt(1.0, c3)
    p.fillRect(rect, glow2)

    # 四周压暗
    vign = QRadialGradient(QPointF(W / 2, H * 0.45), max(W, H) * 0.75)
    vign.setColorAt(0.0, QColor(0, 0, 0, 0))
    vign.setColorAt(0.72, QColor(0, 0, 0, 0))
    vign.setColorAt(1.0, QColor(0, 0, 0, 70))
    p.fillRect(rect, vign)

    p.end()
    if not img.save(OUT, "PNG"):
        print(f"保存失败：{OUT}", file=sys.stderr)
        return 1
    print(f"已生成 {OUT} ({W}x{H})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
