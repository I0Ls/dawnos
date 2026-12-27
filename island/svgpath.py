# -*- coding: utf-8 -*-
"""
SVG path 解析与展平 —— 纯计算，无 Qt 依赖。

hanzi_outline.py 里的笔画轮廓是 SVG path 字符串（M / L / Q / C / Z 等），
Qt 侧可以直接转成 QPainterPath 画曲线，Pillow 侧需要展平成多边形。
两边共用这里的解析结果，保证预览与最终渲染完全一致。

对外接口：
    parse(d)                     → 结构化命令列表
    flatten(cmds, steps)         → [[(x, y), ...], ...]（每个子路径一组多边形点）
    to_path_string(cmds)         → 规范化回 SVG path（调试用）
"""

import re

# 命令 → 参数个数
_ARGC = {
    "M": 2, "L": 2, "H": 1, "V": 1,
    "C": 6, "S": 4, "Q": 4, "T": 2,
    "Z": 0,
}

_TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|(-?\d*\.?\d+(?:[eE][-+]?\d+)?)")


class PathError(ValueError):
    pass


def parse(d):
    """解析 SVG path，返回 [(命令字母(大写), [参数...]), ...]。

    支持 M/L/H/V/C/S/Q/T/Z；A（椭圆弧）不支持，遇到会转成直线近似。
    相对命令（小写）会在这里统一转换成绝对坐标。
    """
    tokens = []
    for m in _TOKEN.finditer(d):
        cmd, num = m.group(1), m.group(2)
        tokens.append(cmd if cmd else float(num))

    cmds = []
    i = 0
    cur = (0.0, 0.0)          # 当前点
    start = (0.0, 0.0)        # 子路径起点
    prev_cmd = None
    prev_ctrl = None

    while i < len(tokens):
        tok = tokens[i]
        if isinstance(tok, str):
            cmd = tok
            i += 1
        else:
            # 隐式重复：M 后续坐标按 L 处理，其余沿用上一个命令
            if prev_cmd is None:
                raise PathError("path 以数字开头：%r" % d[:40])
            cmd = "L" if prev_cmd in ("M", "m") else prev_cmd

        up = cmd.upper()
        if up == "Z":
            cmds.append(("Z", []))
            cur = start
            prev_cmd, prev_ctrl = cmd, None
            continue
        if up not in _ARGC:
            raise PathError("不支持的 path 命令：%s" % cmd)

        n = _ARGC[up]
        args = []
        for _ in range(n):
            if i >= len(tokens) or isinstance(tokens[i], str):
                raise PathError("命令 %s 参数不足：%r" % (cmd, d[:60]))
            args.append(tokens[i])
            i += 1

        rel = cmd.islower()
        if up == "H":
            x = cur[0] + args[0] if rel else args[0]
            args = [x, cur[1]]
            cur = (x, cur[1])
        elif up == "V":
            y = cur[1] + args[0] if rel else args[0]
            args = [cur[0], y]
            cur = (args[0], y)
        elif up == "M":
            x, y = args
            if rel:
                x, y = cur[0] + x, cur[1] + y
            cur = start = (x, y)
            args = [x, y]
        elif up == "L":
            x, y = args
            if rel:
                x, y = cur[0] + x, cur[1] + y
            cur = (x, y)
            args = [x, y]
        elif up == "C":
            pts = list(args)
            if rel:
                for k in range(0, 6, 2):
                    pts[k] += cur[0]
                    pts[k + 1] += cur[1]
            prev_ctrl = (pts[2], pts[3])
            cur = (pts[4], pts[5])
            args = pts
        elif up == "S":
            # 平滑三次：第一控制点由上一命令的反射得到
            if prev_ctrl and prev_cmd and prev_cmd.upper() in ("C", "S"):
                cx = 2 * cur[0] - prev_ctrl[0]
                cy = 2 * cur[1] - prev_ctrl[1]
            else:
                cx, cy = cur
            pts = list(args)
            if rel:
                for k in range(0, 4, 2):
                    pts[k] += cur[0]
                    pts[k + 1] += cur[1]
            args = [cx, cy] + pts
            prev_ctrl = (pts[0], pts[1])
            cur = (pts[2], pts[3])
            up = "C"
        elif up == "Q":
            pts = list(args)
            if rel:
                for k in range(0, 4, 2):
                    pts[k] += cur[0]
                    pts[k + 1] += cur[1]
            prev_ctrl = (pts[0], pts[1])
            cur = (pts[2], pts[3])
            args = pts
        elif up == "T":
            if prev_ctrl and prev_cmd and prev_cmd.upper() in ("Q", "T"):
                cx = 2 * cur[0] - prev_ctrl[0]
                cy = 2 * cur[1] - prev_ctrl[1]
            else:
                cx, cy = cur
            x, y = args
            if rel:
                x, y = cur[0] + x, cur[1] + y
            args = [cx, cy, x, y]
            prev_ctrl = (cx, cy)
            cur = (x, y)
            up = "Q"
        else:                                   # A：不支持，直线近似
            x, y = args[-2], args[-1]
            if rel:
                x, y = cur[0] + x, cur[1] + y
            args = [x, y]
            up = "L"
            cur = (x, y)

        cmds.append((up, args))
        prev_cmd = cmd if up not in ("C", "S", "Q", "T") else up
        if up not in ("C", "Q"):
            prev_ctrl = None

    return cmds


# ---------------------------------------------------------------------------
# 展平
# ---------------------------------------------------------------------------
def _quad(p0, p1, p2, steps):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        out.append((mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
                    mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]))
    return out


def _cubic(p0, p1, p2, p3, steps):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        a, b, c, d = mt * mt * mt, 3 * mt * mt * t, 3 * mt * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def flatten(cmds, steps=10):
    """把命令列表展平成多边形：返回 [[(x, y), ...], ...]，每个子路径一组。"""
    polys = []
    cur_poly = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)

    for cmd, args in cmds:
        if cmd == "M":
            if len(cur_poly) >= 3:
                polys.append(cur_poly)
            cur = start = (args[0], args[1])
            cur_poly = [cur]
        elif cmd == "L":
            cur = (args[0], args[1])
            cur_poly.append(cur)
        elif cmd == "Q":
            ctrl, end = (args[0], args[1]), (args[2], args[3])
            cur_poly.extend(_quad(cur, ctrl, end, steps))
            cur = end
        elif cmd == "C":
            c1, c2, end = (args[0], args[1]), (args[2], args[3]), (args[4], args[5])
            cur_poly.extend(_cubic(cur, c1, c2, end, steps))
            cur = end
        elif cmd == "Z":
            if cur_poly:
                if cur_poly[0] != cur_poly[-1]:
                    cur_poly.append(cur_poly[0])
                if len(cur_poly) >= 3:
                    polys.append(cur_poly)
            cur_poly = []
            cur = start
    if len(cur_poly) >= 3:
        polys.append(cur_poly)
    return polys


def to_path_string(cmds):
    """规范化回 SVG path 字符串（调试/校验用）。"""
    parts = []
    for cmd, args in cmds:
        if cmd == "Z":
            parts.append("Z")
        else:
            parts.append(cmd + " " + " ".join(
                ("%g" % a) for a in args))
    return " ".join(parts)
