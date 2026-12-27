#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DawnOS 1.0.0beta (Prism) — 任务管理器.

A modern, dependency-light replacement for the old PyQt6 taskmanager.py:
  * one persistent psutil worker (no QThread per refresh);
  * Lenovo Vantage-style overview cards and a KDE-like process page;
  * switchable dark/light themes and binary/decimal size units;
  * sortable/searchable process model, inspector and guarded termination.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable

try:
    import psutil
except ImportError:  # reported nicely by main()
    psutil = None  # type: ignore[assignment]

from PyQt6.QtCore import (
    QAbstractTableModel, QModelIndex, QPointF, QRectF, QSize,
    QSortFilterProxyModel, Qt, QThread, pyqtSignal,
)
from PyQt6.QtGui import (
    QAction, QColor, QFont, QIcon, QKeySequence, QLinearGradient, QPainter,
    QPainterPath, QPalette, QPen, QPixmap, QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QPushButton, QSizePolicy, QStackedWidget, QTableView,
    QTextEdit, QVBoxLayout, QWidget,
)

APP_ID = "dawnos-taskmanager"
APP_NAME = "DawnOS 任务管理器"
APP_VERSION = "1.1.0"
DEFAULT_INTERVAL = 1.5
HISTORY_SECONDS = 90
FONT_FAMILY = "Noto Sans CJK SC"
MONO_FAMILY = "JetBrains Mono"
HERE = Path(__file__).resolve().parent
ICON_PATH = HERE / "assets" / "dawnos-taskmanager.svg"

THEME_DARK = "dark"
THEME_LIGHT = "light"
DEFAULT_THEME = THEME_DARK
UNIT_BINARY = "binary"
UNIT_DECIMAL = "decimal"
DEFAULT_UNITS = UNIT_BINARY
UNITS = (UNIT_BINARY, UNIT_DECIMAL)

PAGE_META = {
    "home": ("主页", "设备状态与系统资源一览"),
    "processes": ("进程", "查看并管理当前运行的进程"),
    "settings": ("设置", "调整外观与显示单位"),
}

STATUS_ZH = {
    "running": "运行中",
    "sleeping": "睡眠",
    "disk-sleep": "磁盘等待",
    "waking": "正在唤醒",
    "stopped": "已停止",
    "tracing-stop": "调试暂停",
    "zombie": "僵尸",
    "dead": "已退出",
    "idle": "空闲",
    "parked": "已挂起",
    "locked": "已锁定",
    "waiting": "等待",
    "suspended": "已挂起",
}


# --------------------------------------------------------------------------- theme
@dataclass(frozen=True, slots=True)
class Theme:
    key: str
    label: str
    description: str
    window: str
    sidebar: str
    card: str
    panel: str
    row_alt: str
    border: str
    divider: str
    text: str
    text_secondary: str
    muted: str
    accent: str
    accent_hover: str
    on_accent: str
    accent_soft: str
    selection: str
    hover: str
    success: str
    success_soft: str
    teal: str
    blue: str
    amber: str
    violet: str
    red: str
    red_soft: str
    track: str
    scroll: str


THEMES = {
    THEME_DARK: Theme(
        key=THEME_DARK, label="深色",
        description="深海军蓝与青绿点缀，适合低光环境与 DawnOS 深色桌面",
        window="#08131f", sidebar="#0b1a29", card="#102235", panel="#0b1a29",
        row_alt="#0d1e2f", border="#1f3b52", divider="#1a3145",
        text="#e9f4fd", text_secondary="#c6dced", muted="#88a6bc",
        accent="#2dd4bf", accent_hover="#5eead4", on_accent="#042326",
        accent_soft="#123a42", selection="#123e49", hover="#142d41",
        success="#34d399", success_soft="#0c2a30",
        teal="#2dd4bf", blue="#60a5fa", amber="#fbbf24", violet="#a78bfa",
        red="#fb7185", red_soft="#5a2230", track="#1b3449", scroll="#294861",
    ),
    THEME_LIGHT: Theme(
        key=THEME_LIGHT, label="浅色",
        description="白色圆角卡片与蓝色强调，接近联想 Vantage 的清爽布局",
        window="#f4f6fb", sidebar="#ffffff", card="#ffffff", panel="#f6f8fc",
        row_alt="#fafbfe", border="#e3e8f0", divider="#edf0f5",
        text="#1f2430", text_secondary="#485366", muted="#8791a3",
        accent="#3b5bff", accent_hover="#2947ea", on_accent="#ffffff",
        accent_soft="#eef1ff", selection="#e7ecff", hover="#f2f5fb",
        success="#0f9f7a", success_soft="#e8f8f2",
        teal="#0f9f8f", blue="#3b82f6", amber="#f59e0b", violet="#8b5cf6",
        red="#e5484d", red_soft="#fef0f0", track="#e9edf4", scroll="#cfd6e4",
    ),
}


def build_stylesheet(t: Theme) -> str:
    """Application-wide QSS for one theme (dialogs and menus included)."""
    return f"""
QMainWindow, QWidget#root, QStackedWidget#pages, QWidget#page {{
    background: {t.window};
    color: {t.text};
}}
QWidget#content {{ background: transparent; }}
QFrame#sidebar {{
    background: {t.sidebar}; border: none; border-right: 1px solid {t.border};
}}
QFrame#sidebarDivider {{ background: {t.divider}; border: none; min-height: 1px; max-height: 1px; }}
QLabel {{ background: transparent; color: {t.text}; }}
QLabel#brandName {{ font-size: 20px; font-weight: 800; color: {t.text}; }}
QLabel#brandSub {{ color: {t.muted}; font-size: 11px; }}
QLabel#navSection {{ color: {t.muted}; font-size: 10px; font-weight: 700; padding-left: 10px; }}
QLabel#pageTitle {{ font-size: 27px; font-weight: 800; color: {t.text}; }}
QLabel#pageSubtitle {{ color: {t.muted}; font-size: 12px; }}
QLabel#liveBadge {{
    color: {t.success}; background: {t.success_soft}; border: 1px solid {t.success_soft};
    border-radius: 14px; padding: 5px 12px; font-size: 12px; font-weight: 700;
}}
QLabel#cardTitle {{ font-size: 15px; font-weight: 700; color: {t.text}; }}
QLabel#metricTitle {{ font-size: 13px; font-weight: 700; color: {t.text_secondary}; }}
QLabel#metricValue {{ font-size: 30px; font-weight: 800; color: {t.text}; }}
QLabel#metricSubtitle {{ color: {t.muted}; font-size: 12px; }}
QLabel#smallTag {{ color: {t.muted}; font-size: 11px; }}
QLabel#tag {{
    color: {t.muted}; background: {t.panel}; border: 1px solid {t.border};
    border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 600;
}}
QLabel#deviceHost {{ font-size: 21px; font-weight: 800; color: {t.text}; }}
QLabel#deviceKind {{ color: {t.muted}; font-size: 11px; }}
QLabel#infoKey {{ color: {t.muted}; font-size: 12px; }}
QLabel#infoValue {{ color: {t.text_secondary}; font-size: 12px; font-weight: 600; }}
QLabel#ringUsage {{ color: {t.text_secondary}; font-size: 13px; font-weight: 700; }}
QLabel#ringAvailable {{ color: {t.muted}; font-size: 11px; }}
QLabel#sectionTitle {{ font-size: 15px; font-weight: 700; color: {t.text}; }}
QLabel#settingsNote {{ color: {t.muted}; font-size: 11px; }}
QLabel#choiceTitle {{ font-size: 14px; font-weight: 700; color: {t.text}; }}
QLabel#choiceDesc {{ color: {t.muted}; font-size: 11px; }}
QLabel#unitExample {{ color: {t.accent}; font-size: 15px; font-weight: 800; }}
QLabel#choiceCaption {{ color: {t.muted}; font-size: 10px; }}
QLabel#processCount {{ color: {t.muted}; font-size: 12px; }}
QLabel#statusLeft {{ color: {t.muted}; font-size: 12px; }}
QLabel#statusHint {{ color: {t.muted}; font-size: 11px; }}
QLabel#topRank {{ color: {t.muted}; font-size: 11px; font-weight: 700; }}
QLabel#topName {{ color: {t.text}; font-size: 12px; font-weight: 600; }}
QLabel#topMeta {{ color: {t.muted}; font-size: 12px; }}
QLabel#topHeader {{ color: {t.muted}; font-size: 10px; font-weight: 700; }}
QFrame#card, QFrame#tablePanel {{
    background: {t.card}; border: 1px solid {t.border}; border-radius: 16px;
}}
QFrame#infoPanel {{
    background: {t.panel}; border: 1px solid {t.border}; border-radius: 12px;
}}
QFrame#infoRow {{ background: transparent; border: none; }}
QFrame#infoDivider {{ background: {t.divider}; border: none; max-height: 1px; min-height: 1px; }}
QFrame#topProcessRow {{ background: transparent; border: none; border-radius: 8px; }}
QFrame#topProcessRow:hover {{ background: {t.hover}; }}
QFrame#choiceCard {{
    background: {t.card}; border: 1px solid {t.border}; border-radius: 16px;
}}
QFrame#choiceCard:hover {{ border-color: {t.accent}; }}
QFrame#choiceCard[selected="true"] {{ border: 2px solid {t.accent}; background: {t.card}; }}
QFrame#choiceCard:focus {{ border-color: {t.accent}; }}
QPushButton {{
    background: {t.panel}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 10px; padding: 8px 14px; font-size: 13px; font-weight: 600;
}}
QPushButton:hover {{ background: {t.hover}; border-color: {t.accent}; }}
QPushButton:pressed {{ background: {t.accent_soft}; }}
QPushButton:disabled {{ color: {t.muted}; background: {t.panel}; border-color: {t.divider}; }}
QPushButton#primaryButton {{
    color: {t.on_accent}; background: {t.accent}; border: 1px solid {t.accent};
    padding: 8px 18px; font-weight: 700;
}}
QPushButton#primaryButton:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton#primaryButton:pressed {{ background: {t.accent_hover}; }}
QPushButton#dangerButton {{
    color: {t.red}; background: {t.red_soft}; border: 1px solid {t.red};
}}
QPushButton#dangerButton:hover {{ background: {t.red_soft}; border-color: {t.red}; }}
QPushButton#dangerButton:disabled {{
    color: {t.muted}; background: {t.panel}; border-color: {t.divider};
}}
QPushButton#ghostButton {{
    background: transparent; color: {t.text_secondary}; border: 1px solid {t.border};
}}
QPushButton#ghostButton:hover {{ background: {t.hover}; border-color: {t.accent}; }}
QPushButton#iconButton {{
    background: {t.card}; color: {t.text_secondary}; border: 1px solid {t.border};
    border-radius: 19px; padding: 0px; min-width: 38px; max-width: 38px;
    min-height: 38px; max-height: 38px;
}}
QPushButton#iconButton:hover {{ background: {t.hover}; border-color: {t.accent}; }}
QPushButton#navButton {{
    text-align: left; background: transparent; color: {t.text_secondary}; border: none;
    border-radius: 10px; padding: 10px 12px; font-size: 14px; font-weight: 600;
}}
QPushButton#navButton:hover {{ background: {t.hover}; color: {t.text}; }}
QPushButton#navButton:checked {{ background: {t.accent_soft}; color: {t.accent}; font-weight: 800; }}
QLineEdit#search {{
    background: {t.panel}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 10px; padding: 9px 12px; font-size: 13px;
    selection-background-color: {t.accent}; selection-color: {t.on_accent};
}}
QLineEdit#search:focus {{ border: 1px solid {t.accent}; }}
QTableView {{
    background: transparent; alternate-background-color: {t.row_alt}; color: {t.text_secondary};
    border: none; gridline-color: transparent; selection-background-color: {t.selection};
    selection-color: {t.text}; outline: 0; font-size: 13px;
}}
QTableView::item {{ padding: 6px 10px; border: none; }}
QTableView::item:hover {{ background: {t.hover}; }}
QTableView::item:selected {{ background: {t.selection}; color: {t.text}; }}
QHeaderView::section {{
    background: transparent; color: {t.muted}; border: none;
    border-bottom: 1px solid {t.divider}; padding: 10px 10px;
    font-size: 12px; font-weight: 700;
}}
QHeaderView::section:hover {{ color: {t.accent}; }}
QTableCornerButton::section {{ background: transparent; border: none; }}
QHeaderView {{ background: {t.card}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.scroll}; min-height: 28px; border-radius: 4px; }}
QScrollBar::handle:vertical:hover {{ background: {t.accent}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.scroll}; min-width: 28px; border-radius: 4px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QMenu {{
    background: {t.card}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 8px; padding: 5px;
}}
QMenu::item {{ padding: 7px 24px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.accent_soft}; color: {t.accent}; }}
QMenu::separator {{ height: 1px; background: {t.divider}; margin: 4px 8px; }}
QToolTip {{
    background: {t.text}; color: {t.window}; border: 1px solid {t.border}; padding: 6px;
}}
QMessageBox {{ background: {t.card}; color: {t.text}; }}
QMessageBox QLabel {{ color: {t.text}; }}
QDialog {{ background: {t.window}; color: {t.text}; }}
QLabel#dialogTitle {{ color: {t.text}; font-size: 20px; font-weight: 700; }}
QLabel#dialogHint {{ color: {t.muted}; font-size: 12px; }}
QTextEdit#detailText {{
    background: {t.card}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 12px; padding: 16px;
    selection-background-color: {t.accent}; selection-color: {t.on_accent};
}}
"""


def build_palette(t: Theme) -> QPalette:
    """Fusion palette matching the theme (native subcontrols not covered by QSS)."""
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: t.window,
        QPalette.ColorRole.WindowText: t.text,
        QPalette.ColorRole.Base: t.card,
        QPalette.ColorRole.AlternateBase: t.row_alt,
        QPalette.ColorRole.ToolTipBase: t.text,
        QPalette.ColorRole.Text: t.text,
        QPalette.ColorRole.Button: t.panel,
        QPalette.ColorRole.ButtonText: t.text,
        QPalette.ColorRole.BrightText: t.on_accent,
        QPalette.ColorRole.Highlight: t.accent,
        QPalette.ColorRole.HighlightedText: t.on_accent,
        QPalette.ColorRole.PlaceholderText: t.muted,
        QPalette.ColorRole.Link: t.accent,
        QPalette.ColorRole.Mid: t.border,
        QPalette.ColorRole.Dark: t.border,
        QPalette.ColorRole.Light: t.card,
        QPalette.ColorRole.Midlight: t.divider,
        QPalette.ColorRole.ToolTipText: t.window,
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
                 QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.muted))
    return palette


# --------------------------------------------------------------------------- settings
@dataclass(slots=True)
class Preferences:
    theme: str = DEFAULT_THEME
    units: str = DEFAULT_UNITS


def default_settings_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "dawnos-taskmanager" / "settings.json"


def load_preferences(path: Path | str | None = None) -> Preferences:
    """Load user preferences, tolerating a missing/corrupt file."""
    target = Path(path) if path is not None else default_settings_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return Preferences()
    if not isinstance(data, dict):
        return Preferences()
    theme = data.get("theme") if data.get("theme") in THEMES else DEFAULT_THEME
    units = data.get("units") if data.get("units") in UNITS else DEFAULT_UNITS
    return Preferences(theme=theme, units=units)


def save_preferences(prefs: Preferences, path: Path | str | None = None) -> bool:
    """Atomically save preferences; returns False if the directory is not writable."""
    target = Path(path) if path is not None else default_settings_path()
    payload = json.dumps(
        {"theme": prefs.theme, "units": prefs.units}, ensure_ascii=False, indent=2
    ) + "\n"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, target)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------- helpers
def human_bytes(value: float, units: str = UNIT_BINARY) -> str:
    """Format a byte size as IEC (KiB) or SI (KB) units."""
    value = float(max(0, value))
    if units == UNIT_DECIMAL:
        base, labels = 1000.0, ("B", "KB", "MB", "GB", "TB")
    else:
        base, labels = 1024.0, ("B", "KiB", "MiB", "GiB", "TiB")
    for label in labels[:-1]:
        if value < base:
            if label == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {label}"
        value /= base
    return f"{value:.1f} {labels[-1]}"


def status_text(status: str) -> str:
    return STATUS_ZH.get(status, status or "未知")


def format_cpu_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours, rem = divmod(int(seconds), 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} 小时 {minutes:02d} 分 {secs:02d} 秒"
    if minutes:
        return f"{minutes} 分 {secs:02d} 秒"
    return f"{secs} 秒"


def format_uptime(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days} 天 {hours} 小时"
    if hours:
        return f"{hours} 小时 {minutes} 分"
    return f"{minutes} 分钟"


def system_pretty_name() -> str:
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                value = line.split("=", 1)[1].strip().strip('"')
                if value:
                    return value
    except OSError:
        pass
    return f"{platform.system()} {platform.release()}".strip() or "未知系统"


def cpu_model_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                value = line.split(":", 1)[1].strip()
                if value:
                    return " ".join(value.split())
    except OSError:
        pass
    value = platform.processor() or platform.machine() or "未知处理器"
    return " ".join(value.split())


# --------------------------------------------------------------------------- data
@dataclass(slots=True)
class ProcessRow:
    pid: int
    name: str
    cpu: float
    rss: int
    memory_percent: float
    status: str
    user: str
    threads: int = 0


@dataclass(slots=True)
class SystemSnapshot:
    timestamp: float
    cpu_total: float
    cpu_per_core: list[float]
    memory_percent: float
    memory_used: int
    memory_total: int
    memory_available: int
    swap_percent: float
    disk_percent: float
    disk_used: int
    disk_total: int
    processes: list[ProcessRow] = field(default_factory=list)
    swap_used: int = 0
    swap_total: int = 0


class MonitorWorker(QThread):
    """Sample psutil on one persistent background thread.

    psutil's process CPU percentages are deltas between calls, so keeping the
    thread alive gives meaningful values from the second sample onward. No new
    QThread is created per timer tick.
    """

    snapshot_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, interval: float = DEFAULT_INTERVAL, parent=None):
        super().__init__(parent)
        self.interval = max(0.5, float(interval))
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._sample_count = 0

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self.isRunning():
            self.wait(3000)

    def run(self) -> None:  # noqa: D401 - Qt API name
        if psutil is None:
            self.failed.emit("缺少 python3-psutil，无法读取进程信息")
            return
        try:
            psutil.cpu_percent(interval=None, percpu=True)
            list(psutil.process_iter())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                snap = self.sample()
            except Exception as exc:  # keep the UI alive on transient psutil errors
                self.failed.emit(str(exc))
                snap = None
            if snap is not None:
                self._sample_count += 1
                self.snapshot_ready.emit(snap)
            elapsed = time.monotonic() - started
            self._wake.wait(max(0.05, self.interval - elapsed))
            self._wake.clear()

    def sample(self) -> SystemSnapshot:
        per_core = list(psutil.cpu_percent(interval=None, percpu=True) or [0.0])
        cpu_total = sum(per_core) / max(1, len(per_core))
        vm = psutil.virtual_memory()
        swap = psutil.swap_memory()
        try:
            disk = psutil.disk_usage(os.path.abspath(os.sep))
            disk_pct, disk_used, disk_total = disk.percent, disk.used, disk.total
        except OSError:
            disk_pct, disk_used, disk_total = 0.0, 0, 0

        rows: list[ProcessRow] = []
        for proc in psutil.process_iter():
            if proc.pid == 0:
                # Windows reports the aggregated idle pseudo-process here; it
                # is not a real task and would dominate every CPU column.
                continue
            try:
                with proc.oneshot():
                    pid = proc.pid
                    name = proc.name() or f"PID {pid}"
                    cpu = float(proc.cpu_percent(interval=None) or 0.0)
                    try:
                        rss = int(proc.memory_info().rss)
                    except (psutil.AccessDenied, psutil.ZombieProcess):
                        rss = 0
                    mem_pct = float(proc.memory_percent() or 0.0)
                    status = proc.status()
                    try:
                        user = proc.username() or "—"
                    except (psutil.AccessDenied, KeyError):
                        user = "—"
                    try:
                        threads = proc.num_threads()
                    except psutil.AccessDenied:
                        threads = 0
                rows.append(ProcessRow(pid, name, cpu, rss, mem_pct, status, user, threads))
            except (psutil.NoSuchProcess, psutil.AccessDenied,
                    psutil.ZombieProcess, OSError):
                continue
        return SystemSnapshot(
            timestamp=time.time(), cpu_total=cpu_total, cpu_per_core=per_core,
            memory_percent=vm.percent, memory_used=vm.used, memory_total=vm.total,
            memory_available=vm.available, swap_percent=swap.percent,
            disk_percent=disk_pct, disk_used=disk_used, disk_total=disk_total,
            processes=rows, swap_used=swap.used, swap_total=swap.total,
        )


class ProcessModel(QAbstractTableModel):
    """Read-only process table; one reset per snapshot."""

    HEADERS = ("名称", "PID", "CPU", "内存", "状态", "用户")
    SORT_KEYS = ("name_key", "pid", "cpu", "rss", "status_key", "user_key")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[ProcessRow] = []
        self.theme: Theme = THEMES[DEFAULT_THEME]
        self.units = DEFAULT_UNITS

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return self.HEADERS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                if section in (1, 2, 3):
                    return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            if role == Qt.ItemDataRole.ToolTipRole and section == 2:
                return "单个进程可超过 100%（多核累计占用）"
        return None

    def set_rows(self, rows: Iterable[ProcessRow]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def _notify_all(self) -> None:
        if self.rows:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self.rows) - 1, len(self.HEADERS) - 1),
            )

    def set_theme(self, theme: Theme) -> None:
        if theme is not self.theme:
            self.theme = theme
            self._notify_all()

    def set_units(self, units: str) -> None:
        if units in UNITS and units != self.units:
            self.units = units
            self._notify_all()

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        p = self.rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return p.name
            if col == 1:
                return str(p.pid)
            if col == 2:
                return f"{p.cpu:.1f} %"
            if col == 3:
                return human_bytes(p.rss, self.units)
            if col == 4:
                return status_text(p.status)
            if col == 5:
                return p.user
        elif role == Qt.ItemDataRole.UserRole:
            if col == 0:
                return (p.name or "").casefold()
            if col == 1:
                return p.pid
            if col == 2:
                return p.cpu
            if col == 3:
                return p.rss
            if col == 4:
                return status_text(p.status)
            if col == 5:
                return (p.user or "").casefold()
        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (1, 2, 3):
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        elif role == Qt.ItemDataRole.ToolTipRole:
            return (f"{p.name}\nPID {p.pid} · {status_text(p.status)}\n"
                    f"CPU {p.cpu:.1f}% · 内存 {human_bytes(p.rss, self.units)}"
                    f" ({p.memory_percent:.1f}%) · {p.threads} 个线程\n用户 {p.user}")
        elif role == Qt.ItemDataRole.ForegroundRole and col == 2:
            if p.cpu >= 80:
                return QColor(self.theme.red)
            if p.cpu >= 35:
                return QColor(self.theme.amber)
            if p.cpu >= 1:
                return QColor(self.theme.teal)
            return QColor(self.theme.muted)
        elif role == Qt.ItemDataRole.ForegroundRole and col == 4:
            if p.status in ("zombie", "dead"):
                return QColor(self.theme.red)
            if p.status == "running":
                return QColor(self.theme.success)
        return None


class ProcessFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._query = ""
        self.setDynamicSortFilter(True)
        self.setSortRole(Qt.ItemDataRole.UserRole)
        self.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def set_query(self, text: str) -> None:
        query = (text or "").strip().casefold()
        if query != self._query:
            self._query = query
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._query:
            return True
        model = self.sourceModel()
        if not isinstance(model, ProcessModel) or not (0 <= source_row < len(model.rows)):
            return False
        p = model.rows[source_row]
        haystack = f"{p.name}\n{p.pid}\n{p.user}\n{status_text(p.status)}\n{p.status}".casefold()
        return all(token in haystack for token in self._query.split())

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        a = self.sourceModel().data(left, Qt.ItemDataRole.UserRole)
        b = self.sourceModel().data(right, Qt.ItemDataRole.UserRole)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


# --------------------------------------------------------------------------- painted widgets
def _icon_pixmap(name: str, color: str, size: int = 20) -> QPixmap:
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if name == "home":
        roof = QPainterPath(QPointF(3.0, 9.4))
        roof.lineTo(10.0, 3.3)
        roof.lineTo(17.0, 9.4)
        painter.drawPath(roof)
        walls = QPainterPath(QPointF(5.2, 8.1))
        walls.lineTo(5.2, 16.6)
        walls.lineTo(14.8, 16.6)
        walls.lineTo(14.8, 8.1)
        painter.drawPath(walls)
        painter.drawLine(QPointF(10.0, 16.6), QPointF(10.0, 12.2))
    elif name == "processes":
        for y in (5.2, 10.0, 14.8):
            painter.drawEllipse(QPointF(4.5, y), 1.15, 1.15)
            painter.drawLine(QPointF(8.2, y), QPointF(17.0, y))
    elif name == "settings":
        for y, knob in ((5.0, 13.2), (10.0, 7.0), (15.0, 12.0)):
            painter.drawLine(QPointF(3.0, y), QPointF(knob - 2.7, y))
            painter.drawLine(QPointF(knob + 2.7, y), QPointF(17.0, y))
            painter.drawEllipse(QPointF(knob, y), 2.3, 2.3)
    elif name == "search":
        painter.drawEllipse(QPointF(8.8, 8.8), 4.9, 4.9)
        painter.drawLine(QPointF(12.5, 12.5), QPointF(17.2, 17.2))
    painter.end()
    return pixmap


def make_icon(name: str, color: str, size: int = 20) -> QIcon:
    return QIcon(_icon_pixmap(name, color, size))


def make_nav_icon(name: str, normal: str, checked: str, size: int = 20) -> QIcon:
    icon = QIcon()
    icon.addPixmap(_icon_pixmap(name, normal, size), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_icon_pixmap(name, checked, size), QIcon.Mode.Normal, QIcon.State.On)
    return icon


class Sparkline(QWidget):
    """Antialiased history graph (0..100 scale)."""

    def __init__(self, color: str, theme: Theme | None = None, parent=None):
        super().__init__(parent)
        self._theme = theme or THEMES[DEFAULT_THEME]
        self._color = QColor(color)
        self._values: deque[float] = deque(maxlen=70)
        self.setMinimumHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_colors(self, color: str, theme: Theme) -> None:
        changed = QColor(color) != self._color or theme is not self._theme
        self._color = QColor(color)
        self._theme = theme
        if changed:
            self.update()

    def set_values(self, values: Iterable[float]) -> None:
        self._values = deque(values, maxlen=70)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API name
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._theme
        r = QRectF(self.rect()).adjusted(2, 4, -2, -4)
        if r.width() > 4 and r.height() > 4:
            grid = QColor(t.divider)
            grid.setAlpha(210)
            grid_pen = QPen(grid, 1.0)
            for fraction in (0.25, 0.5, 0.75):
                y = r.bottom() - r.height() * fraction
                painter.setPen(grid_pen)
                painter.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.right(), r.bottom()))

        vals = list(self._values)
        if len(vals) < 2:
            return
        n = len(vals)
        points = []
        for i, value in enumerate(vals):
            x = r.left() + r.width() * i / max(1, n - 1)
            v = min(100.0, max(0.0, float(value)))
            y = r.bottom() - (r.height() * v / 100.0)
            points.append((x, y))
        area = QPainterPath(QPointF(points[0][0], r.bottom()))
        for x, y in points:
            area.lineTo(x, y)
        area.lineTo(points[-1][0], r.bottom())
        area.closeSubpath()
        gradient = QLinearGradient(0, r.top(), 0, r.bottom())
        top = QColor(self._color)
        top.setAlpha(100 if t.key == THEME_DARK else 64)
        bottom = QColor(self._color)
        bottom.setAlpha(0)
        gradient.setColorAt(0, top)
        gradient.setColorAt(1, bottom)
        painter.fillPath(area, gradient)
        line = QPainterPath(QPointF(*points[0]))
        for x, y in points[1:]:
            line.lineTo(x, y)
        painter.setPen(QPen(self._color, 2.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(line)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QPointF(*points[-1]), 3.2, 3.2)


class MetricCard(QFrame):
    """Compact KDE-style resource card: title, big value, history graph."""

    def __init__(self, title: str, accent_attr: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._accent_attr = accent_attr
        theme = THEMES[DEFAULT_THEME]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 12)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(7)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        top.addWidget(self.dot)
        title_label = QLabel(title)
        title_label.setObjectName("metricTitle")
        top.addWidget(title_label)
        top.addStretch(1)
        range_label = QLabel("最近 90 秒")
        range_label.setObjectName("smallTag")
        top.addWidget(range_label)
        layout.addLayout(top)
        self.value_label = QLabel("—")
        self.value_label.setObjectName("metricValue")
        layout.addWidget(self.value_label)
        self.subtitle = QLabel("正在读取…")
        self.subtitle.setObjectName("metricSubtitle")
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.subtitle)
        self.spark = Sparkline(getattr(theme, accent_attr), theme)
        layout.addWidget(self.spark, 1)
        self.apply_theme(theme)

    def apply_theme(self, theme: Theme) -> None:
        color = getattr(theme, self._accent_attr)
        self.dot.setStyleSheet(
            f"background: {color}; border: none; border-radius: 4px;")
        self.spark.set_colors(color, theme)

    def set_value(self, percent: float, subtitle: str, history: Iterable[float]) -> None:
        self.value_label.setText(f"{percent:.0f}%")
        self.subtitle.setText(subtitle)
        self.subtitle.setToolTip(subtitle)
        self.spark.set_values(history)


class RingGauge(QWidget):
    """Circular percentage gauge, reminiscent of Vantage's battery ring."""

    def __init__(self, theme: Theme | None = None, parent=None):
        super().__init__(parent)
        self._value = 0.0
        self._theme = theme or THEMES[DEFAULT_THEME]
        self.setFixedSize(144, 144)

    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_value(self, percent: float) -> None:
        self._value = min(100.0, max(0.0, float(percent)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API name
        del event
        t = self._theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        side = min(self.width(), self.height()) - 22
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        width = 12.0
        track_pen = QPen(QColor(t.track), width, Qt.PenStyle.SolidLine,
                         Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(rect, 0, 360 * 16)
        progress_pen = QPen(QColor(t.blue), width, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap)
        painter.setPen(progress_pen)
        span = int(-360 * 16 * self._value / 100.0)
        if span:
            painter.drawArc(rect, 90 * 16, span)
        percent_font = QFont(self.font())
        percent_font.setPixelSize(28)
        percent_font.setWeight(QFont.Weight.Bold)
        painter.setFont(percent_font)
        painter.setPen(QColor(t.text))
        painter.drawText(
            QRectF(rect.left(), rect.top() + side * 0.30, side, side * 0.28),
            Qt.AlignmentFlag.AlignCenter, f"{self._value:.0f}%")
        caption_font = QFont(self.font())
        caption_font.setPixelSize(11)
        painter.setFont(caption_font)
        painter.setPen(QColor(t.muted))
        painter.drawText(
            QRectF(rect.left(), rect.top() + side * 0.56, side, side * 0.16),
            Qt.AlignmentFlag.AlignCenter, "内存占用")


class MemoryCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumHeight(240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 12)
        layout.setSpacing(2)
        top = QHBoxLayout()
        title = QLabel("内存")
        title.setObjectName("cardTitle")
        top.addWidget(title)
        top.addStretch(1)
        tag = QLabel("实时监控")
        tag.setObjectName("smallTag")
        top.addWidget(tag)
        layout.addLayout(top)
        layout.addStretch(1)
        self.gauge = RingGauge()
        layout.addWidget(self.gauge, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self.usage = QLabel("正在读取…")
        self.usage.setObjectName("ringUsage")
        self.usage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.usage)
        self.available = QLabel("—")
        self.available.setObjectName("ringAvailable")
        self.available.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.available)

    def apply_theme(self, theme: Theme) -> None:
        self.gauge.apply_theme(theme)

    def set_value(self, percent: float, usage: str, available: str) -> None:
        self.gauge.set_value(percent)
        self.usage.setText(usage)
        self.available.setText(available)


class InfoRow(QFrame):
    def __init__(self, key: str, value: str = "—", parent=None):
        super().__init__(parent)
        self.setObjectName("infoRow")
        self.setMinimumHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(12)
        key_label = QLabel(key)
        key_label.setObjectName("infoKey")
        key_label.setMinimumWidth(58)
        layout.addWidget(key_label)
        self.value = QLabel(value)
        self.value.setObjectName("infoValue")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.value.setToolTip(value)
        layout.addWidget(self.value, 1)

    def set_value(self, value: str) -> None:
        self.value.setText(value)
        self.value.setToolTip(value)


class DeviceCard(QFrame):
    """Vantage-style device card: host heading and inset information rows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumHeight(240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(5)
        header = QHBoxLayout()
        header.setSpacing(10)
        host = socket.gethostname() or platform.node() or "DawnOS"
        host_label = QLabel(host)
        host_label.setObjectName("deviceHost")
        host_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        host_label.setToolTip(host)
        header.addWidget(host_label, 1)
        tag = QLabel("本机")
        tag.setObjectName("tag")
        header.addWidget(tag)
        layout.addLayout(header)
        kind = QLabel("设备与系统信息")
        kind.setObjectName("deviceKind")
        layout.addWidget(kind)
        layout.addSpacing(6)
        panel = QFrame()
        panel.setObjectName("infoPanel")
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 3, 0, 3)
        panel_layout.setSpacing(0)
        self.rows = {
            "system": InfoRow("系统", system_pretty_name()),
            "kernel": InfoRow("内核", platform.release() or "—"),
            "cpu": InfoRow("处理器", cpu_model_name()),
            "uptime": InfoRow("已运行", "—"),
        }
        keys = list(self.rows)
        for index, key in enumerate(keys):
            panel_layout.addWidget(self.rows[key], 1)
            if index != len(keys) - 1:
                divider = QFrame()
                divider.setObjectName("infoDivider")
                divider.setFixedHeight(1)
                panel_layout.addWidget(divider)
        layout.addWidget(panel, 1)

    def set_uptime(self, text: str) -> None:
        self.rows["uptime"].set_value(text)


class TopProcessRow(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("topProcessRow")
        self.setMinimumHeight(24)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(6)
        self.rank = QLabel("—")
        self.rank.setObjectName("topRank")
        self.rank.setFixedWidth(24)
        self.rank.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.rank)
        self.name = QLabel("—")
        self.name.setObjectName("topName")
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.name, 1)
        self.pid = QLabel("—")
        self.pid.setObjectName("topMeta")
        self.pid.setFixedWidth(68)
        self.pid.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.pid)
        self.cpu = QLabel("—")
        self.cpu.setObjectName("topMeta")
        self.cpu.setFixedWidth(66)
        self.cpu.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.cpu)
        self.mem = QLabel("—")
        self.mem.setObjectName("topMeta")
        self.mem.setFixedWidth(92)
        self.mem.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.mem)

    def set_process(self, rank: int, row: ProcessRow, units: str, theme: Theme) -> None:
        self.rank.setText(str(rank))
        self.rank.setStyleSheet(
            f"color: {theme.accent if rank == 1 else theme.muted};"
            "font-size: 11px; font-weight: 800; background: transparent;")
        self.name.setText(row.name)
        self.name.setToolTip(f"{row.name} · PID {row.pid} · {row.user}")
        self.pid.setText(str(row.pid))
        self.cpu.setText(f"{row.cpu:.1f}%")
        if row.cpu >= 80:
            cpu_color = theme.red
        elif row.cpu >= 35:
            cpu_color = theme.amber
        elif row.cpu >= 1:
            cpu_color = theme.teal
        else:
            cpu_color = theme.muted
        self.cpu.setStyleSheet(
            f"color: {cpu_color}; font-size: 12px; font-weight: 700; background: transparent;")
        self.mem.setText(human_bytes(row.rss, units))
        self.mem.setToolTip(human_bytes(row.rss, units))

    def clear(self) -> None:
        for label in (self.rank, self.name, self.pid, self.cpu, self.mem):
            label.setText("—")
            label.setToolTip("")
        for label in (self.rank, self.cpu):
            label.setStyleSheet("")


class TopProcessesCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumHeight(176)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 10)
        layout.setSpacing(4)
        top = QHBoxLayout()
        title = QLabel("占用最高的进程")
        title.setObjectName("cardTitle")
        top.addWidget(title)
        top.addStretch(1)
        hint = QLabel("按 CPU 排序 · 前 5 项")
        hint.setObjectName("smallTag")
        top.addWidget(hint)
        layout.addLayout(top)
        header = QHBoxLayout()
        header.setContentsMargins(6, 0, 6, 0)
        header.setSpacing(6)
        rank_head = QLabel("")
        rank_head.setFixedWidth(24)
        header.addWidget(rank_head)
        name_head = QLabel("名称")
        name_head.setObjectName("topHeader")
        header.addWidget(name_head, 1)
        for text, width in (("PID", 68), ("CPU", 66), ("内存", 92)):
            label = QLabel(text)
            label.setObjectName("topHeader")
            label.setFixedWidth(width)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            header.addWidget(label)
        layout.addLayout(header)
        self.rows: list[TopProcessRow] = []
        for _ in range(5):
            row = TopProcessRow()
            layout.addWidget(row, 1)
            self.rows.append(row)

    def set_processes(self, processes: Iterable[ProcessRow], units: str, theme: Theme) -> None:
        top = sorted(processes, key=lambda p: (p.cpu, p.rss), reverse=True)[:len(self.rows)]
        for index, widget in enumerate(self.rows):
            if index < len(top):
                widget.set_process(index + 1, top[index], units, theme)
            else:
                widget.clear()


class CheckBadge(QWidget):
    """Custom painted check/radio indicator (no glyph dependency)."""

    def __init__(self, size: int = 24, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._checked = False
        self._theme = THEMES[DEFAULT_THEME]

    def set_state(self, theme: Theme, checked: bool) -> None:
        self._theme = theme
        self._checked = bool(checked)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API name
        del event
        t = self._theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if self._checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawEllipse(rect)
            tick = QPainterPath(QPointF(rect.left() + rect.width() * 0.27,
                                        rect.top() + rect.height() * 0.52))
            tick.lineTo(rect.left() + rect.width() * 0.43,
                        rect.top() + rect.height() * 0.68)
            tick.lineTo(rect.left() + rect.width() * 0.74,
                        rect.top() + rect.height() * 0.34)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.on_accent), 2.2, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(tick)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.scroll), 1.6))
            painter.drawEllipse(rect)


class ChoiceCard(QFrame):
    """Clickable/focusable settings card with selected property for QSS."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("choiceCard")
        self._selected = False
        self.setProperty("selected", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def _click_through(widget: QWidget) -> None:
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


class ThemePreview(QWidget):
    """Miniature of the overview page, rendered in a fixed theme."""

    def __init__(self, theme: Theme, parent=None):
        super().__init__(parent)
        self._theme = theme
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        _click_through(self)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API name
        del event
        t = self._theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        outer = QPainterPath()
        outer.addRoundedRect(r, 12, 12)
        painter.setClipPath(outer)
        painter.fillRect(r, QColor(t.window))
        sidebar_w = max(76.0, r.width() * 0.24)
        painter.fillRect(QRectF(r.left(), r.top(), sidebar_w, r.height()), QColor(t.sidebar))
        painter.setClipping(False)

        # Sidebar brand and navigation.
        brand_rect = QRectF(r.left() + 10, r.top() + 11, 17, 17)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent))
        painter.drawRoundedRect(brand_rect, 5, 5)
        brand_pen = QColor(t.text)
        brand_pen.setAlpha(125)
        painter.setPen(QPen(brand_pen, 3.2, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(r.left() + 34, r.top() + 15),
                         QPointF(r.left() + sidebar_w - 14, r.top() + 15))
        pale = QColor(t.muted)
        pale.setAlpha(110)
        painter.setPen(QPen(pale, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(r.left() + 34, r.top() + 23),
                         QPointF(r.left() + sidebar_w - 34, r.top() + 23))
        for i in range(3):
            y = r.top() + 43 + i * 20
            if i == 0:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(t.accent_soft))
                painter.drawRoundedRect(QRectF(r.left() + 8, y - 7, sidebar_w - 16, 15), 5, 5)
            bar_color = QColor(t.accent if i == 0 else t.muted)
            bar_color.setAlpha(180 if i == 0 else 110)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bar_color)
            painter.drawRoundedRect(QRectF(r.left() + 17, y - 2, sidebar_w * 0.46, 4), 2, 2)

        # Main heading and the small action pill.
        content_x = r.left() + sidebar_w + 12
        content_w = r.right() - content_x - 12
        text_color = QColor(t.text)
        text_color.setAlpha(210)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(text_color)
        painter.drawRoundedRect(QRectF(content_x, r.top() + 12, min(72.0, content_w * 0.34), 6), 3, 3)
        painter.setBrush(QColor(t.accent))
        painter.drawRoundedRect(QRectF(r.right() - 44, r.top() + 10, 32, 10), 5, 5)
        subtle = QColor(t.muted)
        subtle.setAlpha(90)
        painter.setBrush(subtle)
        painter.drawRoundedRect(QRectF(content_x, r.top() + 23, min(118.0, content_w * 0.55), 3), 1.5, 1.5)

        # Card helper -----------------------------------------------------
        def card(rect: QRectF, fill: str, radius: float = 7) -> None:
            painter.setPen(QPen(QColor(t.border), 1))
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(rect, radius, radius)

        def bar(rect: QRectF, color: str, alpha: int = 150, radius: float = 2) -> None:
            c = QColor(color)
            c.setAlpha(alpha)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(c)
            painter.drawRoundedRect(rect, radius, radius)

        # Row one: device card + ring card (Vantage-like split).
        top_y = r.top() + 36
        row1_h = max(46.0, r.height() * 0.40)
        gap = 7.0
        device_w = (content_w - gap) * 0.61
        ring_x = content_x + device_w + gap
        ring_w = content_w - device_w - gap
        card(QRectF(content_x, top_y, device_w, row1_h), t.card)
        card(QRectF(ring_x, top_y, ring_w, row1_h), t.card)
        bar(QRectF(content_x + 10, top_y + 10, device_w * 0.36, 5), t.text, 190, 2.5)
        panel = QRectF(content_x + 10, top_y + 22, device_w - 20, row1_h - 32)
        painter.setPen(QPen(QColor(t.border), 1))
        painter.setBrush(QColor(t.panel))
        painter.drawRoundedRect(panel, 5, 5)
        for i in range(4):
            yy = panel.top() + 7 + i * ((panel.height() - 12) / 4)
            bar(QRectF(panel.left() + 7, yy, panel.width() * 0.22, 3), t.muted, 120, 1.5)
            bar(QRectF(panel.left() + panel.width() * 0.56, yy, panel.width() * 0.34, 3),
                t.text_secondary, 125, 1.5)
        ring_side = min(row1_h - 18, ring_w - 24, 60.0)
        ring_rect = QRectF(ring_x + (ring_w - ring_side) / 2, top_y + 8, ring_side, ring_side)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(t.track), 4.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 0, 360 * 16)
        painter.setPen(QPen(QColor(t.blue), 4.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring_rect, 90 * 16, int(-360 * 16 * 0.68))
        bar(QRectF(ring_x + ring_w * 0.26, top_y + row1_h - 16, ring_w * 0.48, 4),
            t.text_secondary, 140, 2)

        # Row two: three KDE-like history cards.
        row2_y = top_y + row1_h + gap
        row2_h = max(40.0, r.bottom() - row2_y - 10)
        card_gap = 6.0
        card_w = (content_w - card_gap * 2) / 3
        colors = (t.teal, t.amber, t.violet)
        for i, color in enumerate(colors):
            x = content_x + i * (card_w + card_gap)
            card(QRectF(x, row2_y, card_w, row2_h), t.card)
            bar(QRectF(x + 8, row2_y + 8, card_w * 0.34, 4), t.muted, 130, 2)
            bar(QRectF(x + 8, row2_y + 16, card_w * 0.24, 6), t.text, 180, 2.5)
            graph = QRectF(x + 8, row2_y + 29, card_w - 16, max(8.0, row2_h - 38))
            path = QPainterPath(QPointF(graph.left(), graph.bottom() - graph.height() * 0.34))
            path.lineTo(graph.left() + graph.width() * 0.22, graph.bottom() - graph.height() * 0.58)
            path.lineTo(graph.left() + graph.width() * 0.40, graph.bottom() - graph.height() * 0.42)
            path.lineTo(graph.left() + graph.width() * 0.60, graph.bottom() - graph.height() * 0.78)
            path.lineTo(graph.left() + graph.width() * 0.82, graph.bottom() - graph.height() * 0.62)
            path.lineTo(graph.right(), graph.bottom() - graph.height() * 0.88)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(path)

        painter.setClipping(False)
        painter.setPen(QPen(QColor(t.border), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(outer)
        painter.end()


class ThemeChoice(ChoiceCard):
    def __init__(self, preview_theme: Theme, parent=None):
        super().__init__(parent)
        self._theme = THEMES[DEFAULT_THEME]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 13)
        layout.setSpacing(10)
        self.preview = ThemePreview(preview_theme)
        layout.addWidget(self.preview, 1)
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title = QLabel(f"{preview_theme.label}主题")
        title.setObjectName("choiceTitle")
        text_col.addWidget(title)
        desc = QLabel(preview_theme.description)
        desc.setObjectName("choiceDesc")
        desc.setWordWrap(True)
        text_col.addWidget(desc)
        bottom.addLayout(text_col, 1)
        self.badge = CheckBadge(24)
        bottom.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(bottom)
        for widget in (title, desc, self.badge):
            _click_through(widget)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.badge.set_state(theme, self._selected)

    def set_selected(self, selected: bool) -> None:
        super().set_selected(selected)
        self.badge.set_state(self._theme, selected)


class UnitChoice(ChoiceCard):
    def __init__(self, title: str, description: str, parent=None):
        super().__init__(parent)
        self._theme = THEMES[DEFAULT_THEME]
        self.setMinimumHeight(94)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(12)
        self.badge = CheckBadge(24)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        title_label = QLabel(title)
        title_label.setObjectName("choiceTitle")
        text_col.addWidget(title_label)
        desc = QLabel(description)
        desc.setObjectName("choiceDesc")
        desc.setWordWrap(True)
        text_col.addWidget(desc)
        layout.addLayout(text_col, 1)
        example_col = QVBoxLayout()
        example_col.setSpacing(1)
        self.example = QLabel("—")
        self.example.setObjectName("unitExample")
        self.example.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        example_col.addWidget(self.example)
        caption = QLabel("当前内存")
        caption.setObjectName("choiceCaption")
        caption.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        example_col.addWidget(caption)
        layout.addLayout(example_col)
        for widget in (title_label, desc, self.badge, self.example, caption):
            _click_through(widget)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.badge.set_state(theme, self._selected)

    def set_selected(self, selected: bool) -> None:
        super().set_selected(selected)
        self.badge.set_state(self._theme, selected)

    def set_example(self, text: str) -> None:
        self.example.setText(text)
        self.example.setToolTip(text)


# --------------------------------------------------------------------------- detail dialog
class ProcessDetailDialog(QDialog):
    """Read-only inspector for one PID, tolerant of AccessDenied."""

    def __init__(self, pid: int, theme: Theme | None = None,
                 units: str = UNIT_BINARY, parent=None):
        super().__init__(parent)
        theme = theme or THEMES[DEFAULT_THEME]
        self.setObjectName("detailDialog")
        self.setWindowTitle(f"进程详情 · PID {pid}")
        self.resize(760, 560)
        self.setModal(True)
        self.setStyleSheet(build_stylesheet(theme))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        title = QLabel("进程详情")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        hint = QLabel(f"PID {pid} · 以下信息来自 psutil，只读")
        hint.setObjectName("dialogHint")
        layout.addWidget(hint)
        body = QTextEdit()
        body.setObjectName("detailText")
        body.setReadOnly(True)
        body.setFont(QFont(MONO_FAMILY, 10))
        body.setPlainText(self._describe(pid, units))
        layout.addWidget(body, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("ghostButton")
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)

    @staticmethod
    def _describe(pid: int, units: str = UNIT_BINARY) -> str:
        try:
            p = psutil.Process(pid)
            with p.oneshot():
                name = p.name() or f"PID {pid}"
                status = status_text(p.status())
                user = p.username()
                try:
                    exe = p.exe()
                except (psutil.AccessDenied, OSError):
                    exe = "（权限不足）"
                try:
                    cwd = p.cwd()
                except (psutil.AccessDenied, OSError):
                    cwd = "（权限不足）"
                try:
                    cmdline = " ".join(p.cmdline()) or "—"
                except (psutil.AccessDenied, OSError):
                    cmdline = "（权限不足）"
                created = datetime.fromtimestamp(p.create_time()).strftime("%Y-%m-%d %H:%M:%S")
                try:
                    cpu_times = p.cpu_times()
                    cpu_seconds = float(cpu_times.user + cpu_times.system)
                except (psutil.AccessDenied, AttributeError):
                    cpu_seconds = 0.0
                mi = p.memory_info()
                mem_pct = p.memory_percent()
                threads = p.num_threads()
                try:
                    nice = str(p.nice())
                except psutil.AccessDenied:
                    nice = "（权限不足）"
            pairs = [
                ("名称", name), ("PID", str(pid)), ("状态", status), ("用户", user),
                ("可执行文件", exe), ("命令行", cmdline), ("工作目录", cwd),
                ("启动时间", created), ("线程数", str(threads)), ("Nice", nice),
                ("CPU 时间", format_cpu_time(cpu_seconds)),
                ("常驻内存", f"{human_bytes(mi.rss, units)}  ({mem_pct:.1f}%)"),
                ("虚拟内存", human_bytes(mi.vms, units)),
            ]
            return "\n".join(f"{k:<10}  {v}" for k, v in pairs)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return f"进程 PID {pid} 已退出。"
        except psutil.AccessDenied:
            return f"权限不足，无法读取 PID {pid} 的详细信息。"


# --------------------------------------------------------------------------- main window
class TaskManagerWindow(QMainWindow):
    COLUMN_WIDTHS = {1: 80, 2: 100, 3: 120, 4: 104, 5: 164}

    def __init__(self, interval: float = DEFAULT_INTERVAL, parent=None, *,
                 settings_path: Path | str | None = None,
                 theme: str | None = None, units: str | None = None):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1080, 720)
        self.resize(1280, 820)
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.interval = interval
        self._history_len = max(20, int(HISTORY_SECONDS / max(0.5, interval)))
        self._cpu_history: deque[float] = deque(maxlen=self._history_len)
        self._mem_history: deque[float] = deque(maxlen=self._history_len)
        self._disk_history: deque[float] = deque(maxlen=self._history_len)
        self._swap_history: deque[float] = deque(maxlen=self._history_len)
        self._last_snapshot: SystemSnapshot | None = None
        self._selected_pid_before_refresh: int | None = None
        self.current_page = "home"

        self._settings_path = (Path(settings_path) if settings_path is not None
                               else default_settings_path())
        self._prefs = load_preferences(self._settings_path)
        if theme in THEMES:
            self._prefs.theme = theme
        if units in UNITS:
            self._prefs.units = units
        self.theme = THEMES[self._prefs.theme]
        self.units = self._prefs.units

        self._build_ui()
        self.model = ProcessModel(self)
        self.proxy = ProcessFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        self.table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in self.COLUMN_WIDTHS.items():
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        self.table.selectionModel().currentRowChanged.connect(self._selection_changed)

        self.apply_theme(self._prefs.theme, persist=False)
        self.apply_units(self._prefs.units, persist=False)
        self._set_page("home")

        self.worker = MonitorWorker(interval, self)
        self.worker.snapshot_ready.connect(self.update_snapshot)
        self.worker.failed.connect(self._show_worker_error)
        self.worker.start()

    # ------------------------------------------------------------- construction
    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("root")
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(216)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(18, 22, 18, 20)
        side_layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        brand_icon = QLabel()
        if ICON_PATH.exists():
            brand_icon.setPixmap(QIcon(str(ICON_PATH)).pixmap(QSize(40, 40)))
        brand_icon.setFixedSize(40, 40)
        brand.addWidget(brand_icon)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_name = QLabel("DawnOS")
        brand_name.setObjectName("brandName")
        brand_text.addWidget(brand_name)
        brand_sub = QLabel("任务管理器")
        brand_sub.setObjectName("brandSub")
        brand_text.addWidget(brand_sub)
        brand.addLayout(brand_text, 1)
        side_layout.addLayout(brand)
        side_layout.addSpacing(24)
        nav_section = QLabel("系统监视")
        nav_section.setObjectName("navSection")
        side_layout.addWidget(nav_section)
        side_layout.addSpacing(2)

        self.nav_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key in ("home", "processes"):
            button = self._make_nav_button(key, group)
            side_layout.addWidget(button)
        side_layout.addStretch(1)
        divider = QFrame()
        divider.setObjectName("sidebarDivider")
        divider.setFixedHeight(1)
        side_layout.addWidget(divider)
        side_layout.addSpacing(6)
        settings_button = self._make_nav_button("settings", group)
        side_layout.addWidget(settings_button)
        side_layout.addSpacing(8)
        version = QLabel(f"版本 {APP_VERSION}")
        version.setObjectName("brandSub")
        side_layout.addWidget(version)
        root_layout.addWidget(sidebar)

        content = QWidget()
        content.setObjectName("content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(30, 22, 30, 24)
        content_layout.setSpacing(16)
        header = QHBoxLayout()
        header.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.page_title = QLabel("主页")
        self.page_title.setObjectName("pageTitle")
        title_col.addWidget(self.page_title)
        self.page_subtitle = QLabel("设备状态与系统资源一览")
        self.page_subtitle.setObjectName("pageSubtitle")
        title_col.addWidget(self.page_subtitle)
        header.addLayout(title_col)
        header.addStretch(1)
        self.live_badge = QLabel("●  实时监控")
        self.live_badge.setObjectName("liveBadge")
        header.addWidget(self.live_badge)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("primaryButton")
        self.refresh_btn.setMinimumHeight(38)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.setToolTip("立即刷新 (F5)")
        self.refresh_btn.clicked.connect(self.refresh_now)
        header.addWidget(self.refresh_btn)
        self.settings_btn = QPushButton()
        self.settings_btn.setObjectName("iconButton")
        self.settings_btn.setFixedSize(38, 38)
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.setToolTip("设置 (Ctrl+,)")
        self.settings_btn.clicked.connect(lambda: self._set_page("settings"))
        header.addWidget(self.settings_btn)
        content_layout.addLayout(header)

        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        self.page_widgets = {
            "home": self._build_home_page(),
            "processes": self._build_processes_page(),
            "settings": self._build_settings_page(),
        }
        for widget in self.page_widgets.values():
            self.pages.addWidget(widget)
        content_layout.addWidget(self.pages, 1)
        root_layout.addWidget(content, 1)

        QShortcut(QKeySequence("F5"), self, activated=self.refresh_now)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+,"), self,
                  activated=lambda: self._set_page("settings"))
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self.search, activated=self.search.clear)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self.table,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
                  activated=self.end_selected)

    def _make_nav_button(self, key: str, group: QButtonGroup) -> QPushButton:
        label = PAGE_META[key][0]
        button = QPushButton(label)
        button.setObjectName("navButton")
        button.setCheckable(True)
        button.setMinimumHeight(44)
        button.setIconSize(QSize(20, 20))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False, page=key: self._set_page(page))
        group.addButton(button)
        self.nav_buttons[key] = button
        return button

    def _build_home_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        row1 = QHBoxLayout()
        row1.setSpacing(18)
        self.device_card = DeviceCard()
        self.memory_card = MemoryCard()
        row1.addWidget(self.device_card, 5)
        row1.addWidget(self.memory_card, 3)
        layout.addLayout(row1, 3)
        row2 = QHBoxLayout()
        row2.setSpacing(18)
        self.cpu_card = MetricCard("CPU 使用率", "teal")
        self.disk_card = MetricCard("磁盘存储", "amber")
        self.swap_card = MetricCard("交换分区", "violet")
        row2.addWidget(self.cpu_card, 1)
        row2.addWidget(self.disk_card, 1)
        row2.addWidget(self.swap_card, 1)
        layout.addLayout(row2, 3)
        self.top_card = TopProcessesCard()
        layout.addWidget(self.top_card, 2)
        return page

    def _build_processes_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        panel = QFrame()
        panel.setObjectName("tablePanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(18, 16, 18, 10)
        panel_layout.setSpacing(10)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("搜索名称、PID、用户或状态…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(340)
        self._search_action = self.search.addAction(
            QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._search_changed)
        controls.addWidget(self.search)
        self.result_count = QLabel("正在获取进程列表…")
        self.result_count.setObjectName("processCount")
        controls.addWidget(self.result_count)
        controls.addStretch(1)
        self.end_btn = QPushButton("结束任务")
        self.end_btn.setObjectName("dangerButton")
        self.end_btn.setMinimumHeight(36)
        self.end_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.end_btn.setToolTip("结束选中的进程 (Delete)")
        self.end_btn.setEnabled(False)
        self.end_btn.clicked.connect(self.end_selected)
        controls.addWidget(self.end_btn)
        panel_layout.addLayout(controls)

        self.table = QTableView()
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(39)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().setMinimumSectionSize(60)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(self._show_details_for_index)
        panel_layout.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.status_left = QLabel("正在启动监控…")
        self.status_left.setObjectName("statusLeft")
        footer.addWidget(self.status_left)
        footer.addStretch(1)
        hint = QLabel("点击列标题排序 · 右键或双击查看详情 · F5 刷新")
        hint.setObjectName("statusHint")
        footer.addWidget(hint)
        panel_layout.addLayout(footer)
        layout.addWidget(panel, 1)
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        appearance = QLabel("外观")
        appearance.setObjectName("sectionTitle")
        layout.addWidget(appearance)
        layout.addSpacing(10)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(18)
        self._theme_choices: dict[str, ThemeChoice] = {}
        for key in (THEME_DARK, THEME_LIGHT):
            choice = ThemeChoice(THEMES[key])
            choice.clicked.connect(lambda k=key: self._choose_theme(k))
            theme_row.addWidget(choice, 1)
            self._theme_choices[key] = choice
        layout.addLayout(theme_row)
        layout.addSpacing(24)

        units_title = QLabel("显示单位")
        units_title.setObjectName("sectionTitle")
        layout.addWidget(units_title)
        layout.addSpacing(10)
        units_row = QHBoxLayout()
        units_row.setSpacing(18)
        self.unit_choices: dict[str, UnitChoice] = {}
        specs = (
            (UNIT_BINARY, "二进制单位（IEC）",
             "按 1024 进位：KiB、MiB、GiB，与 KDE 系统监视器一致"),
            (UNIT_DECIMAL, "十进制单位（SI）",
             "按 1000 进位：KB、MB、GB，与存储厂商标称一致"),
        )
        for key, title, description in specs:
            choice = UnitChoice(title, description)
            choice.clicked.connect(lambda k=key: self._choose_units(k))
            units_row.addWidget(choice, 1)
            self.unit_choices[key] = choice
        layout.addLayout(units_row)
        layout.addSpacing(22)

        about = QFrame()
        about.setObjectName("card")
        about_layout = QHBoxLayout(about)
        about_layout.setContentsMargins(20, 14, 20, 14)
        about_layout.setSpacing(14)
        icon = QLabel()
        if ICON_PATH.exists():
            icon.setPixmap(QIcon(str(ICON_PATH)).pixmap(QSize(42, 42)))
        icon.setFixedSize(42, 42)
        about_layout.addWidget(icon)
        about_text = QVBoxLayout()
        about_text.setSpacing(2)
        about_title = QLabel("DawnOS 任务管理器")
        about_title.setObjectName("cardTitle")
        about_text.addWidget(about_title)
        about_desc = QLabel(
            f"版本 {APP_VERSION} · 后台每 {self.interval:.1f} 秒本地采样，不联网、不上传数据")
        about_desc.setObjectName("smallTag")
        about_text.addWidget(about_desc)
        about_layout.addLayout(about_text, 1)
        shortcuts = QLabel("F5 刷新    Ctrl+F 搜索进程    Ctrl+, 设置")
        shortcuts.setObjectName("smallTag")
        shortcuts.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        about_layout.addWidget(shortcuts)
        layout.addWidget(about)

        layout.addSpacing(12)
        self.settings_note = QLabel("更改会立即生效，并自动保存到当前用户设置。")
        self.settings_note.setObjectName("settingsNote")
        layout.addWidget(self.settings_note)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------- theme/units
    def _update_icons(self) -> None:
        t = self.theme
        for key, button in self.nav_buttons.items():
            button.setIcon(make_nav_icon(key, t.muted, t.accent))
        self.settings_btn.setIcon(make_icon("settings", t.text_secondary))
        if hasattr(self, "_search_action"):
            self._search_action.setIcon(make_icon("search", t.muted))

    def _store_preferences(self) -> None:
        if save_preferences(self._prefs, self._settings_path):
            self.settings_note.setText("更改会立即生效，并已保存到当前用户设置。")
        else:
            self.settings_note.setText(
                f"设置已在本次运行生效，但无法保存到：{self._settings_path}")

    def apply_theme(self, name: str, persist: bool = True) -> None:
        if name not in THEMES:
            name = DEFAULT_THEME
        theme = THEMES[name]
        self.theme = theme
        app = QApplication.instance()
        if app is not None:
            app.setPalette(build_palette(theme))
            app.setStyleSheet(build_stylesheet(theme))
        self._update_icons()
        for card in (self.cpu_card, self.disk_card, self.swap_card):
            card.apply_theme(theme)
        self.memory_card.apply_theme(theme)
        for choice in self._theme_choices.values():
            choice.set_theme(theme)
        for choice in self.unit_choices.values():
            choice.set_theme(theme)
        for key, choice in self._theme_choices.items():
            choice.set_selected(key == name)
        if hasattr(self, "model"):
            self.model.set_theme(theme)
        if self._last_snapshot is not None:
            self._render_snapshot(self._last_snapshot)
        if persist:
            self._prefs.theme = name
            self._store_preferences()

    def apply_units(self, units: str, persist: bool = True) -> None:
        if units not in UNITS:
            units = DEFAULT_UNITS
        self.units = units
        if hasattr(self, "model"):
            self.model.set_units(units)
        for key, choice in self.unit_choices.items():
            choice.set_selected(key == units)
        if self._last_snapshot is not None:
            self._render_snapshot(self._last_snapshot)
        if persist:
            self._prefs.units = units
            self._store_preferences()

    def _choose_theme(self, key: str) -> None:
        self.apply_theme(key, persist=True)

    def _choose_units(self, key: str) -> None:
        self.apply_units(key, persist=True)

    # ------------------------------------------------------------- navigation
    def _set_page(self, key: str) -> None:
        if key not in self.page_widgets:
            return
        self.current_page = key
        self.pages.setCurrentWidget(self.page_widgets[key])
        title, subtitle = PAGE_META[key]
        self.page_title.setText(title)
        self.page_subtitle.setText(subtitle)
        self.nav_buttons[key].setChecked(True)

    def _focus_search(self) -> None:
        if self.current_page != "processes":
            self._set_page("processes")
        self.search.setFocus()
        self.search.selectAll()

    def refresh_now(self) -> None:
        self.status_left.setText("正在刷新…")
        self.worker.wake()

    # ------------------------------------------------------------- process page
    def _search_changed(self, text: str) -> None:
        self.proxy.set_query(text)
        self._update_counts()

    def _restore_selection(self, pid: int | None) -> None:
        if pid is None:
            return
        for r, row in enumerate(self.model.rows):
            if row.pid == pid:
                idx = self.proxy.mapFromSource(self.model.index(r, 0))
                if idx.isValid():
                    self.table.selectRow(idx.row())
                return

    def _selected_pid(self) -> int | None:
        idx = self.table.currentIndex()
        if not idx.isValid():
            return None
        src = self.proxy.mapToSource(idx)
        if not src.isValid() or not (0 <= src.row() < len(self.model.rows)):
            return None
        return self.model.rows[src.row()].pid

    def _selection_changed(self, current: QModelIndex, previous: QModelIndex) -> None:
        del previous
        self.end_btn.setEnabled(current.isValid())

    def _update_counts(self) -> None:
        if self._last_snapshot is None:
            return
        total = len(self.model.rows)
        shown = self.proxy.rowCount()
        if self.search.text().strip():
            self.result_count.setText(f"找到 {shown} / {total} 个进程")
        else:
            self.result_count.setText(f"共 {total} 个进程")
        self.status_left.setText(
            f"上次刷新 {time.strftime('%H:%M:%S', time.localtime(self._last_snapshot.timestamp))}"
            f" · 每 {self.interval:.1f} 秒自动采样")

    # ------------------------------------------------------------- data updates
    def _render_snapshot(self, snapshot: SystemSnapshot) -> None:
        t = self.theme
        u = self.units
        cores = getattr(psutil, "cpu_count", lambda logical=True: 0)(logical=True) or 0
        hottest = max(snapshot.cpu_per_core or [0.0])
        self.cpu_card.set_value(
            snapshot.cpu_total,
            f"{cores} 个逻辑核心 · 最高核心 {hottest:.0f}%",
            self._cpu_history,
        )
        self.disk_card.set_value(
            snapshot.disk_percent,
            f"{human_bytes(snapshot.disk_used, u)} / {human_bytes(snapshot.disk_total, u)}",
            self._disk_history,
        )
        if snapshot.swap_total:
            swap_text = (f"{human_bytes(snapshot.swap_used, u)} / "
                         f"{human_bytes(snapshot.swap_total, u)}")
        else:
            swap_text = "未启用交换分区"
        self.swap_card.set_value(snapshot.swap_percent, swap_text, self._swap_history)
        self.memory_card.set_value(
            snapshot.memory_percent,
            f"{human_bytes(snapshot.memory_used, u)} / {human_bytes(snapshot.memory_total, u)}",
            f"可用 {human_bytes(snapshot.memory_available, u)}",
        )
        try:
            uptime = max(0.0, snapshot.timestamp - float(psutil.boot_time()))
            self.device_card.set_uptime(format_uptime(uptime))
        except Exception:  # noqa: BLE001 - boot time is optional information
            self.device_card.set_uptime("—")
        self.top_card.set_processes(snapshot.processes, u, t)
        for key, choice in self.unit_choices.items():
            choice.set_example(
                f"{human_bytes(snapshot.memory_used, key)} / "
                f"{human_bytes(snapshot.memory_total, key)}")

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        self._last_snapshot = snapshot
        selected = self._selected_pid()
        self._cpu_history.append(snapshot.cpu_total)
        self._mem_history.append(snapshot.memory_percent)
        self._disk_history.append(snapshot.disk_percent)
        self._swap_history.append(snapshot.swap_percent)
        self._render_snapshot(snapshot)
        self.table.setUpdatesEnabled(False)
        try:
            self.model.set_rows(snapshot.processes)
            self._restore_selection(selected)
        finally:
            self.table.setUpdatesEnabled(True)
        self.end_btn.setEnabled(self.table.currentIndex().isValid())
        self._update_counts()

    def _show_worker_error(self, message: str) -> None:
        self.status_left.setText(f"读取进程失败：{message}")

    def _show_details_for_index(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        pid = self._selected_pid()
        if pid is None:
            return
        ProcessDetailDialog(pid, self.theme, self.units, self).exec()

    def _show_details(self) -> None:
        pid = self._selected_pid()
        if pid is not None:
            ProcessDetailDialog(pid, self.theme, self.units, self).exec()

    def _context_menu(self, pos) -> None:
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        menu = QMenu(self)
        act_detail = QAction("查看进程详情", self)
        act_detail.triggered.connect(self._show_details)
        menu.addAction(act_detail)
        menu.addSeparator()
        act_end = QAction("结束任务", self)
        act_end.setEnabled(bool(self.end_btn.isEnabled()))
        act_end.triggered.connect(self.end_selected)
        menu.addAction(act_end)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def end_selected(self) -> None:
        pid = self._selected_pid()
        if pid is None:
            self._show_info("请先选择一个进程。", QMessageBox.Icon.Information)
            return
        row = next((p for p in self.model.rows if p.pid == pid), None)
        if row is None:
            return
        if pid == os.getpid():
            self._show_info("这是任务管理器自己，不能在这里结束。", QMessageBox.Icon.Warning)
            return
        if pid <= 1:
            self._show_info("PID 1 是系统初始化进程，不能结束。", QMessageBox.Icon.Warning)
            return
        answer = QMessageBox.question(
            self, "结束任务",
            f"确定要结束 “{row.name}” 吗？\n\nPID {pid} · 用户 {row.user}\n"
            "未保存的工作可能会丢失。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            proc = psutil.Process(pid)
            if proc.name() != row.name:
                raise RuntimeError("进程已变化，请刷新后重试")
            proc.terminate()
            self.status_left.setText(f"已向 {row.name} (PID {pid}) 发送结束请求")
        except psutil.NoSuchProcess:
            self.status_left.setText("进程已经退出")
        except psutil.AccessDenied:
            self._show_info("权限不足：该进程属于其他用户或系统服务，需要以管理员身份运行。",
                            QMessageBox.Icon.Warning)
        except Exception as exc:  # noqa: BLE001
            self._show_info(f"无法结束进程：{exc}", QMessageBox.Icon.Warning)
        self.worker.wake()

    def _show_info(self, text: str, icon=QMessageBox.Icon.Information) -> None:
        box = QMessageBox(self)
        box.setIcon(icon)
        box.setWindowTitle(APP_NAME)
        box.setText(text)
        box.exec()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        self.worker.stop()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DawnOS 任务管理器")
    parser.add_argument("--version", action="version",
                        version=f"DawnOS Task Manager {APP_VERSION}")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                        help="后台采样间隔（秒，默认 1.5）")
    args, qt_args = parser.parse_known_args(argv)
    if psutil is None:
        print("缺少 python3-psutil：请安装 dawnos-taskmanager 的依赖。", file=sys.stderr)
        return 1
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("DawnOS Task Manager")
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("DawnOS")
    app.setDesktopFileName("dawnos-taskmanager")
    app.setStyle("Fusion")
    app.setFont(QFont(FONT_FAMILY, 10))
    window = TaskManagerWindow(max(0.5, args.interval))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
