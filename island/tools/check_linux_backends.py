# -*- coding: utf-8 -*-
"""
Linux 数据源一键体检 —— 不需要 Qt，不需要开岛。

    python3 tools/check_linux_backends.py

检查 media_watch / audio_state / sys_state 三个后端能否在本机工作，
并打印当前读到的值。任何一项 import 失败都会给出原因。
"""

import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


def show(name, fn):
    try:
        print(f"  {name}: {fn()}")
        return True
    except Exception:  # noqa: BLE001
        print(f"  {name}: 异常")
        traceback.print_exc(limit=2)
        return False


def main():
    print("解释器:", sys.executable, sys.version.split()[0])

    print("\n=== media_watch（MPRIS）===")
    import media_watch as mw
    print("  available:", mw.available(), "（依赖 python3-dbus）")
    show("snapshot", mw.snapshot)

    print("\n=== audio_state（pactl / wpctl）===")
    import audio_state as au
    print("  available:", au.available())
    show("volume", au.volume)
    show("active_devices", au.active_devices)

    print("\n=== sys_state（rfkill / nmcli / lsblk）===")
    import sys_state as ss
    print("  radios_available:", ss.radios_available())
    show("radio_states", ss.radio_states)
    show("wlan_info", ss.wlan_info)
    show("internet_up", ss.internet_up)
    show("removable_drives", ss.removable_drives)
    show("hotspot_on", ss.hotspot_on)

    if not (mw.available() and au.available()):
        print("\n有后端不可用。Ubuntu 上一般只缺 python3-dbus：")
        print("    sudo apt install python3-dbus")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
