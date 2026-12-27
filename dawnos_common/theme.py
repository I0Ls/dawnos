# -*- coding: utf-8 -*-
"""DawnOS 视觉常量 / Qt 样式表生成（纯字符串，不 import Qt）。"""

from __future__ import annotations

FONT = "Noto Sans CJK SC"
MONO = "JetBrains Mono, Noto Sans Mono CJK SC, monospace"


def rgba(hex_color: str, alpha: float) -> str:
    """#rrggbb + alpha -> rgba(r,g,b,a)"""
    h = (hex_color or "#ffffff").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:  # noqa: BLE001
        r = g = b = 255
    return f"rgba({r},{g},{b},{max(0.0, min(1.0, alpha)):.3f})"


def panel_qss(accent: str, opacity: float) -> str:
    # 面板底色由 Panel.paintEvent 画（要圆角 + 顶部亮线），
    # 这里只负责子控件，避免 QSS 再叠一层把透明度翻倍。
    return f"""
    QLabel {{ color: #e8eefc; background: transparent; }}
    QLabel#Brand {{ color: {accent}; font-weight: 700; letter-spacing: 1px; }}
    QLabel#Clock {{ color: #f4f8ff; font-weight: 600; }}
    QLabel#Date  {{ color: #8fa3c4; }}
    QPushButton {{
        color: #dbe6fb; background: transparent; border: none;
        padding: 4px 12px; border-radius: 8px;
    }}
    QPushButton:hover {{ background: {rgba('#ffffff', 0.10)}; }}
    QPushButton:pressed {{ background: {rgba('#ffffff', 0.16)}; }}
    """


def launcher_qss(accent: str) -> str:
    return f"""
    QWidget#Launcher {{
        background: {rgba('#0a101d', 0.94)};
        border: 1px solid {rgba('#ffffff', 0.12)};
        border-radius: 18px;
    }}
    QLineEdit {{
        color: #eef4ff; background: {rgba('#ffffff', 0.07)};
        border: 1px solid {rgba('#ffffff', 0.12)};
        border-radius: 10px; padding: 9px 12px; font-size: 15px;
    }}
    QLineEdit:focus {{ border: 1px solid {accent}; }}
    QListWidget {{
        color: #e6eeff; background: transparent; border: none;
        outline: none; font-size: 14px;
    }}
    QListWidget::item {{ padding: 8px 10px; border-radius: 9px; }}
    QListWidget::item:hover {{ background: {rgba('#ffffff', 0.08)}; }}
    QListWidget::item:selected {{ background: {rgba(accent, 0.22)}; }}
    """


def settings_qss(accent: str) -> str:
    return f"""
    QWidget#Settings {{
        background: {rgba('#0a101d', 0.97)};
        border: 1px solid {rgba('#ffffff', 0.12)};
        border-radius: 16px;
    }}
    QLabel {{ color: #e8eefc; background: transparent; }}
    QLabel#Title {{ font-size: 20px; font-weight: 700; }}
    QLabel#Hint {{ color: #8fa3c4; font-size: 12px; }}
    QGroupBox {{
        color: #cfe0ff; border: 1px solid {rgba('#ffffff', 0.10)};
        border-radius: 10px; margin-top: 12px; padding-top: 8px;
    }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; }}
    QSpinBox, QComboBox {{
        color: #eef4ff; background: {rgba('#ffffff', 0.07)};
        border: 1px solid {rgba('#ffffff', 0.12)};
        border-radius: 8px; padding: 5px 8px; min-width: 90px;
    }}
    QPushButton {{
        color: #eaf2ff; background: {rgba('#ffffff', 0.09)};
        border: 1px solid {rgba('#ffffff', 0.12)};
        border-radius: 9px; padding: 7px 16px;
    }}
    QPushButton:hover {{ background: {rgba('#ffffff', 0.15)}; }}
    QPushButton#Primary {{
        background: {accent}; color: #06111f; font-weight: 700;
        border: none;
    }}
    QPushButton#Primary:hover {{ background: {accent}; }}
    """
