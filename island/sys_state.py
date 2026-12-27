# -*- coding: utf-8 -*-
"""
系统开关状态探测（蓝牙 / Wi‑Fi 无线电 / 网络连接 / 移动热点 / 可移动盘）——纯逻辑，无 UI。

Windows：
- 蓝牙 & Wi‑Fi：WinRT Radios 枚举无线电并给出 开/关 状态（无需管理员）。
- 网络连接：TCP 探测公网 DNS。
- Wi‑Fi 名称/热点：netsh 解析。
- 可移动盘：kernel32.GetLogicalDrives。

Linux：
- 无线电：rfkill（软/硬阻塞都算关闭）。
- 网络连接：TCP 探测公网 DNS。
- Wi‑Fi 名称：nmcli。
- 热点：NetworkManager 活动连接里 `802-11-wireless.mode=ap`。
- 可移动盘：lsblk（TRAN=usb 或 hotplug）。

依赖（可选，缺了就相应功能自动跳过）：
    Windows: pip install winrt-Windows.Devices.Radios
    Linux:   rfkill / nmcli / lsblk（NetworkManager 与 util-linux 自带）
"""

from __future__ import annotations

import socket
import subprocess
import sys

_IS_WIN = sys.platform == "win32"
_IS_LINUX = sys.platform.startswith("linux")

# RadioKind: Unknown=0 WiFi=1 MobileBroadband=2 Bluetooth=3 FM=4
RADIO_WIFI = 1
RADIO_BLUETOOTH = 3


# ===========================================================================
# Windows（原实现）
# ===========================================================================
if _IS_WIN:
    import asyncio
    import ctypes

    try:
        import winrt.windows.devices.radios as _radios
        _RADIOS_OK = True
    except Exception:  # noqa: BLE001
        _radios = None
        _RADIOS_OK = False

    _NS_FLAGS = 0
    try:
        _NS_FLAGS = subprocess.CREATE_NO_WINDOW
    except Exception:  # noqa: BLE001
        pass

    def radios_available():
        return _RADIOS_OK

    def radio_states():
        """返回 {kind: 是否开启}，只包含真实存在的无线电。异常返回 {}。"""
        if not _RADIOS_OK:
            return {}
        try:
            return asyncio.run(_radio_states_async())
        except Exception:  # noqa: BLE001
            return {}

    async def _radio_states_async():
        out = {}
        radios = await _radios.Radio.get_radios_async()
        for r in radios:
            k = int(r.kind)
            if k in (RADIO_WIFI, RADIO_BLUETOOTH) and k not in out:
                state = int(r.state)
                # RadioState: 0=Unknown 1=On 2=OnAvailable 3=OnActive 4=Off
                out[k] = state != 4 and state != 0
        return out

    def internet_up(timeout=0.6):
        """能不能连通公网（快速 TCP 试探）"""
        for host in ("1.1.1.1", "223.5.5.5"):
            try:
                with socket.create_connection((host, 53), timeout=timeout):
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _netsh(args):
        try:
            r = subprocess.run(["netsh"] + args, capture_output=True,
                               creationflags=_NS_FLAGS, timeout=4)
            return r.stdout
        except Exception:  # noqa: BLE001
            return b""

    def _contains_any(buf, *words):
        """按 UTF-8 / GBK / ASCII 三种编码分别做字节匹配，绕开本地控制台编码问题"""
        low = buf.lower()
        for w in words:
            encs = []
            if isinstance(w, str):
                try:
                    encs += [w.encode("utf-8"), w.encode("gbk")]
                except Exception:  # noqa: BLE001
                    encs += [w.encode("utf-8", errors="ignore")]
            else:
                encs = [w]
            for e in encs:
                if e in buf or e.lower() in low:
                    return True
        return False

    def wlan_info():
        """返回 (ssid 或 None, 是否处于“有 Wi‑Fi 连接”)。无连接时 ssid 为 None。"""
        buf = _netsh(["wlan", "show", "interfaces"])
        ssid = None
        for line in buf.split(b"\n"):
            stripped = line.strip()
            if stripped[:4].upper() == b"SSID" and b":" in stripped:
                v = stripped.split(b":", 1)[1].strip()
                if v and not _contains_any(v, "无", "<无>", "none", "not connected", "已断开"):
                    ssid = v.decode("utf-8", errors="ignore") or \
                        v.decode("gbk", errors="ignore")
                    break
        return ssid, ssid is not None

    def removable_drives():
        """当前接入的可移动盘：{盘符: 显示名}。失败返回 None。"""
        try:
            k = ctypes.windll.kernel32
            mask = k.GetLogicalDrives()
            out = {}
            for i in range(26):
                if not (mask & (1 << i)):
                    continue
                letter = chr(ord("A") + i)
                root = f"{letter}:\\"
                if k.GetDriveTypeW(ctypes.c_wchar_p(root)) != 2:   # DRIVE_REMOVABLE
                    continue
                label = ctypes.create_unicode_buffer(64)
                fsname = ctypes.create_unicode_buffer(16)
                try:
                    k.GetVolumeInformationW(ctypes.c_wchar_p(root), label, 64,
                                            None, None, None, fsname, 16)
                except Exception:  # noqa: BLE001
                    pass
                name = label.value.strip()
                out[letter] = f"U 盘 {letter}:" + (f" {name}" if name else "")
            return out
        except Exception:  # noqa: BLE001
            return None

    def hotspot_on():
        """移动/托管热点是否已开启；读不到返回 None。"""
        buf = _netsh(["wlan", "show", "hostednetwork"])
        if _contains_any(buf, "已启动", "started", "running"):
            return True
        if _contains_any(buf, "未启动", "已停止", "not started", "stopped"):
            return False
        if _contains_any(buf, "已禁用", "disabled", "已关闭", "off"):
            return False
        return None


# ===========================================================================
# Linux：rfkill / nmcli / lsblk
# ===========================================================================
elif _IS_LINUX:
    import json
    import os
    import shutil

    _RFKILL = shutil.which("rfkill") or "/usr/sbin/rfkill"
    _NMCLI = shutil.which("nmcli")
    _LSBLK = shutil.which("lsblk")

    def radios_available():
        return bool(_RFKILL and os.path.exists(_RFKILL)) or bool(_NMCLI)

    def _run(args, timeout=4):
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "LC_ALL": "C", "LANG": "C"},
        )

    def _rfkill_states():
        """rfkill -n -o TYPE,SOFT,HARD → {kind: on}；失败返回 None。"""
        if not (os.path.exists(_RFKILL)):
            return None
        try:
            r = _run([_RFKILL, "-n", "-o", "TYPE,SOFT,HARD"])
            if r.returncode != 0:
                return None
        except Exception:  # noqa: BLE001
            return None
        out = {}
        mapping = {"wlan": RADIO_WIFI, "wifi": RADIO_WIFI,
                   "bluetooth": RADIO_BLUETOOTH}
        for line in r.stdout.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            kind = mapping.get(parts[0].lower())
            if kind is None or kind in out:
                continue
            # SOFT/HARD: blocked / unblocked
            out[kind] = (parts[1].lower() == "unblocked"
                         and parts[2].lower() == "unblocked")
        return out

    def radio_states():
        """返回 {kind: 是否开启}，只包含真实存在的无线电。异常返回 {}。"""
        st = _rfkill_states()
        if st is not None:
            return st
        # 没有 rfkill 时至少给出 Wi‑Fi 状态
        out = {}
        if _NMCLI:
            try:
                r = _run([_NMCLI, "-t", "radio", "wifi"])
                v = r.stdout.strip()
                if v in ("enabled", "disabled"):
                    out[RADIO_WIFI] = (v == "enabled")
            except Exception:  # noqa: BLE001
                pass
        return out

    def internet_up(timeout=0.6):
        """能不能连通公网（快速 TCP 试探）"""
        for host in ("1.1.1.1", "223.5.5.5"):
            try:
                with socket.create_connection((host, 53), timeout=timeout):
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _nmcli_unescape(s):
        # nmcli -t 把字段里的 ':' 和 '\' 转义成 '\:' / '\\'
        return s.replace("\\:", ":").replace("\\\\", "\\")

    def wlan_info():
        """返回 (ssid 或 None, 是否处于“有 Wi‑Fi 连接”)。"""
        if not _NMCLI:
            return None, False
        try:
            r = _run([_NMCLI, "-t", "-f", "IN-USE,SSID", "dev", "wifi"])
            if r.returncode != 0:
                return None, False
        except Exception:  # noqa: BLE001
            return None, False
        for line in r.stdout.splitlines():
            if not line.strip():
                continue
            in_use, _, ssid = line.partition(":")
            if in_use.strip() in ("*", "yes"):
                ssid = _nmcli_unescape(ssid).strip()
                if ssid:
                    return ssid, True
        # 扫描/漫游的瞬间 IN-USE 可能为空，用当前活动连接名兜底
        try:
            a = _run([_NMCLI, "-t", "-f", "NAME,TYPE",
                      "connection", "show", "--active"])
            if a.returncode == 0:
                for line in a.stdout.splitlines():
                    name, _, ctype = line.rpartition(":")
                    if ctype == "802-11-wireless":
                        ssid = _nmcli_unescape(name).strip()
                        if ssid:
                            return ssid, True
        except Exception:  # noqa: BLE001
            pass
        return None, False

    def _usb_devices():
        if not _LSBLK:
            return None
        try:
            r = _run([_LSBLK, "-J", "-o",
                      "NAME,HOTPLUG,LABEL,MOUNTPOINT,SIZE,TYPE,TRAN"])
            if r.returncode != 0:
                return None
            return json.loads(r.stdout).get("blockdevices", [])
        except Exception:  # noqa: BLE001
            return None

    def removable_drives():
        """当前接入的 USB/可移动盘：{设备路径: 显示名}。失败返回 None。"""
        devs = _usb_devices()
        if devs is None:
            return None
        out = {}
        for dev in devs:
            usb = (str(dev.get("tran") or "").lower() == "usb"
                   or bool(dev.get("hotplug")))
            if not usb:
                continue
            parent_label = (dev.get("label") or "").strip()
            kids = dev.get("children") or []
            if kids:
                for part in kids:
                    name = part.get("name") or ""
                    if not name:
                        continue
                    label = (part.get("label") or "").strip() or parent_label
                    out[f"/dev/{name}"] = \
                        f"U 盘 {name}" + (f" {label}" if label else "")
            elif dev.get("mountpoint"):
                name = dev.get("name") or ""
                out[f"/dev/{name}"] = \
                    f"U 盘 {name}" + (f" {parent_label}" if parent_label else "")
        return out

    def hotspot_on():
        """NetworkManager 里是否有 AP 模式的活动连接；读不到返回 None。"""
        if not _NMCLI:
            return None
        try:
            r = _run([_NMCLI, "-t", "-f", "NAME,TYPE", "connection", "show", "--active"])
            if r.returncode != 0:
                return None
        except Exception:  # noqa: BLE001
            return None
        for line in r.stdout.splitlines():
            if not line.strip():
                continue
            # NAME:TYPE（NAME 里的 ':' 已转义）
            name, _, ctype = line.rpartition(":")
            if ctype != "802-11-wireless":
                continue
            try:
                m = _run([_NMCLI, "-t", "-f", "802-11-wireless.mode",
                          "connection", "show", _nmcli_unescape(name)])
                if m.returncode == 0:
                    mode = m.stdout.strip().rpartition(":")[2].strip()
                    if mode == "ap":
                        return True
            except Exception:  # noqa: BLE001
                continue
        return False


# ===========================================================================
# 其它平台：功能关闭
# ===========================================================================
else:
    def radios_available():
        return False

    def radio_states():
        return {}

    def internet_up(timeout=0.6):
        for host in ("1.1.1.1", "223.5.5.5"):
            try:
                with socket.create_connection((host, 53), timeout=timeout):
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def wlan_info():
        return None, False

    def removable_drives():
        return None

    def hotspot_on():
        return None
