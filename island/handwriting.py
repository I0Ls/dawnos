# -*- coding: utf-8 -*-
"""
手写笔迹几何 —— 纯计算，无 Qt 依赖（可单独测试、也可用 Pillow 预览）。

把 hanzi_data 里的「笔画中心线」变成可绘制的形状：
    中心线点列 → Catmull-Rom 平滑 → 沿法线做变宽度偏移 → 闭合笔锋多边形

为什么是中心线而不是字形轮廓：字形轮廓只能整体填充，做不出「一笔一笔写」；
中心线天然带上笔顺和运笔方向，配合变宽度就能模拟提按顿挫。

字格：所有字共用同一个 900×900 的方框（HANZI_BOX），
这样每个字的大小与位置都保持字体本身的比例，不会因逐字贴合 bbox 而忽大忽小。
该框由全部 58 个字的中位字身框（808×796，中心 516,410）外扩得到。

对外接口：
    stroke_paths(ch)              某字的笔画（已平滑，字格坐标）
    brush_outline(points, width)  单笔的笔锋多边形
    cut_at(points, progress)      按弧长截取到指定进度
    layout(text, cell)            横排布局
    stroke_plan(text, seconds)    手写动画的时间表
"""

import math

import hanzi_data as _HD

# 字格：x0, y0, x1, y1（hanzi-writer 的 1024 坐标系）
HANZI_BOX = (66.0, -40.0, 966.0, 860.0)
HANZI_W = HANZI_BOX[2] - HANZI_BOX[0]
HANZI_H = HANZI_BOX[3] - HANZI_BOX[1]

# 「笔迹轨迹」宽度（字格坐标）：写字时用它沿中心线扫过，扫到哪里就露出哪一段轮廓。
# 必须宽于最粗的笔画，否则笔画边缘会露不出来；太宽又会让笔尖跑到笔画前面去。
TRAIL_WIDTH = 118.0
# 单笔弧长权重下限：很短的笔画（点、短横）也要占一点时间，否则一闪而过
MIN_STROKE_WEIGHT = 0.35
# 字与字之间的额外停顿（秒），以及笔画之间的停顿。
# 字间停顿给足一点，每个字才「落」得清楚，像真的一字一字写；
# 笔间只留极短的一顿（提笔换锋），太长会显得在卡顿。
CHAR_PAUSE = 0.22
STROKE_PAUSE = 0.012


# ---------------------------------------------------------------------------
# 曲线平滑
# ---------------------------------------------------------------------------
def smooth(points, per_seg=14):
    """Catmull-Rom 样条重采样：中心线点很稀疏（常常只有 3~6 个点），
    直接连折线会显得僵硬，插值后才有运笔的圆转感。"""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 2:
        return pts
    if len(pts) == 2:
        (x0, y0), (x1, y1) = pts
        return [(x0 + (x1 - x0) * i / per_seg, y0 + (y1 - y0) * i / per_seg)
                for i in range(per_seg + 1)]
    ext = [pts[0]] + pts + [pts[-1]]
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for j in range(per_seg):
            t = j / per_seg
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(pts[-1])
    return out


_SMOOTH_CACHE = {}


def stroke_paths(ch):
    """某字的全部笔画（平滑后），字格坐标系。缺数据返回 None。"""
    if ch in _SMOOTH_CACHE:
        return _SMOOTH_CACHE[ch]
    raw = _HD.STROKES.get(ch)
    if not raw:
        _SMOOTH_CACHE[ch] = None
        return None
    paths = [smooth(sk) for sk in raw if len(sk) >= 2]
    paths = [p for p in paths if len(p) >= 2]
    _SMOOTH_CACHE[ch] = paths or None
    return _SMOOTH_CACHE[ch]


# ---------------------------------------------------------------------------
# 手写计划：把「字形轮廓」和「中心线」配成对
# ---------------------------------------------------------------------------
_PLAN_CACHE = {}


def char_plan(ch):
    """返回该字的手写计划，缺数据返回 None。

    计划中每一笔包含：
        cmds    该笔字形轮廓的 SVG 命令（已解析、已转成绝对坐标）
        median  平滑后的中心线（决定运笔方向与揭开顺序）
        length  中心线弧长（用于按笔画长短分配时间）

    cmds 只解析不展平 —— Qt 侧会直接把它转成 QPainterPath 画曲线，
    展平反而会把曲线变成折线。需要多边形的地方（如无 Qt 场景）自己调
    svgpath.flatten()。
    """
    if ch in _PLAN_CACHE:
        return _PLAN_CACHE[ch]

    plan = None
    try:
        import hanzi_outline
        import svgpath
        outlines = hanzi_outline.OUTLINES.get(ch)
        medians = _HD.STROKES.get(ch)
        # 轮廓与中心线必须一一对应，否则宁可不画（避免错位）
        if outlines and medians and len(outlines) == len(medians):
            strokes = []
            for d, med in zip(outlines, medians):
                cmds = svgpath.parse(d)
                if not cmds:
                    continue
                median = smooth(med)
                strokes.append({
                    "cmds": cmds,
                    "median": median,
                    "length": total_length(median),
                })
            if strokes:
                plan = strokes
    except Exception:  # noqa: BLE001
        plan = None

    _PLAN_CACHE[ch] = plan
    return plan


# ---------------------------------------------------------------------------
# 弧长工具
# ---------------------------------------------------------------------------
def arc_lengths(points):
    """累积弧长数组，长度与 points 相同。"""
    acc = [0.0]
    for i in range(1, len(points)):
        acc.append(acc[-1] + math.hypot(points[i][0] - points[i - 1][0],
                                        points[i][1] - points[i - 1][1]))
    return acc


def total_length(points):
    acc = arc_lengths(points)
    return acc[-1] if acc else 0.0


def cut_at(points, progress):
    """按弧长把点列截到 progress（0~1），返回新点列。"""
    if progress >= 1.0:
        return points
    if progress <= 0.0:
        return []
    acc = arc_lengths(points)
    target = acc[-1] * progress
    out = [points[0]]
    for i in range(1, len(points)):
        if acc[i] <= target:
            out.append(points[i])
            continue
        seg = acc[i] - acc[i - 1]
        if seg <= 1e-9:
            break
        t = (target - acc[i - 1]) / seg
        out.append((points[i - 1][0] + (points[i][0] - points[i - 1][0]) * t,
                    points[i - 1][1] + (points[i][1] - points[i - 1][1]) * t))
        break
    return out if len(out) >= 2 else []


# ---------------------------------------------------------------------------
# 动画时间表
# ---------------------------------------------------------------------------
def stroke_plan(text, seconds):
    """把手写过程排成时间表。

    返回 (计划, 总时长)：
        计划 = [(字序号, 笔序号, 起笔时刻, 完成时刻), ...]
    各笔按中心线弧长分配时间（长笔画写得久），并保证每笔有最短可见时长。
    优先用字形轮廓的中心线（与最终渲染同一套数据），缺轮廓时退回中心线数据。
    """
    entries = []
    for ci, ch in enumerate(text):
        plan = char_plan(ch)
        if plan:
            for si, st in enumerate(plan):
                entries.append((ci, si, st["length"]))
            continue
        paths = stroke_paths(ch)              # 降级：只有中心线
        if not paths:
            continue
        for si, pts in enumerate(paths):
            entries.append((ci, si, total_length(pts)))

    if not entries:
        return [], seconds

    weights = [max(MIN_STROKE_WEIGHT * 60.0, ln) for _, _, ln in entries]
    pauses = STROKE_PAUSE * len(entries) + CHAR_PAUSE * max(0, len(text) - 1)
    budget = max(0.5, seconds - pauses)
    scale = budget / sum(weights)

    plan = []
    t = 0.0
    prev_char = entries[0][0]
    for (ci, si, _ln), w in zip(entries, weights):
        if ci != prev_char:
            t += CHAR_PAUSE
            prev_char = ci
        else:
            t += STROKE_PAUSE
        dur = w * scale
        plan.append((ci, si, t, t + dur))
        t += dur
    return plan, t


def plan_progress(plan, now):
    """给定时刻，返回 (已完成笔集合, 正在写的笔, 当前笔进度)。"""
    done = set()
    current = None
    cur_p = 1.0
    for ci, si, t0, t1 in plan:
        if now >= t1:
            done.add((ci, si))
        elif now >= t0:
            current = (ci, si, t0, t1)
            span = t1 - t0
            cur_p = (now - t0) / span if span > 1e-6 else 1.0
            break
        else:
            break
    if current is None:
        return done, None, 1.0
    return done, (current[0], current[1]), cur_p
