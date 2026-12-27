#!/usr/bin/env bash
# 安装 DawnOS 桌面组件的 .desktop（app_id / portal 需要），设置项会出现在启动器里。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
PY="/usr/bin/python3"
mkdir -p "$APPS"

write_entry() {
    local file="$1" name="$2" comment="$3" exec_path="$4" icon="$5" wmclass="$6" hidden="${7:-false}"
    cat > "$APPS/$file" <<EOF
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec=$PY "$exec_path"
Path=$(dirname "$exec_path")
Icon=$icon
Terminal=false
Categories=Utility;
StartupWMClass=$wmclass
NoDisplay=$hidden
EOF
}

write_entry dawn-settings.desktop "DawnOS 设置" "桌面外观与面板设置" \
    "$ROOT/desktop/settings/settings.py" "preferences-system" "dawn-settings" false
write_entry dawn-panel.desktop "DawnOS 面板" "底部面板（自动启动）" \
    "$ROOT/desktop/panel/panel.py" "panel" "dawn-panel" true
write_entry dawn-wallpaper.desktop "DawnOS 壁纸" "渐变壁纸（自动启动）" \
    "$ROOT/desktop/wallpaper/wallpaper.py" "preferences-desktop-wallpaper" "dawn-wallpaper" true
write_entry dawn-launcher.desktop "DawnOS 启动器" "应用启动器（Super+Space）" \
    "$ROOT/desktop/panel/launcher.py" "system-search" "dawn-launcher" true

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi
echo "已写入 $APPS/dawn-{settings,panel,wallpaper,launcher}.desktop"
