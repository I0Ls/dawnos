# -*- coding: utf-8 -*-
"""
DawnOS 应用启动器（独立客户端）。

app_id = dawn-launcher；合成器把它居中并给键盘焦点。
本地 socket `dawn-launcher` 用来被 Super+Space / 面板按钮切换显示。
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from dawnos_common import config, theme

SESSION = os.environ.get("DAWN_SESSION", "default")
SOCKET = f"dawn-launcher-{SESSION}"
SERVICE_DIRS = [
    Path.home() / ".local/share/applications",
    Path("/usr/share/applications"),
]
FIELD_CODE = re.compile(r"%[fFuUiIcCkKdDnNvVmM]")


def _read_desktop(path: Path):
    data = {}
    in_entry = False
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        return None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            in_entry = (s == "[Desktop Entry]")
            continue
        if not in_entry or not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        data[k.strip()] = v.strip()
    if data.get("Type") != "Application":
        return None
    if str(data.get("NoDisplay", "")).lower() == "true":
        return None
    if str(data.get("Hidden", "")).lower() == "true":
        return None
    exec_line = data.get("Exec", "")
    if not exec_line:
        return None
    name = (data.get("Name[zh_CN]") or data.get("Name") or path.stem).strip()
    comment = (data.get("Comment[zh_CN]") or data.get("Comment") or "").strip()
    icon = data.get("Icon", "").strip()
    terminal = str(data.get("Terminal", "")).lower() == "true"
    return {"name": name, "comment": comment, "exec": exec_line,
            "icon": icon, "terminal": terminal}


def scan_apps():
    seen = set()
    apps = []
    for d in SERVICE_DIRS:
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.desktop")):
            app = _read_desktop(path)
            if not app:
                continue
            key = (app["name"].casefold(), app["exec"])
            if key in seen:
                continue
            seen.add(key)
            apps.append(app)
    apps.sort(key=lambda a: a["name"].casefold())
    return apps


def launch_app(app: dict, cfg: dict):
    cmd = shlex.split(FIELD_CODE.sub("", app["exec"]).strip())
    if not cmd:
        return
    if app.get("terminal"):
        term = cfg["desktop"].get("terminal") or "konsole"
        cmd = ([term, "-e"] if term.endswith("konsole") else [term]) + cmd
    try:
        subprocess.Popen(cmd, env=os.environ.copy(), start_new_session=True)
    except Exception:  # noqa: BLE001
        pass


class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("Launcher")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("DawnOS Launcher")
        self.resize(720, 520)

        self.cfg = config.load()
        self.apps = scan_apps()

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索应用…")
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._launch_current)

        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        self.list.itemActivated.connect(lambda _i: self._launch_current())
        self.list.itemDoubleClicked.connect(lambda _i: self._launch_current())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        self.setStyleSheet(theme.launcher_qss(
            self.cfg["wallpaper"]["accent"]))
        self._fill(self.apps)

        self.server = QLocalServer(self)
        QLocalServer.removeServer(SOCKET)
        self.server.newConnection.connect(self._on_conn)
        self.server.listen(SOCKET)

        self.hide()

    def _fill(self, apps):
        self.list.clear()
        for app in apps:
            item = QListWidgetItem(app["name"])
            if app["comment"]:
                item.setToolTip(app["comment"])
            icon = QIcon.fromTheme(app["icon"]) if app["icon"] else QIcon()
            if icon.isNull():
                icon = QIcon.fromTheme("application-x-executable")
            if not icon.isNull():
                item.setIcon(icon)
            item.setData(Qt.ItemDataRole.UserRole, app)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _filter(self, text):
        q = (text or "").strip().casefold()
        if not q:
            self._fill(self.apps)
            return
        self._fill([a for a in self.apps
                    if q in a["name"].casefold()
                    or q in a["comment"].casefold()
                    or q in a["exec"].casefold()])

    def _launch_current(self):
        item = self.list.currentItem()
        if item is None:
            return
        launch_app(item.data(Qt.ItemDataRole.UserRole), self.cfg)
        self.hide()

    def toggle(self):
        if self.isVisible():
            self.hide()
        else:
            self.cfg = config.load()
            self.apps = scan_apps()
            self.search.clear()
            self._fill(self.apps)
            self.show()
            self.raise_()
            self.search.setFocus()

    def _on_conn(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            if sock is None:
                continue
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                self._read(sock)

    def _read(self, sock: QLocalSocket):
        data = bytes(sock.readAll()).decode(errors="ignore").strip()
        if data in ("toggle", "show", "toggle-launcher"):
            self.toggle()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._launch_current()
            return
        if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            row = self.list.currentRow()
            step = 1 if e.key() == Qt.Key.Key_Down else -1
            row = max(0, min(self.list.count() - 1, row + step))
            self.list.setCurrentRow(row)
            return
        super().keyPressEvent(e)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("DawnOS Launcher")
    app.setDesktopFileName("dawn-launcher")
    app.setQuitOnLastWindowClosed(False)

    probe = QLocalSocket()
    probe.connectToServer(SOCKET)
    if probe.waitForConnected(150):
        probe.write(b"toggle\n")
        probe.waitForBytesWritten(150)
        return 0                 # 已有一个启动器，交给它切换

    w = Launcher()
    if "--show" in sys.argv:
        w.toggle()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
