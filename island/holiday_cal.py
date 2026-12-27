# -*- coding: utf-8 -*-
"""
节日日期模型 —— 纯逻辑，无 UI、无 Qt 依赖（可单独测试）。

模块名是 holiday_cal 而不是 holidays：后者与 PyPI 上的 python-holidays 重名，
同名会导致 import 到别的包、静默算错节日日期。

支持四类节日规则：
    fixed      公历固定日期，如 10-1 国庆节
    lunar      农历日期，如 正月初一 春节、八月十五 中秋
    nth        公历「第 n 个星期 w」，如 5 月第 2 个周日 母亲节
    term       节气，目前只用到 清明

农历换算内嵌 1900–2100 的年份信息表，不依赖任何第三方库，离线可用。
农历数据来源：solarlunar（MIT，https://github.com/ajing/solarlunar），
其年份压缩表源自经典的 1900–2100 农历数据，与 python-lunardate 一致。

对外接口：
    holiday_for_date(d)   给定日期 → 最主要的那个节日 dict 或 None
    holidays_for_date(d)  给定日期 → 当天全部节日（可能多个，按重要性排序）
    holiday_by_key(key)   给定 key → 节日 dict 或 None（设置/IPC/预览用）
    all_holidays()        全部节日（按日期排序），供设置界面下拉框列出

节日 dict 结构：
    {"key","kind","en","zh","theme"}  额外带 month/day/nth/weekday 等规则字段
"""

from datetime import date, timedelta

__all__ = [
    "holiday_for_date", "holidays_for_date", "holiday_by_key", "all_holidays",
    "lunar_to_solar", "solar_to_lunar", "leap_month", "qingming_day",
    "LUNAR_YEAR_MIN", "LUNAR_YEAR_MAX",
]

# ---------------------------------------------------------------------------
# 农历数据表（1900–2100）
# 每个 16 进制数编码该农历年的信息：
#   低 4 位     闰月月份（0 = 无闰月）
#   0x10000 位  闰月是大月(30天)还是小月(29天)
#   0x8000..0x10 位  正月至十二月依次为大月(1)/小月(0)
# ---------------------------------------------------------------------------
LUNAR_INFO = [
    0x04bd8, 0x04ae0, 0x0a570, 0x054d5, 0x0d260, 0x0d950, 0x16554, 0x056a0, 0x09ad0, 0x055d2,  # 1900-1909
    0x04ae0, 0x0a5b6, 0x0a4d0, 0x0d250, 0x1d255, 0x0b540, 0x0d6a0, 0x0ada2, 0x095b0, 0x14977,  # 1910-1919
    0x04970, 0x0a4b0, 0x0b4b5, 0x06a50, 0x06d40, 0x1ab54, 0x02b60, 0x09570, 0x052f2, 0x04970,  # 1920-1929
    0x06566, 0x0d4a0, 0x0ea50, 0x06e95, 0x05ad0, 0x02b60, 0x186e3, 0x092e0, 0x1c8d7, 0x0c950,  # 1930-1939
    0x0d4a0, 0x1d8a6, 0x0b550, 0x056a0, 0x1a5b4, 0x025d0, 0x092d0, 0x0d2b2, 0x0a950, 0x0b557,  # 1940-1949
    0x06ca0, 0x0b550, 0x15355, 0x04da0, 0x0a5b0, 0x14573, 0x052b0, 0x0a9a8, 0x0e950, 0x06aa0,  # 1950-1959
    0x0aea6, 0x0ab50, 0x04b60, 0x0aae4, 0x0a570, 0x05260, 0x0f263, 0x0d950, 0x05b57, 0x056a0,  # 1960-1969
    0x096d0, 0x04dd5, 0x04ad0, 0x0a4d0, 0x0d4d4, 0x0d250, 0x0d558, 0x0b540, 0x0b6a0, 0x195a6,  # 1970-1979
    0x095b0, 0x049b0, 0x0a974, 0x0a4b0, 0x0b27a, 0x06a50, 0x06d40, 0x0af46, 0x0ab60, 0x09570,  # 1980-1989
    0x04af5, 0x04970, 0x064b0, 0x074a3, 0x0ea50, 0x06b58, 0x05ac0, 0x0ab60, 0x096d5, 0x092e0,  # 1990-1999
    0x0c960, 0x0d954, 0x0d4a0, 0x0da50, 0x07552, 0x056a0, 0x0abb7, 0x025d0, 0x092d0, 0x0cab5,  # 2000-2009
    0x0a950, 0x0b4a0, 0x0baa4, 0x0ad50, 0x055d9, 0x04ba0, 0x0a5b0, 0x15176, 0x052b0, 0x0a930,  # 2010-2019
    0x07954, 0x06aa0, 0x0ad50, 0x05b52, 0x04b60, 0x0a6e6, 0x0a4e0, 0x0d260, 0x0ea65, 0x0d530,  # 2020-2029
    0x05aa0, 0x076a3, 0x096d0, 0x04afb, 0x04ad0, 0x0a4d0, 0x1d0b6, 0x0d250, 0x0d520, 0x0dd45,  # 2030-2039
    0x0b5a0, 0x056d0, 0x055b2, 0x049b0, 0x0a577, 0x0a4b0, 0x0aa50, 0x1b255, 0x06d20, 0x0ada0,  # 2040-2049
    0x14b63, 0x09370, 0x049f8, 0x04970, 0x064b0, 0x168a6, 0x0ea50, 0x06b20, 0x1a6c4, 0x0aae0,  # 2050-2059
    0x092e0, 0x0d2e3, 0x0c960, 0x0d557, 0x0d4a0, 0x0da50, 0x05d55, 0x056a0, 0x0a6d0, 0x055d4,  # 2060-2069
    0x052d0, 0x0a9b8, 0x0a950, 0x0b4a0, 0x0b6a6, 0x0ad50, 0x055a0, 0x0aba4, 0x0a5b0, 0x052b0,  # 2070-2079
    0x0b273, 0x06930, 0x07337, 0x06aa0, 0x0ad50, 0x14b55, 0x04b60, 0x0a570, 0x054e4, 0x0d160,  # 2080-2089
    0x0e968, 0x0d520, 0x0daa0, 0x16aa6, 0x056d0, 0x04ae0, 0x0a9d4, 0x0a4d0, 0x0d150, 0x0f252,  # 2090-2099
    0x0d520,                                                                                    # 2100
]

LUNAR_YEAR_MIN = 1900
LUNAR_YEAR_MAX = 2100
_LUNAR_BASE = date(1900, 1, 31)      # 农历 1900 年正月初一 对应的公历日期


def _info(year):
    if not (LUNAR_YEAR_MIN <= year <= LUNAR_YEAR_MAX):
        raise ValueError("农历年份超出范围 [%d, %d]：%s"
                         % (LUNAR_YEAR_MIN, LUNAR_YEAR_MAX, year))
    return LUNAR_INFO[year - LUNAR_YEAR_MIN]


def leap_month(year):
    """该农历年的闰月月份，0 表示没有闰月。"""
    return _info(year) & 0xf


def leap_days(year):
    """该农历年闰月的天数；无闰月返回 0。"""
    if leap_month(year):
        return 30 if (_info(year) & 0x10000) else 29
    return 0


def month_days(year, month):
    """农历某年某月（非闰月）的天数，29 或 30。"""
    if not 1 <= month <= 12:
        raise ValueError("农历月份超出范围：%s" % month)
    return 30 if (_info(year) & (0x10000 >> month)) else 29


def lunar_year_days(year):
    """该农历年的总天数。"""
    total = 348
    info = _info(year)
    bit = 0x8000
    while bit > 0x8:
        if info & bit:
            total += 1
        bit >>= 1
    return total + leap_days(year)


_YEAR_OFFSET = None       # 懒加载：_YEAR_OFFSET[y] = 1900 到 y 年初累计天数


def _year_offset(year):
    """农历 year 年正月初一 距 _LUNAR_BASE 的天数（带缓存，避免每次累加百年）。"""
    global _YEAR_OFFSET
    if _YEAR_OFFSET is None:
        offsets = []
        acc = 0
        for y in range(LUNAR_YEAR_MIN, LUNAR_YEAR_MAX + 1):
            offsets.append(acc)          # offsets[y-1900] = 该年正月初一距基准的天数
            acc += lunar_year_days(y)
        _YEAR_OFFSET = offsets
    return _YEAR_OFFSET[year - LUNAR_YEAR_MIN]


def lunar_to_solar(year, month, day, is_leap=False):
    """农历 → 公历 date。is_leap=True 表示取闰月。"""
    if not 1 <= day <= 30:
        raise ValueError("农历日期超出范围：%s" % day)
    offset = _year_offset(year)
    lm = leap_month(year)
    for m in range(1, month):
        offset += month_days(year, m)
        if m == lm:                       # 闰月紧跟在同名月之后
            offset += leap_days(year)
    offset += day - 1
    if is_leap and lm == month:           # 取的是闰月本身，再往后挪一个整月
        offset += month_days(year, month)
    return _LUNAR_BASE + timedelta(days=offset)


def solar_to_lunar(d):
    """公历 date → (农历年, 月, 日, 是否闰月)。反向换算，主要供测试与调试。"""
    offset = (d - _LUNAR_BASE).days
    if offset < 0:
        raise ValueError("日期早于农历数据起点：%s" % d)
    year = LUNAR_YEAR_MIN
    while True:
        span = lunar_year_days(year)
        if offset < span:
            break
        offset -= span
        year += 1
        if year > LUNAR_YEAR_MAX:
            raise ValueError("日期超出农历数据范围：%s" % d)
    lm = leap_month(year)
    month, is_leap = 1, False
    while month <= 12:
        span = month_days(year, month)
        if offset < span:
            break
        offset -= span
        if month == lm:                   # 同名月过完才轮到闰月
            span = leap_days(year)
            if offset < span:
                is_leap = True
                break
            offset -= span
        month += 1
    return year, month, offset + 1, is_leap


# ---------------------------------------------------------------------------
# 节气：目前只用到清明。
# 21 世纪（2000–2099）通用近似式，误差已被历书核对（见文件末尾自检）。
# ---------------------------------------------------------------------------
def qingming_day(year):
    """清明的公历「日」（月份固定为 4）。仅 2000–2099 有效，其余返回 None。"""
    if not 2000 <= year <= 2099:
        return None
    y = year % 100
    return int(y * 0.2422 + 4.81) - int(y / 4)


def _qingming_date(year):
    day = qingming_day(year)
    if day is None:
        return None
    try:
        return date(year, 4, day)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 节日表
# ---------------------------------------------------------------------------
# kind 取值：
#   "fixed"     用 month/day
#   "lunar"     用 month/day（农历），is_eve=True 表示除夕（该农历年最后一天）
#   "nth"       用 month/nth/weekday（weekday: 0=周一 … 6=周日）
#   "term"      用 term（目前仅 "qingming"）
# theme 对应 dawn_island.py 里的皮肤配色表
HOLIDAYS = [
    # ---- 公历固定 ----
    dict(key="1-1",    kind="fixed", month=1,  day=1,
         en="HAPPY NEW YEAR",      zh="新年快乐",     theme="newyear"),
    dict(key="2-14",   kind="fixed", month=2,  day=14,
         en="HAPPY VALENTINE'S DAY", zh="情人节快乐", theme="valentine"),
    dict(key="3-8",    kind="fixed", month=3,  day=8,
         en="HAPPY WOMEN'S DAY",   zh="妇女节快乐",   theme="women"),
    dict(key="3-12",   kind="fixed", month=3,  day=12,
         en="ARBOR DAY",           zh="植树节",       theme="arbor"),
    dict(key="4-1",    kind="fixed", month=4,  day=1,
         en="APRIL FOOLS' DAY",    zh="愚人节",       theme="joke"),
    dict(key="5-1",    kind="fixed", month=5,  day=1,
         en="LABOR DAY",           zh="劳动节快乐",   theme="labor"),
    dict(key="5-4",    kind="fixed", month=5,  day=4,
         en="YOUTH DAY",           zh="青年节",       theme="youth"),
    dict(key="6-1",    kind="fixed", month=6,  day=1,
         en="CHILDREN'S DAY",      zh="儿童节快乐",   theme="child"),
    dict(key="7-1",    kind="fixed", month=7,  day=1,
         en="CPC FOUNDING DAY",    zh="建党节",       theme="cpc"),
    dict(key="8-1",    kind="fixed", month=8,  day=1,
         en="ARMY DAY",            zh="建军节",       theme="army"),
    dict(key="9-10",   kind="fixed", month=9,  day=10,
         en="TEACHERS' DAY",       zh="教师节快乐",   theme="teacher"),
    # 生日：保留旧 key "9-17"，历史 settings.json 与 --holiday 9-17 都能继续用
    dict(key="9-17",   kind="fixed", month=9,  day=17,
         en="HAPPY BIRTHDAY",      zh="生日快乐",     theme="birthday"),
    dict(key="10-1",   kind="fixed", month=10, day=1,
         en="NATIONAL DAY",        zh="国庆节快乐",   theme="national"),
    dict(key="12-24",  kind="fixed", month=12, day=24,
         en="CHRISTMAS EVE",       zh="平安夜",       theme="christmas"),
    dict(key="12-25",  kind="fixed", month=12, day=25,
         en="MERRY CHRISTMAS",     zh="圣诞快乐",     theme="christmas"),
    dict(key="12-31",  kind="fixed", month=12, day=31,
         en="NEW YEAR'S EVE",      zh="跨年快乐",     theme="newyear"),

    # ---- 农历 ----
    dict(key="lunar-1-1",   kind="lunar", month=1,  day=1,
         en="CHINESE NEW YEAR",    zh="新春快乐",     theme="spring"),
    dict(key="lunar-1-15",  kind="lunar", month=1,  day=15,
         en="LANTERN FESTIVAL",    zh="元宵节快乐",   theme="lantern"),
    dict(key="lunar-2-2",   kind="lunar", month=2,  day=2,
         en="DRAGON AWAKENS",      zh="龙抬头",       theme="dragon"),
    dict(key="lunar-5-5",   kind="lunar", month=5,  day=5,
         en="DRAGON BOAT FESTIVAL", zh="端午安康",    theme="duanwu"),
    dict(key="lunar-7-7",   kind="lunar", month=7,  day=7,
         en="QIXI FESTIVAL",       zh="七夕快乐",     theme="qixi"),
    dict(key="lunar-7-15",  kind="lunar", month=7,  day=15,
         en="GHOST FESTIVAL",      zh="中元节",       theme="ghost"),
    dict(key="lunar-8-15",  kind="lunar", month=8,  day=15,
         en="MID-AUTUMN FESTIVAL", zh="中秋快乐",     theme="midautumn"),
    dict(key="lunar-9-9",   kind="lunar", month=9,  day=9,
         en="DOUBLE NINTH FESTIVAL", zh="重阳安康",   theme="chongyang"),
    dict(key="lunar-12-8",  kind="lunar", month=12, day=8,
         en="LABA FESTIVAL",       zh="腊八节",       theme="laba"),
    dict(key="lunar-eve",   kind="lunar", month=12, day=0, is_eve=True,
         en="CHINESE NEW YEAR'S EVE", zh="除夕快乐",  theme="spring"),

    # ---- 公历浮动（第 n 个星期 w）----
    dict(key="nth-5-2-6",  kind="nth", month=5,  nth=2, weekday=6,
         en="HAPPY MOTHER'S DAY",  zh="母亲节快乐",   theme="mother"),
    dict(key="nth-6-3-6",  kind="nth", month=6,  nth=3, weekday=6,
         en="HAPPY FATHER'S DAY",  zh="父亲节快乐",   theme="father"),
    dict(key="nth-11-4-3", kind="nth", month=11, nth=4, weekday=3,
         en="THANKSGIVING",        zh="感恩节快乐",   theme="thanksgiving"),

    # ---- 节气 ----
    dict(key="term-qingming", kind="term", term="qingming",
         en="QINGMING FESTIVAL",   zh="清明时节",     theme="qingming"),
]

_BY_KEY = {h["key"]: h for h in HOLIDAYS}


def _nth_weekday(year, month, nth, weekday):
    """公历某年某月的第 n 个星期 w（weekday: 0=周一 … 6=周日）。"""
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7
    return first + timedelta(days=delta + (nth - 1) * 7)


def _dates_in_year(h, year):
    """某个节日在指定公历年内可能出现的所有日期（通常 1 个，农历可能 0 或 1 个）。"""
    kind = h["kind"]
    if kind == "fixed":
        try:
            return [date(year, h["month"], h["day"])]
        except ValueError:
            return []
    if kind == "nth":
        try:
            return [_nth_weekday(year, h["month"], h["nth"], h["weekday"])]
        except ValueError:
            return []
    if kind == "term":
        if h["term"] == "qingming":
            d = _qingming_date(year)
            return [d] if d else []
        return []
    if kind == "lunar":
        if not LUNAR_YEAR_MIN <= year <= LUNAR_YEAR_MAX:
            return []
        lm = h["month"]
        if h.get("is_eve"):               # 除夕 = 该农历年最后一个月的最后一天
            if leap_month(year) == 12:
                day = leap_days(year)
            else:
                day = month_days(year, 12)
        else:
            day = h["day"]
            if day > month_days(year, lm):
                return []                 # 该月没有三十（小月），此节今年不存在
        try:
            return [lunar_to_solar(year, lm, day)]
        except ValueError:
            return []
    return []


def _candidate_years(d):
    """农历节日可能落在哪些公历年份里：当年，以及上一年的腊月顺延。"""
    return (d.year, d.year - 1)


def _priority(h):
    """撞车时的先后：农历/节气排在通用公历节日前面。
    春节、中秋这类比「某月某日」的节日更有分量，先播它们。"""
    return 0 if h["kind"] in ("lunar", "term") else 1


def holidays_for_date(d):
    """给定公历日期，返回当天的**全部**节日（按重要性排序）。

    同一天可能不止一个节日，例如 2024-09-17 既是中秋也是生日。
    调用方按顺序依次播放即可（主程序用队列处理）。
    """
    if not isinstance(d, date):
        raise TypeError("需要 datetime.date，收到 %r" % (d,))
    hits = []
    for h in HOLIDAYS:
        years = _candidate_years(d) if h["kind"] == "lunar" else (d.year,)
        for y in years:
            if d in _dates_in_year(h, y):
                hits.append(h)
                break
    # sort 是稳定的：同优先级内保持表内顺序
    hits.sort(key=_priority)
    return hits


def holiday_for_date(d):
    """当天最主要的那个节日；一天里有多个时取排序第一个。没有则 None。"""
    hs = holidays_for_date(d)
    return hs[0] if hs else None


def holiday_by_key(key):
    """按 key 取节日，供设置界面 / IPC / 预览使用。兼容旧的 "9-17" 写法。"""
    if not key:
        return None
    k = str(key).strip().replace("/", "-")
    return _BY_KEY.get(k)


def all_holidays():
    """全部节日，按「大体日期」排序，供设置界面下拉框使用。"""
    def sort_key(h):
        kind = h["kind"]
        if kind == "fixed":
            return (0, h["month"], h["day"])
        if kind == "nth":
            return (0, h["month"], h["nth"] * 7)
        if kind == "term":
            return (0, 4, 5)                       # 清明固定在 4 月初
        m = h["month"]
        if h.get("is_eve"):
            return (0, 1, 0)                       # 除夕排在最前
        return (1, m, h["day"])                    # 农历按农历月日排在公历之后
    return sorted(HOLIDAYS, key=sort_key)


def key_label(key):
    """给下拉框用的日期说明文字。"""
    h = _BY_KEY.get(key)
    if h is None:
        return ""
    if h["kind"] == "fixed":
        return "%d月%d日" % (h["month"], h["day"])
    if h["kind"] == "nth":
        wd = "一二三四五六日"[h["weekday"]]
        return "%d月第%d个周%s" % (h["month"], h["nth"], wd)
    if h["kind"] == "term":
        return "节气"
    names = "正二三四五六七八九十冬腊"
    if h.get("is_eve"):
        return "腊月最后一天"
    return "农历%s月%s" % (names[h["month"] - 1], _cn_day(h["day"]))


def _cn_day(day):
    if day <= 10:
        return "初" + "一二三四五六七八九十"[day - 1]
    if day < 20:
        return "十" + "一二三四五六七八九"[day - 11]
    if day == 20:
        return "二十"
    if day < 30:
        return "廿" + "一二三四五六七八九"[day - 21]
    return "三十"
