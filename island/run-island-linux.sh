#!/usr/bin/env bash
# =============================================================================
#  DawnIsland Linux 启动器
#
#  为什么固定用 /usr/bin/python3：
#    · island 需要 PyQt6 + python3-dbus + psutil + PyYAML，这些装在系统
#      解释器（Ubuntu 26.04 是 3.14）里；
#    · DawnShell 的 venv 是 Python 3.12，只有 wlroots 绑定，没有 PyQt6/dbus。
#    两个环境刻意分开，避免互相污染。
#
#  用法：
#      ./run-island-linux.sh
#      QT_QPA_PLATFORM=xcb ./run-island-linux.sh     # KDE 是 X11 会话时
# =============================================================================
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

PY="${DAWN_ISLAND_PY:-/usr/bin/python3}"
if [[ ! -x "$PY" ]]; then
    echo "找不到 $PY" >&2
    exit 1
fi

exec "$PY" dawn_island.py "$@"
