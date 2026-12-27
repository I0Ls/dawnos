# -*- coding: utf-8 -*-
"""
Windows 通知镜像 —— 只做“取增量”，不含任何 UI / Qt 依赖。

原理：UserNotificationListener（WinRT，Windows 10 1709+）的枚举接口
`get_notifications_async` 在未打包应用下可用（读取现有/新增通知都行），
但其事件订阅 `add_notification_changed` 在未打包应用下会报“Element not
found”，因此这里改为**轮询快照 + ID 增量对比**：每轮拿当前全部 toast，
对比上一轮的 id 集合，多出来的就是新到的通知。

依赖（需另行安装）：
    pip install winrt-Windows.UI.Notifications winrt-Windows.UI.Notifications.Management \
                winrt-Windows.ApplicationModel winrt-Windows.Foundation
注意：
    - 只对“走 Windows 通知中心”的应用有效（Telegram / 邮件 / 各种 UWP）。
      WeChat 电脑版用的是自绘弹窗，不经 Windows 通知，抓不到——这是系统限制。
    - 未经 Windows 通知的进程（管理员权限）发出的通知也可能读不到。
"""

import time

try:
    import asyncio
    from winrt.windows.ui.notifications import NotificationKinds
    from winrt.windows.ui.notifications.management import (
        UserNotificationListener, UserNotificationListenerAccessStatus,
    )
    _WINRT_OK = True
except Exception:  # noqa: BLE001
    _WINRT_OK = False


def available():
    return _WINRT_OK


def _texts_of(notification):
    """从 toast 视觉里尽量取出 [标题, 正文…] 文本列表"""
    out = []
    try:
        for binding in notification.notification.visual.bindings:
            for elem in binding.get_text_elements():
                s = (elem.text or "").strip()
                if s:
                    out.append(s)
    except Exception:  # noqa: BLE001
        pass
    return out


class WindowsToastPoller:
    """轮询 Action Center 的工具对象（线程安全程度：单线程使用）。"""

    def __init__(self, poll_interval=1.2):
        self.poll_interval = poll_interval
        self._seen = None          # 首次轮询建基线，之后只报增量
        self._allowed = None

    def poll_once(self):
        """
        返回本轮“新增通知”列表，每项形如 (aumid, app_name, [标题, 正文…])。
        不可用 / 无权限时返回 []；第一次调用仅建基线。
        """
        if not _WINRT_OK:
            return []
        try:
            return asyncio.run(self._poll())
        except Exception:  # noqa: BLE001
            time.sleep(self.poll_interval)
            return []

    async def _poll(self):
        listener = UserNotificationListener.current
        if self._allowed is None:
            try:
                st = await listener.request_access_async()
                self._allowed = (
                    st == UserNotificationListenerAccessStatus.ALLOWED
                )
            except Exception:  # noqa: BLE001
                self._allowed = False
        if not self._allowed:
            return []

        try:
            toasts = await listener.get_notifications_async(NotificationKinds.TOAST)
        except Exception:  # noqa: BLE001
            return []

        current = {}
        for n in toasts:
            try:
                texts = _texts_of(n)
                if not texts:
                    continue
                ai = n.app_info
                aumid = (ai.app_user_model_id if ai else "") or ""
                try:
                    app = (ai.display_info.display_name if ai else "") or aumid
                except Exception:  # noqa: BLE001
                    app = aumid
                current[n.id] = (aumid, app, texts)
            except Exception:  # noqa: BLE001
                continue

        if self._seen is None:
            self._seen = set(current)
            return []

        new_items = [current[i] for i in current if i not in self._seen]
        self._seen = set(current)
        return new_items
