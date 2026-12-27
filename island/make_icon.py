# -*- coding: utf-8 -*-
"""
生成 Dawn Island 应用图标：
  assets/app.ico   （Windows exe 图标 + 运行期托盘/任务栏图标，多尺寸）
  assets/app.png   （256px 预览）

用法：
    python make_icon.py
依赖：Pillow
设计：深色圆角方块 + 内嵌“灵动岛”渐变胶囊条（#667eea → #764ba2）。
"""

import os
from PIL import Image, ImageDraw

SIZES = [16, 24, 32, 48, 64, 128, 256]

BG = (20, 22, 29, 255)          # 外框
BG_IN = (10, 11, 16, 255)       # 内嵌暗底
TOP = (102, 126, 234)           # 渐变起点 #667eea
BOTTOM = (118, 75, 162)         # 渐变终点 #764ba2
NOTCH = (30, 32, 42, 255)       # 胶囊中心的“灵动岛”黑条


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def make(size):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 深色圆角外框
    rad = int(size * 0.23)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=rad, fill=BG)

    # 内嵌暗底（再缩一圈）
    ins = int(size * 0.09)
    d.rounded_rectangle(
        [ins, ins, size - 1 - ins, size - 1 - ins],
        radius=int(size * 0.16), fill=BG_IN,
    )

    # 水平渐变“灵动岛”胶囊条
    x0, x1 = int(size * 0.16), int(size * 0.84)
    y0, y1 = int(size * 0.40), int(size * 0.60)
    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for x in range(x0, x1):
        t = (x - x0) / max(1, (x1 - x0 - 1))
        gd.line([x, 0, x, size - 1], fill=lerp(TOP, BOTTOM, t) + (255,))

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [x0, y0, x1 - 1, y1 - 1], radius=(y1 - y0) // 2, fill=255,
    )
    img.paste(grad, (0, 0), mask)

    # 胶囊中心“相机岛”黑条
    nw = int((x1 - x0) * 0.30)
    nh = int((y1 - y0) * 0.55)
    d.rounded_rectangle(
        [(x0 + x1 - nw) // 2, (y0 + y1 - nh) // 2,
         (x0 + x1 + nw) // 2, (y0 + y1 + nh) // 2],
        radius=nh // 2, fill=NOTCH,
    )
    return img


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    assets = os.path.join(here, "assets")
    os.makedirs(assets, exist_ok=True)

    base = make(256)
    base.save(os.path.join(assets, "app.png"))

    # 多尺寸 ICO
    icon_path = os.path.join(assets, "app.ico")
    base.save(icon_path, format="ICO", sizes=[(s, s) for s in SIZES])

    print(f"wrote {icon_path}")
    print(f"wrote {os.path.join(assets, 'app.png')}")


if __name__ == "__main__":
    main()
