#!/usr/bin/env bash
# =============================================================================
#  安装 DawnIsland 的 Linux 桌面项 + 自启动项
#
#  做三件事：
#    1. ~/.local/share/applications/dawn-island.desktop  —— 修 portal 的
#       "App info not found for 'dawn-island'" 警告
#    2. ~/.config/autostart/dawn-island.desktop           —— 登录后自启（--auto）
#    3. ~/.local/share/icons/.../dawn-island.png          —— 图标
#
#  路径按“当前脚本所在目录”写死。以后把 island 搬到别的目录，重跑一次即可。
# =============================================================================
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${DAWN_ISLAND_PY:-/usr/bin/python3}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTO="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

mkdir -p "$APPS" "$AUTO" "$ICONS"

if [[ -f "$HERE/assets/app.png" ]]; then
    cp -f "$HERE/assets/app.png" "$ICONS/dawn-island.png"
fi

write_desktop() {
    local out="$1" extra="${2:-}"
    cat > "$out" <<EOF
[Desktop Entry]
Type=Application
Name=Dawn Island
Name[zh_CN]=破晓岛
Comment=Dynamic Island for DawnOS
Exec=$PY "$HERE/dawn_island.py"$extra
Path=$HERE
Icon=dawn-island
Terminal=false
Categories=Utility;
StartupWMClass=dawn-island
EOF
}

write_desktop "$APPS/dawn-island.desktop"
write_desktop "$AUTO/dawn-island.desktop" " --auto"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi

echo "已安装："
echo "  $APPS/dawn-island.desktop"
echo "  $AUTO/dawn-island.desktop"
[[ -f "$ICONS/dawn-island.png" ]] && echo "  $ICONS/dawn-island.png"
echo
echo "取消自启动：删掉 $AUTO/dawn-island.desktop"
