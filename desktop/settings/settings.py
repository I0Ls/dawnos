# -*- coding: utf-8 -*-
"""
DawnOS 设置（独立客户端）。

app_id = dawn-settings；合成器把它居中。
它是唯一写 ~/.config/dawnos/settings.json 的地方，
壁纸 / 面板 / 合成器都监听这个文件的 mtime 自动生效。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication, QColorDialog, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from dawnos_common import config, theme


class ColorButton(QPushButton):
    def __init__(self, value: str):
        super().__init__()
        self._value = value or "#ffffff"
        self.setFixedHeight(30)
        self.clicked.connect(self._pick)
        self._refresh()

    def _refresh(self):
        self.setText(self._value)
        self.setStyleSheet(
            f"background: {self._value}; color: "
            f"{'#06111f' if QColor(self._value).lightness() > 140 else '#f4f8ff'};"
            "border: 1px solid rgba(255,255,255,0.20); border-radius: 8px;"
            "font-weight: 600;")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._value), self, "选择颜色")
        if c.isValid():
            self._value = c.name()
            self._refresh()

    def value(self) -> str:
        return self._value


class Settings(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("Settings")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("DawnOS Settings")
        self.resize(560, 560)

        self.cfg = config.load()
        self._orig = copy.deepcopy(self.cfg)

        title = QLabel("DawnOS 设置")
        title.setObjectName("Title")
        hint = QLabel("改动保存在 ~/.config/dawnos/settings.json，桌面组件会自动生效")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)

        # ---- 外观
        self.c_accent = ColorButton(self.cfg["wallpaper"]["accent"])
        self.c_top = ColorButton(self.cfg["wallpaper"]["top"])
        self.c_bottom = ColorButton(self.cfg["wallpaper"]["bottom"])
        g_look = QGroupBox("外观")
        f1 = QFormLayout(g_look)
        f1.setContentsMargins(14, 18, 14, 12)
        f1.setSpacing(10)
        f1.addRow("强调色", self.c_accent)
        f1.addRow("壁纸顶部", self.c_top)
        f1.addRow("壁纸底部", self.c_bottom)

        # ---- 面板
        self.s_height = QSpinBox()
        self.s_height.setRange(28, 64)
        self.s_height.setValue(int(self.cfg["panel"]["height"]))
        self.s_opacity = QDoubleSpinBox()
        self.s_opacity.setRange(0.30, 1.00)
        self.s_opacity.setSingleStep(0.05)
        self.s_opacity.setDecimals(2)
        self.s_opacity.setValue(float(self.cfg["panel"]["opacity"]))
        g_panel = QGroupBox("面板")
        f2 = QFormLayout(g_panel)
        f2.setContentsMargins(14, 18, 14, 12)
        f2.setSpacing(10)
        f2.addRow("高度（px）", self.s_height)
        f2.addRow("不透明度", self.s_opacity)

        # ---- 岛
        self.s_margin = QSpinBox()
        self.s_margin.setRange(0, 60)
        self.s_margin.setValue(int(self.cfg["island"]["margin_top"]))
        g_island = QGroupBox("灵动岛")
        f3 = QFormLayout(g_island)
        f3.setContentsMargins(14, 18, 14, 12)
        f3.setSpacing(10)
        f3.addRow("距顶部（px）", self.s_margin)

        self.status = QLabel("")
        self.status.setObjectName("Hint")

        btn_default = QPushButton("恢复默认")
        btn_cancel = QPushButton("关闭")
        btn_save = QPushButton("保存并应用")
        btn_save.setObjectName("Primary")
        btn_default.clicked.connect(self.restore)
        btn_cancel.clicked.connect(self.close)
        btn_save.clicked.connect(self.save)

        row = QHBoxLayout()
        row.addWidget(btn_default)
        row.addStretch(1)
        row.addWidget(self.status)
        row.addWidget(btn_cancel)
        row.addWidget(btn_save)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(title)
        lay.addWidget(hint)
        lay.addWidget(g_look)
        lay.addWidget(g_panel)
        lay.addWidget(g_island)
        lay.addStretch(1)
        lay.addLayout(row)

        self.setStyleSheet(theme.settings_qss(
            self.cfg["wallpaper"]["accent"]))

    def restore(self):
        self.cfg = copy.deepcopy(config.DEFAULTS)
        self.c_accent._value = self.cfg["wallpaper"]["accent"]
        self.c_accent._refresh()
        self.c_top._value = self.cfg["wallpaper"]["top"]
        self.c_top._refresh()
        self.c_bottom._value = self.cfg["wallpaper"]["bottom"]
        self.c_bottom._refresh()
        self.s_height.setValue(int(self.cfg["panel"]["height"]))
        self.s_opacity.setValue(float(self.cfg["panel"]["opacity"]))
        self.s_margin.setValue(int(self.cfg["island"]["margin_top"]))
        self.status.setText("已恢复默认值，点保存生效")

    def save(self):
        self.cfg["wallpaper"]["accent"] = self.c_accent.value()
        self.cfg["wallpaper"]["top"] = self.c_top.value()
        self.cfg["wallpaper"]["bottom"] = self.c_bottom.value()
        self.cfg["panel"]["height"] = int(self.s_height.value())
        self.cfg["panel"]["opacity"] = float(self.s_opacity.value())
        self.cfg["island"]["margin_top"] = int(self.s_margin.value())
        try:
            config.save(self.cfg)
            self._orig = copy.deepcopy(self.cfg)
            self.status.setText("已保存")
            self.setStyleSheet(theme.settings_qss(
                self.cfg["wallpaper"]["accent"]))
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"保存失败：{e}")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("DawnOS Settings")
    app.setDesktopFileName("dawn-settings")
    app.setQuitOnLastWindowClosed(True)
    w = Settings()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
