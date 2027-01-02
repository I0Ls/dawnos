# -*- coding: utf-8 -*-
"""
Dawn Island beta · 破晓岛 —— Windows 极简“灵动岛”（终末地 HUD 风 + Windows 消息镜像）

形态（按需求整理）：
  1. 顶部居中细长胶囊（终末地工业 HUD 皮肤：分段 CPU/MEM/NET、等宽数字、LED、细分隔线），
     任务栏可见、可固定、可拖动；
  2. Windows 消息提示：检测到其它应用发来的系统通知（toast）时，胶囊下方滑出一条
     灵动岛式消息横幅（来源 + 标题 + 正文），排队显示、点击可关、可开关镜像；
  3. 其它信息在系统托盘二级菜单：CPU/内存/网络/电池/时间/IP/开机时长 + 显隐、开场、
     发送测试消息、镜像开关、开机自启、退出；
  4. 开场动画：Dawn Island + 破晓岛 淡入淡出。

Windows 消息镜像说明（详见 win_toast_listen.py）：
  - 走官方 UserNotificationListener 轮询增量（读旧 + 对比新 ID），每 ~1 秒；
  - 只对“真正发 Windows 通知”的应用有效（Telegram/邮件/UWP 等）。
    WeChat 电脑版用自绘弹窗、不走系统通知中心，抓不到 —— 系统限制，无法绕过；
  - 首次运行会以“当前已有通知”为基线，只报之后新到的，不会把旧通知刷一遍。

运行：
    python dawn_island.py
依赖（除 PyQt6 / psutil）：
    pip install winrt-Windows.UI.Notifications winrt-Windows.UI.Notifications.Management \
                winrt-Windows.ApplicationModel winrt-Windows.Foundation

调试参数：
    --no-intro   跳过开场动画
    --smoke      约 2.5s 后自动退出（打包后自测）
"""

import os
import sys
import time
import json
import math
import socket
import random
import re
import platform
import urllib.request
import ctypes
import ctypes.wintypes

# 尽量早地记起点（含 PyQt6 导入耗时），--startup-bench 用它统计“到胶囊出现”的耗时
T0 = time.monotonic()
from datetime import datetime
from collections import deque

from PyQt6.QtCore import (
    Qt, QThread, QTimer, pyqtSignal, QPropertyAnimation, QEasingCurve,
    QVariantAnimation, QRectF, QRect, QPointF,
    QT_VERSION_STR, PYQT_VERSION_STR,
)
from PyQt6.QtGui import (
    QAction, QIcon, QPixmap, QPainter, QColor, QFont, QLinearGradient,
    QFontMetrics, QPen, QPainterPath, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QFrame, QHBoxLayout, QVBoxLayout,
    QMenu, QSystemTrayIcon, QPushButton, QGroupBox, QCheckBox, QScrollArea,
    QComboBox, QColorDialog,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

try:
    import psutil
except Exception:  # noqa: BLE001
    psutil = None

try:
    import winreg
except Exception:  # noqa: BLE001
    winreg = None

# ---- 重依赖懒加载：winrt / pycaw 这类导入很慢，放到后台线程里按需加载，
#      让胶囊先出来、功能随后就绪（开机自启时的观感差别很明显）
import importlib

_LAZY = {}


def _load(name):
    """按需导入并缓存；失败缓存成 None（不抛）"""
    if name in _LAZY:
        return _LAZY[name]
    try:
        mod = importlib.import_module(name)
    except Exception:  # noqa: BLE001
        mod = None
    _LAZY[name] = mod
    return mod


APP_KEY = "DawnIsland"
APP_NAME_EN = "Dawn Island"
APP_NAME_ZH = "破晓岛"
APP_TITLE = f"{APP_NAME_EN} · {APP_NAME_ZH}"
# Beta 标记：功能/视觉还在打磨，先标出来
BETA_TAG = "Beta"
# 版本号：设置窗口展示与 APT 版本检查都以它为准（改版只改这一处）
APP_VERSION = "beta2"


def version_text():
    """版本显示文本：版本号里已经含 beta 时，不再重复追加 Beta 标记"""
    v = str(APP_VERSION).strip()
    txt = f"v{v}"
    if BETA_TAG.lower() not in v.lower():
        txt += f" · {BETA_TAG}"
    return txt


APP_DISPLAY = f"{APP_TITLE} · {version_text()}"

# ---------------- 版本检查 ----------------
ISLAND_PACKAGE_NAME = "dawnos-island"
ISLAND_UPDATE_URL = (
    "https://i0ls.github.io/dawnos/apt/"
    "dists/stable/main/binary-amd64/Packages"
)


def _version_numbers(text):
    """把版本字符串里的数字序列用于比较（beta2 < beta10，r6-1 < r6-2）。"""
    return tuple(int(x) for x in re.findall(r"\d+", str(text or "")))


def _app_version_key(text):
    m = re.search(r"beta\s*(\d+)", str(text or ""), re.I)
    if m:
        return (1, int(m.group(1)))
    return (0, _version_numbers(text))


def parse_apt_package_versions(index_text, package_name=ISLAND_PACKAGE_NAME):
    """从 Debian Packages 索引中返回某包的全部 Version（可能含保留的旧版）。"""
    versions = []
    package = None
    version = None
    for line in (index_text or "").splitlines() + [""]:
        if not line.strip():
            if package == package_name and version:
                versions.append(version)
            package = None
            version = None
            continue
        if line.startswith("Package:"):
            package = line.split(":", 1)[1].strip()
        elif package == package_name and line.startswith("Version:"):
            version = line.split(":", 1)[1].strip()
    return versions


def latest_island_package(index_text):
    """从索引里的多个版本选最高版本，例如 beta2+r6-1 胜过 beta1+r5-1。"""
    versions = parse_apt_package_versions(index_text)
    if not versions:
        return None
    return max(versions, key=_version_numbers)


def app_version_from_package(package_version):
    """1.0.0beta2+r6-1 → beta2；没有 beta 标记时退回上游基础版本。"""
    m = re.search(r"beta\s*(\d+)", str(package_version or ""), re.I)
    if m:
        return f"beta{int(m.group(1))}"
    return re.sub(r"[-+].*$", "", str(package_version or "").strip())


def version_is_newer(latest, current):
    """比较两个版本标签；latest 可以是完整 Debian 版本或 betaN。"""
    return _app_version_key(latest) > _app_version_key(current)


class UpdateCheckThread(QThread):
    """后台从 GitHub Pages 的 DawnOS APT 仓库读取最新破晓岛版本。"""

    result_ready = pyqtSignal(dict)

    def __init__(self, url=None):
        super().__init__()
        self.url = url or ISLAND_UPDATE_URL

    def run(self):
        sep = "&" if "?" in self.url else "?"
        url = f"{self.url}{sep}check={int(time.time())}"
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": f"DawnOS-Island/{APP_VERSION}",
                    "Cache-Control": "no-cache",
                    "Pragma": "no-cache",
                },
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                index_text = resp.read(2 * 1024 * 1024).decode("utf-8", "replace")
            latest_pkg = latest_island_package(index_text)
            if not latest_pkg:
                raise ValueError("仓库索引中没有 dawnos-island 包")
            self.result_ready.emit({
                "ok": True,
                "package_version": latest_pkg,
                "app_version": app_version_from_package(latest_pkg),
            })
        except Exception as exc:  # noqa: BLE001
            self.result_ready.emit({
                "ok": False,
                "error": str(exc) or exc.__class__.__name__,
            })

# ---------------- 节日手写动画 ----------------
# (月, 日): (英文标语, 中文标语, 是否公众假期——True 会多加撒花点缀)
HOLIDAYS = {
    (1, 1):   ("HAPPY NEW YEAR",    "新年快乐",   True),
    (2, 14):  ("VALENTINE'S DAY",   "情人节",     True),
    (4, 5):   ("QINGMING FESTIVAL", "清明时节",   True),
    (5, 1):   ("LABOR DAY",         "劳动节快乐", True),
    (6, 1):   ("CHILDREN'S DAY",    "儿童节",     True),
    (9, 17):  ("HAPPY BIRTHDAY",    "生日快乐",   True),
    (10, 1):  ("NATIONAL DAY",      "国庆节快乐", True),
    (12, 25): ("MERRY CHRISTMAS",   "圣诞快乐",   True),
}
HOLIDAY_HOLD = 10.0          # 写完后停留秒数
HOLIDAY_STATE = os.path.join(
    os.environ.get("APPDATA") or os.environ.get("TEMP", "."),
    "DawnIsland", "holiday.txt")
CONFIG_PATH = os.path.join(os.path.dirname(HOLIDAY_STATE), "settings.json")


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def save_config(cfg):
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:  # noqa: BLE001
        pass


def holiday_today():
    t = datetime.now()
    return HOLIDAYS.get((t.month, t.day))


def holiday_played_today():
    try:
        with open(HOLIDAY_STATE, "r", encoding="utf-8") as f:
            return f.read().strip() == datetime.now().strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return False


def mark_holiday_played():
    try:
        os.makedirs(os.path.dirname(HOLIDAY_STATE), exist_ok=True)
        with open(HOLIDAY_STATE, "w", encoding="utf-8") as f:
            f.write(datetime.now().strftime("%Y-%m-%d"))
    except Exception:  # noqa: BLE001
        pass
SINGLE_SOCKET_KEY = "DawnIsland.SingleInstance"
LINUX_AUTOSTART = os.path.join(os.path.expanduser("~/.config/autostart"),
                               "dawn-island.desktop")
AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Explorer 对“启动”项默认有约 10s 延迟，把这个值设 0 可以立刻跑
STARTUP_DELAY_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Serialize"

# ---- 电量提醒阈值（可改） ----
LOW_BATTERY_PCT = 20     # 进入“低电量”提醒（对应 Windows 省电模式开启点）
FULL_CHARGE_PCT = 95     # 插电且电量 ≥ 此值 → “充满”提醒

# ---------------- 终末地 HUD 风格配色 ----------------
C_ACCENT = "#38d9c8"     # 主强调（标签 / 横线）
C_ACCENT2 = "#3f6cff"    # 渐变副色（品牌/图标）
C_BG_HI = "#000000"      # 面板亮面（纯黑）
C_BG_LO = "#000000"      # 面板暗面（纯黑）
C_HAIR = "#2a2a2a"       # 细分隔线 / 描边（中性灰）
C_TEXT = "#eef2f9"       # 主要文字（数值）
C_SUB = "#8d97ab"        # 次要文字（标签/说明）
C_DIM = "#5c6678"        # 更弱文字（时间戳）
C_LOW = "#ff4d4f"        # 低电量警示红（≤20%）
C_TRACK = "#1f1f1f"      # 进度条 / 底槽（中性深灰）

MONO_FONT = "Consolas"   # 等宽数字字体

BOOT_TIME = None


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def fmt_speed(kb):
    if kb >= 1024:
        return f"{kb / 1024:.1f}M"
    return f"{kb:.0f}K"


def fmt_uptime(seconds):
    d, rem = divmod(int(seconds), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}天 {h}小时"
    if h:
        return f"{h}小时 {m}分"
    return f"{m}分钟"


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def now_text():
    week = "一二三四五六日"[datetime.now().weekday()]
    return datetime.now().strftime(f"%Y-%m-%d 周{week} %H:%M")


def now_time_short():
    return datetime.now().strftime("%H:%M")


def autostart_enabled():
    if winreg is None:
        # Linux：看 ~/.config/autostart 下有没有我们的 .desktop
        try:
            return os.path.isfile(LINUX_AUTOSTART)
        except Exception:  # noqa: BLE001
            return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY) as k:
            winreg.QueryValueEx(k, APP_KEY)
        return True
    except FileNotFoundError:
        return False
    except Exception:
        return False


def app_command():
    """自启命令行：带 --auto，启动时跳过开场动画，直接出胶囊"""
    if getattr(sys, "frozen", False):
        base = f'"{sys.executable}"'
    else:
        base = f'"{sys.executable}" "{os.path.abspath(__file__)}"'
    return base + " --auto"


def set_startup_delay_off(off=True):
    """关掉 Explorer 的启动项延迟（默认约 10s）；关闭自启时恢复默认"""
    if winreg is None:
        return True        # Linux 没有注册表延迟，视作成功
    try:
        if off:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                  STARTUP_DELAY_KEY) as k:
                winreg.SetValueEx(k, "StartupDelayInMSec", 0,
                                  winreg.REG_DWORD, 0)
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    STARTUP_DELAY_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, "StartupDelayInMSec")
            except FileNotFoundError:
                pass
        return True
    except Exception:  # noqa: BLE001
        return False


def set_autostart(enabled):
    if winreg is None:
        # Linux：写/删 ~/.config/autostart/dawn-island.desktop
        try:
            if enabled:
                os.makedirs(os.path.dirname(LINUX_AUTOSTART), exist_ok=True)
                here = os.path.dirname(os.path.abspath(__file__))
                with open(LINUX_AUTOSTART, "w", encoding="utf-8") as f:
                    f.write(
                        "[Desktop Entry]\n"
                        "Type=Application\n"
                        "Name=Dawn Island\n"
                        "Name[zh_CN]=破晓岛\n"
                        f"Exec={app_command()}\n"
                        f"Path={here}\n"
                        "Icon=dawn-island\n"
                        "Terminal=false\n"
                        "Categories=Utility;\n"
                        "StartupWMClass=dawn-island\n"
                    )
            elif os.path.isfile(LINUX_AUTOSTART):
                os.unlink(LINUX_AUTOSTART)
            return True
        except Exception:  # noqa: BLE001
            return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, AUTOSTART_REG_KEY, 0,
            winreg.KEY_SET_VALUE,
        ) as k:
            if enabled:
                winreg.SetValueEx(k, APP_KEY, 0, winreg.REG_SZ, app_command())
            else:
                winreg.DeleteValue(k, APP_KEY)
        set_startup_delay_off(bool(enabled))     # 同时处理启动延迟
        return True
    except FileNotFoundError:
        return False
    except Exception:
        return False


def paint_icon(size):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    r = size * 0.23
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#14161d"))
    p.drawRoundedRect(0, 0, size, size, r, r)

    inner = size * 0.10
    p.setBrush(QColor("#0a0b10"))
    p.drawRoundedRect(int(size * inner), int(size * inner),
                      int(size * (1 - 2 * inner)), int(size * (1 - 2 * inner)),
                      r * 0.8, r * 0.8)

    x0, x1 = size * 0.18, size * 0.82
    y0, y1 = size * 0.40, size * 0.60
    lg = QLinearGradient(x0, 0, x1, 0)
    lg.setColorAt(0.0, QColor(C_ACCENT))
    lg.setColorAt(1.0, QColor(C_ACCENT2))
    p.setBrush(lg)
    p.drawRoundedRect(int(x0), int(y0), int(x1 - x0), int(y1 - y0),
                      (y1 - y0) / 2, (y1 - y0) / 2)
    p.end()
    return pm


def load_icon():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(base, "assets", "app.ico"),
                 os.path.join(base, "assets", "app.png")):
        if os.path.exists(cand):
            ic = QIcon(cand)
            if not ic.isNull():
                return ic
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(paint_icon(s))
    return ic


# ---------------------------------------------------------------------------
# Liquid Glass：Win10 DWM 背景模糊 + 玻璃 QSS
#   “液态玻璃”≈ 半透模糊背景 + 顶部 specular 高光 + 细亮边框（Apple iOS26 风）。
#   背景毛玻璃走 DWM（ACRYLIC 优先，BLURBEHIND 兜底）；若你的系统不支持，
#   则退化为“玻璃高光皮肤”（依旧半透明、带光泽，只是透不出背景）。
# ---------------------------------------------------------------------------

# 玻璃配色参数（想调直接改这几条）
G_HI_STOP_TOP = "rgba(255,255,255,0.22)"   # 顶部高光（纯黑玻璃上的中性高光）
G_HI_STOP_MID = "rgba(255,255,255,0.04)"   # 高光衰减
G_BASE_TOP = "rgba(0,0,0,0.94)"            # 玻璃体上半（纯黑）
G_BASE_BOT = "rgba(0,0,0,0.98)"            # 玻璃体下半（纯黑）
G_BORDER = "rgba(255,255,255,0.22)"        # 玻璃细亮边


def _wca_set(hwnd, state, color):
    """SetWindowCompositionAttribute 单次调用"""
    class ACCENT(ctypes.Structure):
        _fields_ = [("AccentState", ctypes.c_int),
                    ("AccentFlags", ctypes.c_int),
                    ("GradientColor", ctypes.c_uint),
                    ("AnimationId", ctypes.c_int)]

    class WCADATA(ctypes.Structure):
        _fields_ = [("Attribute", ctypes.c_int),
                    ("Data", ctypes.POINTER(ACCENT)),
                    ("SizeOfData", ctypes.c_size_t)]

    accent = ACCENT(state, 0, color, 0)
    data = WCADATA(19, ctypes.pointer(accent), ctypes.sizeof(accent))
    try:
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(
            ctypes.c_void_p(int(hwnd)), ctypes.byref(data)))
    except Exception:
        return False


def apply_dwm_blur(hwnd, on):
    """启用/关闭某窗口的 DWM 背景模糊。启用时先试 ACRYLIC(4) 再 BLURBEHIND(3)。
    tint 为 ABGR 深色调，只有 ACRYLIC 会用到。"""
    if on:
        tint = 0x56000000  # 纯黑压暗（ABGR），玻璃不再偏蓝
        if _wca_set(hwnd, 4, tint):
            return True
        return _wca_set(hwnd, 3, 0)
    return _wca_set(hwnd, 0, 0)


def pill_qss(radius, glass):
    if glass:
        return f"""
            QFrame#pill {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {G_HI_STOP_TOP},
                    stop:0.08 {G_HI_STOP_MID},
                    stop:0.25 {G_BASE_TOP},
                    stop:1 {G_BASE_BOT});
                border-radius: {radius}px;
                border: 1px solid {G_BORDER};
            }}
        """
    return f"""
        QFrame#pill {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {C_BG_HI}, stop:1 {C_BG_LO});
            border-radius: {radius}px;
            border: 1px solid {C_HAIR};
        }}
    """


def banner_qss(glass):
    if glass:
        return f"""
            QFrame#ncard {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {G_HI_STOP_TOP},
                    stop:0.10 {G_HI_STOP_MID},
                    stop:0.3 {G_BASE_TOP},
                    stop:1 {G_BASE_BOT});
                border-radius: 16px;
                border: 1px solid {G_BORDER};
            }}
        """
    return f"""
        QFrame#ncard {{
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {C_BG_HI}, stop:1 {C_BG_LO});
            border-radius: 16px;
            border: 1px solid {C_HAIR};
        }}
    """


def paint_glass_backdrop(p, rect, radius):
    """玻璃主体：纯黑底 + 中性高光 + 内缘阴影(厚度) + 细白边。"""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.save()
    p.setClipPath(path)

    # 纯黑玻璃主体（不透明，确保任何背景下都是纯黑）
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0))
    p.drawPath(path)

    # 顶部中性高光（不再偏蓝）
    env = QLinearGradient(0, y, 0, y + h)
    env.setColorAt(0.0, QColor(255, 255, 255, 30))
    env.setColorAt(0.30, QColor(255, 255, 255, 6))
    env.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setBrush(env)
    p.drawPath(path)

    # 内缘阴影（厚度/深度感：紧贴边缘内侧一圈暗晕）
    inset = QRectF(x + 3.0, y + 3.0, w - 6.0, h - 6.0)
    ipath = QPainterPath()
    ipath.addRoundedRect(inset, max(1.0, radius - 3.0), max(1.0, radius - 3.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, 110), 7))
    p.drawPath(ipath)
    p.restore()

    # 外缘：细白边
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 150), 1))
    p.drawRoundedRect(rect, radius, radius)


def paint_specular_sweep(p, rect, radius, t):
    """周期性斜向移动镜面高光带 —— luguan liquid_glass 的招牌观感。
    每 ~4s 一条亮带从左上滑向右下（宽度由 gloss 参数近似为面板尺寸比例）。"""
    spec_cycle = 4.2   # 秒
    sweep_len = 0.9    # 秒
    ph = (t % spec_cycle)
    if ph >= sweep_len:
        return
    s = ph / sweep_len                       # 0→1
    w, h = rect.width(), rect.height()
    # 固定斜向（视觉更“苹果”，不像绕圈旋转那么晕）
    dx, dy = 0.82, 0.35
    L = (dx * dx + dy * dy) ** 0.5
    ux, uy = dx / L, dy / L
    ax, ay = -uy, ux                       # 垂直方向（band 沿此渐变）
    cx = rect.x() + w * (s * 1.4 - 0.2)    # 光带中心沿对角线扫过
    cy = rect.y() + h * (s * 1.4 - 0.2) * (dy / dx)
    half = max(w, h) * 0.5
    A = (cx - ax * half, cy - ay * half)
    B = (cx + ax * half, cy + ay * half)

    grad = QLinearGradient(A[0], A[1], B[0], B[1])
    band_w = 0.16                          # 高光带宽度占比
    mid = 0.5
    grad.setColorAt(max(0.0, mid - band_w), QColor(255, 255, 255, 0))
    grad.setColorAt(mid, QColor(255, 255, 255, 120))
    grad.setColorAt(min(1.0, mid + band_w), QColor(255, 255, 255, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(rect, radius, radius)


class LgGlassFrame(QFrame):
    """可自绘的“玻璃/普通”圆角帧。普通态=原深色渐变；玻璃态=自绘 Apple 玻璃层次。
    子控件（文字等）画在其上，因此文字保持清晰。"""

    def __init__(self, radius, parent=None):
        super().__init__(parent)
        self._radius = float(radius)
        self._glass = False
        self._t0 = 0.0
        self._timer = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_glass(self, on):
        self._glass = bool(on)
        if on and self._timer is None:
            self._t0 = time.time()
            self._timer = QTimer(self)
            self._timer.setInterval(40)          # 驱动移动高光重绘
            self._timer.timeout.connect(self.update)
            self._timer.start()
        elif not on and self._timer is not None:
            self._timer.stop()
            self._timer.deleteLater()
            self._timer = None
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        r = min(self._radius, rect.height() / 2.0)

        if not self._glass:
            grad = QLinearGradient(0, 0, 0, rect.height())
            grad.setColorAt(0.0, QColor(C_BG_HI))
            grad.setColorAt(1.0, QColor(C_BG_LO))
            p.setPen(QPen(QColor(C_HAIR), 1))
            p.setBrush(grad)
            p.drawRoundedRect(rect, r, r)
        else:
            paint_glass_backdrop(p, rect, r)
            paint_specular_sweep(p, rect, r, time.time() - self._t0)
        p.end()


def clip_to_width(text, font, width_px):
    """按可用像素宽度截断加省略号，防止单行标签溢出"""
    if not text:
        return text
    fm = QFontMetrics(font)
    if fm.horizontalAdvance(text) <= width_px:
        return text
    t = text
    while t and fm.horizontalAdvance(t + "…") > width_px:
        t = t[:-1]
    return t + "…"


# ---------------------------------------------------------------------------
# 系统监控线程
# ---------------------------------------------------------------------------

class MonitorThread(QThread):
    data_ready = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        global BOOT_TIME
        if psutil is None:
            return
        try:
            BOOT_TIME = psutil.boot_time()
        except Exception:
            BOOT_TIME = None

        last_net = psutil.net_io_counters()
        last_t = time.monotonic()

        while self._running:
            try:
                cpu = psutil.cpu_percent(interval=1.0)
            except Exception:
                cpu = 0.0
            if not self._running:
                break
            try:
                mem = psutil.virtual_memory()
                net = psutil.net_io_counters()
                now = time.monotonic()
                dt = max(now - last_t, 1e-3)
                upload = (net.bytes_sent - last_net.bytes_sent) / 1024.0 / dt
                download = (net.bytes_recv - last_net.bytes_recv) / 1024.0 / dt
                last_net, last_t = net, now

                battery, plugged = None, None
                try:
                    if psutil.sensors_battery is not None:
                        b = psutil.sensors_battery()
                        if b is not None:
                            battery, plugged = b.percent, b.power_plugged
                except Exception:
                    pass

                self.data_ready.emit({
                    "cpu": cpu,
                    "mem_percent": mem.percent,
                    "mem_used": mem.used / 1024 ** 3,
                    "mem_total": mem.total / 1024 ** 3,
                    "upload": upload,
                    "download": download,
                    "battery": battery,
                    "plugged": plugged,
                })
            except Exception:
                time.sleep(2)


# ---------------------------------------------------------------------------
# 主胶囊（终末地 HUD 皮肤，任务栏可见、可拖动）
# ---------------------------------------------------------------------------

def _make_cell(tag):
    """一个两行小段：小标签 + 等宽数字"""
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 2, 0, 2)
    v.setSpacing(0)
    t = QLabel(tag)
    t.setAlignment(Qt.AlignmentFlag.AlignCenter)
    t.setStyleSheet(f"color: {C_SUB}; font-size: 9px; background: transparent;")
    val = QLabel("--")
    val.setAlignment(Qt.AlignmentFlag.AlignCenter)
    val.setStyleSheet(
        f"color: {C_TEXT}; font-size: 13px; font-weight: 600;"
        f" font-family: '{MONO_FONT}'; background: transparent;"
    )
    v.addWidget(t)
    v.addWidget(val)
    return box, val


def foreground_fullscreen(exclude_hwnds=()):
    """前台窗口是否全屏铺满主屏（排除桌面/任务栏等）"""
    try:
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        if not hwnd or int(hwnd) in set(exclude_hwnds):
            return False
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hwnd, cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd",
                         "Windows.UI.Core.CoreWindow"):
            return False
        r = ctypes.wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        sw = u.GetSystemMetrics(0)
        sh = u.GetSystemMetrics(1)
        return (r.right - r.left) >= sw and (r.bottom - r.top) >= sh
    except Exception:  # noqa: BLE001
        return False


class VolumeOsd(QWidget):
    """音量 OSD：胶囊下方弹出的小条（音量条 + 百分比 + 静音状态）"""

    W, H = 208, 38

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)      # 不设的话就是 Qt 默认的 640×480 大块
        self.pct = 0
        self.muted = False
        self._glass = False
        self._fade = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._hide_now)
        self.hide()

    def set_glass(self, on):
        self._glass = bool(on)
        self.update()

    def show_vol(self, anchor, pct, muted):
        self.pct = max(0, min(100, int(pct)))
        self.muted = bool(muted)
        self.move(anchor.x() + (anchor.width() - self.W) // 2,
                  anchor.frameGeometry().bottom() + 8)
        self._timer.stop()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self.raise_()
            self._fade_to(1.0, 140)
        self.update()
        self._timer.start(1500)

    def _fade_to(self, v, ms, cb=None):
        if self._fade is not None:
            self._fade.stop()
            self._fade.deleteLater()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(int(ms))
        a.setStartValue(self.windowOpacity())
        a.setEndValue(v)
        a.setEasingCurve(QEasingCurve.Type.OutCubic if v > 0
                         else QEasingCurve.Type.InCubic)
        if cb:
            a.finished.connect(cb)
        self._fade = a
        a.start()

    def _hide_now(self):
        self._fade_to(0.0, 200, self.hide)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2.0                      # 细长胶囊，和主岛同一形态
        rect = QRectF(1, 1, w - 2, h - 2)
        if self._glass:
            paint_glass_backdrop(p, rect, r)
        else:
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0.0, QColor(C_BG_HI))
            grad.setColorAt(1.0, QColor(C_BG_LO))
            p.setPen(QPen(QColor(C_HAIR), 1))
            p.setBrush(grad)
            p.drawRoundedRect(rect, r, r)

        accent = QColor(C_LOW) if self.muted else QColor(C_ACCENT)
        cy = h / 2.0

        # 小喇叭图标（画出来，不用 emoji）
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C_SUB) if not self.muted else QColor(C_LOW))
        spk = QPainterPath()
        spk.moveTo(14, cy - 3)
        spk.lineTo(18, cy - 3)
        spk.lineTo(23, cy - 7)
        spk.lineTo(23, cy + 7)
        spk.lineTo(18, cy + 3)
        spk.lineTo(14, cy + 3)
        spk.closeSubpath()
        p.drawPath(spk)
        if not self.muted:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(accent, 1.4))
            p.drawArc(QRectF(23, cy - 5, 8, 10), -60 * 16, 120 * 16)
        else:
            p.setPen(QPen(QColor(C_LOW), 1.6))
            p.drawLine(QPointF(26, cy - 4), QPointF(31, cy + 4))

        # 音量条
        bar_x, bar_w, bar_h = 38.0, w - 38 - 50.0, 6.0
        by = cy - bar_h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C_TRACK))
        p.drawRoundedRect(QRectF(bar_x, by, bar_w, bar_h), 3, 3)
        fill = 0.0 if self.muted else max(3.0, bar_w * self.pct / 100.0)
        if fill:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(bar_x, by, fill, bar_h), 3, 3)

        # 百分比
        p.setPen(QColor(C_LOW) if self.muted else QColor(C_TEXT))
        f = QFont(MONO_FONT)
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(w - 48, 0, 38, h),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   "静音" if self.muted else f"{self.pct}%")
        p.end()


class PillWindow(QWidget):
    def __init__(self, icon):
        super().__init__()
        self._on_close = None
        self._on_intro = None
        self._on_hide = None
        self._on_quit = None
        self._on_moved = None      # 拖动后回调（App 用来跟移动画横幅）

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_DISPLAY)
        self.setWindowIcon(icon)

        self.PILL_W = 540
        self.PILL_H = 42
        self.setFixedHeight(self.PILL_H)
        self.setMinimumWidth(0)
        self.resize(self.PILL_W, self.PILL_H)

        # 二级岛（B 面）回调与状态
        self._on_media = None
        self._on_hotspot = None
        self._on_screenshot = None
        self._on_device = None
        self._flipped = False
        self._flip_anim = None
        self._flip_timer = None
        self._press_pos = None
        self._moved = False
        self._last_media = {}

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._glass = False
        self.container = LgGlassFrame(self.PILL_H / 2.0)
        lay.addWidget(self.container)

        holder = QHBoxLayout(self.container)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.setSpacing(0)

        # ---------- A 面：系统监控 ----------
        self.face_a = QWidget()
        inner = QHBoxLayout(self.face_a)
        inner.setContentsMargins(18, 4, 18, 4)
        inner.setSpacing(0)

        def _sep():
            s = QFrame()
            s.setFixedSize(1, 20)
            s.setStyleSheet(f"background: {C_HAIR}; border: none;")
            inner.addWidget(s)

        cpu_box, self.cpu_value = _make_cell("CPU")
        mem_box, self.mem_value = _make_cell("MEM")
        net_box, self.net_value = _make_cell("NET")
        inner.addWidget(cpu_box, 1)
        inner.addSpacing(10)
        _sep()
        inner.addSpacing(10)
        inner.addWidget(mem_box, 1)
        inner.addSpacing(10)
        _sep()
        inner.addSpacing(10)
        inner.addWidget(net_box, 2)
        holder.addWidget(self.face_a)

        # ---------- B 面：二级岛（媒体 + 快捷操作） ----------
        self.face_b = QWidget()
        b = QHBoxLayout(self.face_b)
        b.setContentsMargins(14, 4, 14, 4)
        b.setSpacing(8)

        self.media_lbl = QLabel("未在播放")
        self.media_lbl.setStyleSheet(
            f"color: {C_SUB}; font-size: 11px; background: transparent;"
        )
        b.addWidget(self.media_lbl, 1)

        b.addWidget(self._mk_btn("◀◀", lambda: self._media_ctl("prev")))
        self.play_btn = self._mk_btn("▶", lambda: self._media_ctl("playpause"))
        b.addWidget(self.play_btn)
        b.addWidget(self._mk_btn("▶▶", lambda: self._media_ctl("next")))
        b.addSpacing(6)
        b.addWidget(self._mk_btn("热点", self._open_hotspot))
        b.addWidget(self._mk_btn("截图", self._screenshot))
        self.face_b.hide()
        holder.addWidget(self.face_b)

        # 拖动 / 点击（容器事件传导到胶囊自身）
        self.container.mousePressEvent = self.mousePressEvent
        self.container.mouseMoveEvent = self.mouseMoveEvent
        self.container.mouseReleaseEvent = self.mouseReleaseEvent
        self._drag = None

    # ---- 二级岛小按钮 ----
    def _mk_btn(self, text, cb):
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedHeight(28)
        btn.setMinimumWidth(40 if len(text) > 2 else 30)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(255,255,255,0.08);
                color: {C_TEXT};
                border: 1px solid {C_HAIR};
                border-radius: 8px;
                font-size: 11px;
                padding: 0 8px;
            }}
            QPushButton:hover {{ background: rgba(255,255,255,0.18); }}
            QPushButton:pressed {{ background: rgba(255,255,255,0.28); }}
        """)
        btn.clicked.connect(cb)
        return btn

    def _media_ctl(self, action):
        if self._on_media:
            self._on_media(action)

    def _open_hotspot(self):
        if self._on_hotspot:
            self._on_hotspot()

    def _screenshot(self):
        if self._on_screenshot:
            self._on_screenshot()

    def update_media(self, d):
        """d: {playing,title,artist}（来自 SMTC）"""
        self._last_media = d or {}
        title = (d or {}).get("title") or ""
        artist = (d or {}).get("artist") or ""
        if title:
            text = f"{title} — {artist}" if artist else title
        else:
            text = "未在播放"
        self.media_lbl.setText(clip_to_width(text, QFont(self.font().family(), 11), 300))
        self.play_btn.setText("❚❚" if (d or {}).get("playing") else "▶")
        self.media_lbl.setToolTip(text)

    # ---- 翻转：A 面(监控) ↔ B 面(二级岛) ----
    def flip(self, to=None):
        target = (not self._flipped) if to is None else bool(to)
        if self._flip_anim is not None and \
                self._flip_anim.state() == QPropertyAnimation.State.Running:
            return
        cx = self.x() + self.width() // 2
        y = self.y()
        mid = QRect(cx - 18, y, 36, self.PILL_H)
        end = QRect(cx - self.PILL_W // 2, y, self.PILL_W, self.PILL_H)

        a1 = QPropertyAnimation(self, b"geometry", self)
        a1.setDuration(150)
        a1.setStartValue(self.geometry())
        a1.setEndValue(mid)
        a1.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _swap():
            self._flipped = target
            self.face_a.setVisible(not target)
            self.face_b.setVisible(target)
            a2 = QPropertyAnimation(self, b"geometry", self)
            a2.setDuration(180)
            a2.setStartValue(mid)
            a2.setEndValue(end)
            a2.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._flip_anim = a2
            a2.start()

        a1.finished.connect(_swap)
        self._flip_anim = a1
        a1.start()

        if self._flip_timer is None:
            self._flip_timer = QTimer(self)
            self._flip_timer.setSingleShot(True)
            self._flip_timer.timeout.connect(lambda: self.flip(False))
        if target:
            self._flip_timer.start(9000)     # B 面停 9s 自动翻回
        else:
            self._flip_timer.stop()

    # 设备插拔改由 DriveThread 轮询盘符实现（真机上 QWidget.nativeEvent 钩子会硬崩，
    # 这里不再挂原生事件，保证稳定）

    # ---- 液态玻璃 ----
    def set_glass(self, on):
        self._glass = bool(on)
        self.container.set_glass(self._glass)
        if on:
            self._apply_blur()
        elif self.isVisible():
            apply_dwm_blur(int(self.winId()), False)
        self.update()

    def _apply_blur(self):
        if self._glass and self.isVisible():
            apply_dwm_blur(int(self.winId()), True)

    # ---- 数据 ----
    def set_stats(self, cpu, mem, down, up):
        self.cpu_value.setText(f"{cpu:.0f}%")
        self.mem_value.setText(f"{mem:.0f}%")
        self.net_value.setText(f"↓{fmt_speed(down)}  ↑{fmt_speed(up)}")
        self.setToolTip(
            f"{APP_DISPLAY}\nCPU {cpu:.0f}% · 内存 {mem:.0f}% · "
            f"↓ {down:.1f} KB/s · ↑ {up:.1f} KB/s"
        )

    # ---- 拖动 / 轻点翻转 ----
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint()
            self._press_pos = pos
            self._moved = False
            self._drag = pos - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._drag:
            pos = event.globalPosition().toPoint()
            if self._press_pos is not None and \
                    (pos - self._press_pos).manhattanLength() > 4:
                self._moved = True
            if self._moved:
                self.move(pos - self._drag)
                if self._on_moved:
                    self._on_moved()
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._moved and self._drag is not None:
                self.flip()          # 轻点一下 → 翻到二级岛 / 翻回来
            self._drag = None
            self._press_pos = None

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)
        act_intro = menu.addAction("播放开场动画")
        act_hide = menu.addAction("隐藏到托盘")
        menu.addSeparator()
        act_quit = menu.addAction("退出")
        chosen = menu.exec(event.globalPos())
        if chosen == act_intro and self._on_intro:
            self._on_intro()
        elif chosen == act_hide and self._on_hide:
            self._on_hide()
        elif chosen == act_quit and self._on_quit:
            self._on_quit()

    def closeEvent(self, event):
        if self._on_close:
            self._on_close(event)
        else:
            event.accept()


# ---------------------------------------------------------------------------
# 消息横幅（灵动岛消息提示：胶囊下方滑出）
# ---------------------------------------------------------------------------

class NotificationBanner(QWidget):
    """单条消息卡片：淡入 → 停留 → 淡出；点击立即关闭。"""
    def __init__(self, font_ui):
        super().__init__()
        self._timer = None
        self._fade = None
        self._on_finish = None
        self._font = font_ui

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_TITLE)

        self.W = 540
        self.H = 118
        self.setFixedSize(self.W, self.H)

        self._glass = False
        self.card = LgGlassFrame(16.0)

        v = QVBoxLayout(self.card)
        v.setContentsMargins(16, 10, 16, 12)
        v.setSpacing(4)

        # 顶部强调线
        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet(
            f"background: {C_ACCENT}; border-radius: 1px; border: none;"
        )
        line_box = QHBoxLayout()
        line_box.setContentsMargins(0, 0, 0, 0)
        line_box.addWidget(line)
        line_box.addStretch(1)   # 只占左侧约 1/3，像加载指示条
        line_host = QWidget()
        line_host.setLayout(line_box)
        v.addWidget(line_host)

        # 第一行：来源 + 时间
        meta = QHBoxLayout()
        meta.setSpacing(6)
        self.app_lbl = QLabel()
        self.app_lbl.setStyleSheet(
            f"color: {C_ACCENT}; font-size: 10px; background: transparent;"
        )
        self.time_lbl = QLabel()
        self.time_lbl.setStyleSheet(
            f"color: {C_DIM}; font-size: 10px; background: transparent;"
        )
        meta.addWidget(self.app_lbl)
        meta.addStretch(1)
        meta.addWidget(self.time_lbl)
        v.addLayout(meta)

        # 标题（加粗白）
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet(
            "color: %s; font-size: 13px; font-weight: 700;"
            " background: transparent;" % C_TEXT
        )
        v.addWidget(self.title_lbl)

        # 正文（灰，单行截断）
        self.body_lbl = QLabel()
        self.body_lbl.setStyleSheet(
            f"color: {C_SUB}; font-size: 11px; background: transparent;"
        )
        v.addWidget(self.body_lbl)

        v.addStretch(1)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.card)
        self.hide()

    # ---- 内容 ----
    def set_notification(self, item):
        app = item.get("app", "")
        title = item.get("title", "")
        body = item.get("body", "")
        self.app_lbl.setText(app)
        self.time_lbl.setText(now_time_short())

        inner_w = self.W - 32 - 8
        self.title_lbl.setText(clip_to_width(title, self._title_font(), inner_w))
        if body:
            self.body_lbl.setText(clip_to_width(body, self._body_font(), inner_w))
            self.body_lbl.show()
        else:
            self.body_lbl.hide()

    def _title_font(self):
        f = QFont(self._font)
        f.setPointSizeF(max(f.pointSizeF(), 11.0))
        f.setBold(True)
        return f

    def _body_font(self):
        f = QFont(self._font)
        f.setPointSizeF(max(f.pointSizeF(), 10.0))
        return f

    # ---- 位置：挂在胶囊正下方 ----
    def anchor_to(self, pill):
        x = pill.x() + (pill.width() - self.W) // 2
        y = pill.frameGeometry().bottom() + 8
        self.move(x, y)

    # ---- 播放 ----
    def set_glass(self, on):
        self._glass = bool(on)
        self.card.set_glass(self._glass)
        if on and self.isVisible():
            apply_dwm_blur(int(self.winId()), True)
        elif self.isVisible():
            apply_dwm_blur(int(self.winId()), False)
        self.update()

    def play(self, item, anchor_pill, duration_ms, on_finish):
        """淡入 → 停留 duration → 淡出 → on_finish（anchor_pill 决定落点）"""
        self._on_finish = on_finish
        self.set_notification(item)
        self.anchor_to(anchor_pill)
        self.show()
        self.raise_()
        if self._glass:
            apply_dwm_blur(int(self.winId()), True)
        self._animate(0.0, 1.0, 180, None)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._dismiss)
        self._timer.start(duration_ms)

    def _animate(self, a, b, ms, cb=None):
        self._stop_fade()
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(ms)
        anim.setStartValue(a)
        anim.setEndValue(b)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic if b > a
                            else QEasingCurve.Type.InCubic)
        if cb:
            anim.finished.connect(cb)
        self._fade = anim
        anim.start()

    def _stop_fade(self):
        if self._fade is not None:
            try:
                self._fade.stop()
            except Exception:
                pass
            self._fade.deleteLater()
            self._fade = None

    def dismiss_now(self):
        """点击/隐藏时：立即关闭并推进队列，不等动画"""
        if self._timer is not None:
            self._timer.stop()
            self._timer.deleteLater()
            self._timer = None
        self._stop_fade()
        self.setWindowOpacity(0.0)
        self.hide()
        self._fire_finish()

    def _dismiss(self, immediate=False):
        if self._timer is not None:
            self._timer.stop()
            self._timer.deleteLater()
            self._timer = None
        if immediate:
            self.dismiss_now()
        else:
            self._animate(self.windowOpacity(), 0.0, 240, self._after_hide)

    def _after_hide(self):
        self.hide()
        self._fire_finish()

    def _fire_finish(self):
        cb = self._on_finish
        self._on_finish = None
        if cb:
            cb()

    def mousePressEvent(self, event):
        self.dismiss_now()
        event.accept()


# ---------------------------------------------------------------------------
# 外置小电量胶囊（自绘电池图标 + 百分比）
# ---------------------------------------------------------------------------

class BatteryPill(QWidget):
    def __init__(self, icon):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(f"{APP_TITLE} · 电量")
        self.setWindowIcon(icon)

        self.W, self.H = 148, 40
        self.setFixedSize(self.W, self.H)
        self.pct = 0
        self.plugged = None
        self._drag = None
        self._glass = False
        self._timer = None
        self._t0 = 0.0
        self._color = None            # 自定义电池显示颜色；None = 默认配色
        self.hide()

    def set_color(self, color):
        """自定义电池显示颜色；None / 无效值 = 使用默认配色"""
        c = QColor(color) if color else QColor()
        self._color = c if c.isValid() else None
        self.update()

    def set_battery(self, pct, plugged):
        self.pct = max(0, min(100, int(round(pct))))
        self.plugged = plugged
        tip = "充电中" if plugged else "使用电池"
        self.setToolTip(f"{APP_DISPLAY}\n电量 {self.pct}%（{tip}）")
        self.update()

    # ---- 液态玻璃 ----
    def set_glass(self, on):
        self._glass = bool(on)
        if on:
            self._t0 = time.time()
            if self._timer is None:
                self._timer = QTimer(self)
                self._timer.setInterval(40)
                self._timer.timeout.connect(self.update)
                self._timer.start()
            if self.isVisible():
                apply_dwm_blur(int(self.winId()), True)
        else:
            if self._timer is not None:
                self._timer.stop()
                self._timer.deleteLater()
                self._timer = None
            if self.isVisible():
                apply_dwm_blur(int(self.winId()), False)
        self.update()

    def showEvent(self, event):
        if getattr(self, "_glass", False):
            apply_dwm_blur(int(self.winId()), True)
        super().showEvent(event)

    # ---- 拖动独立摆放 ----
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.globalPosition().toPoint()
                          - self.frameGeometry().topLeft())
            event.accept()

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._drag:
            self.move(event.globalPosition().toPoint() - self._drag)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2.0
        rect = QRectF(1, 1, w - 2, h - 2)

        if self._glass:
            paint_glass_backdrop(p, rect, r)
            if getattr(self, "_t0", None):
                paint_specular_sweep(p, rect, r, time.time() - self._t0)
        else:
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0.0, QColor(C_BG_HI))
            grad.setColorAt(1.0, QColor(C_BG_LO))
            p.setPen(QPen(QColor(C_HAIR), 1))
            p.setBrush(grad)
            p.drawRoundedRect(rect, r, r)

        low = self.pct <= 20
        custom = self._color if (self._color is not None
                                 and self._color.isValid()) else None
        if low:
            accent = QColor(C_LOW)
            text_color = QColor(C_LOW)
        elif custom is not None:
            accent = QColor(custom)
            text_color = QColor(custom)
        else:
            accent = QColor(C_ACCENT)
            text_color = (QColor(C_ACCENT) if self.plugged
                          else QColor(C_TEXT))

        # 电池图标（左侧）：外壳 + 端子 + 按百分比填充
        bx, by = 14.0, h / 2 - 8.0
        body = QRectF(bx, by, 34, 16)
        p.setPen(QPen(QColor(C_HAIR), 1.2))
        p.setBrush(QColor(C_BG_LO))
        p.drawRoundedRect(body, 3, 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C_BG_LO))
        p.drawRoundedRect(QRectF(bx + 2, by + 2, 30, 12), 2, 2)
        fill = QRectF(bx + 2, by + 2, max(3.0, 30.0 * self.pct / 100.0), 12)
        p.setBrush(accent)
        p.drawRoundedRect(fill, 2, 2)
        p.setPen(QPen(QColor(C_HAIR), 1.4))
        p.setBrush(QColor(C_HAIR))
        p.drawRect(QRectF(bx + 36, by + 5, 3.5, 6))

        # 百分比文字（右侧）
        p.setPen(text_color)
        f = QFont(MONO_FONT)
        f.setPixelSize(15)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(54, 0, w - 60, h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   f"{self.pct}%")

        # 右下角充电状态小点
        p.setPen(Qt.PenStyle.NoPen)
        if self.plugged:
            dot_color = QColor(C_LOW) if low else (
                QColor(custom) if custom is not None else QColor(C_ACCENT))
        else:
            dot_color = QColor(C_DIM)
        p.setBrush(dot_color)
        p.drawEllipse(QPointF(w - 12, h - 10), 3, 3)
        p.end()


# ---------------------------------------------------------------------------
# zmd 式“超充模式”弹出动画（插电 / 拔电）
# ---------------------------------------------------------------------------

class ChargePopup(QWidget):
    """顶部胶囊弹出：插电= 撑高→SUPER CHARGE MODE→收缩成大号电量%；拔电=直接电量%。"""

    W = 560
    H_A = 64      # 圆胶囊高（电量态）
    H_B = 96      # 工业高矩形（SUPER CHARGE 态）
    # 各段时长（ms）—— 动作段（进出/撑高/收缩）已放慢到一半速度，
    # 停留段保持不变以免整段拖太久
    T = dict(fade_in=500, grow=560, hold_title=800, shrink=520,
             hold_pct=250, fade_out=520)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_TITLE)

        self.phase = "pct"     # "super" | "pct"（仅描述，绘制以 _blend 为准）
        self.mode = "plug"     # "plug" | "unplug"
        self.pct = 0
        self._blend = 0.0      # 0=标题可见，1=电量数字可见（交叉淡化）
        self._anim = None
        self._fade = None
        self._blend_anim = None
        self._on_done = None
        self._gx = self._gy = 0
        self._glass = False
        self._tick = None
        self._tick_cap = 0.0
        self._custom = None      # 非 None 时走“通用公告”模式（如外接显示屏）
        self.hide()

    # ---------------- 液态玻璃 ----------------
    def set_glass(self, on):
        self._glass = bool(on)
        if on:
            self._t0 = time.time()
            if getattr(self, "_timer", None) is None:
                self._timer = QTimer(self)
                self._timer.setInterval(40)
                self._timer.timeout.connect(self.update)
                self._timer.start()
            if self.isVisible():
                apply_dwm_blur(int(self.winId()), True)
        else:
            if getattr(self, "_timer", None) is not None:
                self._timer.stop()
                self._timer.deleteLater()
                self._timer = None
            if self.isVisible():
                apply_dwm_blur(int(self.winId()), False)
        self.update()

    def showEvent(self, event):
        if getattr(self, "_glass", False):
            apply_dwm_blur(int(self.winId()), True)
        super().showEvent(event)

    # ---------------- 播放序列 ----------------
    def play(self, mode, pct, x, y, on_done=None, custom=None):
        self.abort()
        self._custom = custom
        self.mode = "plug" if mode else "unplug"
        self.pct = max(0.0, min(100.0, float(pct)))   # 保留小数：超级快充要看出在充
        self._on_done = on_done
        self._gx, self._gy = int(x), int(y)
        self.setGeometry(self._gx, self._gy, self.W, self.H_A)
        self.phase = "super" if self.mode == "plug" else "pct"
        # 插电从标题开始；拔电直接是电量数字
        self._set_blend(0.0 if self.mode == "plug" else 1.0)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()

        T = self.T
        if self.mode == "plug":
            self._chain([
                lambda nx: self._fade_to(1.0, T["fade_in"], nx),
                lambda nx: self._grow(self.H_B, T["grow"], nx),
                lambda nx: self._wait(T["hold_title"], nx),
                lambda nx: self._start_shrink(nx),   # 收缩同时标题淡出/数字淡入
                lambda nx: self._hold_pct(nx),       # 电量停留：读数跳着涨，模拟快充
                lambda nx: self._fade_to(0.0, T["fade_out"], nx),
                self._finish,
            ])
        else:
            self._chain([
                lambda nx: self._fade_to(1.0, T["fade_in"], nx),
                lambda nx: self._wait(T["hold_pct"] * 0.8, nx),
                lambda nx: self._fade_to(0.0, T["fade_out"], nx),
                self._finish,
            ])

    def abort(self):
        self._tick_stop()
        for a in (self._anim, self._fade, self._blend_anim):
            if a is not None:
                try:
                    a.stop()
                except Exception:
                    pass
                a.deleteLater()
        self._anim = self._fade = self._blend_anim = None

    def cancel(self):
        """外部（如隐藏胶囊）立即收掉并触发回调"""
        self.abort()
        self._finish()

    def _set_phase(self, ph):
        self.phase = ph
        self.update()

    def _set_blend(self, v):
        self._blend = max(0.0, min(1.0, float(v)))
        self.update()

    def _blend_to(self, v, ms):
        if self._blend_anim is not None:
            self._blend_anim.stop()
            self._blend_anim.deleteLater()
        a = QVariantAnimation(self)
        a.setDuration(int(ms))
        a.setStartValue(self._blend)
        a.setEndValue(v)
        a.setEasingCurve(QEasingCurve.Type.InOutCubic)
        a.valueChanged.connect(self._set_blend)
        self._blend_anim = a
        a.start()

    def _start_shrink(self, nx):
        """收缩到电量态：同一段时间里标题淡出、电量数字淡入（交叉淡化）"""
        self._set_phase("pct")
        self._blend_to(1.0, self.T["shrink"])
        self._grow(self.H_A, self.T["shrink"], nx)

    # ---- 超充读数跳动（模拟快充）----
    def _hold_pct(self, nx):
        """电量态停留：0.1 位慢爬、0.01 位快速翻动，直到淡出，营造“还在猛充”的感觉"""
        if self._custom or self.pct >= 100.0:   # 公告模式 / 已满电：数字固定不跳
            QTimer.singleShot(int(self.T["hold_pct"]), nx)
            return
        self._tick_cap = min(100.0, self.pct + 0.3)   # 整体涨幅压小，别虚标
        if self._tick is None:
            self._tick = QTimer(self)
            self._tick.setInterval(45)
            self._tick.timeout.connect(self._tick_up)
            self._tick.start()
        QTimer.singleShot(int(self.T["hold_pct"]), nx)

    def _tick_up(self):
        if self.pct < self._tick_cap:
            # 慢爬：整体涨得很缓（0.1/个位几乎不动）
            self.pct = min(self._tick_cap,
                           self.pct + random.uniform(0.001, 0.005))
            # 快抖：±0.03 只让 0.01 位一直翻，0.1 位只在偶尔过界时动一下
            self.pct += random.uniform(-0.03, 0.03)
        else:
            # 到顶后轻微“呼吸”，数字仍然在动（不超过 100%）
            self.pct += random.uniform(-0.03, 0.03)
            lo = max(0.0, self._tick_cap - 0.08)
            hi = min(100.0, self._tick_cap + 0.01)
            self.pct = max(lo, min(hi, self.pct))
        self.pct = max(0.0, min(100.0, self.pct))
        self.update()

    def _tick_stop(self):
        if self._tick is not None:
            self._tick.stop()
            self._tick.deleteLater()
            self._tick = None

    # ---- 串行动画小工具 ----
    def _chain(self, funcs):
        it = iter(funcs)

        def _next():
            try:
                f = next(it)
            except StopIteration:
                return
            try:
                f(_next)
            except Exception:
                self._finish()

        _next()

    def _wait(self, ms, nx):
        QTimer.singleShot(max(1, int(ms)), nx)

    def _fade_to(self, v, ms, nx=None):
        if self._fade is not None:
            self._fade.stop()
            self._fade.deleteLater()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(int(ms))
        a.setStartValue(self.windowOpacity())
        a.setEndValue(v)
        a.setEasingCurve(QEasingCurve.Type.OutCubic if v > 0
                         else QEasingCurve.Type.InCubic)
        if nx is not None:
            a.finished.connect(nx)
        self._fade = a
        a.start()

    def _grow(self, h, ms, nx=None):
        if self._anim is not None:
            self._anim.stop()
            self._anim.deleteLater()
        start = self.geometry()
        end = QRect(start.x(), start.y(), self.W, int(h))
        a = QPropertyAnimation(self, b"geometry", self)
        a.setDuration(int(ms))
        a.setStartValue(start)
        a.setEndValue(end)
        a.setEasingCurve(QEasingCurve.Type.InOutCubic)
        if nx is not None:
            a.finished.connect(nx)
        self._anim = a
        a.start()

    def _finish(self):
        self._tick_stop()
        self.hide()
        self.setWindowOpacity(0.0)
        self.phase = "pct"
        self._custom = None
        cb = self._on_done
        self._on_done = None
        if cb:
            cb()

    # 点击提前收掉
    def mousePressEvent(self, event):
        self._fade_to(0.0, 120, self._finish)
        event.accept()

    # ---------------- 绘制 ----------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        low = (not self._custom) and self.pct <= 20
        if self._custom:
            accent = QColor(self._custom.get("color", C_ACCENT))
        else:
            accent = QColor(C_LOW) if low else QColor(C_ACCENT)

        r = min(32.0, h * 0.5)
        rect = QRectF(1, 1, w - 2, h - 2)
        if self._glass:
            paint_glass_backdrop(p, rect, r)
            if getattr(self, "_t0", None):
                paint_specular_sweep(p, rect, r, time.time() - self._t0)
        else:
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0.0, QColor(C_BG_HI))
            grad.setColorAt(1.0, QColor(C_BG_LO))
            p.setPen(QPen(QColor(C_HAIR), 1))
            p.setBrush(grad)
            p.drawRoundedRect(rect, r, r)

        # 顶部一小段强调线（工业感）
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(QRectF(24, 3, 40, 2), 1, 1)

        # 内容按 _blend 交叉淡化：标题(blend→0) ↔ 电量数字(blend→1)
        title_a = (1.0 - self._blend) if self.mode == "plug" else 0.0
        if title_a > 0.02:
            self._paint_title(p, w, h, accent, title_a)
        if self._blend > 0.02:
            self._paint_pct(p, w, h, accent, low, min(1.0, self._blend))
        p.end()

    def _paint_title(self, p, w, h, accent, alpha):
        if self._custom:            # 通用公告：自定义英文主标 + 中文副标
            cy = h / 2.0 - 6
            cc = QColor(C_TEXT)
            cc.setAlphaF(alpha)
            p.setPen(cc)
            f = QFont("Segoe UI")
            f.setPixelSize(17)
            f.setWeight(QFont.Weight.DemiBold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
            p.setFont(f)
            p.drawText(QRectF(0, cy - 18, w, 24),
                       Qt.AlignmentFlag.AlignCenter,
                       self._custom.get("en", ""))
            ca = QColor(accent)
            ca.setAlphaF(alpha)
            p.setPen(ca)
            f2 = QFont()
            f2.setPixelSize(12)
            f2.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 6)
            p.setFont(f2)
            p.drawText(QRectF(0, cy + 10, w, 18),
                       Qt.AlignmentFlag.AlignCenter,
                       self._custom.get("zh", ""))
            return
        cy = h / 2.0 - 6
        c = QColor(C_TEXT)
        c.setAlphaF(alpha)
        p.setPen(c)
        f = QFont("Segoe UI")
        f.setPixelSize(17)
        f.setWeight(QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(f)
        p.drawText(QRectF(0, cy - 18, w, 24),
                   Qt.AlignmentFlag.AlignCenter, "SUPER CHARGE MODE")

        ca = QColor(accent)
        ca.setAlphaF(alpha)
        p.setPen(ca)
        f2 = QFont()
        f2.setPixelSize(12)
        f2.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 8)
        p.setFont(f2)
        p.drawText(QRectF(0, cy + 10, w, 18),
                   Qt.AlignmentFlag.AlignCenter, "超充模式")

    def _paint_pct(self, p, w, h, accent, low, alpha):
        if self._custom:            # 通用公告：中文小标 + 主内容 + 副行
            cc = self._custom
            cs = QColor(C_SUB)
            cs.setAlphaF(alpha)
            p.setPen(cs)
            ft = QFont()
            ft.setPixelSize(9)
            ft.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
            p.setFont(ft)
            p.drawText(QRectF(0, h * 0.12, w, 14),
                       Qt.AlignmentFlag.AlignCenter, cc.get("zh", ""))

            ct = QColor(C_TEXT)
            ct.setAlphaF(alpha)
            p.setPen(ct)
            fv = QFont(MONO_FONT)
            fv.setPixelSize(int(round(19 + 5 * alpha)))
            fv.setWeight(QFont.Weight.DemiBold)
            p.setFont(fv)
            p.drawText(QRectF(0, h * 0.27, w, 32),
                       Qt.AlignmentFlag.AlignCenter, cc.get("value", ""))

            sub = cc.get("sub", "")
            if sub:
                csub = QColor(C_SUB)
                csub.setAlphaF(alpha)
                p.setPen(csub)
                fs = QFont()
                fs.setPixelSize(10)
                p.setFont(fs)
                p.drawText(QRectF(0, h * 0.62, w, 16),
                           Qt.AlignmentFlag.AlignCenter, sub)

            ca = QColor(accent)
            ca.setAlphaF(alpha * 0.9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ca)
            p.drawRoundedRect(QRectF(w / 2 - 60, h - 13, 120, 3), 1.5, 1.5)
            return
        # 小标签
        c = QColor(C_SUB)
        c.setAlphaF(alpha)
        p.setPen(c)
        ft = QFont()
        ft.setPixelSize(9)
        ft.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        p.setFont(ft)
        tag = "正在充电 · AC POWER" if self.mode == "plug" else "外接电源已断开"
        p.drawText(QRectF(0, h * 0.16, w, 14),
                   Qt.AlignmentFlag.AlignCenter, tag)

        # 大号百分比
        base = QColor(C_LOW) if low else QColor(C_TEXT)
        base.setAlphaF(alpha)
        p.setPen(base)
        f = QFont(MONO_FONT)
        # 数字随淡化微微放大，过渡更“长出来”而不是硬切
        f.setPixelSize(int(round(24 + 6 * alpha)))
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        # 超充(插电)显示到 0.01% 并跳动，体现“还在猛充”；拔电显示整数即可
        pct_txt = (f"{self.pct:.2f}%" if self.mode == "plug"
                   else f"{self.pct:.0f}%")
        p.drawText(QRectF(0, h * 0.30, w, 34),
                   Qt.AlignmentFlag.AlignCenter, pct_txt)

        # 底部细电量条
        bar_w = 120.0
        bx = (w - bar_w) / 2.0
        by = h - 12
        p.setPen(Qt.PenStyle.NoPen)
        bgc = QColor(C_TRACK)
        bgc.setAlphaF(alpha)
        p.setBrush(bgc)
        p.drawRoundedRect(QRectF(bx, by, bar_w, 3), 1.5, 1.5)
        ca = QColor(accent)
        ca.setAlphaF(alpha)
        p.setBrush(ca)
        p.drawRoundedRect(QRectF(bx, by, max(3.0, bar_w * self.pct / 100.0), 3),
                          1.5, 1.5)


# ---------------------------------------------------------------------------
# Windows 通知镜像线程（轮询增量 → Qt 信号）
# ---------------------------------------------------------------------------

class MirrorThread(QThread):
    toast = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._poller = None

    def stop(self):
        self.requestInterruption()
        if self._poller is not None:
            self._poller._stop = True

    def run(self):
        wtl = _load("win_toast_listen")
        if wtl is None or not wtl.available():
            return
        poller = wtl.WindowsToastPoller(poll_interval=1.2)
        self._poller = poller
        while not self.isInterruptionRequested():
            for aumid, app, texts in poller.poll_once():
                if len(texts) == 1:
                    title, body = app, texts[0]
                else:
                    title, body = texts[0], " ".join(texts[1:])
                self.toast.emit({"app": app, "aumid": aumid,
                                 "title": title, "body": body})
            self.msleep(900)


# ---------------------------------------------------------------------------
# 系统开关监听（蓝牙 / Wi‑Fi / 网络 / 热点 → 灵动岛弹窗）
# ---------------------------------------------------------------------------

class SysStateThread(QThread):
    change = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._prev = {}

    def stop(self):
        self.requestInterruption()

    def run(self):
        ss = _load("sys_state")
        if ss is None:
            return
        idx = 0
        while not self.isInterruptionRequested():
            try:
                rs = ss.radio_states()
                for kind, label in ((ss.RADIO_BLUETOOTH, "bluetooth"),
                                    (ss.RADIO_WIFI, "wifi_radio")):
                    now = rs.get(kind)
                    if now is None:
                        continue
                    key = label
                    if key not in self._prev:
                        self._prev[key] = now       # 基线，只在之后报变化
                    elif now != self._prev[key]:
                        self._prev[key] = now
                        self.change.emit({"kind": key, "on": now})

                # 网络连接 + Wi‑Fi 名称 + 热点（每 ~2s 一次，netsh 略贵）
                if idx % 2 == 0:
                    ssid, has = ss.wlan_info()
                    net = ss.internet_up()
                    key = "internet"
                    if key not in self._prev:
                        self._prev[key] = net
                    elif net != self._prev[key]:
                        self._prev[key] = net
                        self.change.emit({"kind": key, "on": net, "ssid": ssid or ""})

                    hot = ss.hotspot_on()
                    key = "hotspot"
                    if hot is not None:             # None=读不到，保持上次避免误报
                        if key not in self._prev:
                            self._prev[key] = hot
                        elif hot != self._prev[key]:
                            self._prev[key] = hot
                            self.change.emit({"kind": key, "on": hot})
            except Exception:  # noqa: BLE001
                pass
            idx += 1
            self.msleep(1000)


# ---------------------------------------------------------------------------
# 媒体会话监听（SMTC）+ 音频状态监听（音量 / 设备连接）
# ---------------------------------------------------------------------------

class MediaThread(QThread):
    media = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._prev = None

    def stop(self):
        self.requestInterruption()

    def run(self):
        mw = _load("media_watch")
        if mw is None or not mw.available():
            return
        while not self.isInterruptionRequested():
            d = mw.snapshot()
            if d is not None:
                key = (d.get("playing"), d.get("title"), d.get("artist"))
                if key != self._prev:
                    self._prev = key
                    self.media.emit(d)
            self.msleep(1200)


class DriveThread(QThread):
    """U 盘/移动盘插拔：轮询盘符（不用原生事件钩子，稳）"""
    drive = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._prev = None

    def stop(self):
        self.requestInterruption()

    def run(self):
        ss = _load("sys_state")
        if ss is None:
            return
        while not self.isInterruptionRequested():
            cur = ss.removable_drives()
            if cur is not None:
                if self._prev is None:
                    self._prev = cur
                elif cur != self._prev:
                    for letter in cur:
                        if letter not in self._prev:
                            self.drive.emit({"arrival": True, "name": cur[letter]})
                    for letter in self._prev:
                        if letter not in cur:
                            self.drive.emit({"arrival": False,
                                             "name": self._prev[letter]})
                    self._prev = cur
            self.msleep(1500)


class AudioThread(QThread):
    volume = pyqtSignal(dict)
    devices = pyqtSignal(list, list)      # (新连接, 已断开)

    def __init__(self, parent=None):
        super().__init__(parent)

    def stop(self):
        self.requestInterruption()

    def run(self):
        au = _load("audio_state")
        if au is None or not au.available():
            return
        prev_vol = None
        prev_dev = None
        idx = 0
        while not self.isInterruptionRequested():
            v = au.volume()
            if v is not None:
                if prev_vol is not None and (
                        abs(v[0] - prev_vol[0]) >= 1 or v[1] != prev_vol[1]):
                    self.volume.emit({"pct": v[0], "muted": v[1]})
                prev_vol = v
            if idx % 3 == 0:
                d = au.active_devices()
                if d is not None:
                    if prev_dev is None:
                        prev_dev = d
                    elif d != prev_dev:
                        add = sorted(d - prev_dev)
                        rem = sorted(prev_dev - d)
                        if add or rem:
                            self.devices.emit(add, rem)
                        prev_dev = d
            idx += 1
            self.msleep(500)


# ---------------------------------------------------------------------------
# 开场动画（品牌卡 → 上移缩小到顶部胶囊 → 淡成监控岛）
# ---------------------------------------------------------------------------

class IntroMorph(QWidget):
    """开场：大号品牌卡在屏幕中部淡入，随后整体上移并缩成顶部胶囊大小，
    到位的瞬间把主胶囊淡入，自己淡出 —— 一条连续轨迹，不再“先关再开”断档。"""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_TITLE)

        self._on_show = None
        self._on_done = None
        self._revealed = False
        self._final = QRect()
        self._geom = None
        self._fade = None
        self.hide()

    # ---- 播放 ----
    def start(self, final_rect, on_show=None, on_done=None):
        self._on_show = on_show
        self._on_done = on_done
        self._revealed = False
        self._final = final_rect

        W0, H0 = 660, 320
        scr = QApplication.primaryScreen().availableGeometry()
        x = scr.x() + (scr.width() - W0) // 2
        y = scr.y() + (scr.height() - H0) // 2
        self.setGeometry(x, y, W0, H0)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self._fade_to(1.0, 520, self._after_in)

    def _after_in(self):
        QTimer.singleShot(720, self._start_morph)

    def _start_morph(self):
        if self._geom is not None:
            self._geom.stop()
            self._geom.deleteLater()
        a = QPropertyAnimation(self, b"geometry", self)
        a.setDuration(1320)
        a.setStartValue(self.geometry())
        a.setEndValue(self._final)
        a.setEasingCurve(QEasingCurve.Type.InOutCubic)
        a.finished.connect(self._after_morph)
        self._geom = a
        a.start()

    def _after_morph(self):
        # 到位即交付主胶囊（淡入），再让本卡淡出
        self._reveal()
        QTimer.singleShot(240, self._fade_out)

    def _reveal(self):
        if self._revealed:
            return
        self._revealed = True
        if self._on_show:
            self._on_show()

    def _fade_out(self):
        self._fade_to(0.0, 460, self._finish)

    def _finish(self):
        self.hide()
        # 不 deleteLater：离屏/部分环境在动画回调里销毁父窗口会崩，
        # 改为隐藏保留（由 App 持有引用，量小可忽略）
        cb = self._on_done
        self._on_done = None
        if cb:
            cb()

    def _fade_to(self, v, ms, cb):
        if self._fade is not None:
            self._fade.stop()
            self._fade.deleteLater()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(int(ms))
        a.setStartValue(self.windowOpacity())
        a.setEndValue(v)
        a.setEasingCurve(QEasingCurve.Type.OutCubic if v > 0
                         else QEasingCurve.Type.InCubic)
        if cb:
            a.finished.connect(cb)
        self._fade = a
        a.start()

    def skip(self):
        """点一下直接完成：交付主岛并收尾"""
        for a in (self._geom, self._fade):
            if a is not None:
                try:
                    a.stop()
                except Exception:
                    pass
        self._reveal()
        self.hide()
        # 注意：这里不 deleteLater —— 离屏下删除带活动动画父窗口会崩，
        # 隐藏保留由 App 持有引用即可，量小可忽略
        if self._on_done:
            self._on_done()

    def mousePressEvent(self, event):
        self.skip()
        event.accept()

    # ---- 绘制：文字随窗口缩小等比变小，随上移一路“收进去” ----
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = min(52.0, h * 0.5)

        rect = QRectF(1, 1, w - 2, h - 2)
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(C_BG_HI))
        grad.setColorAt(1.0, QColor(C_BG_LO))
        p.setPen(QPen(QColor(C_HAIR), 1))
        p.setBrush(grad)
        p.drawRoundedRect(rect, r, r)

        en_px = max(8, int(h * 0.16))
        zh_px = max(6, int(en_px * 0.42))

        # 顶部强调线（随宽度等比缩短，别在缩小时冲出圆角）
        line_w = max(20.0, w * 0.14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C_ACCENT))
        p.drawRoundedRect(QRectF(w / 2 - line_w / 2, max(8, h * 0.12),
                                 line_w, 2), 1, 1)

        block_h = en_px + 6 + zh_px
        ty = (h - block_h) / 2

        p.setPen(QColor(C_TEXT))
        f = QFont("Segoe UI")
        f.setPixelSize(en_px)
        f.setWeight(QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        p.setFont(f)
        p.drawText(QRectF(0, ty, w, en_px + 4),
                   Qt.AlignmentFlag.AlignCenter, APP_NAME_EN)

        p.setPen(QColor(C_SUB))
        f2 = QFont()
        f2.setPixelSize(zh_px)
        p.setFont(f2)
        p.drawText(QRectF(0, ty + en_px + 4, w, zh_px + 2),
                   Qt.AlignmentFlag.AlignCenter,
                   f"{APP_NAME_ZH} · {BETA_TAG}")
        p.end()


# ---------------------------------------------------------------------------
# 节日手写动画（画笔书写 → 停留 10s → 整幅缩放落到灵动岛上）
# ---------------------------------------------------------------------------

class HolidayOverlay(QWidget):
    """双击空格 提前结束停留并进入缩放；Esc 立即关闭；双击鼠标同空格。"""

    WRITE_EN = 2.5        # 英文书写时长（秒）
    WRITE_ZH = 1.8        # 中文书写时长
    GAP = 0.25            # 两行之间停顿
    SHRINK = 0.85         # 缩放落岛时长

    def __init__(self, en, zh, festive, target_rect, on_done=None):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_TITLE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._en, self._zh, self._festive = en, zh, festive
        self._target = target_rect
        self._on_done = on_done
        self._t0 = time.monotonic()
        self._hold_end = None
        self._shrink_t0 = None
        self._skip = False
        self._last_space = 0.0
        self._finished = False

        self.setGeometry(QApplication.primaryScreen().geometry())

        # 用大字号建文字轮廓，绘制时再按屏幕缩放（保证清晰 + 可裁剪出笔迹）
        self._path_en = self._make_path(en, 200, QFont.Weight.Bold, 4, "Segoe UI")
        self._path_zh = self._make_path(zh, 150, QFont.Weight.DemiBold, 10, "")

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @staticmethod
    def _make_path(text, px, weight, spacing, family):
        f = QFont(family) if family else QFont()
        f.setPixelSize(px)
        f.setWeight(weight)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
        path = QPainterPath()
        path.addText(0, 0, f, text)
        return path

    # ---------------- 时间线 ----------------
    def _tick(self):
        now = time.monotonic()
        if self._shrink_t0 is not None:
            if now - self._shrink_t0 >= self.SHRINK:
                self._finish()
            else:
                self.update()
            return
        if self._skip and self._hold_end is None:
            self._hold_end = now
        total = self.WRITE_EN + self.GAP + self.WRITE_ZH
        if self._hold_end is None and (now - self._t0) >= total:
            self._hold_end = now + HOLIDAY_HOLD
        if self._hold_end is not None and now >= self._hold_end:
            self._shrink_t0 = now
        self.update()

    def _progress(self):
        if self._skip or self._shrink_t0 is not None:
            return 1.0, 1.0
        el = time.monotonic() - self._t0
        pe = min(1.0, max(0.0, el / self.WRITE_EN))
        pz = min(1.0, max(0.0, (el - self.WRITE_EN - self.GAP) / self.WRITE_ZH))
        return 1 - (1 - pe) ** 2, 1 - (1 - pz) ** 2   # 收笔略缓，手感更顺

    def _begin_finish(self):
        if self._shrink_t0 is None and not self._finished:
            self._skip = True
            self._hold_end = time.monotonic()

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        self.close()
        cb = self._on_done
        self._on_done = None
        if cb:
            cb()

    # ---------------- 交互 ----------------
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            now = time.monotonic()
            if now - self._last_space <= 0.8:      # 两次空格 → 提前收
                self._last_space = 0.0
                self._begin_finish()
            else:
                self._last_space = now
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._finish()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self._begin_finish()
        event.accept()

    # ---------------- 绘制 ----------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(0, 0, 0, 230))

        if self._festive:
            self._paint_confetti(p, w, h)

        pe, pz = self._progress()
        if self._shrink_t0 is not None:
            s = min(1.0, (time.monotonic() - self._shrink_t0) / self.SHRINK)
            e = s * s * (3 - 2 * s)                     # smoothstep
            cx, cy = w / 2.0, h / 2.0
            tx = self._target.center().x()
            ty = self._target.center().y()
            p.save()
            p.translate(cx + (tx - cx) * e, cy + (ty - cy) * e)
            k = 1.0 - 0.86 * e
            p.scale(k, k)
            p.translate(-cx, -cy)
            p.setOpacity(max(0.0, 1.0 - e * 1.05))
            self._paint_words(p, w, h, pe, pz)
            p.restore()
        else:
            self._paint_words(p, w, h, pe, pz)
            self._paint_hint(p, w, h)
        p.end()

    def _layout(self, path, w, h, width_ratio, cy_ratio):
        b = path.boundingRect()
        k = (w * width_ratio) / max(1.0, b.width())
        bw, bh = b.width() * k, b.height() * k
        return b, k, (w - bw) / 2.0, h * cy_ratio - bh / 2.0, bw, bh

    def _paint_words(self, p, w, h, pe, pz):
        for path, prog, ratio, cyr in (
                (self._path_en, pe, 0.74, 0.42),
                (self._path_zh, pz, 0.46, 0.60)):
            if prog <= 0.001:
                continue
            b, k, x0, y0, bw, bh = self._layout(path, w, h, ratio, cyr)
            p.save()
            p.setClipRect(QRectF(x0 - 4, y0 - 14, bw * prog + 8, bh + 28))
            p.translate(x0 - b.x() * k, y0 - b.y() * k)
            p.scale(k, k)
            glow = QColor(C_ACCENT)
            glow.setAlpha(70)
            p.setPen(QPen(glow, 6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C_TEXT) if path is self._path_en
                       else QColor(C_ACCENT))
            p.drawPath(path)
            p.restore()

            if prog < 0.999:                           # 笔尖光点
                tip = QPointF(x0 + bw * prog, y0 + bh / 2.0)
                rg = QRadialGradient(tip, 26)
                c1 = QColor(C_ACCENT)
                c1.setAlpha(200)
                c2 = QColor(C_ACCENT)
                c2.setAlpha(0)
                rg.setColorAt(0.0, c1)
                rg.setColorAt(1.0, c2)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(rg)
                p.drawEllipse(tip, 26, 26)

    def _paint_confetti(self, p, w, h):
        t = time.monotonic() - self._t0
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(28):
            sx = (math.sin(i * 12.9898) * 43758.5453) % 1.0
            sy = (math.sin(i * 78.233) * 12345.6789) % 1.0
            x = sx * w
            y = (sy * h + t * (18 + (i % 5) * 6)) % h
            col = QColor(C_ACCENT) if i % 3 else QColor(C_TEXT)
            col.setAlpha(int(30 + 40 * (0.5 + 0.5 * math.sin(t * 2 + i))))
            p.setBrush(col)
            r = 2.0 + (i % 3)
            p.drawEllipse(QPointF(x, y), r, r)

    def _paint_hint(self, p, w, h):
        p.setPen(QColor(C_DIM))
        f = QFont()
        f.setPixelSize(11)
        p.setFont(f)
        p.drawText(QRectF(0, h - 54, w, 18),
                   Qt.AlignmentFlag.AlignCenter, "双击空格跳过 · Esc 关闭")
        if self._hold_end is not None:
            left = max(0.0, self._hold_end - time.monotonic())
            frac = min(1.0, left / HOLIDAY_HOLD)
            bar_w = w * 0.22
            x0 = (w - bar_w) / 2.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C_TRACK))
            p.drawRoundedRect(QRectF(x0, h - 30, bar_w, 3), 1.5, 1.5)
            p.setBrush(QColor(C_ACCENT))
            p.drawRoundedRect(QRectF(x0, h - 30, bar_w * frac, 3), 1.5, 1.5)


# ---------------------------------------------------------------------------
# 设置窗口（集中管理所有开关，终末地 HUD 风格）
# ---------------------------------------------------------------------------

class SettingsWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle(f"{APP_TITLE} · 设置")
        self.setWindowIcon(app.icon)
        self.setObjectName("settings")
        self.setStyleSheet(f"""
            QWidget#settings {{ background: {C_BG_LO}; }}
            QLabel {{ color: {C_TEXT}; background: transparent; }}
            QGroupBox {{
                color: {C_ACCENT};
                border: 1px solid {C_HAIR};
                border-radius: 10px;
                margin-top: 14px;
                padding: 10px 12px 8px 12px;
                font-size: 12px;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                letter-spacing: 1px;
            }}
            QCheckBox {{
                color: {C_TEXT};
                font-size: 12px;
                spacing: 10px;
                padding: 5px 0;
            }}
            QCheckBox::indicator {{
                width: 15px; height: 15px;
                border: 1px solid {C_HAIR};
                border-radius: 4px;
                background: rgba(255,255,255,0.05);
            }}
            QCheckBox::indicator:hover {{ border-color: {C_ACCENT}; }}
            QCheckBox::indicator:checked {{
                background: {C_ACCENT};
                border-color: {C_ACCENT};
            }}
            QCheckBox::indicator:disabled {{
                border-color: #2a2a2a;
                background: rgba(255,255,255,0.02);
            }}
            QCheckBox:disabled {{ color: {C_DIM}; }}
            QPushButton {{
                background: rgba(255,255,255,0.06);
                color: {C_TEXT};
                border: 1px solid {C_HAIR};
                border-radius: 8px;
                padding: 7px 12px;
                font-size: 12px;
            }}
            QPushButton:hover {{ border-color: {C_ACCENT}; color: {C_ACCENT}; }}
            QPushButton:pressed {{ background: rgba(56,217,200,0.18); }}
            QComboBox {{
                background: rgba(255,255,255,0.06);
                color: {C_TEXT};
                border: 1px solid {C_HAIR};
                border-radius: 8px;
                padding: 6px 10px;
                font-size: 12px;
            }}
            QComboBox:hover {{ border-color: {C_ACCENT}; }}
            QComboBox:disabled {{ color: {C_DIM}; border-color: #2a2a2a; }}
            QComboBox::drop-down {{ border: none; width: 20px; }}
            QComboBox QAbstractItemView {{
                background: {C_BG_HI};
                color: {C_TEXT};
                border: 1px solid {C_HAIR};
                selection-background-color: rgba(56,217,200,0.25);
                outline: none;
            }}
        """)

        # 内容放进滚动区：以后加设置项也不会把小屏撑爆
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
            QScrollBar::handle:vertical {
                background: rgba(255,255,255,0.18);
                border-radius: 4px;
                min-height: 24px;
            }
            QScrollBar::handle:vertical:hover { background: rgba(56,217,200,0.55); }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        panel = QWidget()
        panel.setStyleSheet("background: transparent;")
        scroll.setWidget(panel)
        root = QVBoxLayout(panel)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        title = QLabel(APP_TITLE)
        title.setStyleSheet(
            f"color: {C_TEXT}; font-size: 17px; font-weight: 700;"
        )
        sub = QLabel(f"设置 · {version_text()}")
        sub.setStyleSheet(f"color: {C_DIM}; font-size: 11px;")
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(title)
        head.addWidget(sub)
        root.addLayout(head)

        # ---- 显示 ----
        g1 = self._group("显示")
        self.chk_glass = self._check(g1, "液态玻璃效果",
                                     app.glass_on, app._set_glass)
        self.chk_fullhide = self._check(g1, "全屏时自动隐藏",
                                        app.fullhide_on, app._set_fullhide)
        root.addWidget(g1)

        # ---- 通知 ----
        g2 = self._group("通知")
        self.chk_mirror = self._check(g2, "镜像 Windows 通知",
                                      app.mirror is not None, app._set_mirror)
        if not app.mirror_available():
            self.chk_mirror.setEnabled(False)
            self.chk_mirror.setToolTip("需安装 winrt-Windows.UI.Notifications 等包")
        self.chk_sys = self._check(g2, "系统开关提示（蓝牙 / Wi‑Fi / 网络 / 热点）",
                                   app.syswatch is not None, app._set_syswatch)
        root.addWidget(g2)

        # ---- 媒体 ----
        g3 = self._group("媒体")
        self.chk_media = self._check(g3, "媒体控制 + 切歌",
                                     app.media_on, app._set_media)
        if not app.media_available():
            self.chk_media.setEnabled(False)
            self.chk_media.setToolTip("需安装 winrt-Windows.Media.Control")
        self.chk_volume = self._check(g3, "音量提示 + 设备连接",
                                      app.volume_on, app._set_volume)
        if not app.audio_available():
            self.chk_volume.setEnabled(False)
            self.chk_volume.setToolTip("需安装 pycaw")
        root.addWidget(g3)

        # ---- 电池 ----
        g_bat = self._group("电池")
        bat_row = QHBoxLayout()
        bat_row.setSpacing(8)
        self.bat_swatch = QLabel()
        self.bat_swatch.setFixedSize(22, 22)
        bat_row.addWidget(self.bat_swatch)
        self.btn_bat_color = QPushButton("电池显示颜色…")
        self.btn_bat_color.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bat_color.clicked.connect(self._pick_battery_color)
        bat_row.addWidget(self.btn_bat_color, 1)
        b_bat_reset = QPushButton("恢复默认")
        b_bat_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        b_bat_reset.clicked.connect(lambda: self.app.set_battery_color(None))
        bat_row.addWidget(b_bat_reset)
        g_bat.layout().addLayout(bat_row)
        bat_hint = QLabel("电量百分比与电池图标颜色；低电量（≤20%）仍以红色警示")
        bat_hint.setStyleSheet(
            f"color: {C_DIM}; font-size: 10px; background: transparent;"
        )
        bat_hint.setWordWrap(True)
        g_bat.layout().addWidget(bat_hint)
        root.addWidget(g_bat)
        self._update_battery_swatch()

        # ---- 启动 ----
        g4 = self._group("启动")
        self.chk_auto = self._check(g4, "开机自启",
                                    autostart_enabled(), set_autostart)
        root.addWidget(g4)

        # ---- 节日（自选展示） ----
        g6 = self._group("节日")
        g6lay = g6.layout()

        self.chk_holiday_custom = QCheckBox("自选节日（忽略日期，启动时播放所选）")
        self.chk_holiday_custom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_holiday_custom.setChecked(bool(getattr(app, "holiday_custom",
                                                       False)))
        g6lay.addWidget(self.chk_holiday_custom)

        self.combo_holiday = QComboBox()
        self.combo_holiday.setCursor(Qt.CursorShape.PointingHandCursor)
        for (mm, dd), (en, zh, _f) in sorted(HOLIDAYS.items()):
            self.combo_holiday.addItem(f"{mm:02d}-{dd:02d}　{zh}（{en}）",
                                       f"{mm}-{dd}")
        cur = self.combo_holiday.findData(getattr(app, "holiday_key", ""))
        if cur >= 0:
            self.combo_holiday.setCurrentIndex(cur)
        self.combo_holiday.setEnabled(self.chk_holiday_custom.isChecked())
        g6lay.addWidget(self.combo_holiday)

        b_play_pick = QPushButton("播放所选节日")
        b_play_pick.setCursor(Qt.CursorShape.PointingHandCursor)
        b_play_pick.clicked.connect(app.preview_selected_holiday)
        g6lay.addWidget(b_play_pick)

        self.chk_holiday_custom.toggled.connect(self._on_holiday_custom)
        self.combo_holiday.currentIndexChanged.connect(self._on_holiday_key)
        root.addWidget(g6)

        # ---- 关于（版本信息） ----
        g5 = self._group("关于")
        g5lay = g5.layout()
        running = "打包 exe" if getattr(sys, "frozen", False) else "源码运行"
        for text, dim in (
            (APP_TITLE, False),
            (f"版本　{version_text()}", False),
            (f"运行环境　Python {platform.python_version()} · "
             f"Qt {QT_VERSION_STR} · PyQt {PYQT_VERSION_STR}", True),
            (f"运行方式　{running}", True),
        ):
            lab = QLabel(text)
            lab.setStyleSheet(
                f"color: {C_DIM if dim else C_TEXT}; font-size: 11px;"
                " background: transparent;"
            )
            g5lay.addWidget(lab)
        b_update = QPushButton("检查更新")
        b_update.setToolTip("从 GitHub Pages 的 DawnOS APT 仓库检查最新版本")
        b_update.setCursor(Qt.CursorShape.PointingHandCursor)
        b_update.clicked.connect(app.check_updates)
        g5lay.addWidget(b_update)
        self.b_update = b_update
        self.update_status = QLabel("")
        self.update_status.setWordWrap(True)
        self.update_status.setStyleSheet(
            f"color: {C_DIM}; font-size: 11px; background: transparent;"
        )
        g5lay.addWidget(self.update_status)
        self.set_update_status(
            getattr(app, "update_message", f"当前版本 {version_text()}"),
            getattr(app, "update_kind", "info"),
        )
        if getattr(app, "_update_checking", False):
            self.set_update_busy(True)
        root.addWidget(g5)

        # ---- 按钮 ----
        row = QHBoxLayout()
        row.setSpacing(8)
        b_test = QPushButton("发送测试消息")
        b_test.clicked.connect(app.send_test_notification)
        b_intro = QPushButton("播放开场动画")
        b_intro.clicked.connect(app.replay_intro)
        b_holiday = QPushButton("节日动画")
        b_holiday.clicked.connect(lambda: app.play_holiday(preview=True))
        b_charge = QPushButton("超充动画演示")
        b_charge.clicked.connect(app._demo_charge)
        b_reset = QPushButton("重置节日记录")
        b_reset.clicked.connect(app.reset_holiday_record)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.close)
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        for b in (b_test, b_intro, b_holiday):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        for b in (b_charge, b_reset, b_close):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row2.addWidget(b)
        root.addLayout(row)
        root.addLayout(row2)

        # 打开时居中：宽度固定 440，高度自适应但不超屏幕 90%（超出则滚动）
        self.setFixedWidth(440)
        scr = QApplication.primaryScreen().availableGeometry()
        need = panel.sizeHint().height()
        self.setFixedHeight(max(320, min(need, int(scr.height() * 0.9))))
        self.move(scr.center().x() - self.width() // 2,
                  scr.center().y() - self.height() // 2)

        # 外部状态变化时自动回读（不反向触发开关）
        self._sync = QTimer(self)
        self._sync.setInterval(500)
        self._sync.timeout.connect(self._refresh)
        self._sync.start()

    # ---- 小组件 ----
    @staticmethod
    def _group(text):
        g = QGroupBox(text)
        lay = QVBoxLayout(g)
        lay.setContentsMargins(12, 8, 12, 10)
        lay.setSpacing(2)
        return g

    @staticmethod
    def _check(group, text, checked, on_toggle):
        chk = QCheckBox(text)
        chk.setChecked(bool(checked))
        chk.setCursor(Qt.CursorShape.PointingHandCursor)
        chk.toggled.connect(on_toggle)
        group.layout().addWidget(chk)
        return chk

    # ---- 版本检查 ----
    def set_update_busy(self, busy):
        self.b_update.setEnabled(not busy)
        self.b_update.setText("正在检查…" if busy else "检查更新")

    def set_update_status(self, text, kind="info"):
        color = {"ok": C_ACCENT, "accent": C_ACCENT,
                 "error": C_LOW}.get(kind, C_DIM)
        self.update_status.setText(str(text))
        self.update_status.setStyleSheet(
            f"color: {color}; font-size: 11px; background: transparent;"
        )

    # ---- 电池颜色 ----
    def _update_battery_swatch(self):
        color = getattr(self.app, "battery_color", None) or C_ACCENT
        self.bat_swatch.setStyleSheet(
            f"background: {color}; border: 1px solid {C_HAIR};"
            " border-radius: 5px;"
        )

    def _pick_battery_color(self):
        cur = QColor(getattr(self.app, "battery_color", None) or C_ACCENT)
        c = QColorDialog.getColor(cur, self, "选择电池显示颜色")
        if c.isValid():
            self.app.set_battery_color(c.name())
            self._update_battery_swatch()

    # ---- 节日自选 ----
    def _on_holiday_custom(self, on):
        self.combo_holiday.setEnabled(bool(on))
        self.app.set_holiday_custom(bool(on), self.combo_holiday.currentData())

    def _on_holiday_key(self, _idx):
        self.app.set_holiday_custom(self.chk_holiday_custom.isChecked(),
                                    self.combo_holiday.currentData())

    def _refresh(self):
        pairs = (
            (self.chk_glass, self.app.glass_on),
            (self.chk_fullhide, self.app.fullhide_on),
            (self.chk_mirror, self.app.mirror is not None),
            (self.chk_sys, self.app.syswatch is not None),
            (self.chk_media, self.app.media_on),
            (self.chk_volume, self.app.volume_on),
            (self.chk_auto, autostart_enabled()),
        )
        for chk, val in pairs:
            if chk.isEnabled() and chk.isChecked() != bool(val):
                chk.blockSignals(True)
                chk.setChecked(bool(val))
                chk.blockSignals(False)

        # 节日自选状态回读（不反向触发）
        if self.chk_holiday_custom.isChecked() != bool(self.app.holiday_custom):
            self.chk_holiday_custom.blockSignals(True)
            self.chk_holiday_custom.setChecked(bool(self.app.holiday_custom))
            self.chk_holiday_custom.blockSignals(False)
            self.combo_holiday.setEnabled(bool(self.app.holiday_custom))
        i = self.combo_holiday.findData(self.app.holiday_key)
        if i >= 0 and i != self.combo_holiday.currentIndex():
            self.combo_holiday.blockSignals(True)
            self.combo_holiday.setCurrentIndex(i)
            self.combo_holiday.blockSignals(False)
        self._update_battery_swatch()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if getattr(self, "_sync", None) is not None:
            self._sync.stop()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# 应用编排
# ---------------------------------------------------------------------------

class DawnIslandApp:
    def __init__(self, qapp):
        self.qapp = qapp
        self.quitting = False
        self.monitor = MonitorThread()
        self.last = {}
        self.banner = None
        self.banner_active = False
        self.notif_queue = deque()
        self.mirror = None
        self.syswatch = None
        self.settings_win = None
        self.holiday_win = None
        self._update_thread = None
        self._update_checking = False
        self.update_message = f"当前版本 {version_text()} · 点击按钮检查更新"
        self.update_kind = "info"
        # 节日自选（持久化在 settings.json）
        self.cfg = load_config()
        self.holiday_custom = bool(self.cfg.get("holiday_custom", False))
        self.holiday_key = str(self.cfg.get("holiday_key") or "9-17")
        # 电池显示颜色（持久化；None = 默认配色）
        self.battery_color = self._clean_color(self.cfg.get("battery_color"))
        self.media_thread = None
        self.audio_thread = None
        self.drive_thread = None
        self._last_media_title = None
        self._last_bt_dev = None
        self._user_hidden = False
        self._fs_hidden = False
        self.media_on = True
        self.volume_on = True
        self.device_on = True
        self.fullhide_on = True

        font_family = (qapp.font().family() or "Microsoft YaHei UI")
        self.ui_font = QFont(font_family, 11)

        self.icon = load_icon()
        qapp.setWindowIcon(self.icon)

        self.pill = PillWindow(self.icon)
        self.banner = NotificationBanner(self.ui_font)
        self.battery = BatteryPill(self.icon)
        self.battery.set_color(self.battery_color)
        self.charge = ChargePopup()
        self.osd = VolumeOsd()
        self.charge_active = False
        self._pending_charge = None
        self._battery_ready = False
        self._plug_prev = None
        self._battery_prev_pct = None
        self.glass_on = False

        self._bind_pill()
        self._build_tray()
        self.monitor.data_ready.connect(self._on_data)
        self.monitor.start()
        qapp.aboutToQuit.connect(self._shutdown)

        # 默认开启 Windows 通知镜像（可用时）
        self._set_mirror(True)
        # 系统开关提示（蓝牙 / Wi‑Fi / 网络 / 热点）
        self._set_syswatch(True)
        # 媒体控制条 / 音量 OSD / 设备连接提示 / 全屏自动隐藏
        self._set_media(True)
        self._set_volume(True)
        self._fs_timer = QTimer()
        self._fs_timer.setInterval(1200)
        self._fs_timer.timeout.connect(self._check_fullscreen)
        self._fs_timer.start()
        # 外接显示屏 连接/断开 → 复用超充模板动画
        self._screen_pending = None
        self._screen_timer = QTimer()
        self._screen_timer.setSingleShot(True)
        self._screen_timer.setInterval(1100)     # 抖一下再报，避开系统连发事件
        self._screen_timer.timeout.connect(self._emit_screen_event)
        try:
            inst = QApplication.instance()
            inst.screenAdded.connect(self._on_screen_added)
            inst.screenRemoved.connect(self._on_screen_removed)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _clean_color(value):
        c = QColor(str(value)) if value else QColor()
        return c.name() if c.isValid() else None

    # ---------------- 胶囊 ----------------
    def _bind_pill(self):
        self.pill._on_intro = self.replay_intro
        self.pill._on_hide = self.hide_pill
        self.pill._on_quit = self.quit
        self.pill._on_close = self._pill_close_event
        self.pill._on_moved = self._pill_moved
        self.pill._on_media = self._media_control
        self.pill._on_hotspot = self._open_hotspot
        self.pill._on_screenshot = self._screenshot

    def _pill_moved(self):
        if self.banner_active and self.banner.isVisible():
            self.banner.anchor_to(self.pill)
        if self._battery_ready and self.battery.isVisible():
            self._place_battery()

    def _place_battery(self):
        """把电量胶囊摆到主胶囊右侧（放不下就放左侧），跟随主胶囊"""
        if not self.battery.isVisible():
            return
        scr = QApplication.primaryScreen().availableGeometry()
        gap = 14
        bw = self.battery.width()
        x = self.pill.x() + self.pill.width() + gap
        if x + bw > scr.right():
            x = self.pill.x() - gap - bw
        x = max(scr.left(), min(x, scr.right() - bw))
        y = self.pill.y() + (self.pill.height() - self.battery.height()) // 2
        self.battery.move(x, y)

    def _pill_close_event(self, event):
        if self.quitting:
            event.accept()
            return
        event.ignore()
        self.hide_pill()

    def _pill_rect(self):
        scr = QApplication.primaryScreen().availableGeometry()
        return QRect(
            scr.x() + (scr.width() - self.pill.width()) // 2,
            scr.y() + 16,
            self.pill.width(), self.pill.height(),
        )

    def _place_pill(self):
        r = self._pill_rect()
        self.pill.move(r.x(), r.y())

    def _fade_pill_in(self, ms=400):
        if hasattr(self, "_pill_fade") and self._pill_fade is not None:
            self._pill_fade.stop()
            self._pill_fade.deleteLater()
        self.pill.setWindowOpacity(0.0)
        a = QPropertyAnimation(self.pill, b"windowOpacity", self.pill)
        a.setDuration(ms)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.Type.OutCubic)
        a.finished.connect(lambda: self.pill.setWindowOpacity(1.0))
        self._pill_fade = a
        a.start()

    def show_pill(self, fade=False):
        self._place_pill()
        self.pill.show()
        self.pill.raise_()
        self.pill.activateWindow()
        if self.glass_on:
            self.pill._apply_blur()
        if fade:
            self._fade_pill_in()
        else:
            self.pill.setWindowOpacity(1.0)
        if self._battery_ready:
            self.battery.show()
            self._place_battery()
        self._pump_banner()   # 若隐藏期间攒了消息，恢复显示后补播
        if getattr(self, "_bench", False) and not getattr(self, "_bench_done", False):
            self._bench_done = True
            try:
                path = os.path.join(os.environ.get("TEMP", "."),
                                    "dawn_startup.txt")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(f"{(time.monotonic() - T0) * 1000:.0f} ms\n")
            except Exception:  # noqa: BLE001
                pass
            QTimer.singleShot(150, self.quit)

    def hide_pill(self, user=False):
        if user:
            self._user_hidden = True
        self.pill.hide()
        self.battery.hide()
        self.osd.hide()
        self._pending_charge = None
        if self.banner_active:
            self.banner.dismiss_now()
        if self.charge_active:
            self.charge.cancel()

    def toggle_pill(self):
        if self.pill.isVisible():
            self.hide_pill(user=True)      # 手动隐藏：全屏退出后也不自动弹回
        else:
            self._user_hidden = False
            self._fs_hidden = False
            self.show_pill()

    def replay_intro(self):
        self._play_intro()

    def open_settings(self):
        """打开设置窗口（已在则前置），打开即居中"""
        try:
            if self.settings_win is not None and self.settings_win.isVisible():
                self.settings_win.raise_()
                self.settings_win.activateWindow()
                return
        except RuntimeError:
            self.settings_win = None
        self.settings_win = SettingsWindow(self)
        self.settings_win.show()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    # ---------------- 版本检查 ----------------
    def _set_update_ui(self, message=None, kind="info", busy=None):
        if message is not None:
            self.update_message = str(message)
            self.update_kind = kind
        win = self.settings_win
        if win is None:
            return
        try:
            if message is not None:
                win.set_update_status(message, kind)
            if busy is not None:
                win.set_update_busy(bool(busy))
        except RuntimeError:
            self.settings_win = None

    def check_updates(self):
        """从 GitHub Pages APT 仓库检查 dawnos-island 是否有新版本。"""
        if self._update_checking:
            return
        if self._update_thread is not None and self._update_thread.isRunning():
            return
        self._update_checking = True
        self._set_update_ui("正在检查更新…", "info", busy=True)
        thread = UpdateCheckThread()
        self._update_thread = thread
        thread.result_ready.connect(self._on_update_result)
        thread.finished.connect(self._on_update_thread_finished)
        try:
            thread.start()
        except Exception as exc:  # noqa: BLE001
            self._update_checking = False
            self._update_thread = None
            self._set_update_ui(f"检查更新失败：{exc}", "error", busy=False)

    def _on_update_result(self, result):
        self._update_checking = False
        if not result.get("ok"):
            self._set_update_ui(
                f"检查更新失败：{result.get('error', '未知错误')}",
                "error", busy=False,
            )
            return
        latest_pkg = result.get("package_version", "")
        latest_app = result.get("app_version", "")
        if latest_app and version_is_newer(latest_app, APP_VERSION):
            msg = f"发现新版本 {latest_app}（当前 {version_text()}）"
            if latest_pkg:
                msg += f" · 软件包 {latest_pkg}"
            self._set_update_ui(msg, "accent", busy=False)
            self.notify(
                APP_NAME_ZH,
                f"发现新版本 {latest_app}",
                f"当前 {version_text()}。请通过系统软件更新获取新版本。",
            )
        else:
            msg = f"已是最新版本 · {version_text()}"
            if latest_pkg:
                msg += f"（最新软件包 {latest_pkg}）"
            self._set_update_ui(msg, "ok", busy=False)

    def _on_update_thread_finished(self):
        thread = self._update_thread
        if thread is not None and not thread.isRunning():
            self._update_thread = None

    # ---------------- 节日手写动画 ----------------
    def play_holiday(self, preview=False, date=None):
        """播放节日动画。
        preview=True：没有节日时用生日样例演示；
        date="9-17"：强制播放指定日期的节日（方便随时复现）。"""
        if self.holiday_win is not None:
            return
        info = None
        if date:
            try:
                mm, dd = str(date).replace("/", "-").split("-")[:2]
                info = HOLIDAYS.get((int(mm), int(dd)))
            except Exception:  # noqa: BLE001
                info = None
        if info is None:
            info = holiday_today()
        if info is None:
            if not preview:
                return
            info = ("HAPPY BIRTHDAY", "生日快乐", True)
        en, zh, festive = info
        # 播放标记（排查用）：%TEMP%\dawn_holiday_last.txt
        try:
            with open(os.path.join(os.environ.get("TEMP", "."),
                                   "dawn_holiday_last.txt"),
                      "w", encoding="utf-8") as f:
                f.write(f"{en}|{zh}|{datetime.now():%Y-%m-%d %H:%M:%S}\n")
        except Exception:  # noqa: BLE001
            pass
        self._holiday_pill_was_visible = self.pill.isVisible()
        self.holiday_win = HolidayOverlay(
            en, zh, festive, self.pill.frameGeometry(),
            on_done=self._on_holiday_done,
        )
        self.holiday_win.show()
        self.holiday_win.raise_()
        self.holiday_win.activateWindow()
        self.holiday_win.setFocus()

    def set_holiday_custom(self, on, key=None):
        """自选节日开关 / 选中的节日（持久化）"""
        self.holiday_custom = bool(on)
        if key:
            self.holiday_key = str(key)
        self.cfg["holiday_custom"] = self.holiday_custom
        self.cfg["holiday_key"] = self.holiday_key
        save_config(self.cfg)

    def preview_selected_holiday(self):
        """播放当前选中的节日（忽略日期）"""
        self.play_holiday(preview=True, date=self.holiday_key)

    def _maybe_play_holiday(self):
        """启动时的节日播放逻辑：
        - 勾了“自选节日” → 每次启动都播所选节日（方便展示）
        - 否则按当天日期，且当天只播一次"""
        if self.holiday_custom:
            try:
                mm, dd = str(self.holiday_key).split("-")[:2]
                info = HOLIDAYS.get((int(mm), int(dd)))
            except Exception:  # noqa: BLE001
                info = None
            if info:
                self.play_holiday(preview=True, date=self.holiday_key)
                return
        if holiday_today() and not holiday_played_today():
            self.play_holiday()
            mark_holiday_played()

    def _handle_ipc(self):
        """第二个实例发来的指令：show / holiday:9-17 / charge"""
        srv = _single_server
        if srv is None:
            return
        conn = srv.nextPendingConnection()
        if conn is None:
            return
        try:
            data = bytes(conn.readAll()).decode("utf-8", "ignore").strip()
        except Exception:  # noqa: BLE001
            data = ""
        try:
            conn.disconnectFromServer()
        except Exception:  # noqa: BLE001
            pass
        if data.startswith("holiday"):
            _, _, d = data.partition(":")
            self.play_holiday(preview=True, date=(d or None))
        elif data == "charge":
            self._demo_charge()
        else:
            self.show_pill()

    def reset_holiday_record(self):
        """把“已播日期”改写成过去日期（不删文件），下次启动遇到节日会重新播放"""
        try:
            os.makedirs(os.path.dirname(HOLIDAY_STATE), exist_ok=True)
            with open(HOLIDAY_STATE, "w", encoding="utf-8") as f:
                f.write("1970-01-01")
        except Exception:  # noqa: BLE001
            pass
        self.notify("节日", "已重置节日播放记录",
                    "下次启动若遇到节日会重新播放")

    def _on_holiday_done(self):
        self.holiday_win = None
        if getattr(self, "_holiday_pill_was_visible", True) and \
                not self.quitting:
            self.show_pill()
        self._pump_banner()

    def _play_intro(self):
        self.hide_pill()
        self._intro = IntroMorph()
        self._intro.start(
            final_rect=self._pill_rect(),
            on_show=self._intro_reveal_pill,
            on_done=self._intro_finished,
        )

    def _intro_reveal_pill(self):
        if not self.quitting:
            self.show_pill(fade=True)

    def _intro_finished(self):
        self._intro = None
        self._maybe_play_holiday()      # 今天是节日且没播过 → 接着播

    # ---------------- 消息横幅队列 ----------------
    def notify(self, app, title, body=""):
        self.notif_queue.append((app, title, body))
        while len(self.notif_queue) > 5:
            self.notif_queue.popleft()
        self._pump_banner()

    def _pump_banner(self):
        # 胶囊不可见或正在播超充动画时先不发（消息留在队列，之后补播）
        if (self.banner_active or self.charge_active
                or not self.notif_queue or not self.pill.isVisible()):
            return
        app, title, body = self.notif_queue.popleft()
        self.banner_active = True
        dur = min(8000, max(4200, 3200 + len(title + body)))
        item = {"app": app, "title": title, "body": body}
        self.banner.play(item, self.pill, dur, on_finish=self._on_banner_done)

    def _on_banner_done(self):
        self.banner_active = False
        self._pump_banner()

    # ---------------- 电池显示颜色 ----------------
    def set_battery_color(self, color=None):
        """设置电池显示颜色（None = 恢复默认），并持久化到 settings.json"""
        self.battery_color = self._clean_color(color)
        if self.battery_color:
            self.cfg["battery_color"] = self.battery_color
        else:
            self.cfg.pop("battery_color", None)
        save_config(self.cfg)
        self.battery.set_color(self.battery_color)
        win = self.settings_win
        if win is not None:
            try:
                win._update_battery_swatch()
            except Exception:  # noqa: BLE001
                pass

    # ---------------- 电量 / zmd 超充动画 ----------------
    def _check_plug_edge(self, plug, pct):
        """监测 AC 插拔边沿：变化才触发动画（首次采样只记基线）"""
        if self._plug_prev is None:
            self._plug_prev = plug
            return
        if plug != self._plug_prev:
            self._plug_prev = plug
            self._trigger_charge(plug, pct)

    def _check_battery_alerts(self, pct, plug):
        """低电量 / 充满 的阈值提醒：只在穿越阈值时提醒一次，不重复刷屏"""
        prev = self._battery_prev_pct
        self._battery_prev_pct = pct
        if prev is None:
            # 基线：开机时就已经是低电量 → 补提醒一次
            if pct <= LOW_BATTERY_PCT:
                self.notify(APP_NAME_ZH, "电量偏低",
                            f"当前仅剩 {pct:.0f}%，建议尽快接入电源。")
            return
        if pct <= LOW_BATTERY_PCT and prev > LOW_BATTERY_PCT:
            self.notify(APP_NAME_ZH, "进入低电量模式",
                        f"电量已降至 {pct:.0f}%，建议尽快充电。")
        if plug and pct >= FULL_CHARGE_PCT and prev < FULL_CHARGE_PCT:
            self.notify(APP_NAME_ZH, "电池已充满",
                        f"电量 {pct:.0f}%，可以拔掉电源了。")

    def _trigger_charge(self, plug, pct):
        if not self.pill.isVisible():
            return
        if self.charge_active:
            self._pending_charge = (plug, pct)   # 动画中又插拔 → 暂存，播完补
            return
        if self.banner_active:
            self.banner.dismiss_now()
        self._pending_charge = None
        self.charge_active = True
        cx = self.pill.x() + (self.pill.width() - self.charge.W) // 2
        cy = self.pill.frameGeometry().bottom() + 6
        self.charge.play(plug, pct, cx, cy, on_done=self._on_charge_done)

    def _on_charge_done(self):
        self.charge_active = False
        pending = self._pending_charge
        self._pending_charge = None
        if pending:
            self._trigger_charge(*pending)
        else:
            self._pump_banner()

    def _demo_charge(self):
        pct = self.last.get("battery")
        if pct is None and psutil is not None:
            try:
                b = psutil.sensors_battery()
                pct = b.percent if b else None
            except Exception:
                pct = None
        if pct is None:
            pct = 100.0     # 无电池的台式机/主机：用满电超充动画演示
        if not self.pill.isVisible():
            self.show_pill()
        self._trigger_charge(True, pct)

    # ---------------- Windows 通知镜像 ----------------
    def _set_mirror(self, enabled):
        if self.mirror_available():
            if enabled and (self.mirror is None or not self.mirror.isRunning()):
                self.mirror = MirrorThread(self.qapp)
                self.mirror.toast.connect(self._on_mirror_toast)
                self.mirror.start()
            elif not enabled and self.mirror is not None:
                self.mirror.stop()
                self.mirror.wait(2500)
                self.mirror = None
        if getattr(self, "act_mirror", None) is not None:
            self.act_mirror.setChecked(self.mirror is not None)

    @staticmethod
    def mirror_available():
        wtl = _load("win_toast_listen")
        return bool(wtl is not None and wtl.available())

    @staticmethod
    def media_available():
        mw = _load("media_watch")
        return bool(mw is not None and mw.available())

    @staticmethod
    def audio_available():
        au = _load("audio_state")
        return bool(au is not None and au.available())

    def _on_mirror_toast(self, d):
        self.notify(d.get("app", "Windows"), d.get("title", ""), d.get("body", ""))

    # ---------------- 系统开关提示（蓝牙 / Wi‑Fi / 网络 / 热点） ----------------
    def _set_syswatch(self, enabled):
        if enabled and (self.syswatch is None or not self.syswatch.isRunning()):
            self.syswatch = SysStateThread(self.qapp)
            self.syswatch.change.connect(self._on_sys_change)
            self.syswatch.start()
        elif not enabled and self.syswatch is not None:
            self.syswatch.stop()
            self.syswatch.wait(2500)
            self.syswatch = None
        if self.tray is not None and getattr(self, "act_sys", None) is not None:
            self.act_sys.setChecked(enabled)

    def _on_sys_change(self, d):
        kind, on = d.get("kind"), bool(d.get("on"))
        if kind == "bluetooth":
            self.notify("系统", "蓝牙已开启" if on else "蓝牙已关闭", "")
        elif kind == "wifi_radio":
            self.notify("系统", "Wi‑Fi 已开启" if on else "Wi‑Fi 已关闭", "")
        elif kind == "internet":
            if on:
                ssid = d.get("ssid", "")
                body = f"已连接到 {ssid}" if ssid else "网络已恢复"
                self.notify("系统", "已连接网络", body)
            else:
                self.notify("系统", "网络已断开", "可能移出了覆盖范围或关闭了 Wi‑Fi")
        elif kind == "hotspot":
            self.notify("系统", "移动热点已开启" if on else "移动热点已关闭", "")

    # ---------------- 媒体控制（二级岛） ----------------
    def _set_media(self, enabled):
        if enabled and (self.media_thread is None
                        or not self.media_thread.isRunning()):
            self.media_thread = MediaThread(self.qapp)
            self.media_thread.media.connect(self._on_media_info)
            self.media_thread.start()
        elif not enabled and self.media_thread is not None:
            self.media_thread.stop()
            self.media_thread.wait(1500)
            self.media_thread = None
        self.media_on = bool(enabled)
        if self.tray is not None and getattr(self, "act_media", None) is not None:
            self.act_media.setChecked(bool(enabled))

    def _on_media_info(self, d):
        self.pill.update_media(d)
        title = d.get("title") or ""
        if d.get("playing") and title and title != self._last_media_title:
            self._last_media_title = title
            self.notify("媒体", title, d.get("artist") or "正在播放")

    def _media_control(self, action):
        mw = _load("media_watch")
        if mw is None or not mw.available():
            self.notify("媒体", "没有可控制的播放器",
                        "先在任意播放器里放首歌试试")
            return
        mw.control(action)

    def _open_hotspot(self):
        try:
            os.startfile("ms-settings:network-mobilehotspot")
        except Exception:  # noqa: BLE001
            pass

    def _screenshot(self):
        try:
            os.startfile("ms-screenclip:")
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 音量 OSD / 设备连接 ----------------
    def _set_volume(self, enabled):
        if enabled and (self.audio_thread is None
                        or not self.audio_thread.isRunning()):
            self.audio_thread = AudioThread(self.qapp)
            self.audio_thread.volume.connect(self._on_volume)
            self.audio_thread.devices.connect(self._on_devices)
            self.audio_thread.start()
            self.drive_thread = DriveThread(self.qapp)
            self.drive_thread.drive.connect(self._on_device_plug)
            self.drive_thread.start()
        elif not enabled and self.audio_thread is not None:
            self.audio_thread.stop()
            self.audio_thread.wait(1500)
            self.audio_thread = None
            if self.drive_thread is not None:
                self.drive_thread.stop()
                self.drive_thread.wait(1500)
                self.drive_thread = None
        self.volume_on = bool(enabled)
        if self.tray is not None and getattr(self, "act_volume", None) is not None:
            self.act_volume.setChecked(bool(enabled))

    def _on_volume(self, d):
        if self.pill.isVisible():
            self.osd.show_vol(self.pill, d["pct"], d["muted"])

    def _on_devices(self, add, rem):
        if not self.device_on:
            return
        for name in add[:2]:
            self.notify("设备", "已连接音频设备", name)
        for name in rem[:2]:
            self.notify("设备", "已断开音频设备", name)

    def _on_device_plug(self, d):
        if not self.device_on:
            return
        arrival = bool(d.get("arrival"))
        self.notify("设备", "已接入设备" if arrival else "已移除设备",
                    d.get("name", ""))

    # ---------------- 全屏自动隐藏 ----------------
    def _own_hwnds(self):
        out = []
        for w in (self.pill, self.banner, self.battery, self.charge, self.osd):
            try:
                out.append(int(w.winId()))
            except Exception:  # noqa: BLE001
                pass
        return out

    # ---------------- 外接显示屏（超充模板公告） ----------------
    @staticmethod
    def _screen_info(screen):
        try:
            dpr = screen.devicePixelRatio() or 1.0
            s = screen.size()
            w = int(round(s.width() * dpr))
            h = int(round(s.height() * dpr))
            hz = screen.refreshRate()
            try:
                name = screen.model() or ""
            except Exception:  # noqa: BLE001
                name = ""
            if not name:
                name = screen.name() or "外接显示屏"
            return {"name": name, "value": f"{w}×{h} · {hz:.0f}Hz"}
        except Exception:  # noqa: BLE001
            return {"name": "外接显示屏", "value": ""}

    def _on_screen_added(self, screen):
        info = self._screen_info(screen)
        self._screen_pending = {"en": "EXTERNAL DISPLAY",
                                "zh": "外接显示屏已连接",
                                "value": info["value"], "sub": info["name"]}
        self._screen_timer.start()

    def _on_screen_removed(self, screen):
        info = self._screen_info(screen)     # 立刻取信息（对象随后可能被销毁）
        self._screen_pending = {"en": "DISPLAY DISCONNECTED",
                                "zh": "外接显示屏已断开",
                                "value": info["name"], "sub": ""}
        self._screen_timer.start()

    def _emit_screen_event(self):
        item = self._screen_pending
        self._screen_pending = None
        if not item or not self.device_on:
            return
        # 胶囊不可见 / 正在播别的动画 → 退化成普通横幅，别丢信息
        if not self.pill.isVisible() or self.charge_active:
            self.notify("显示", item.get("zh", ""), item.get("value", ""))
            return
        if self.banner_active:
            self.banner.dismiss_now()
        self.charge_active = True
        cx = self.pill.x() + (self.pill.width() - self.charge.W) // 2
        cy = self.pill.frameGeometry().bottom() + 6
        self.charge.play(True, 0, cx, cy, on_done=self._on_charge_done,
                         custom=item)

    def _set_fullhide(self, on):
        self.fullhide_on = bool(on)
        if not self.fullhide_on and self._fs_hidden:
            self._fs_hidden = False
            if not self._user_hidden:
                self.show_pill()
        if self.tray is not None and getattr(self, "act_fullhide", None) is not None:
            self.act_fullhide.setChecked(self.fullhide_on)

    def _check_fullscreen(self):
        if not self.fullhide_on:
            return
        fs = foreground_fullscreen(self._own_hwnds())
        if fs and self.pill.isVisible():
            self._fs_hidden = True
            self.pill.hide()
            self.battery.hide()
            if self.banner_active:
                self.banner.dismiss_now()
            if self.charge_active:
                self.charge.cancel()
        elif not fs and self._fs_hidden:
            self._fs_hidden = False
            if not self._user_hidden:
                self.show_pill()

    def send_test_notification(self):
        self.notify(APP_NAME_EN, "测试消息",
                    "这是灵动岛的消息提示示例 —— 用来预览横幅样式。")

    # ---------------- 液态玻璃开关 ----------------
    def _set_glass(self, on):
        self.glass_on = bool(on)
        for w in (self.pill, self.banner, self.battery, self.charge, self.osd):
            w.set_glass(on)
        if self.tray is not None and getattr(self, "act_glass", None) is not None:
            self.act_glass.setChecked(on)

    # ---------------- 托盘 ----------------
    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.icon, self.qapp)
        self.tray.setToolTip(APP_DISPLAY)

        menu = QMenu()
        menu.setStyleSheet(MENU_QSS)

        hdr = menu.addAction(f"{APP_DISPLAY}　（开发版）")
        hdr.setEnabled(False)
        menu.addSeparator()

        # 系统信息（只读四项）
        self.act_cpu = self._info_action(menu, "CPU　--")
        self.act_mem = self._info_action(menu, "内存　--")
        self.act_net = self._info_action(menu, "网络　--")
        self.act_bat = self._info_action(menu, "电池　--")
        menu.addSeparator()

        act_toggle = menu.addAction("显示 / 隐藏胶囊")
        act_toggle.triggered.connect(self.toggle_pill)

        act_settings = menu.addAction("设置…")
        act_settings.triggered.connect(self.open_settings)

        menu.addSeparator()
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self.quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    @staticmethod
    def _info_action(menu, text):
        act = menu.addAction(text)
        act.setEnabled(False)
        return act

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_pill()

    # ---------------- 监控数据 ----------------
    def _on_data(self, d):
        self.last = d
        self.pill.set_stats(d["cpu"], d["mem_percent"], d["download"], d["upload"])

        # 电量胶囊 + 插拔电边沿
        plug = d.get("plugged")
        pct = d.get("battery")
        if plug is not None and pct is not None:
            self.battery.set_battery(pct, plug)
            if not self._battery_ready:
                self._battery_ready = True
                if self.pill.isVisible():
                    self.battery.show()
                    self._place_battery()
            self._check_plug_edge(plug, pct)
            self._check_battery_alerts(pct, plug)

        if self.tray is None:
            return

        self.act_cpu.setText(f"CPU 使用率　{d['cpu']:.0f}%")
        self.act_mem.setText(
            f"内存占用　{d['mem_percent']:.0f}%　"
            f"（{d['mem_used']:.1f} / {d['mem_total']:.1f} GB）"
        )
        self.act_net.setText(
            f"网络速度　↓ {d['download']:.1f} KB/s　↑ {d['upload']:.1f} KB/s"
        )
        if d["battery"] is None:
            self.act_bat.setText("电池　（本机无电池）")
        else:
            state = "充电中" if d["plugged"] else "使用电池"
            self.act_bat.setText(f"电池　{d['battery']:.0f}%　{state}")

        if self.tray is not None:
            self.tray.setToolTip(
                f"{APP_DISPLAY}\nCPU {d['cpu']:.0f}% · 内存 {d['mem_percent']:.0f}% · "
                f"电池 {d['battery'] if d['battery'] is not None else '--'}%"
            )

    # ---------------- 退出 ----------------
    def _shutdown(self):
        """退出时停线程：先优雅，超时就强制 terminate，保证进程一定退出、不留占用"""
        for t in (self.monitor, self.mirror, self.syswatch, self._update_thread,
                  self.media_thread, self.audio_thread, self.drive_thread):
            if t is None:
                continue
            if not t.isRunning():
                continue
            try:
                if hasattr(t, "stop"):
                    t.stop()
                else:
                    t.requestInterruption()
                if not t.wait(1200):
                    t.terminate()
                    t.wait(500)
            except Exception:
                pass

    def quit(self):
        self.quitting = True
        self.hide_pill()
        if self.tray is not None:
            self.tray.hide()
        self.qapp.quit()


MENU_QSS = """
QMenu {
    background-color: #000000;
    color: #dfe3ee;
    border: 1px solid #2a2a2a;
    border-radius: 8px;
    padding: 6px;
}
QMenu::item {
    padding: 5px 22px 5px 12px;
    border-radius: 5px;
    background: transparent;
}
QMenu::item:selected { background: #1f1f1f; }
QMenu::item:disabled { color: #5c6678; }
QMenu::separator { height: 1px; background: #2a2a2a; margin: 6px 8px; }
QMenu::indicator { width: 14px; height: 14px; }
"""


# ---------------------------------------------------------------------------
# 单实例 + 入口
# ---------------------------------------------------------------------------

_single_server = None


def notify_running_instance(payload=b"show"):
    """已有实例在跑时，把指令发过去（show / holiday:9-17 / charge）"""
    sock = QLocalSocket()
    sock.connectToServer(SINGLE_SOCKET_KEY)
    if sock.waitForConnected(200):
        sock.write(payload)
        sock.waitForBytesWritten(200)
        sock.disconnectFromServer()
        return True
    return False


def listen_single_instance(on_second):
    global _single_server
    QLocalServer.removeServer(SINGLE_SOCKET_KEY)
    server = QLocalServer()
    if server.listen(SINGLE_SOCKET_KEY):
        server.newConnection.connect(on_second)
        _single_server = server
        return True
    return False


def _raise_priority():
    """提高进程优先级：开机/登录时系统繁忙，优先级高一点能更快把界面画出来"""
    try:
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x00008000)  # ABOVE_NORMAL
    except Exception:  # noqa: BLE001
        pass


def main():
    _raise_priority()

    # 依赖自检：懒加载的模块走 importlib，打包时需 --hidden-import，这里确认都在
    if "--deps-check" in sys.argv:
        checks = (("win_toast_listen", "available"),
                  ("media_watch", "available"),
                  ("audio_state", "available"),
                  ("sys_state", None))
        lines = []
        for name, attr in checks:
            mod = _load(name)
            if mod is None:
                lines.append(f"{name}: MISSING")
            elif attr and not getattr(mod, attr, lambda: False)():
                lines.append(f"{name}: present-but-unavailable")
            else:
                lines.append(f"{name}: ok")
        try:
            with open(os.path.join(os.environ.get("TEMP", "."),
                                   "dawn_deps_check.txt"), "w",
                      encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:  # noqa: BLE001
            pass
        os._exit(0)      # winrt 的后台线程会拖住解释器收尾，直接退

    # 打包自检：确认 winrt 被正确打进 exe（写结果到 %TEMP%\dawn_mirror_check.txt）
    if "--mirror-check" in sys.argv:
        path = os.path.join(os.environ.get("TEMP", "."), "dawn_mirror_check.txt")
        try:
            wtl = _load("win_toast_listen")
            ok = wtl is not None and wtl.available()
            detail = "available"
            if ok:
                p = wtl.WindowsToastPoller()
                p.poll_once()          # 建基线（也验证权限）
                detail = "poll ok"
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"available={ok} detail={detail}\n")
        except Exception as e:  # noqa: BLE001
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"error={e!r}\n")
        sys.exit(0)

    qapp = QApplication(sys.argv)

    font_family = "Microsoft YaHei UI" if sys.platform == "win32" else "Noto Sans CJK SC"
    qapp.setFont(QFont(font_family, 10))
    qapp.setApplicationName(APP_NAME_EN)
    # Wayland 下这就是 app_id；DawnShell 靠它认出岛并给它特殊待遇。
    # 其它桌面里这行也无害（用于 .desktop 匹配）。
    qapp.setDesktopFileName("dawn-island")
    qapp.setApplicationDisplayName(APP_TITLE)
    qapp.setQuitOnLastWindowClosed(False)

    # 解析节日参数（若已有实例在跑，把指令转发给它可以随时复现）
    holiday_arg = ""
    if "--holiday" in sys.argv:
        i = sys.argv.index("--holiday")
        holiday_arg = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        if holiday_arg.startswith("-"):
            holiday_arg = ""
    payload = b"show"
    if "--holiday" in sys.argv:
        payload = f"holiday:{holiday_arg}".encode()
    elif "--demo-charge" in sys.argv:
        payload = b"charge"

    if notify_running_instance(payload):
        sys.exit(0)

    app_obj = DawnIslandApp(qapp)
    listen_single_instance(app_obj._handle_ipc)

    # 启动耗时自测：要在 show_pill 之前置位（由 show_pill 负责写文件并退出）
    if "--startup-bench" in sys.argv:
        app_obj._bench = True

    # --auto（开机自启）与 --no-intro 都直接出胶囊，不播开场动画，启动最快
    if "--no-intro" in sys.argv or "--auto" in sys.argv:
        app_obj.show_pill()
        app_obj._maybe_play_holiday()
    else:
        app_obj._play_intro()

    # 预览节日动画：--holiday 用今天（无节日则生日样例）；--holiday 9-17 指定日期
    if "--holiday" in sys.argv:
        QTimer.singleShot(
            1200,
            lambda a=holiday_arg: app_obj.play_holiday(preview=True, date=a))

    if "--demo-charge" in sys.argv:
        QTimer.singleShot(2600, app_obj._demo_charge)

    if "--smoke" in sys.argv:
        QTimer.singleShot(2800, app_obj.quit)

    # 主循环退出后立即结束进程，避免后台线程拖住 exe 不退出（曾出现残留/锁文件）
    rc = qapp.exec()
    os._exit(rc)


if __name__ == "__main__":
    main()
