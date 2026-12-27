#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DawnOS 1.0.0beta (Prism) 图形安装器。

界面：欢迎 → 磁盘与分区 → 系统组件 → 用户 → 确认 → 安装进度 → 完成。
真正动磁盘的逻辑在 dawnos-install.py（以 root 运行），这里只负责收集选项。

用法：
    dawnos-installer-gui                 # live 桌面里点“安装 DawnOS”
    dawnos-installer-gui --demo          # 只翻页，不安装（调试界面）
    dawnos-installer-gui --shots DIR     # 无头渲染每一页为 PNG
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import QPointF, QProcess, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QPainter, QPixmap)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                             QComboBox, QFileDialog, QFormLayout, QFrame,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
                             QProgressBar, QPushButton, QSizePolicy, QSpinBox,
                             QStackedWidget, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

VERSION = "1.0.0beta"
CODENAME = "prism"
INSTALLER_BUILD = "20261226"
ACCENT = QColor("#4fd1ff")
ACCENT2 = QColor("#7a5cff")
USER_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")
HOST_RE = re.compile(
    r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\Z")

HERE = Path(__file__).resolve().parent


def asset(*names: str) -> Path:
    """按“源码目录 → 已安装目录”的顺序找资源。"""
    roots = [HERE / "assets", Path("/usr/share/dawnos"),
             Path("/opt/dawnos/installer-assets")]
    for name in names:
        for root in roots:
            p = root / name
            if p.exists():
                return p
    return roots[0] / names[0]


def engine_path() -> str:
    local = HERE / "dawnos-install.py"
    if local.exists():          # 源码目录 / 测试时与 GUI 放在一起
        return str(local)
    installed = Path("/usr/local/sbin/dawnos-install")
    if installed.exists():
        return str(installed)
    return str(local)


def human_size(n: int) -> str:
    if n <= 0:
        return "?"
    t = n / (1024 ** 4)
    if t >= 1:
        return f"{t:.2f} TB"
    g = n / (1024 ** 3)
    return f"{g:.1f} GB"


def lerp(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


# ---------------------------------------------------------------- 背景与标志
class Background(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pix = QPixmap(str(asset("wallpaper.png")))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self.pix.isNull():
            scaled = self.pix.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            p.drawPixmap(x, y, scaled)
        p.fillRect(self.rect(), QColor(3, 7, 16, 120))


class Logo(QWidget):
    """把用户手打的 d/a/o 标志用等宽字体画出来，按行做青→紫渐变。"""

    def __init__(self, text_path: Path, parent=None):
        super().__init__(parent)
        try:
            self.lines = text_path.read_text(encoding="utf-8").rstrip("\n").splitlines()
        except Exception:  # noqa: BLE001
            self.lines = ["DawnOS"]
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        cols = max((len(x) for x in self.lines), default=1)
        rows = max(1, len(self.lines))

        font = QFont("DejaVu Sans Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        # 先按高度定字号，再按宽度收紧
        size_h = int(self.height() / (rows * 1.18))
        probe = QFont(font)
        probe.setPixelSize(100)
        char_w = QFontMetricsF(probe).horizontalAdvance("M")
        size_w = int(100 * self.width() / max(1.0, cols * char_w))
        px = max(5, min(size_h, size_w))
        font.setPixelSize(px)
        p.setFont(font)

        fm = p.fontMetrics()
        cw = fm.horizontalAdvance("M")
        lh = fm.height()
        total_w = cols * cw
        total_h = rows * lh
        ox = 0
        oy = (self.height() - total_h) / 2 + fm.ascent()

        for i, line in enumerate(self.lines):
            t = i / max(1, rows - 1)
            p.setPen(lerp(ACCENT, ACCENT2, t))
            p.drawText(QPointF(ox, oy + i * lh), line)


# ---------------------------------------------------------------- 页面基类
class Page(QWidget):
    def __init__(self, wiz: "Wizard"):
        super().__init__()
        self.wiz = wiz

    def validate(self) -> str | None:
        return None

    def on_enter(self):
        pass


# ---------------------------------------------------------------- 欢迎页
class WelcomePage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.logo = Logo(asset("logo.txt"))
        self.logo.setFixedHeight(280)
        lay.addWidget(self.logo)

        title = QLabel(f"DawnOS {VERSION}")
        title.setObjectName("h1")
        lay.addWidget(title)

        sub = QLabel(f"{CODENAME.upper()} · 破晓岛")
        sub.setObjectName("sub")
        lay.addWidget(sub)

        text = QLabel(
            "欢迎来到破晓。\n\n"
            "这个安装器会把 DawnOS 写入你选择的磁盘：KDE Plasma 桌面、"
            "破晓岛，以及为这台机器编译的 7.4.0 内核。\n\n"
            "安装会清空目标磁盘。开始前，请确认重要数据已经备份。")
        text.setWordWrap(True)
        text.setObjectName("body")
        lay.addSpacing(12)
        lay.addWidget(text)
        lay.addStretch(1)

        tip = QLabel("提示：整个安装过程大约 5–15 分钟，取决于磁盘速度。")
        tip.setObjectName("sub")
        lay.addWidget(tip)


# ---------------------------------------------------------------- 磁盘页
class DiskPage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        head = QHBoxLayout()
        h = QLabel("选择安装位置")
        h.setObjectName("h2")
        head.addWidget(h)
        head.addStretch(1)
        self.refresh_btn = QPushButton("刷新磁盘")
        self.refresh_btn.setToolTip("重新扫描磁盘（例如刚接入的硬盘或虚拟机磁盘）")
        self.refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self.refresh_btn)
        lay.addLayout(head)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["磁盘", "容量", "接口", "型号"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(150)
        self.table.itemSelectionChanged.connect(self._on_select)
        lay.addWidget(self.table)

        self.hint = QLabel("正在扫描磁盘…")
        self.hint.setObjectName("sub")
        lay.addWidget(self.hint)

        warn = QLabel(
            "整块磁盘会被重新分区：512 MiB EFI 系统分区 + ext4 根分区。"
            "磁盘上的原有数据会全部丢失。")
        warn.setObjectName("warn")
        warn.setWordWrap(True)
        lay.addWidget(warn)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("根分区大小"), 0, 0)
        self.root_spin = QSpinBox()
        self.root_spin.setRange(0, 1000000)
        self.root_spin.setSingleStep(4096)
        self.root_spin.setSuffix(" MiB")
        self.root_spin.setSpecialValueText("使用全部剩余空间")
        self.root_spin.setValue(0)
        grid.addWidget(self.root_spin, 0, 1)

        grid.addWidget(QLabel("交换文件"), 1, 0)
        self.swap = QComboBox()
        self.swap.addItem("不创建", 0)
        self.swap.addItem("2 GiB", 2048)
        self.swap.addItem("4 GiB", 4096)
        self.swap.addItem("8 GiB", 8192)
        self.swap.setCurrentIndex(2)
        grid.addWidget(self.swap, 1, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        lay.addStretch(1)

        self.disks: list[dict] = []

    def populate(self, disks: list[dict]):
        self.disks = disks
        self.table.setRowCount(0)
        for d in disks:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, val in enumerate((d["path"], human_size(d["size"]),
                                     d["tran"], d["model"])):
                item = QTableWidgetItem(str(val))
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, d)
                self.table.setItem(r, c, item)
        if disks:
            self.hint.setText(
                f"已发现 {len(disks)} 块可用磁盘（Live 启动介质已自动排除）。")
            self.table.selectRow(0)
            self._on_select()
        else:
            self.hint.setText(
                "没有找到可安装的磁盘。请接入目标磁盘后点“刷新磁盘”。")

    def refresh(self, force_sample: bool = False):
        if force_sample:
            self.populate([
                {"path": "/dev/sda", "size": 500 * 1024 ** 3,
                 "tran": "sata", "model": "WDC WD5000AZLX-00K4KA0"},
                {"path": "/dev/nvme0n1", "size": 1024 * 1024 ** 3,
                 "tran": "nvme", "model": "DawnOS Test Disk"},
            ])
            return
        disks = []
        try:
            out = subprocess.run(
                ["lsblk", "-J", "-b", "-d", "-o", "NAME,SIZE,MODEL,TRAN"],
                capture_output=True, text=True).stdout
            live = self.wiz.live_disk()
            for d in json.loads(out or "{}").get("blockdevices", []):
                path = "/dev/" + (d.get("name") or "")
                if re.match(r"^/dev/(loop|ram|zram|sr|fd)", path):
                    continue
                if live and os.path.realpath(path) == os.path.realpath(live):
                    continue
                disks.append({
                    "path": path,
                    "size": int(d.get("size") or 0),
                    "tran": (d.get("tran") or "-").strip(),
                    "model": (d.get("model") or "-").strip() or "-",
                })
        except Exception:  # noqa: BLE001
            pass
        self.populate(disks)

    def _on_select(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self.disks):
            self.root_spin.setMaximum(0)
            return
        mib = self.disks[row]["size"] // (1024 ** 2)
        self.root_spin.setMaximum(max(0, mib - 1024))

    def on_enter(self):
        if not self.disks:
            self.refresh()

    def selected(self) -> dict | None:
        row = self.table.currentRow()
        if 0 <= row < len(self.disks):
            return self.disks[row]
        return None

    def validate(self) -> str | None:
        if self.selected() is None:
            return "请选择要安装的磁盘。"
        return None


# ---------------------------------------------------------------- 组件页
COMPONENTS = [
    ("island", "破晓岛", "顶部居中的动态岛，安装后开机自启。", True, False),
    ("firewall", "防火墙", "启用 ufw，默认拒绝入站连接。", False, True),
    ("input", "中文输入法", "fcitx5 与拼音输入法。", False, True),
    ("office", "办公套件", "LibreOffice Writer / Calc / Impress。", False, True),
    ("dev", "开发工具", "gcc、make、git、Python 开发环境。", False, True),
    ("printing", "打印支持", "CUPS 与打印机配置工具。", False, True),
]


class ComponentsPage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        h = QLabel("选择系统组件")
        h.setObjectName("h2")
        lay.addWidget(h)

        sub = QLabel("基础系统与 KDE Plasma 始终安装；下面是可选项。")
        sub.setObjectName("sub")
        lay.addWidget(sub)
        lay.addSpacing(6)

        self.boxes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        for i, (tag, title, desc, default, net) in enumerate(COMPONENTS):
            cb = QCheckBox(title + ("  *" if net else ""))
            cb.setChecked(default)
            self.boxes[tag] = cb
            d = QLabel(desc)
            d.setObjectName("sub")
            d.setWordWrap(True)
            grid.addWidget(cb, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(d, i, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        lay.addStretch(1)

        note = QLabel("* 需要联网，安装时会从清华大学镜像源下载。")
        note.setObjectName("sub")
        lay.addWidget(note)

    def components(self) -> list[str]:
        return [t for t, cb in self.boxes.items() if cb.isChecked()]


# ---------------------------------------------------------------- 用户页
class UserPage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        h = QLabel("创建你的账户")
        h.setObjectName("h2")
        lay.addWidget(h)

        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)

        self.hostname = QLineEdit("dawnos")
        self.username = QLineEdit("dawn")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm = QLineEdit()
        self.confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_pw = QCheckBox("显示密码")
        self.show_pw.toggled.connect(self._toggle_password)

        self.timezone = QComboBox()
        self.timezone.setEditable(True)
        for tz in ("Asia/Shanghai", "Asia/Hong_Kong", "Asia/Taipei",
                   "Asia/Tokyo", "Europe/London", "America/New_York",
                   "UTC"):
            self.timezone.addItem(tz)
        self.locale = QComboBox()
        self.locale.addItems(["zh_CN.UTF-8", "en_US.UTF-8"])

        self.autologin = QCheckBox("开机自动登录到桌面（锁屏仍可用）")
        self.autologin.setChecked(True)

        form.addRow("主机名", self.hostname)
        form.addRow("用户名", self.username)
        form.addRow("密码", self.password)
        form.addRow("确认密码", self.confirm)
        form.addRow("", self.show_pw)
        form.addRow("时区", self.timezone)
        form.addRow("语言", self.locale)
        form.addRow("", self.autologin)
        lay.addLayout(form)
        lay.addStretch(1)

        tip = QLabel("用户名只能包含小写字母、数字、下划线和短横线。")
        tip.setObjectName("sub")
        lay.addWidget(tip)

    def _toggle_password(self, checked: bool):
        mode = (QLineEdit.EchoMode.Normal if checked
                else QLineEdit.EchoMode.Password)
        self.password.setEchoMode(mode)
        self.confirm.setEchoMode(mode)

    def validate(self) -> str | None:
        user = self.username.text().strip()
        hostname = self.hostname.text().strip()
        timezone = self.timezone.currentText().strip()
        if not USER_RE.fullmatch(user):
            return "用户名不合法：只能用小写字母、数字、下划线或短横线。"
        if len(hostname) > 253 or not HOST_RE.fullmatch(hostname):
            return "主机名不合法：每段只能包含字母、数字和内部短横线。"
        if (not timezone or timezone.startswith("/")
                or ".." in Path(timezone).parts
                or not (Path("/usr/share/zoneinfo") / timezone).is_file()):
            return f"时区无效：{timezone or '（空）'}。请选择 /usr/share/zoneinfo 中存在的时区。"
        if not self.password.text():
            return "密码不能为空。"
        if self.password.text() != self.confirm.text():
            return "两次输入的密码不一致。"
        if any(ch in self.password.text() for ch in ":\n\r"):
            return "密码不能包含冒号或换行。"
        return None


# ---------------------------------------------------------------- 确认页
class ConfirmPage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        h = QLabel("确认安装")
        h.setObjectName("h2")
        lay.addWidget(h)

        self.summary = QLabel()
        self.summary.setObjectName("body")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.summary)
        lay.addStretch(1)

        warn = QLabel("这一步会永久清空目标磁盘，无法撤销。")
        warn.setObjectName("warn")
        lay.addWidget(warn)

        row = QHBoxLayout()
        row.addWidget(QLabel("输入 ERASE 继续："))
        self.erase = QLineEdit()
        self.erase.setPlaceholderText("ERASE")
        self.erase.textChanged.connect(lambda _: self.wiz.update_nav())
        row.addWidget(self.erase, 1)
        lay.addLayout(row)

    def on_enter(self):
        d = self.wiz.disk_page.selected()
        u = self.wiz.user_page
        c = self.wiz.comp_page
        comps = c.components()
        labels = {t: title for t, title, *_ in COMPONENTS}
        esc = lambda value: html.escape(str(value))
        root_mb = self.wiz.disk_page.root_spin.value()
        swap_text = self.wiz.disk_page.swap.currentText()
        disk_text = (f"{esc(d['path'])}  ·  {human_size(d['size'])}"
                     if d else "?")
        root_text = ("全部剩余空间" if not root_mb
                     else f"{root_mb} MiB")
        self.summary.setText(
            f"<table cellspacing='7'>"
            f"<tr><td style='color:#9fb0c7'>目标磁盘</td><td>{disk_text}</td></tr>"
            f"<tr><td style='color:#9fb0c7'>分区</td><td>512 MiB ESP + ext4 根分区（{root_text}）</td></tr>"
            f"<tr><td style='color:#9fb0c7'>交换文件</td><td>{esc(swap_text)}</td></tr>"
            f"<tr><td style='color:#9fb0c7'>内核</td><td>7.4.0-dawnos（自编译）</td></tr>"
            f"<tr><td style='color:#9fb0c7'>主机名</td><td>{esc(u.hostname.text().strip())}</td></tr>"
            f"<tr><td style='color:#9fb0c7'>用户</td><td>{esc(u.username.text().strip())}</td></tr>"
            f"<tr><td style='color:#9fb0c7'>时区 / 语言</td><td>{esc(u.timezone.currentText().strip())} · {esc(u.locale.currentText())}</td></tr>"
            f"<tr><td style='color:#9fb0c7'>组件</td><td>{esc('、'.join(labels.get(x, x) for x in comps) or '仅基础系统')}</td></tr>"
            f"<tr><td style='color:#9fb0c7'>自动登录</td><td>{'是' if u.autologin.isChecked() else '否'}</td></tr>"
            f"</table>")

    def validate(self) -> str | None:
        if self.erase.text().strip() != "ERASE":
            return "请输入 ERASE 以确认清空磁盘。"
        return None


# ---------------------------------------------------------------- 进度页
class ProgressPage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        h = QLabel("正在安装 DawnOS")
        h.setObjectName("h2")
        lay.addWidget(h)

        self.status = QLabel("准备开始…")
        self.status.setObjectName("body")
        lay.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        lay.addWidget(self.bar)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(4000)
        lay.addWidget(self.log, 1)

        tip = QLabel("安装过程中请不要断电、不要拔掉安装介质。")
        tip.setObjectName("warn")
        lay.addWidget(tip)

    def append(self, text: str):
        self.log.appendPlainText(text)


# ---------------------------------------------------------------- 完成页
class FinishPage(Page):
    def __init__(self, wiz):
        super().__init__(wiz)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        self.title = QLabel("安装完成")
        self.title.setObjectName("h1")
        lay.addWidget(self.title)

        self.body = QLabel(
            "DawnOS 已经写入磁盘。拔掉安装介质后重启，就能进入 "
            "KDE Plasma 桌面和破晓岛。")
        self.body.setObjectName("body")
        self.body.setWordWrap(True)
        lay.addWidget(self.body)
        lay.addStretch(1)

        row = QHBoxLayout()
        self.reboot_btn = QPushButton("立即重启")
        self.reboot_btn.setObjectName("primary")
        self.reboot_btn.clicked.connect(self._reboot)
        self.exit_btn = QPushButton("退出安装器")
        self.exit_btn.clicked.connect(QApplication.quit)
        self.retry_btn = QPushButton("返回修改")
        self.retry_btn.clicked.connect(self.wiz.retry_after_failure)
        self.retry_btn.hide()
        row.addStretch(1)
        row.addWidget(self.retry_btn)
        row.addWidget(self.exit_btn)
        row.addWidget(self.reboot_btn)
        lay.addLayout(row)

    def set_result(self, ok: bool, msg: str = ""):
        if ok:
            self.title.setText("安装完成")
            self.body.setText(
                "DawnOS 已经写入磁盘。拔掉安装介质后重启，就能进入 "
                "KDE Plasma 桌面和破晓岛。")
            self.reboot_btn.show()
            self.retry_btn.hide()
            self.exit_btn.setText("退出安装器")
        else:
            self.title.setText("安装失败")
            self.body.setText(msg or "安装没有完成，请查看日志。")
            self.reboot_btn.hide()
            self.retry_btn.show()
            self.exit_btn.setText("退出安装器")

    def _reboot(self):
        for cmd in (["sudo", "-n", "systemctl", "reboot"],
                    ["systemctl", "reboot"]):
            try:
                subprocess.Popen(cmd)
                return
            except Exception:  # noqa: BLE001
                continue


# ---------------------------------------------------------------- 主窗口
class Wizard(QMainWindow):
    def __init__(self, demo: bool = False):
        super().__init__()
        self.demo = demo
        self.proc: QProcess | None = None
        self._buf = ""
        self._last_error = ""
        self._recent: list[str] = []
        self._config_path: Path | None = None

        self.setWindowTitle(f"DawnOS {VERSION} 安装器")
        self.resize(1120, 740)

        root = Background()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(28, 24, 28, 22)

        self.card = QFrame()
        self.card.setObjectName("card")
        outer.addWidget(self.card, 1)

        inner = QVBoxLayout(self.card)
        inner.setContentsMargins(38, 30, 38, 24)
        inner.setSpacing(16)

        self.stack = QStackedWidget()
        inner.addWidget(self.stack, 1)

        self.welcome = WelcomePage(self)
        self.disk_page = DiskPage(self)
        self.comp_page = ComponentsPage(self)
        self.user_page = UserPage(self)
        self.confirm_page = ConfirmPage(self)
        self.progress_page = ProgressPage(self)
        self.finish_page = FinishPage(self)
        self.pages = [self.welcome, self.disk_page, self.comp_page,
                      self.user_page, self.confirm_page,
                      self.progress_page, self.finish_page]
        for p in self.pages:
            self.stack.addWidget(p)

        nav = QHBoxLayout()
        self.step = QLabel("步骤 1 / 5")
        self.step.setObjectName("sub")
        nav.addWidget(self.step)
        nav.addStretch(1)
        self.back_btn = QPushButton("上一步")
        self.back_btn.clicked.connect(self.go_back)
        self.next_btn = QPushButton("下一步")
        self.next_btn.setObjectName("primary")
        self.next_btn.clicked.connect(self.go_next)
        nav.addWidget(self.back_btn)
        nav.addWidget(self.next_btn)
        inner.addLayout(nav)
        self.nav_widgets = (self.step, self.back_btn, self.next_btn)

        self.stack.currentChanged.connect(self.on_page_changed)
        self.on_page_changed(0)

    def closeEvent(self, event):
        if (self.proc is not None
                and self.proc.state() != QProcess.ProcessState.NotRunning):
            QMessageBox.information(
                self, "安装正在进行",
                "DawnOS 正在写入目标磁盘，现在关闭会中断安装。\n"
                "请等待安装完成后再关闭安装器。")
            event.ignore()
            return
        super().closeEvent(event)

    def retry_after_failure(self):
        """失败后回到确认页，让用户修正选项再试一次。"""
        self._last_error = ""
        self.confirm_page.erase.clear()
        self.set_page(4)

    # ------------------------------------------------------------ 导航
    def set_page(self, i: int):
        self.stack.setCurrentIndex(i)

    def on_page_changed(self, i: int):
        page = self.pages[i]
        if i <= 4:
            self.step.show()
            self.back_btn.show()
            self.next_btn.show()
            self.step.setText(f"步骤 {i + 1} / 5")
            self.back_btn.setEnabled(i > 0)
            self.next_btn.setText("开始安装" if i == 4 else "下一步")
        else:
            for w in self.nav_widgets:
                w.hide()
        if i == 6:
            self.step.hide()
        page.on_enter()
        self.update_nav()

    def update_nav(self):
        i = self.stack.currentIndex()
        if i == 4:
            self.next_btn.setEnabled(
                self.confirm_page.erase.text().strip() == "ERASE")
        else:
            self.next_btn.setEnabled(True)

    def go_back(self):
        i = self.stack.currentIndex()
        if 0 < i <= 4:
            self.set_page(i - 1)

    def go_next(self):
        i = self.stack.currentIndex()
        page = self.pages[i]
        err = page.validate()
        if err:
            QMessageBox.warning(self, "还不能继续", err)
            return
        if i == 4:
            self.start_install()
        elif i < 4:
            self.set_page(i + 1)

    # ------------------------------------------------------------ 安装
    def live_disk(self) -> str | None:
        def disk_of(path: str) -> str | None:
            try:
                src = subprocess.run(
                    ["findmnt", "-n", "-o", "SOURCE", path],
                    capture_output=True, text=True).stdout.strip()
                if not src.startswith("/dev/"):
                    return None
                parent = subprocess.run(
                    ["lsblk", "-no", "PKNAME", src],
                    capture_output=True, text=True).stdout.strip()
                return "/dev/" + parent if parent else src
            except Exception:  # noqa: BLE001
                return None

        d = disk_of("/")
        if d:
            return d
        for p in ("/cdrom", "/run/live/medium"):
            if os.path.ismount(p):
                d = disk_of(p)
                if d:
                    return d
        return None

    def start_install(self):
        if self.demo:
            self.set_page(5)
            self.progress_page.bar.setValue(62)
            self.progress_page.status.setText("正在复制系统文件（演示模式）")
            self.progress_page.append("[demo] 这里会显示安装引擎的实时日志。")
            return

        disk = self.disk_page.selected()
        u = self.user_page
        cfg = {
            "disk": disk["path"],
            "source": "/",
            "hostname": u.hostname.text().strip(),
            "user": u.username.text().strip(),
            "password": u.password.text(),
            "timezone": u.timezone.currentText().strip(),
            "locale": u.locale.currentText(),
            "autologin": u.autologin.isChecked(),
            "components": self.comp_page.components(),
            "swap_mb": self.disk_page.swap.currentData(),
            "root_size_mb": self.disk_page.root_spin.value(),
            "erase": "ERASE",
        }
        try:
            subprocess.run(["sudo", "-n", "true"], check=True,
                           capture_output=True)
        except Exception:  # noqa: BLE001
            QMessageBox.critical(
                self, "没有权限",
                "当前环境没有免密 sudo。请在终端里运行：\n\n"
                "  sudo dawnos-install")
            return

        path = Path("/tmp/dawnos-install-config.json")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        self._config_path = path

        self.set_page(5)
        self._last_error = ""
        self._recent = []
        self.progress_page.log.clear()
        self.progress_page.bar.setValue(0)
        self.progress_page.status.setText("正在启动安装引擎…")

        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.start("sudo", ["-n", engine_path(), "--config", str(path)])
        if not self.proc.waitForStarted(4000):
            QMessageBox.critical(self, "启动失败", "无法启动安装引擎。")
            self.set_page(4)

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput()).decode(
            errors="replace")
        self._buf += data
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.startswith("DAWN_PROGRESS "):
                parts = line.split(" ", 2)
                if len(parts) == 3:
                    try:
                        self.progress_page.bar.setValue(int(parts[1]))
                    except ValueError:
                        pass
                    self.progress_page.status.setText(parts[2])
            elif line.strip():
                self.progress_page.append(line)
                self._recent.append(line.strip())
                del self._recent[:-3]
                if "安装失败：" in line:
                    self._last_error = re.sub(
                        r"^\[\d\d:\d\d:\d\d\]\s*", "", line.strip())

    def _finished(self, code: int, _status):
        if self._config_path:
            try:
                self._config_path.unlink()
            except OSError:
                pass
        ok = code == 0
        msg = self._last_error or "安装引擎返回了错误。"
        if not ok and not self._last_error:
            msg = f"安装引擎没有成功启动或提前退出（退出码 {code}）。"
            if self._recent:
                msg += "\n最后输出：" + " | ".join(self._recent[-2:])
        if not ok and "/var/log/dawnos-install.log" not in msg:
            msg += "\n\n日志见 /var/log/dawnos-install.log。"
        self.finish_page.set_result(
            ok, "" if ok else msg)
        self.set_page(6)


# ---------------------------------------------------------------- 样式与入口
STYLE = """
* { color: #e6edf7; font-family: "Noto Sans CJK SC", "Noto Sans", sans-serif; font-size: 14px; }
#card { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(6,11,24,158), stop:0.55 rgba(8,14,28,122),
        stop:1 rgba(12,18,38,150));
        border: 1px solid rgba(79,209,255,90); border-radius: 20px; }
QLabel#h1 { font-size: 32px; font-weight: 600; color: #f4f9ff; }
QLabel#h2 { font-size: 21px; font-weight: 600; color: #f4f9ff; }
QLabel#sub { color: #93a6bf; font-size: 13px; }
QLabel#body { color: #d6e1ee; font-size: 14px; line-height: 150%; }
QLabel#warn { color: #ffb86b; font-size: 13px; }
QPushButton { background: rgba(79,209,255,28); border: 1px solid rgba(79,209,255,120);
              border-radius: 10px; padding: 9px 24px; color: #dff6ff; }
QPushButton:hover { background: rgba(79,209,255,55); }
QPushButton:disabled { color: #5c6678; border-color: rgba(92,102,120,90); background: transparent; }
QPushButton#primary { background: #2fb7e6; color: #04121c; border: none; font-weight: 600; }
QPushButton#primary:hover { background: #4fd1ff; }
QLineEdit, QComboBox, QSpinBox { background: rgba(255,255,255,16); border: 1px solid rgba(130,160,190,90);
                                 border-radius: 8px; padding: 7px 10px; }
QComboBox QAbstractItemView { background: #0d1526; selection-background-color: #2fb7e6; }
QTableWidget { background: rgba(255,255,255,10); border: 1px solid rgba(130,160,190,70);
               border-radius: 10px; gridline-color: rgba(130,160,190,45); }
QHeaderView::section { background: #0e182a; border: none; padding: 7px; color: #9fb0c7; }
QTableWidget::item:selected { background: rgba(79,209,255,85); color: #f4f9ff; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 17px; height: 17px; border-radius: 5px;
                       border: 1px solid rgba(140,170,200,140);
                       background: rgba(255,255,255,18); }
QCheckBox::indicator:hover { border-color: rgba(79,209,255,200); }
QCheckBox::indicator:checked { background: #2fb7e6; border-color: #4fd1ff; }
QProgressBar { border: 1px solid rgba(79,209,255,90); border-radius: 8px;
               background: rgba(255,255,255,12); text-align: center; min-height: 18px; }
QProgressBar::chunk { background: #2fb7e6; border-radius: 7px; }
QPlainTextEdit { background: rgba(0,0,0,90); border: 1px solid rgba(130,160,190,70);
                 border-radius: 8px; font-family: "DejaVu Sans Mono", monospace;
                 font-size: 12px; color: #b9c7d8; }
"""


def take_shots(outdir: Path):
    outdir.mkdir(parents=True, exist_ok=True)
    app = QApplication([sys.argv[0]])
    app.setStyleSheet(STYLE)
    w = Wizard(demo=True)
    w.disk_page.populate([
        {"path": "/dev/sda", "size": 500 * 1024 ** 3,
         "tran": "sata", "model": "WDC WD5000AZLX-00K4KA0"},
        {"path": "/dev/nvme0n1", "size": 1024 * 1024 ** 3,
         "tran": "nvme", "model": "DawnOS Test Disk"},
    ])
    w.resize(1120, 740)
    w.show()
    app.processEvents()

    w.set_page(0)
    app.processEvents()
    w.grab().save(str(outdir / "1-welcome.png"))

    w.set_page(1)
    app.processEvents()
    w.grab().save(str(outdir / "2-disk.png"))

    w.set_page(2)
    app.processEvents()
    w.grab().save(str(outdir / "3-components.png"))

    w.set_page(3)
    app.processEvents()
    w.grab().save(str(outdir / "4-user.png"))

    w.confirm_page.on_enter()
    w.confirm_page.erase.setText("ERASE")
    w.set_page(4)
    app.processEvents()
    w.grab().save(str(outdir / "5-confirm.png"))

    w.set_page(5)
    w.progress_page.bar.setValue(62)
    w.progress_page.status.setText("正在复制系统文件…")
    w.progress_page.append("[12:03:41] $ rsync -aAX / /mnt/dawnos-target/")
    w.progress_page.append("[12:04:02] 已复制 2.1 GiB / 4.3 GiB")
    app.processEvents()
    w.grab().save(str(outdir / "6-progress.png"))

    w.finish_page.set_result(True)
    w.set_page(6)
    app.processEvents()
    w.grab().save(str(outdir / "7-finish.png"))
    print(f"已输出到 {outdir}")


def main() -> int:
    ap = argparse.ArgumentParser(description="DawnOS installer GUI")
    ap.add_argument("--demo", action="store_true",
                    help="只翻页，不真正安装")
    ap.add_argument("--shots", metavar="DIR",
                    help="无头渲染每一页为 PNG 后退出")
    args = ap.parse_args()

    if args.shots:
        take_shots(Path(args.shots))
        return 0

    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    w = Wizard(demo=args.demo)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
