# -*- coding: utf-8 -*-
#dev ver 2 —— Windows 固定精简版
"""
破晓OS 灵动岛（固定精简版，Windows）

相对 dev ver 1 的改动：
  1. 去掉「折叠/展开 + 几何动画」，改成固定大小的常驻面板，规避原版展开时的跳动/裁切/状态错乱；
  2. 内容精简为：系统监控 + 通知中心（快捷操作区移除）；
  3. 顶部居中，固定大小，按住面板空白处可拖动；重启回到顶部居中；
  4. win32 下自动用 Microsoft YaHei UI（替代 Linux 的 Noto Sans CJK SC）；
  5. 顺手修掉原版几个问题：
     - 监控线程里 `import psutil` 写在 run() 内，setup_monitor 的 except ImportError 永远抓不到，
       缺 psutil 时会在后台线程无限刷错误 —— 改为模块顶层可选导入；
     - collapse() 每次调用都重复 connect(finished)，会累积多余回调；
     - 动画未结束就再点，is_expanded 与界面状态错乱 —— 本版已无动画，不再有此问题。

依赖：PyQt6、psutil（psutil 缺失时仅监控不工作，界面仍能跑）
"""

import sys
import time

from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QFrame, QProgressBar, QMenu
)
from PyQt6.QtCore import Qt, pyqtSignal, QThread
from PyQt6.QtGui import QFont

try:
    import psutil
except Exception:  # noqa: BLE001 —— 缺 psutil 不影响界面本身
    psutil = None


class SystemMonitorThread(QThread):
    """后台系统监控线程（CPU / 内存 / 网速）"""
    data_ready = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        if psutil is None:
            return

        last_net = psutil.net_io_counters()
        last_t = time.monotonic()

        while self._running:
            time.sleep(1.0)
            if not self._running:
                break
            try:
                cpu = psutil.cpu_percent(interval=None)
                mem = psutil.virtual_memory()
                net = psutil.net_io_counters()
                now = time.monotonic()

                dt = max(now - last_t, 1e-3)
                upload = (net.bytes_sent - last_net.bytes_sent) / 1024.0 / dt  # KB/s
                download = (net.bytes_recv - last_net.bytes_recv) / 1024.0 / dt  # KB/s
                last_net, last_t = net, now

                self.data_ready.emit({
                    'cpu': cpu,
                    'mem_percent': mem.percent,
                    'mem_used': mem.used / 1024 ** 3,  # GB
                    'mem_total': mem.total / 1024 ** 3,
                    'upload': upload,
                    'download': download,
                })
            except Exception:
                time.sleep(2)


class NotificationItem(QFrame):
    """通知项（紧凑版）"""
    def __init__(self, icon="📢", title="通知", content="内容", parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            QFrame {
                background: rgba(70, 70, 70, 0.55);
                border-radius: 8px;
            }
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(8)

        icon_label = QLabel(icon)
        icon_label.setStyleSheet("font-size: 15px;")
        layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)

        title_label = QLabel(title)
        title_label.setStyleSheet("color: white; font-weight: bold; font-size: 11px;")
        text_layout.addWidget(title_label)

        content_label = QLabel(content)
        content_label.setStyleSheet("color: #9a9a9a; font-size: 10px;")
        text_layout.addWidget(content_label)

        layout.addLayout(text_layout)
        layout.addStretch()


class DynamicIsland(QWidget):
    """灵动岛主窗口（固定精简版）"""

    WIDTH = 320          # 面板宽度（逻辑像素）
    Y_OFFSET = 20        # 距工作区顶部的间距
    MAX_NOTIFICATIONS = 3  # 通知最多保留条数（配合固定高度，满了挤掉最旧的）

    def __init__(self):
        super().__init__()

        # 窗口设置：无边框 / 置顶 / 工具窗（不进任务栏）
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.notifications = []

        self._setup_ui()

        # 固定大小：高度 = 当前内容所需 + 为 MAX_NOTIFICATIONS 预留的行数。
        # 之后即使新增通知也不会撑破/改变窗口尺寸（多出的高度由底部 stretch 吸收）。
        height = self.container.sizeHint().height()
        slots_free = self.MAX_NOTIFICATIONS - self.notif_container.count()
        if slots_free > 0:
            probe = NotificationItem("", "", "")   # 只用于量一行通知的高度
            height += slots_free * (probe.sizeHint().height() + 6)  # 6 = 行距
            probe.deleteLater()
        self.setFixedSize(self.WIDTH, height)

        # 顶部居中
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            screen.x() + (screen.width() - self.WIDTH) // 2,
            screen.y() + self.Y_OFFSET,
        )

        self._setup_monitor()
        self.show()

    # ---------------- UI ----------------
    def _setup_ui(self):
        """搭建固定面板：标题 + 系统监控 + 通知中心"""
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # 主容器（圆角矩形背景）
        self.container = QFrame()
        self.container.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2a2a2a, stop:1 #1a1a1a);
                border-radius: 18px;
                border: 1px solid rgba(255,255,255,0.1);
            }
        """)
        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(10)

        # 标题栏
        title_layout = QHBoxLayout()
        title = QLabel("🌅 破晓OS 灵动岛")
        title.setStyleSheet("color: white; font-weight: bold; font-size: 13px;")
        title_layout.addWidget(title)
        title_layout.addStretch()
        layout.addLayout(title_layout)

        # === 系统监控 ===
        monitor_frame = QFrame()
        monitor_frame.setStyleSheet("""
            QFrame {
                background: rgba(255,255,255,0.05);
                border-radius: 10px;
            }
        """)
        monitor_layout = QVBoxLayout(monitor_frame)
        monitor_layout.setContentsMargins(10, 8, 10, 8)
        monitor_layout.setSpacing(5)

        monitor_title = QLabel("📊 系统监控")
        monitor_title.setStyleSheet("color: #667eea; font-weight: bold; font-size: 11px;")
        monitor_layout.addWidget(monitor_title)

        cpu_layout = QHBoxLayout()
        cpu_label = QLabel("CPU")
        cpu_label.setStyleSheet("color: #bbb; font-size: 11px;")
        cpu_label.setFixedWidth(34)
        cpu_layout.addWidget(cpu_label)
        self.cpu_bar = QProgressBar()
        self.cpu_bar.setRange(0, 100)
        self.cpu_bar.setValue(0)
        self.cpu_bar.setTextVisible(True)
        self.cpu_bar.setStyleSheet("""
            QProgressBar {
                background: rgba(255,255,255,0.1);
                border-radius: 4px;
                height: 14px;
                color: white;
                font-size: 9px;
            }
            QProgressBar::chunk {
                background: #667eea;
                border-radius: 4px;
            }
        """)
        cpu_layout.addWidget(self.cpu_bar)
        monitor_layout.addLayout(cpu_layout)

        mem_layout = QHBoxLayout()
        mem_label = QLabel("内存")
        mem_label.setStyleSheet("color: #bbb; font-size: 11px;")
        mem_label.setFixedWidth(34)
        mem_layout.addWidget(mem_label)
        self.mem_bar = QProgressBar()
        self.mem_bar.setRange(0, 100)
        self.mem_bar.setValue(0)
        self.mem_bar.setTextVisible(True)
        self.mem_bar.setStyleSheet("""
            QProgressBar {
                background: rgba(255,255,255,0.1);
                border-radius: 4px;
                height: 14px;
                color: white;
                font-size: 9px;
            }
            QProgressBar::chunk {
                background: #764ba2;
                border-radius: 4px;
            }
        """)
        mem_layout.addWidget(self.mem_bar)
        monitor_layout.addLayout(mem_layout)

        self.net_detail_label = QLabel("⬇ -- KB/s  |  ⬆ -- KB/s")
        self.net_detail_label.setStyleSheet("color: #aaa; font-size: 10px;")
        monitor_layout.addWidget(self.net_detail_label)

        layout.addWidget(monitor_frame)

        # === 通知中心 ===
        notif_title = QLabel("🔔 通知中心")
        notif_title.setStyleSheet("color: white; font-weight: bold; font-size: 11px;")
        layout.addWidget(notif_title)

        self.notif_container = QVBoxLayout()
        self.notif_container.setSpacing(6)
        layout.addLayout(self.notif_container)
        layout.addStretch()

        # 示例通知
        self.add_notification("📢", "系统", "灵动岛已启动")
        self.add_notification("💾", "存储", "磁盘使用 68%")

        self.main_layout.addWidget(self.container)

    # ---------------- 监控 ----------------
    def _setup_monitor(self):
        if psutil is None:
            self.net_detail_label.setText("需安装 psutil 才能监控")
            self.mem_bar.setEnabled(False)
            self.cpu_bar.setEnabled(False)
            return

        self.monitor_thread = SystemMonitorThread(self)
        self.monitor_thread.data_ready.connect(self._update_monitor)
        self.monitor_thread.start()

    def _update_monitor(self, data):
        self.cpu_bar.setValue(int(data['cpu']))
        self.mem_bar.setValue(int(data['mem_percent']))
        self.mem_bar.setFormat(
            f"{data['mem_percent']:.0f}%  {data['mem_used']:.1f}/{data['mem_total']:.1f} GB"
        )
        self.net_detail_label.setText(
            f"⬇ {data['download']:.1f} KB/s  |  ⬆ {data['upload']:.1f} KB/s"
        )

    def stop_monitor(self):
        """停止后台监控线程（退出时调用）"""
        thread = getattr(self, 'monitor_thread', None)
        if thread is not None and thread.isRunning():
            thread.stop()
            thread.wait(2000)

    # ---------------- 通知 ----------------
    def add_notification(self, icon, title, content):
        item = NotificationItem(icon, title, content)
        self.notif_container.addWidget(item)
        self.notifications.append(item)

        if len(self.notifications) > self.MAX_NOTIFICATIONS:
            old = self.notifications.pop(0)
            self.notif_container.removeWidget(old)
            old.deleteLater()

    # ---------------- 拖动 ----------------
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_pos = (
                event.globalPosition().toPoint()
                - self.frameGeometry().topLeft()
            )
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and hasattr(self, 'drag_pos'):
            self.move(event.globalPosition().toPoint() - self.drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_pos = None  # 清理，避免误拖

    # ---------------- 右键菜单 ----------------
    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #2a2a2a;
                color: white;
                border: 1px solid rgba(255,255,255,0.15);
                border-radius: 6px;
                padding: 4px;
            }
            QMenu::item { padding: 5px 18px; border-radius: 4px; }
            QMenu::item:selected { background: #4a4a6a; }
        """)
        quit_action = menu.addAction("退出")
        chosen = menu.exec(event.globalPos())
        if chosen == quit_action:
            self.close()

    def closeEvent(self, event):
        self.stop_monitor()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)

    # 字体适配：Windows 用雅黑，Linux 用 Noto
    font_family = "Microsoft YaHei UI" if sys.platform == "win32" else "Noto Sans CJK SC"
    app.setFont(QFont(font_family, 10))

    island = DynamicIsland()
    app.aboutToQuit.connect(island.stop_monitor)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
