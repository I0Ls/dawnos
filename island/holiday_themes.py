# -*- coding: utf-8 -*-
"""
节日开屏的皮肤：配色 + 背景装饰 —— 需要 Qt（只用 QPainter 绘图，不依赖主程序）。

每个节日在 holidays.py 里引用一个 theme 名，这里定义该 theme 长什么样：
    bg        背景色 (r, g, b, a)
    ink_zh    中文手写墨色
    ink_en    英文墨色
    accent    笔尖光晕 / 高光 / 进度条颜色
    deco      背景装饰类型
    palette   装饰用色（循环取用）
    glow      中文墨色的外发光强度 0~1

加新节日时：在 THEMES 里加一项，或直接复用已有 theme 名即可。
"""

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainterPath, QPen, QRadialGradient

__all__ = ["THEMES", "theme_for", "paint_deco", "DECO_KINDS"]


def _t(bg, ink_zh, ink_en, accent, deco, palette, glow=0.55):
    return dict(bg=bg, ink_zh=ink_zh, ink_en=ink_en, accent=accent,
                deco=deco, palette=palette, glow=glow)


# 统一的暗底基调，各节日在此基础上微微偏色
THEMES = {
    # ---- 公历固定 ----
    "newyear": _t((8, 10, 20, 236), "#ffe9a8", "#f2f6ff", "#ffc247", "confetti",
                  ("#ffc247", "#5b8cff", "#fff3d0", "#8fb4ff")),
    "valentine": _t((18, 8, 16, 236), "#ffd0e0", "#ffe3ef", "#ff6f9c", "hearts",
                    ("#ff6f9c", "#ff9ec2", "#ffd0e0")),
    "women": _t((16, 9, 18, 236), "#ffd6ea", "#ffeaf5", "#e46bb0", "petals",
                ("#e46bb0", "#ff9ecb", "#c86bd8", "#ffe0f0")),
    "arbor": _t((7, 14, 11, 236), "#c8f0c0", "#e6f7e2", "#4fc47a", "leaves",
                ("#4fc47a", "#8fd96a", "#2f9e5a")),
    "joke": _t((18, 14, 7, 236), "#ffe9b0", "#fff4d8", "#ffb43d", "confetti",
               ("#ffb43d", "#ff8c42", "#ffe9b0", "#7ad0ff")),
    "labor": _t((18, 10, 8, 236), "#ffd9b0", "#ffeada", "#ff8a3d", "confetti",
                ("#ff8a3d", "#ffc247", "#ff6b4a")),
    "youth": _t((7, 15, 14, 236), "#b8f2e6", "#e2fbf5", "#2fc7a8", "confetti",
                ("#2fc7a8", "#5bd6a8", "#a8f0d8")),
    "child": _t((10, 11, 20, 236), "#ffe9a8", "#ffffff", "#ff9b3d", "confetti",
                ("#ff9b3d", "#4fc3f7", "#ff6f9c", "#8fd96a", "#ffd54f")),
    "cpc": _t((20, 7, 8, 238), "#ffd9c0", "#ffe8d8", "#e63946", "stars",
              ("#e63946", "#ffd54f", "#ff8a3d")),
    "army": _t((9, 14, 10, 238), "#e0e8c8", "#eef2df", "#7a9e3d", "stars",
               ("#7a9e3d", "#c8d96b", "#e63946")),
    "teacher": _t((17, 13, 7, 236), "#ffe6b8", "#fff5e0", "#f0a83d", "petals",
                  ("#f0a83d", "#ffd54f", "#ffe6b8")),
    "birthday": _t((12, 10, 18, 236), "#ffe1a0", "#fff3d8", "#ffb703", "confetti",
                   ("#ffb703", "#ff6f9c", "#4fc3f7", "#8fd96a", "#c86bd8")),
    "national": _t((20, 7, 7, 238), "#ffe0b8", "#fff0dc", "#e63946", "stars",
                   ("#e63946", "#ffd54f", "#ff8a3d", "#fff0dc")),
    "christmas": _t((6, 15, 11, 238), "#d8f0d0", "#ffffff", "#e63946", "snow",
                    ("#ffffff", "#d8f0d0", "#e63946", "#8fd96a")),

    # ---- 农历 ----
    "spring": _t((22, 7, 7, 240), "#ffe0a0", "#fff2d8", "#ff4d4f", "lantern",
                 ("#ff4d4f", "#ffd54f", "#ff8a3d")),
    "lantern": _t((20, 9, 7, 238), "#ffe6b0", "#fff5e2", "#ff9b3d", "lantern",
                  ("#ff9b3d", "#ff6b4a", "#ffd54f")),
    "dragon": _t((7, 15, 12, 236), "#c0f0d8", "#e6fbf0", "#3fbf8f", "confetti",
                 ("#3fbf8f", "#8fd96a", "#5bd6c8")),
    "duanwu": _t((7, 14, 10, 238), "#cfe8b8", "#e8f5da", "#6f9e3d", "leaves",
                 ("#6f9e3d", "#a8c96b", "#4f7e2f")),
    "qixi": _t((14, 8, 20, 238), "#ffd6ec", "#ffeaf7", "#c86bd8", "hearts",
               ("#c86bd8", "#ff9ecb", "#8f6bff", "#ffd6ec")),
    "ghost": _t((10, 11, 15, 240), "#c8d0d8", "#dfe6ee", "#6b7a8f", "none",
                ("#6b7a8f", "#8f9aab"), glow=0.35),
    "midautumn": _t((10, 12, 20, 238), "#ffe6a8", "#fff6dd", "#ffcc4d", "moon",
                    ("#ffcc4d", "#ffe6a8", "#fff6dd")),
    "chongyang": _t((17, 13, 8, 236), "#ffe0a8", "#fff2d8", "#e8a83d", "petals",
                    ("#e8a83d", "#ffd54f", "#c88a3d")),
    "laba": _t((18, 11, 8, 238), "#ffd9b0", "#ffeada", "#d97a3d", "snow",
               ("#ffeada", "#ffd9b0", "#d97a3d")),

    # ---- 公历浮动 ----
    "mother": _t((18, 8, 14, 236), "#ffd6e0", "#ffeeF4", "#e8608c", "petals",
                 ("#e8608c", "#ff9ecb", "#ffd6e0")),
    "father": _t((7, 12, 20, 236), "#c0d8f0", "#e2eefb", "#3d7fd9", "confetti",
                 ("#3d7fd9", "#6ba8f0", "#c0d8f0")),
    "thanksgiving": _t((18, 12, 7, 236), "#ffd9a8", "#ffeada", "#d97a2f", "leaves",
                       ("#d97a2f", "#e8a83d", "#a85a2f", "#c8d96b")),
    "qingming": _t((9, 13, 14, 238), "#cfe0e0", "#e4f0f0", "#6f9e9e", "rain",
                   ("#6f9e9e", "#9ec0c0", "#cfe0e0"), glow=0.35),
}

_FALLBACK = THEMES["newyear"]

DECO_KINDS = ("confetti", "lantern", "snow", "moon", "stars",
              "hearts", "petals", "leaves", "rain", "none")


def theme_for(name):
    """取主题；名字不存在时退回默认主题（不抛异常，保证动画总能播）。"""
    return THEMES.get(name) or _FALLBACK


# ---------------------------------------------------------------------------
# 装饰
# ---------------------------------------------------------------------------
def _hash(i, salt=0.0):
    """[0,1) 的确定性伪随机数 —— 不用 random，保证每帧稳定、无状态。"""
    v = math.sin(i * 12.9898 + salt * 78.233) * 43758.5453
    return v - math.floor(v)


def paint_deco(p, w, h, t, theme):
    """主入口：按主题画背景装饰。p 为 QPainter，t 为动画已进行的秒数。"""
    kind = theme.get("deco", "none")
    if kind == "none":
        return
    fn = _PAINTERS.get(kind)
    if fn is None:
        return
    p.save()
    fn(p, w, h, t, theme)
    p.restore()


def _color(theme, i):
    pal = theme["palette"]
    return QColor(pal[i % len(pal)])


def _deco_confetti(p, w, h, t, theme):
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(30):
        x = _hash(i) * w
        speed = 16 + (i % 5) * 7
        y = (_hash(i, 1) * h + t * speed) % h
        col = _color(theme, i)
        col.setAlpha(int(30 + 45 * (0.5 + 0.5 * math.sin(t * 2 + i))))
        p.setBrush(col)
        r = 2.0 + (i % 3)
        p.drawEllipse(QPointF(x, y), r, r)


def _deco_lantern(p, w, h, t, theme):
    """飘落的灯笼：圆角矩形灯身 + 上下灯座 + 流苏，配一点暖光。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(9):
        x = _hash(i, 2) * w
        speed = 12 + (i % 4) * 6
        y = (_hash(i, 3) * h + t * speed) % (h + 120) - 60
        s = 0.75 + (i % 3) * 0.25
        lw, lh = 26 * s, 34 * s
        col = _color(theme, i)
        c = QColor(col)
        c.setAlpha(150)
        # 暖光
        rg = QRadialGradient(QPointF(x, y), lw * 1.5)
        glow = QColor(col)
        glow.setAlpha(46)
        rg.setColorAt(0.0, glow)
        transparent = QColor(col)
        transparent.setAlpha(0)
        rg.setColorAt(1.0, transparent)
        p.setBrush(rg)
        p.drawEllipse(QPointF(x, y), lw * 1.5, lw * 1.5)
        # 灯身
        p.setBrush(c)
        p.drawRoundedRect(QRectF(x - lw / 2, y - lh / 2, lw, lh), lw * 0.36, lw * 0.36)
        # 灯座与流苏
        seat = QColor(col)
        seat.setAlpha(210)
        p.setBrush(seat)
        p.drawRect(QRectF(x - lw * 0.22, y - lh / 2 - 2.5, lw * 0.44, 3))
        p.drawRect(QRectF(x - lw * 0.22, y + lh / 2 - 0.5, lw * 0.44, 3))
        p.drawRect(QRectF(x - 1, y + lh / 2 + 2, 2, 9 * s))


def _deco_snow(p, w, h, t, theme):
    """雪花：大小不一的白点缓慢飘落，带横向摆动。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(46):
        base_x = _hash(i, 4) * w
        speed = 10 + (i % 5) * 6
        y = (_hash(i, 5) * h + t * speed) % h
        x = base_x + math.sin(t * 0.8 + i) * 12
        col = QColor(theme["palette"][i % len(theme["palette"])])
        col.setAlpha(90 + int(90 * (0.5 + 0.5 * math.sin(t * 1.6 + i * 2))))
        p.setBrush(col)
        r = 1.2 + (i % 4) * 0.7
        p.drawEllipse(QPointF(x, y), r, r)


def _deco_moon(p, w, h, t, theme):
    """中秋：一轮圆月挂在右上方，带柔和光晕与淡淡月晕纹理。"""
    cx, cy = w * 0.78, h * 0.24
    r = min(w, h) * 0.17
    col = QColor(theme["accent"])
    rg = QRadialGradient(QPointF(cx, cy), r * 2.6)
    halo = QColor(col)
    halo.setAlpha(30)
    rg.setColorAt(0.0, halo)
    rg.setColorAt(0.45, QColor(col.red(), col.green(), col.blue(), 12))
    rg.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(rg)
    p.drawEllipse(QPointF(cx, cy), r * 2.6, r * 2.6)
    # 月盘
    disc = QColor(col)
    disc.setAlpha(52)
    p.setBrush(disc)
    p.drawEllipse(QPointF(cx, cy), r, r)
    # 月面斑纹（用确定性圆点模拟）
    p.setBrush(QColor(col.red(), col.green(), col.blue(), 26))
    for i in range(5):
        a = i * 1.9
        rr = r * (0.18 + 0.16 * _hash(i, 6))
        p.drawEllipse(QPointF(cx + math.cos(a) * r * 0.45,
                              cy + math.sin(a) * r * 0.45), rr, rr)


def _deco_stars(p, w, h, t, theme):
    """五角星：缓慢闪烁并微微上浮。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(16):
        x = _hash(i, 7) * w
        y = (_hash(i, 8) * h - t * 6) % h
        s = 4.5 + (i % 4) * 2.2
        col = _color(theme, i)
        col.setAlpha(int(60 + 120 * (0.5 + 0.5 * math.sin(t * 1.8 + i * 1.3))))
        p.setBrush(col)
        p.drawPath(_star_path(QPointF(x, y), s))


def _star_path(c, r):
    path = QPainterPath()
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.42
        pt = QPointF(c.x() + rr * math.cos(ang), c.y() + rr * math.sin(ang))
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    return path


def _deco_hearts(p, w, h, t, theme):
    """爱心：缓缓上浮，大小交替。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(16):
        x = _hash(i, 9) * w
        y = (h + 40 - (_hash(i, 10) * h + t * (14 + (i % 4) * 5)) % (h + 80))
        s = 4.0 + (i % 3) * 2.6
        col = _color(theme, i)
        col.setAlpha(int(70 + 90 * (0.5 + 0.5 * math.sin(t * 2 + i))))
        p.setBrush(col)
        p.drawPath(_heart_path(QPointF(x, y), s))


def _heart_path(c, r):
    path = QPainterPath()
    path.moveTo(c.x(), c.y() + r * 0.85)
    path.cubicTo(c.x() - r * 1.5, c.y() - r * 0.35,
                 c.x() - r * 0.45, c.y() - r * 1.25,
                 c.x(), c.y() - r * 0.35)
    path.cubicTo(c.x() + r * 0.45, c.y() - r * 1.25,
                 c.x() + r * 1.5, c.y() - r * 0.35,
                 c.x(), c.y() + r * 0.85)
    path.closeSubpath()
    return path


def _deco_petals(p, w, h, t, theme):
    """花瓣：旋转飘落的小椭圆。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(22):
        x = _hash(i, 11) * w
        speed = 11 + (i % 4) * 5
        y = (_hash(i, 12) * h + t * speed) % h
        col = _color(theme, i)
        col.setAlpha(int(70 + 80 * (0.5 + 0.5 * math.sin(t * 1.5 + i))))
        p.setBrush(col)
        p.save()
        p.translate(x, y)
        p.rotate((t * 40 + i * 37) % 360)
        p.drawEllipse(QPointF(0, 0), 4.6 + (i % 3), 2.2 + (i % 2) * 0.6)
        p.restore()


def _deco_leaves(p, w, h, t, theme):
    """落叶：带尖角的叶片，左右摇摆着落下。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(18):
        base_x = _hash(i, 13) * w
        speed = 13 + (i % 4) * 6
        y = (_hash(i, 14) * h + t * speed) % h
        x = base_x + math.sin(t * 1.2 + i * 0.7) * 16
        s = 5.0 + (i % 3) * 2.0
        col = _color(theme, i)
        col.setAlpha(int(75 + 85 * (0.5 + 0.5 * math.sin(t * 1.4 + i))))
        p.setBrush(col)
        path = QPainterPath()
        path.moveTo(x, y - s)
        path.quadTo(x + s * 0.9, y, x, y + s)
        path.quadTo(x - s * 0.9, y, x, y - s)
        path.closeSubpath()
        p.drawPath(path)


def _deco_rain(p, w, h, t, theme):
    """细雨：斜向雨丝，缓缓下移。"""
    col = QColor(theme["palette"][0])
    col.setAlpha(70)
    p.setPen(QPen(col, 1.4))
    for i in range(40):
        x = _hash(i, 15) * (w + 80) - 40
        y = (_hash(i, 16) * h + t * (90 + (i % 4) * 30)) % (h + 60) - 30
        ln = 12 + (i % 4) * 6
        p.drawLine(QPointF(x, y), QPointF(x - ln * 0.32, y + ln))


_PAINTERS = {
    "confetti": _deco_confetti,
    "lantern": _deco_lantern,
    "snow": _deco_snow,
    "moon": _deco_moon,
    "stars": _deco_stars,
    "hearts": _deco_hearts,
    "petals": _deco_petals,
    "leaves": _deco_leaves,
    "rain": _deco_rain,
}
