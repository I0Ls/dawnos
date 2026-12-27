# -*- coding: utf-8 -*-
"""
手写字形朝向自检 —— 跑真实的 HolidayOverlay 渲染，再和系统楷体做像素比对。

    python tools/check_orientation.py

背景：hanzi-writer 的笔画坐标是**字体坐标系（y 轴向上）**，Qt 是 y 轴向下。
少做一次翻转，整个字就是倒的 —— 而倒过来的汉字乍看仍然「像字」，
肉眼很容易看漏（这个 bug 就是这么做出来的）。所以这里用数值断言把它钉死：
把手写渲染的字形和楷体基准都栅格化，比较「原样 / 左右翻 / 上下翻 / 旋转180°」
四种朝向的 IoU，要求「原样」得分最高且足够高。

需要 PyQt6 与 Pillow（后者仅用于读写中间图）。Windows 上楷体为 C:\\Windows\\Fonts\\simkai.ttf。
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 这些字左右/上下都不对称，方向一错分数立刻掉下来
CHARS = ["秋", "快", "中", "新", "乐", "母", "午", "安"]
MIN_IOU = 0.40          # 「原样」的最低及格线（实测正常在 0.5~0.8）
MARGIN = 0.10           # 「原样」要比其它朝向至少高这么多

W, H = 1400, 700
N = 96


def main():
    try:
        import numpy as np
        from PIL import Image
        from PyQt6.QtWidgets import QApplication
    except Exception as e:                       # noqa: BLE001
        print("需要 PyQt6 / Pillow / numpy，已跳过：%s" % e)
        return 0

    import dawn_island as D

    app = QApplication.instance() or QApplication([])
    from PyQt6.QtCore import QRect

    target = QRect(490, 20, 300, 40)

    def to_mask(qimg):
        tmp = os.path.join(ROOT, "preview", "_orient_tmp.png")
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        qimg.save(tmp)
        a = np.array(Image.open(tmp).convert("L"))
        os.remove(tmp)
        return a > 100

    def tight_norm(a, n=N):
        ys, xs = np.nonzero(a)
        if len(xs) == 0:
            return np.zeros((n, n), bool)
        a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        img = Image.fromarray((a * 255).astype(np.uint8)).resize(
            (n, n), Image.LANCZOS)
        return np.array(img) > 100

    def iou(a, b):
        u = np.logical_or(a, b).sum()
        return float(np.logical_and(a, b).sum()) / u if u else 0.0

    def mine(ch):
        """真实渲染路径：建 HolidayOverlay，写到 100%，取字格区域"""
        ov = D.HolidayOverlay("", ch, "ghost", target)   # ghost 主题无装饰干扰
        ov.resize(W, H)
        ov._timer.stop()
        import time
        ov._t0 = time.monotonic() - ov._write_end
        ov._hold_end = None
        ov._shrink_t0 = None
        ov._skip = False
        ov._last_tip = None
        pm = ov.grab()
        ov.close()
        img = pm.toImage()
        # 只裁字格所在的横条，避开底部的提示文字
        band = int(H * 0.42)
        sub = img.copy(0, band, W, int(H * 0.40))
        return tight_norm(to_mask(sub))

    def font(ch):
        from PyQt6.QtCore import QRect as R, Qt
        from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
        path = QPainterPath()
        f = QFont()
        f.setFamilies(["KaiTi", "Microsoft YaHei UI", "SimSun"])
        f.setPixelSize(300)
        path.addText(0, 0, f, ch)
        b = path.boundingRect()
        img = QImage(512, 512, QImage.Format.Format_ARGB32)
        img.fill(QColor("#000000"))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.translate(256, 256)
        p.scale(430 / max(b.width(), b.height()),
                430 / max(b.width(), b.height()))
        p.translate(-b.center().x(), -b.center().y())
        p.drawPath(path)
        p.end()
        return tight_norm(to_mask(img))

    ok = fail = 0
    print("手写字形朝向自检（与系统楷体比对 IoU，越高越吻合）\n")
    print("%-4s %8s %8s %8s %9s   %s" % ("字", "原样", "左右翻", "上下翻", "旋转180", "判定"))
    for ch in CHARS:
        base = font(ch)
        m = mine(ch)
        scores = {
            "原样": iou(m, base),
            "左右翻": iou(np.fliplr(m), base),
            "上下翻": iou(np.flipud(m), base),
            "旋转180": iou(np.rot90(m, 2), base),
        }
        best = max(scores, key=scores.get)
        good = (best == "原样" and scores["原样"] >= MIN_IOU
                and scores["原样"] >= max(v for k, v in scores.items()
                                          if k != "原样") + MARGIN)
        ok, fail = (ok + 1, fail) if good else (ok, fail + 1)
        print("%-4s %8.3f %8.3f %8.3f %9.3f   %s"
              % (ch, scores["原样"], scores["左右翻"], scores["上下翻"],
                 scores["旋转180"], "OK" if good else "**朝向不对**"))

    print("\n通过 %d 项，失败 %d 项" % (ok, fail))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
