# -*- coding: utf-8 -*-
"""
媒体会话探测 + 控制（Windows SMTC / Linux MPRIS）——纯逻辑，无 UI。

读：当前播放的标题/艺人/播放状态（手机灵动岛那块 Live Activity 的数据源）。
控：上一首 / 播放暂停 / 下一首。

Windows 依赖：pip install winrt-Windows.Media.Control
Linux 依赖：系统自带的 python3-dbus（Ubuntu 上是 python3-dbus，KDE 默认安装）
缺了则 available()=False，媒体功能自动不启用。
"""

from __future__ import annotations

import sys

_IS_WIN = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")

# PlaybackStatus: Closed=0 Opened=1 Changing=2 Stopped=3 Playing=4 Paused=5
PLAYING = 4


# ===========================================================================
# Windows：SMTC（原实现，未改动逻辑）
# ===========================================================================
if _IS_WIN:
    import asyncio

    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as _Mgr,
        )
        _OK = True
    except Exception:  # noqa: BLE001
        _Mgr = None
        _OK = False

    def available():
        return _OK

    def snapshot():
        """返回 {playing, title, artist, app}；没有会话也返回空记录；不可用返回 None。"""
        if not _OK:
            return None
        try:
            return asyncio.run(_snapshot())
        except Exception:  # noqa: BLE001
            return None

    async def _session():
        mgr = await _Mgr.request_async()
        s = mgr.get_current_session()
        if s is None:
            for x in mgr.get_sessions():
                if x is not None:
                    s = x
                    break
        return s

    async def _snapshot():
        s = await _session()
        if s is None:
            return {"playing": False, "title": "", "artist": "", "app": ""}
        try:
            props = await s.try_get_media_properties_async()
            title = (props.title or "").strip()
            artist = (props.artist or "").strip()
        except Exception:  # noqa: BLE001
            title, artist = "", ""
        status = 0
        try:
            info = s.get_playback_info()
            status = int(info.playback_status) if info else 0
        except Exception:  # noqa: BLE001
            pass
        return {"playing": status == PLAYING, "title": title,
                "artist": artist, "app": s.source_app_user_model_id or ""}

    async def _control(action):
        s = await _session()
        if s is None:
            return False
        if action == "next":
            return bool(await s.try_skip_next_async())
        if action == "prev":
            return bool(await s.try_skip_previous_async())
        playing = False
        try:
            info = s.get_playback_info()
            playing = bool(info) and int(info.playback_status) == PLAYING
        except Exception:  # noqa: BLE001
            pass
        if playing:
            return bool(await s.try_pause_async())
        return bool(await s.try_play_async())

    def control(action):
        """action: 'prev' | 'playpause' | 'next'"""
        if not _OK:
            return False
        try:
            return asyncio.run(_control(action))
        except Exception:  # noqa: BLE001
            return False


# ===========================================================================
# Linux：MPRIS（D-Bus 标准协议）
#
# 所有播放器都在 org.mpris.MediaPlayer2.* 下暴露同一套接口：
#   /org/mpris/MediaPlayer2
#   org.mpris.MediaPlayer2.Player.PlaybackStatus / Metadata
#   PlayPause / Next / Previous
# 优先选正在播放的那个；都不在播放就沿用上次选中的，避免通知跳来跳去。
# ===========================================================================
elif _IS_LINUX:
    try:
        import dbus
        _OK = True
    except Exception:  # noqa: BLE001
        dbus = None
        _OK = False

    _PREFIX = "org.mpris.MediaPlayer2."
    _last_player = None

    def available():
        return _OK

    def _session_bus():
        return dbus.SessionBus()

    def _player_names(bus):
        try:
            names = [str(n) for n in bus.list_names()]
        except Exception:  # noqa: BLE001
            return []
        # mpris-proxy 也会把手机/蓝牙播放器桥接进来，属于正常来源
        return [n for n in names if n.startswith(_PREFIX)]

    def _read_one(bus, name):
        try:
            obj = bus.get_object(name, "/org/mpris/MediaPlayer2")
            props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
            player = "org.mpris.MediaPlayer2.Player"
            try:
                status = str(props.Get(player, "PlaybackStatus", timeout=1.0))
            except Exception:  # noqa: BLE001
                status = ""
            try:
                identity = str(props.Get("org.mpris.MediaPlayer2", "Identity",
                                         timeout=1.0)).strip()
            except Exception:  # noqa: BLE001
                identity = ""
            title = artist = ""
            try:
                meta = props.Get(player, "Metadata", timeout=1.0)
                title = str(meta.get("xesam:title", "") or "").strip()
                raw = meta.get("xesam:artist", "")
                if isinstance(raw, (list, tuple)):
                    artist = ", ".join(str(x) for x in raw if x).strip()
                else:
                    artist = str(raw or "").strip()
            except Exception:  # noqa: BLE001
                pass
            return {
                "playing": status == "Playing",
                "title": title,
                "artist": artist,
                "app": identity or name[len(_PREFIX):],
            }
        except Exception:  # noqa: BLE001
            return None

    def _collect(bus):
        out = []
        for name in _player_names(bus):
            info = _read_one(bus, name)
            if info is not None:
                info["_name"] = name
                out.append(info)
        return out

    def _choose(items):
        global _last_player
        playing = [i for i in items if i.get("playing")]
        if playing:
            chosen = playing[0]
        else:
            chosen = next((i for i in items if i.get("_name") == _last_player),
                          items[0])
        _last_player = chosen.get("_name")
        return chosen

    def snapshot():
        """返回 {playing, title, artist, app}；没有播放器返回空记录；不可用返回 None。"""
        if not _OK:
            return None
        try:
            bus = _session_bus()
            items = _collect(bus)
            if not items:
                return {"playing": False, "title": "", "artist": "", "app": ""}
            chosen = dict(_choose(items))
            chosen.pop("_name", None)
            return chosen
        except Exception:  # noqa: BLE001
            return None

    def control(action):
        """action: 'prev' | 'playpause' | 'next'"""
        if not _OK:
            return False
        try:
            bus = _session_bus()
            items = _collect(bus)
            if not items:
                return False
            name = _choose(items).get("_name")
            obj = bus.get_object(name, "/org/mpris/MediaPlayer2")
            player = dbus.Interface(obj, "org.mpris.MediaPlayer2.Player")
            if action == "next":
                player.Next(timeout=2.0)
            elif action == "prev":
                player.Previous(timeout=2.0)
            else:
                player.PlayPause(timeout=2.0)
            return True
        except Exception:  # noqa: BLE001
            return False


# ===========================================================================
# 其它平台：功能关闭
# ===========================================================================
else:
    def available():
        return False

    def snapshot():
        return None

    def control(action):
        return False
