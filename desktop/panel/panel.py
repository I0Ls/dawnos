# -*- coding: utf-8 -*-
"""
DawnOS 底部面板（独立客户端）。

app_id = dawn-panel；合成器把它钉在屏幕底部、铺满宽度、压在普通窗口上方。
内容：品牌 / 时钟 / 终端 / 应用启动器 / 设置。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QWidget,
)

from dawnos_common import config, theme

PY = "/usr/bin/python3"
HERE = Path(__file__).resolve().parent
SESSION = os.environ.get("DAWN_SESSION", "default")
SINGLETON = f"dawn-panel-{SESSION}"


class TaskButton(QPushButton):
    """任务栏里的一个窗口按钮：左键聚焦，中键关闭。"""

    def __init__(self, win: dict, panel: "DawnPanel"):
        title = win.get("title") or win.get("app_id") or "窗口"
        if len(title) > 26:
            title = title[:25] + "…"
        super().__init__(title, panel)
        self.win_id = win.get("id")
        self.panel = panel
        self.setToolTip(win.get("title") or win.get("app_id") or "")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMaximumWidth(200)
        self._apply_focus(bool(win.get("focused")))
        self.clicked.connect(self._activate)

    def _apply_focus(self, focused: bool):
        accent = self.panel.cfg["wallpaper"]["accent"]
        if focused:
            self.setStyleSheet(
                f"QPushButton {{ background: {theme.rgba(accent, 0.24)};"
                f" color: #eaf8ff; border: 1px solid {theme.rgba(accent, 0.55)};"
                " border-radius: 8px; padding: 3px 10px; }")
        else:
            self.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.05);"
                " color: #dbe6fb; border: 1px solid transparent;"
                " border-radius: 8px; padding: 3px 10px; }"
                "QPushButton:hover { background: rgba(255,255,255,0.12); }")

    def _activate(self):
        self.panel.send_ipc({"type": "activate", "id": self.win_id})

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            self.panel.send_ipc({"type": "close", "id": self.win_id})
            return
        super().mousePressEvent(e)


class DawnPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("DawnPanel")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("DawnOS Panel")

        # 单实例：已有面板在跑就别再开一个
        self.server = QLocalServer(self)
        QLocalServer.removeServer(SINGLETON)
        self.server.listen(SINGLETON)

        self.cfg = config.load()
        self._mtime = config.mtime()
        self._apply_style()

        self.brand = QLabel("DAWN")
        self.brand.setObjectName("Brand")
        self.clock = QLabel("")
        self.clock.setObjectName("Clock")
        self.date = QLabel("")
        self.date.setObjectName("Date")

        self.btn_term = QPushButton("终端")
        self.btn_apps = QPushButton("应用")
        self.btn_settings = QPushButton("设置")
        self.btn_term.clicked.connect(self.open_terminal)
        self.btn_apps.clicked.connect(self.toggle_launcher)
        self.btn_settings.clicked.connect(self.open_settings)

        # 任务栏：合成器通过 unix socket 推窗口列表过来
        self.tasks = QWidget()
        self.task_lay = QHBoxLayout(self.tasks)
        self.task_lay.setContentsMargins(0, 0, 0, 0)
        self.task_lay.setSpacing(6)
        self.task_lay.addStretch(1)
        self.windows: list[dict] = []
        self._tasks_key = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 0, 18, 0)
        lay.setSpacing(10)
        lay.addWidget(self.brand)
        lay.addWidget(self.tasks, 1)
        lay.addSpacing(10)
        lay.addWidget(self.clock)
        lay.addWidget(self.date)
        lay.addWidget(self.btn_term)
        lay.addWidget(self.btn_apps)
        lay.addWidget(self.btn_settings)

        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)
        self._clock.start(1000)
        self._tick()

        self._poll = QTimer(self)
        self._poll.timeout.connect(self._reload)
        self._poll.start(2000)

        self._ipc_buf = b""
        self._ipc = QLocalSocket(self)
        self._ipc.readyRead.connect(self._read_ipc)
        self._ipc.disconnected.connect(self._schedule_ipc)
        self._ipc.errorOccurred.connect(lambda _e: self._schedule_ipc())
        self._ipc_retry = QTimer(self)
        self._ipc_retry.setSingleShot(True)
        self._ipc_retry.timeout.connect(self._connect_ipc)
        self._connect_ipc()

    # ---------------------------------------------------------------- 任务栏 IPC
    def _connect_ipc(self):
        state = self._ipc.state()
        if state in (QLocalSocket.LocalSocketState.ConnectedState,
                     QLocalSocket.LocalSocketState.ConnectingState):
            return
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"),
                            f"dawn-shell-{SESSION}.sock")
        self._ipc.connectToServer(path)

    def _schedule_ipc(self):
        if not self._ipc_retry.isActive():
            self._ipc_retry.start(1500)

    def _read_ipc(self):
        self._ipc_buf += bytes(self._ipc.readAll())
        while b"\n" in self._ipc_buf:
            line, self._ipc_buf = self._ipc_buf.split(b"\n", 1)
            if not line.strip():
                continue
            try:
                msg = json.loads(line.decode("utf-8", errors="ignore"))
            except Exception:  # noqa: BLE001
                continue
            if msg.get("type") == "windows":
                self._update_tasks(msg.get("windows") or [])
            elif msg.get("type") == "shutdown":
                QApplication.instance().quit()

    def _update_tasks(self, windows: list[dict]):
        key = tuple((w.get("id"), w.get("title"), bool(w.get("focused")))
                    for w in windows)
        if key == self._tasks_key:
            return
        self._tasks_key = key
        self.windows = windows

        while self.task_lay.count():
            item = self.task_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        shown = windows[:7]
        for win in shown:
            self.task_lay.addWidget(TaskButton(win, self))
        if len(windows) > len(shown):
            more = QLabel(f"+{len(windows) - len(shown)}")
            more.setObjectName("Hint")
            self.task_lay.addWidget(more)
        self.task_lay.addStretch(1)

        if os.environ.get("DAWN_DEBUG"):
            print(f"[panel] windows={len(windows)}", flush=True)

    def send_ipc(self, obj: dict):
        if self._ipc.state() == QLocalSocket.LocalSocketState.ConnectedState:
            self._ipc.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())

    def _apply_style(self):
        self.cfg = config.load()
        self.setFixedHeight(int(self.cfg["panel"]["height"]))
        if self.width() < 640:
            self.resize(1280, int(self.cfg["panel"]["height"]))
        self.setStyleSheet(theme.panel_qss(
            self.cfg["wallpaper"]["accent"], float(self.cfg["panel"]["opacity"])))

    def _reload(self):
        m = config.mtime()
        if m != self._mtime:
            self._mtime = m
            self._apply_style()

    def _tick(self):
        now = datetime.now()
        week = "一二三四五六日"[now.weekday()]
        self.clock.setText(now.strftime("%H:%M"))
        self.date.setText(now.strftime(f"%m月%d日 周{week}"))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if os.environ.get("DAWN_DEBUG"):
            print(f"[panel] resize {self.width()}x{self.height()}", flush=True)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        path = QPainterPath()
        # 底部两个角留在屏幕外，只圆上面两个角
        path.addRoundedRect(QRectF(0, 0, w, h + 18), 14, 14)
        alpha = float(self.cfg["panel"]["opacity"])
        p.fillPath(path, QColor(7, 11, 20, int(255 * alpha)))
        p.setPen(QColor(255, 255, 255, 26))
        p.drawLine(0, 0, w, 0)
        p.end()

    # ---------------------------------------------------------------- 动作
    def open_terminal(self):
        term = self.cfg["desktop"].get("terminal") or "konsole"
        cmd = [term, "--separate"] if term.endswith("konsole") else [term]
        try:
            subprocess.Popen(cmd, env=os.environ.copy(), start_new_session=True)
        except FileNotFoundError:
            pass

    def toggle_launcher(self):
        try:
            subprocess.Popen(
                [PY, str(HERE / "ctl.py"), "toggle-launcher"],
                env=os.environ.copy(), start_new_session=True)
        except Exception:  # noqa: BLE001
            pass

    def open_settings(self):
        try:
            subprocess.Popen(
                [PY, str(ROOT / "desktop" / "settings" / "settings.py")],
                env=os.environ.copy(), start_new_session=True)
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("DawnOS Panel")
    app.setDesktopFileName("dawn-panel")
    app.setQuitOnLastWindowClosed(False)

    probe = QLocalSocket()
    probe.connectToServer(SINGLETON)
    if probe.waitForConnected(150):
        return 0                 # 已有面板在跑

    w = DawnPanel()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
