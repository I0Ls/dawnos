# -*- coding: utf-8 -*-
"""
音频状态探测（系统音量 / 音频设备连接）——纯逻辑，无 UI。

- 音量：默认输出端的主音量与静音状态（用于音量 OSD）。
- 设备：当前存在的音频端点名字集合（蓝牙耳机/音箱、USB 耳麦插拔时集合会变），
  用它的增减来做“设备已连接 / 已断开”提示。

Windows 依赖：pip install pycaw
Linux 依赖：pactl（PipeWire/PulseAudio 都带）或 wpctl（WirePlumber）
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

_IS_WIN = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")


# ===========================================================================
# Windows：Core Audio / pycaw（原实现）
# ===========================================================================
if _IS_WIN:
    import warnings

    try:
        from pycaw.pycaw import AudioUtilities
        _OK = True
    except Exception:  # noqa: BLE001
        AudioUtilities = None
        _OK = False

    def available():
        return _OK

    def volume():
        """返回 (百分比 0-100, 是否静音)；失败返回 None。"""
        if not _OK:
            return None
        try:
            spk = AudioUtilities.GetSpeakers()
            vol = spk.EndpointVolume
            pct = int(round(vol.GetMasterVolumeLevelScalar() * 100))
            return pct, bool(vol.GetMute())
        except Exception:  # noqa: BLE001
            return None

    def active_devices():
        """当前 Active 的音频设备名集合（失败返回 None，调用方应视为“未知”不动状态）。"""
        if not _OK:
            return None
        try:
            out = set()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")     # pycaw 读某些设备属性会刷无害告警
                for d in AudioUtilities.GetAllDevices():
                    try:
                        if str(d.state).endswith("Active"):
                            name = (d.FriendlyName or "").strip()
                            if name:
                                out.add(name)
                    except Exception:  # noqa: BLE001
                        continue
            return out
        except Exception:  # noqa: BLE001
            return None


# ===========================================================================
# Linux：pactl / wpctl
#
# 用 `pactl -f json`，不解析本地化文本（中文系统上 "Mute: 否" 这种会坑）。
# 设备集合取“所有存在的 sink + 非 monitor 的 source”：
# Windows 那边是 Active 端点，Linux 上设备不在播放时是 SUSPENDED，
# 但插拔（USB/蓝牙）依然会让集合变化，正好符合这个信号源的用途。
# ===========================================================================
elif _IS_LINUX:
    _PACTL = shutil.which("pactl")
    _WPCTL = shutil.which("wpctl")
    _OK = bool(_PACTL or _WPCTL)

    def _run(args, timeout=3):
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "LC_ALL": "C"},
        )

    def _json(args):
        try:
            r = _run(args)
            if r.returncode != 0 or not r.stdout.strip():
                return None
            return json.loads(r.stdout)
        except Exception:  # noqa: BLE001
            return None

    def _pactl_volume():
        info = _json([_PACTL, "-f", "json", "info"])
        if not info:
            return None
        default = info.get("default_sink_name")
        sinks = _json([_PACTL, "-f", "json", "list", "sinks"]) or []
        sink = next((s for s in sinks if s.get("name") == default), None)
        if sink is None:
            return None
        pcts = []
        for v in (sink.get("volume") or {}).values():
            try:
                pcts.append(int(str(v.get("value_percent", "0")).rstrip("%")))
            except Exception:  # noqa: BLE001
                pass
        pct = max(pcts) if pcts else 0
        return pct, bool(sink.get("mute"))

    def _wpctl_volume():
        try:
            r = _run([_WPCTL, "get-volume", "@DEFAULT_AUDIO_SINK@"])
            if r.returncode != 0:
                return None
            m = re.search(r"Volume:\s*([0-9.]+)", r.stdout)
            if not m:
                return None
            pct = int(round(float(m.group(1)) * 100))
            return pct, "[MUTED]" in r.stdout
        except Exception:  # noqa: BLE001
            return None

    def available():
        return _OK

    def volume():
        """返回 (百分比 0-100, 是否静音)；失败返回 None。"""
        # 先 wpctl：一次进程调用就够；pactl JSON 要 info + list sinks 两次
        for fn in ((_wpctl_volume if _WPCTL else None),
                   (_pactl_volume if _PACTL else None)):
            if fn is None:
                continue
            try:
                v = fn()
                if v is not None:
                    return v
            except Exception:  # noqa: BLE001
                continue
        return None

    def _pretty(name, desc):
        desc = (desc or "").strip()
        if desc and desc != "(null)":
            return desc
        n = name
        if n.startswith("alsa_output.usb-") or n.startswith("alsa_input.usb-"):
            return "USB 音频设备"
        if n.startswith("bluez_output.") or n.startswith("bluez_input."):
            return "蓝牙音频设备"
        if n.startswith("alsa_output."):
            rest = n[len("alsa_output."):]
            if "analog-stereo" in rest:
                return "内置音频（模拟立体声）"
            if "hdmi" in rest:
                return "HDMI 音频"
            return f"音频输出（{rest}）"
        if n.startswith("alsa_input."):
            return "内置麦克风"
        return n

    def active_devices():
        """当前存在的音频设备名集合（失败返回 None）。"""
        if not _OK:
            return None
        out = set()
        try:
            if _PACTL:
                for args, is_source in (
                    ([_PACTL, "-f", "json", "list", "sinks"], False),
                    ([_PACTL, "-f", "json", "list", "sources"], True),
                ):
                    data = _json(args) or []
                    for d in data:
                        name = str(d.get("name") or "")
                        if not name:
                            continue
                        if is_source and name.endswith(".monitor"):
                            continue        # 回环监视源不是真实设备
                        out.add(_pretty(name, d.get("description")))
                return out
        except Exception:  # noqa: BLE001
            pass
        return None


# ===========================================================================
# 其它平台：功能关闭
# ===========================================================================
else:
    def available():
        return False

    def volume():
        return None

    def active_devices():
        return None
