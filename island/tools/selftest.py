# -*- coding: utf-8 -*-
"""
节日动画自检 —— 纯逻辑，不需要 Qt，随时可跑。

    python tools/selftest.py

检查三件事：
  1. 农历换算是否正确（拿已知历书日期对账：春节 / 中秋 / 端午 / 除夕 / 闰月 / 清明）
  2. 节日表是否自洽（每个节日都能定位到日期、主题存在、标语的每个字都有笔画数据）
  3. 笔画数据是否完整（中心线与字形轮廓一一对应、数目一致）

加节日、改标语之后跑一下，能挡掉绝大多数低级错误。
农历表一旦错了只会在某一天静默出错，靠肉眼很难发现，所以这几项对账值得留着。
"""

import os
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import holiday_cal as HC          # noqa: E402
import handwriting as HW          # noqa: E402

OK = 0
FAIL = 0


def check(label, got, want):
    global OK, FAIL
    if got == want:
        OK += 1
    else:
        FAIL += 1
        print("  x %-30s 期望 %s，实得 %s" % (label, want, got))


def section(title):
    print("\n=== %s ===" % title)


# ---------------------------------------------------------------------------
# 1. 农历换算（公历日期取自历书）
# ---------------------------------------------------------------------------
def test_lunar():
    section("春节（农历正月初一）")
    for y, want in {2020: "2020-01-25", 2021: "2021-02-12", 2022: "2022-02-01",
                    2023: "2023-01-22", 2024: "2024-02-10", 2025: "2025-01-29",
                    2026: "2026-02-17", 2027: "2027-02-06", 2028: "2028-01-26",
                    2029: "2029-02-13", 2030: "2030-02-03"}.items():
        check("春节 %d" % y, str(HC.lunar_to_solar(y, 1, 1)), want)

    section("中秋 / 端午")
    for y, want in {2024: "2024-09-17", 2025: "2025-10-06",
                    2026: "2026-09-25"}.items():
        check("中秋 %d" % y, str(HC.lunar_to_solar(y, 8, 15)), want)
    for y, want in {2024: "2024-06-10", 2025: "2025-05-31",
                    2026: "2026-06-19"}.items():
        check("端午 %d" % y, str(HC.lunar_to_solar(y, 5, 5)), want)

    section("闰月")
    for y, want in {2020: 4, 2022: 0, 2023: 2, 2025: 6, 2026: 0}.items():
        check("闰月 %d" % y, HC.leap_month(y), want)
    d = HC.lunar_to_solar(2025, 6, 10, is_leap=True)
    check("2025 闰六月初十", str(d), "2025-08-03")
    check("反查是闰月", HC.solar_to_lunar(d)[3], True)

    section("除夕（腊月最后一天）")
    for y, want in {2025: "2025-01-28", 2026: "2026-02-16",
                    2027: "2027-02-05"}.items():
        lm = HC.leap_month(y - 1)
        day = HC.leap_days(y - 1) if lm == 12 else HC.month_days(y - 1, 12)
        check("除夕(迎%d年)" % y, str(HC.lunar_to_solar(y - 1, 12, day)), want)

    section("清明（节气）")
    for y, want in {2020: "2020-04-04", 2021: "2021-04-04", 2022: "2022-04-05",
                    2023: "2023-04-05", 2024: "2024-04-04", 2025: "2025-04-04",
                    2026: "2026-04-05", 2027: "2027-04-05"}.items():
        check("清明 %d" % y, "%d-04-%02d" % (y, HC.qingming_day(y)), want)

    section("浮动节日（顺带校验星期几）")
    for y, want in {2024: "2024-05-12", 2025: "2025-05-11",
                    2026: "2026-05-10"}.items():
        d = HC._nth_weekday(y, 5, 2, 6)
        check("母亲节 %d" % y, str(d), want)
        check("  是周日", d.weekday(), 6)
    for y, want in {2024: "2024-06-16", 2025: "2025-06-15",
                    2026: "2026-06-21"}.items():
        check("父亲节 %d" % y, str(HC._nth_weekday(y, 6, 3, 6)), want)
    for y, want in {2024: "2024-11-28", 2025: "2025-11-27",
                    2026: "2026-11-26"}.items():
        d = HC._nth_weekday(y, 11, 4, 3)
        check("感恩节 %d" % y, str(d), want)
        check("  是周四", d.weekday(), 3)

    section("农历 ↔ 公历 往返一致（2024-2030 全部月份）")
    bad = []
    for y in range(2024, 2031):
        for m in range(1, 13):
            for day in (1, 15, 28):
                if day > HC.month_days(y, m):
                    continue
                back = HC.solar_to_lunar(HC.lunar_to_solar(y, m, day))
                if back[:3] != (y, m, day) or back[3]:
                    bad.append((y, m, day, back))
    check("往返不一致条目数", len(bad), 0)
    for b in bad[:5]:
        print("     ", b)


# ---------------------------------------------------------------------------
# 2. 节日表自洽
# ---------------------------------------------------------------------------
def test_holidays():
    section("节日表")
    hs = HC.all_holidays()
    check("节日总数", len(hs), len(HC.HOLIDAYS))
    check("key 无重复", len({h["key"] for h in hs}), len(hs))
    check("旧 key 兼容 (9-17)", HC.holiday_by_key("9-17")["zh"], "生日快乐")
    check("斜杠写法兼容 (9/17)", HC.holiday_by_key("9/17")["zh"], "生日快乐")
    check("空 key", HC.holiday_by_key(""), None)

    try:
        import holiday_themes
        missing = [h["theme"] for h in hs
                   if h["theme"] not in holiday_themes.THEMES]
    except Exception as e:                      # noqa: BLE001 —— 没装 Qt 也要能跑
        print("  (跳过主题检查：%s)" % e)
        missing = []
    check("缺主题的节日", missing or "无", "无")

    # 全量扫描 2024-2030：每个节日都应至少触发一次，且不能崩
    found, crashes = {}, []
    d, end = date(2024, 1, 1), date(2030, 12, 31)
    while d <= end:
        try:
            h = HC.holiday_for_date(d)
        except Exception as e:                  # noqa: BLE001
            crashes.append((d, repr(e)))
            h = None
        if h:
            found.setdefault(h["key"], []).append(str(d))
        d += timedelta(days=1)
    check("扫描异常数", len(crashes), 0)
    for c in crashes[:5]:
        print("     ", c)

    # 注意：生日(9-17) 与中秋会撞在同一天（2024-09-17 既是中秋也是生日），
    # holiday_for_date 只取最主要的一个（农历优先），holidays_for_date 返回全部，
    # 主程序用队列把撞车的节日依次播完。
    never = [h["key"] for h in hs if not found.get(h["key"])]
    check("从未触发的节日", never, [])
    check("2024-09-17 主节日是中秋",
          HC.holiday_for_date(date(2024, 9, 17))["key"], "lunar-8-15")
    check("2025-09-17 是生日",
          HC.holiday_for_date(date(2025, 9, 17))["key"], "9-17")

    section("同一天多个节日（排队播放的依据）")
    both = HC.holidays_for_date(date(2024, 9, 17))
    check("2024-09-17 节日个数", len(both), 2)
    check("  顺序：先中秋", both[0]["key"] if both else None, "lunar-8-15")
    check("  顺序：后生日", both[1]["key"] if len(both) > 1 else None, "9-17")
    check("2025-09-17 只有生日",
          [h["key"] for h in HC.holidays_for_date(date(2025, 9, 17))], ["9-17"])
    check("无节日日期返回空表",
          HC.holidays_for_date(date(2026, 3, 15)), [])
    # 全量扫描：逐日把当天的节日列表打出来，确认没有日期出现 3 个以上
    maxn, worst = 0, None
    d = date(2024, 1, 1)
    while d <= date(2030, 12, 31):
        n = len(HC.holidays_for_date(d))
        if n > maxn:
            maxn, worst = n, d
        d += timedelta(days=1)
    check("单日最多节日数（2024-2030）", maxn, 2)
    print("     最多的一天：%s（%s）" % (worst, "、".join(
        h["zh"] for h in HC.holidays_for_date(worst))))


# ---------------------------------------------------------------------------
# 3. 笔画数据
# ---------------------------------------------------------------------------
def test_strokes():
    section("笔画数据")
    try:
        import hanzi_data as HD
        import hanzi_outline as HO
        import svgpath
    except Exception as e:                      # noqa: BLE001
        print("  (跳过：%s)" % e)
        return

    check("中心线字数 == 轮廓字数", len(HD.STROKES), len(HO.OUTLINES))
    bad = []
    for ch in sorted(HD.STROKES):
        med = HD.STROKES[ch]
        out = HO.OUTLINES.get(ch)
        if out is None:
            bad.append((ch, "缺轮廓"))
            continue
        if len(med) != len(out):
            bad.append((ch, "笔画数不一致 %d/%d" % (len(med), len(out))))
            continue
        for i, d in enumerate(out):
            try:
                if not svgpath.flatten(svgpath.parse(d)):
                    bad.append((ch, "第%d笔轮廓为空" % i))
            except Exception as e:              # noqa: BLE001
                bad.append((ch, "第%d笔解析失败 %r" % (i, e)))
    check("笔画数据问题", bad[:6] or "无", "无")

    section("标语用字覆盖率")
    miss = []
    for h in HC.HOLIDAYS:
        for ch in h["zh"]:
            if not HW.char_plan(ch):
                miss.append((h["key"], ch))
    check("缺笔画数据的标语字", miss or "无", "无")
    check("可手写汉字数", len(HD.STROKES), 58)


if __name__ == "__main__":
    print("节日动画自检  (Python %s)" % sys.version.split()[0])
    test_lunar()
    test_holidays()
    test_strokes()
    print("\n" + "=" * 48)
    print("通过 %d 项，失败 %d 项" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)
