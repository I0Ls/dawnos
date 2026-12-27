# -*- coding: utf-8 -*-
"""
抓取节日开屏手写动画所需的汉字笔画轮廓数据，生成 D:\\island\\hanzi_outline.py。

数据来源：hanzi-writer-data (https://github.com/chanind/hanzi-writer-data)，
源自 Make Me a Hanzi 项目，MIT 协议。坐标系 1024×1024，原点在左上。
每项的 JSON 结构为 {"strokes": [...], "medians": [...], "radStrokes": [...]}，
本脚本只取 strokes（每个元素是一笔的 SVG path 轮廓字符串），数组顺序即真实笔顺。

用法：
    python tools/fetch_outline.py

可重复运行，会覆盖生成 hanzi_outline.py。新增节日汉字时，把字加进 CHARS 即可。

输出格式（hanzi_outline.py）：
    # -*- coding: utf-8 -*-
    OUTLINES = {
        "七": ["M 101 340 Q ...", "M 364 750 Q ..."],
        ...
    }
    path 字符串原样保留，字按 Unicode 码点排序。
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# 需要抓取的汉字清单（按节日/主题整理，脚本会按码点排序后输出）
CHARS = [
    # 元旦 / 跨年
    "新", "年", "快", "乐", "跨",
    # 情人节 / 妇女节 / 母亲节 / 父亲节
    "情", "人", "妇", "女", "母", "亲", "父",
    # 植树节
    "植", "树",
    # 愚人节
    "愚",
    # 劳动节
    "劳", "动",
    # 儿童节
    "儿", "童",
    # 青年节
    "青",
    # 建党节 / 建军节
    "建", "党", "军",
    # 教师节
    "教", "师",
    # 生日
    "生", "日",
    # 国庆节
    "国", "庆", "节",
    # 平安夜 / 圣诞节
    "平", "安", "夜", "圣", "诞",
    # 春节 / 元宵节
    "春", "元", "宵",
    # 龙抬头
    "龙", "抬", "头",
    # 端午节
    "端", "午",
    # 七夕节
    "七", "夕",
    # 中秋节 / 重阳节
    "中", "秋", "重", "阳",
    # 腊八节 / 除夕
    "腊", "八", "除",
    # 感恩节
    "感", "恩",
    # 清明节
    "清", "明", "时",
    # 健康（通用祝福）
    "康",
]

CDN = "https://cdn.jsdelivr.net/npm/hanzi-writer-data@2/{}.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "hanzi_outline.py")

HEADER = '''# -*- coding: utf-8 -*-
"""
节日开屏手写动画用的汉字笔画轮廓数据 —— 自动生成，请勿手工编辑。

数据来源：hanzi-writer-data (https://github.com/chanind/hanzi-writer-data)，
源自 Make Me a Hanzi 项目，MIT 协议。坐标系 1024×1024，原点在左上。
每一项是一个字的笔画列表，内层每个元素是一笔的 SVG path 轮廓字符串，
数组顺序即真实书写笔顺。配合 hanzi_data.py 的 medians 使用：
沿中心线推进，用轮廓填充，即可得到「一笔一画写出来」的效果。

重新生成：见 tools/fetch_outline.py
"""

# 字 -> 每笔的 SVG path 轮廓
OUTLINES = {
'''


def fetch_strokes(ch, retries=3):
    """抓取单个字的 strokes（SVG path 轮廓），失败抛异常。"""
    url = CDN.format(urllib.parse.quote(ch))
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["strokes"]
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError("fetch %s failed: %s" % (ch, last))


def clean(strokes):
    """丢弃空笔/过短的噪声笔，path 字符串原样保留。"""
    out = []
    for s in strokes:
        if isinstance(s, str) and len(s) > 20:
            out.append(s)
    return out


def main():
    # 去重 + 按 Unicode 码点排序
    chars = sorted(set(CHARS))
    print("待抓取汉字：%d 个" % len(chars))

    data = {}
    missing = []
    for i, ch in enumerate(chars, 1):
        try:
            strokes = clean(fetch_strokes(ch))
        except Exception as exc:  # noqa: BLE001
            print("  [缺失] %s  %s" % (ch, exc))
            missing.append(ch)
            continue
        if not strokes:
            print("  [空数据] %s" % ch)
            missing.append(ch)
            continue
        data[ch] = strokes
        print("  [%2d/%d] %s  %d 笔" % (i, len(chars), ch, len(strokes)))

    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(HEADER)
        for ch in sorted(data):
            f.write("    %s: %s,\n" % (
                json.dumps(ch, ensure_ascii=False),
                json.dumps(data[ch], ensure_ascii=False),
            ))
        f.write("}\n")

    print("\n已写出 %s（%d 个字）" % (OUT, len(data)))
    if missing:
        print("缺失 %d 个：%s" % (len(missing), "".join(missing)))
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
