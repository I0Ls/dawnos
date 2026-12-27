# -*- coding: utf-8 -*-
"""
DawnOS 桌面配置：一份 JSON，合成器和各客户端共享。

路径：$XDG_CONFIG_HOME/dawnos/settings.json（默认 ~/.config/dawnos/settings.json）

设计原则：
- 合成器只读不写；设置 App 是唯一写入方。
- 缺字段用默认值补，旧配置不会因为新增项而报错。
- 文件用 tmp + os.replace 原子写，读的一方不会读到半个 JSON。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dawnos"
CONFIG_PATH = CONFIG_DIR / "settings.json"

DEFAULTS: dict[str, Any] = {
    "wallpaper": {
        # 深色蓝紫渐变，和岛的冷色玻璃搭
        "top": "#080d1a",
        "bottom": "#172340",
        "accent": "#4fd1ff",
    },
    "island": {
        "margin_top": 8,
    },
    "panel": {
        "height": 40,
        "opacity": 0.80,
        "autostart": True,
    },
    "desktop": {
        "terminal": "konsole",
        "spawn_components": True,
    },
}


def _merge(base: dict, extra: dict) -> dict:
    """递归补默认值，不改 base。"""
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return _merge(DEFAULTS, data)
    except FileNotFoundError:
        pass
    except Exception:  # noqa: BLE001
        # 坏文件不阻塞桌面启动，用默认值
        pass
    return _merge(DEFAULTS, {})


def save(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="settings.", dir=str(CONFIG_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, CONFIG_PATH)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def mtime() -> float:
    try:
        return CONFIG_PATH.stat().st_mtime
    except OSError:
        return 0.0
