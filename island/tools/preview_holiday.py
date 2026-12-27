# -*- coding: utf-8 -*-
"""
节日开屏预览 —— 把节日动画逐帧渲染成 PNG，不用真的等到节日就能看效果。

    python tools/preview_holiday.py                 # 渲染几个代表性节日
    python tools/preview_holiday.py lunar-8-15      # 渲染指定节日（key 见 holidays 下拉框）
    python tools/preview_holiday.py 10-1 --size 1600x900

图片输出到 preview/ 目录，文件名形如 lunar-8-15_3.png（数字是第几帧）。

加了新节日、改了配色之后，用它出一遍图，比反复等日期快得多。
需要能正常导入 PyQt6；窗口不会真的弹出来（用 grab() 离屏渲染）。
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

DEFAULT_KEYS = ["lunar-8-15", "lunar-1-1", "10-1", "12-25", "2-14"]
FRAMES = 5


def main():
    ap = argparse.ArgumentParser(description="节日开屏预览")
    ap.add_argument("keys", nargs="*", help="节日 key，缺省渲染几个代表性节日")
    ap.add_argument("--size", default="1280x720", help="画布尺寸，如 1600x900")
    ap.add_argument("--out", default=os.path.join(ROOT, "preview"), help="输出目录")
    args = ap.parse_args()

    from PyQt6.QtCore import QRect
    from PyQt6.QtWidgets import QApplication

    import dawn_island as D
    import holiday_cal as HC

    try:
        w, h = (int(v) for v in args.size.lower().split("x"))
    except Exception:
        print("--size 格式应为 宽x高，例如 1280x720")
        return 2

    keys = args.keys or DEFAULT_KEYS
    os.makedirs(args.out, exist_ok=True)

    app = QApplication([])
    target = QRect((w - 300) // 2, 20, 300, 40)     # 模拟顶部胶囊，缩放动画的落点

    for key in keys:
        info = HC.holiday_by_key(key)
        if info is None:
            print("跳过未知节日：%s" % key)
            continue
        ov = D.HolidayOverlay(info["en"], info["zh"], info["theme"], target)
        ov.resize(w, h)
        ov._timer.stop()                            # 冻结时间轴，逐帧指定
        total = ov._write_end
        for i in range(FRAMES):
            t = total * i / max(1, FRAMES - 1)
            ov._t0 = time.monotonic() - t
            ov._hold_end = None
            ov._shrink_t0 = None
            ov._skip = False
            path = os.path.join(args.out, "%s_%d.png" % (key, i))
            ov.grab().save(path)
        ov.close()
        print("%-14s %-8s 中文 %2d 笔 / %.1fs  -> %s_0..%d.png"
              % (key, info["zh"], ov._zh_strokes, ov._zh_total,
                 key, FRAMES - 1))

    print("\n输出目录：%s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
