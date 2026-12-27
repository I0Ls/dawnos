#!/usr/bin/env bash
# =============================================================================
#  DawnOS 1.0.0beta (Prism) — rootfs 集成
#
#  做四件事：
#    1. 把 rootfs 的内核从 7.2.12 升到 7.3.3
#    2. 装破晓岛运行依赖，把应用装进 /opt/dawnos/island
#    3. 配置破晓岛自启动（Plasma Wayland + XWayland）
#    4. 写品牌：os-release / lsb-release / issue / logo
#
#  用法（必须 root）：
#      sudo /bin/bash main-tools/integrate-rootfs.sh
#      或
#      pkexec /bin/bash main-tools/integrate-rootfs.sh
#
#  可选环境变量：
#      ROOT=...            默认 $HOME/dawnos/rootfs
#      SRC=...             破晓岛源码目录
#      PURGE_OLD_KERNEL=1  装完 7.3.3 后卸掉 7.2.12（默认保留作回退）
# =============================================================================
set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SELF_DIR/.." && pwd)"

ROOT="${ROOT:-$HOME/dawnos/rootfs}"
SRC="${SRC:-$REPO_ROOT/island}"
PKGS="${PKGS:-$HOME/dawnos/pkgs}"
KVER="7.3.3-dawnos-beta-7"
KDIR="7.3.3"
OS_VER="1.0.0beta"
OS_CODE="prism"
OS_PRETTY="DawnOS ${OS_VER} (Prism)"
PURGE_OLD_KERNEL="${PURGE_OLD_KERNEL:-0}"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 sudo 或 pkexec 运行"
[[ -d "$ROOT/etc" ]] || die "rootfs 不存在：$ROOT"
[[ -f "$ROOT/usr/bin/sddm" ]] || die "$ROOT 里没有 sddm，先跑 install-desktop.sh"
[[ -f "$SRC/dawn_island.py" ]] || die "找不到破晓岛源码：$SRC"
[[ -f "$PKGS/linux-image-${KVER}_${KDIR}-1_amd64.deb" ]] \
    || die "找不到内核 deb：$PKGS/linux-image-${KVER}_${KDIR}-1_amd64.deb"

# ---------------------------------------------------------------- 挂载
cleanup() {
    for m in dev/pts dev proc sys; do
        mountpoint -q "$ROOT/$m" 2>/dev/null && umount -l "$ROOT/$m" || true
    done
}
trap cleanup EXIT

say "挂载伪文件系统"
mountpoint -q "$ROOT/dev"      || mount --bind /dev "$ROOT/dev"
mountpoint -q "$ROOT/dev/pts"  || mount --bind /dev/pts "$ROOT/dev/pts"
mountpoint -q "$ROOT/proc"     || mount -t proc  proc  "$ROOT/proc"
mountpoint -q "$ROOT/sys"      || mount -t sysfs sysfs "$ROOT/sys"

# chroot 里 systemd-resolved 没跑，stub 链接会断
rm -f "$ROOT/etc/resolv.conf"
printf 'nameserver 223.5.5.5\nnameserver 119.29.29.29\n' \
    > "$ROOT/etc/resolv.conf"

in_root() {
    chroot "$ROOT" /usr/bin/env -i \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/root TERM=dumb LANG=C.UTF-8 \
        DEBIAN_FRONTEND=noninteractive "$@"
}

# ---------------------------------------------------------------- 1. 依赖
say "安装破晓岛运行依赖"
in_root apt-get update -qq
in_root apt-get install -y --no-install-recommends \
    python3-pyqt6 python3-dbus python3-psutil python3-yaml python3-pil \
    libxcb-cursor0 pulseaudio-utils rfkill \
    chafa \
    fonts-noto-cjk fonts-noto-color-emoji

# neofetch 已从 26.04 软件源移除。装不上就把宿主机的脚本带进 rootfs——
# 它本身是一个自包含的 bash 脚本，不依赖 apt 包。
if ! in_root apt-get install -y --no-install-recommends neofetch; then
    warn "软件源里没有 neofetch，改用宿主机的 /usr/bin/neofetch"
    if [[ -f /usr/bin/neofetch ]]; then
        install -Dm755 /usr/bin/neofetch "$ROOT/usr/local/bin/neofetch"
        [[ -f /usr/share/man/man1/neofetch.1.gz ]] && \
            install -Dm644 /usr/share/man/man1/neofetch.1.gz \
                "$ROOT/usr/local/share/man/man1/neofetch.1.gz"
    else
        warn "宿主机也没有 neofetch，跳过（不影响安装器和桌面）"
    fi
fi

# ---------------------------------------------------------------- 2. 内核
say "安装内核 ${KVER}"
mkdir -p "$ROOT/tmp/dawnos-debs"
cp -v "$PKGS/linux-image-${KVER}_${KDIR}-1_amd64.deb" \
      "$PKGS/linux-headers-${KVER}_${KDIR}-1_amd64.deb" \
      "$ROOT/tmp/dawnos-debs/"
# chroot 里的 update-grub 会把宿主机的根 UUID 写进 grub.cfg；
# 镜像的菜单由 make-image.sh 在镜像内部生成，这里先临时禁用钩子。
GRUB_HOOK="$ROOT/etc/kernel/postinst.d/zz-update-grub"
if [[ -x "$GRUB_HOOK" ]]; then
    chmod -x "$GRUB_HOOK"
fi

if ! in_root dpkg -i \
        "/tmp/dawnos-debs/linux-image-${KVER}_${KDIR}-1_amd64.deb" \
        "/tmp/dawnos-debs/linux-headers-${KVER}_${KDIR}-1_amd64.deb"; then
    warn "内核 dpkg 报错，尝试 apt-get -f install"
    in_root apt-get -f install -y --no-install-recommends || true
fi
in_root update-initramfs -u -k all

if [[ -f "$GRUB_HOOK" ]]; then
    chmod +x "$GRUB_HOOK"
fi
rm -rf "$ROOT/tmp/dawnos-debs"

if [[ "$PURGE_OLD_KERNEL" == "1" ]]; then
    say "卸载旧内核 7.2.12"
    in_root apt-get purge -y linux-image-7.2.12-dawnos-beta-7 || true
fi

# ---------------------------------------------------------------- 3. 破晓岛
say "安装破晓岛到 /opt/dawnos/island"
install -d "$ROOT/opt/dawnos/island"
rsync -a --delete \
    --exclude 'dist/' --exclude 'dist_dir/' --exclude 'build/' \
    --exclude 'preview/' --exclude '__pycache__/' --exclude 'DawnIsland/' \
    --exclude '*.spec' --exclude '*.bat' --exclude 'dawn_holiday_last.txt' \
    "$SRC/" "$ROOT/opt/dawnos/island/"
chown -R root:root "$ROOT/opt/dawnos/island"
chmod -R u=rwX,go=rX "$ROOT/opt/dawnos/island"

say "写启动包装器 /usr/local/bin/dawn-island"
cat > "$ROOT/usr/local/bin/dawn-island" <<'EOF'
#!/bin/sh
# DawnOS 包装器：
#   · 固定用系统 python3（PyQt6 / dbus / psutil 在这里）
#   · 强制 XWayland（KDE 26.04 只有 Wayland 会话，island 需要 X11 行为）
#   · 给 island 一个可写配置目录（它默认往 APPDATA/TEMP 写）
set -eu
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
export APPDATA="$XDG_CONFIG_HOME"
export TEMP="$XDG_CACHE_HOME/dawn-island"
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"
mkdir -p "$TEMP"
exec /usr/bin/python3 /opt/dawnos/island/dawn_island.py "$@"
EOF
chmod 755 "$ROOT/usr/local/bin/dawn-island"

say "安装图标与桌面项"
install -Dm644 "$SRC/assets/app.png" \
    "$ROOT/usr/share/icons/hicolor/256x256/apps/dawn-island.png"

cat > "$ROOT/usr/share/applications/dawn-island.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Dawn Island
Name[zh_CN]=破晓岛
Comment=Dynamic Island for DawnOS
Exec=/usr/local/bin/dawn-island --auto
Path=/opt/dawnos/island
Icon=dawn-island
Terminal=false
Categories=Utility;
StartupWMClass=dawn-island
EOF

install -d "$ROOT/home/dawn/.config/autostart"
cp "$ROOT/usr/share/applications/dawn-island.desktop" \
   "$ROOT/home/dawn/.config/autostart/dawn-island.desktop"
chown -R 1000:1000 "$ROOT/home/dawn/.config"

# ---------------------------------------------------------------- 3b. 安装器
INSTDIR="$REPO_ROOT/installer"
say "安装图形安装器与品牌资源"
install -Dm755 "$INSTDIR/dawnos-install.py" \
    "$ROOT/usr/local/sbin/dawnos-install"
install -Dm755 "$INSTDIR/dawnos-installer-gui.py" \
    "$ROOT/usr/local/bin/dawnos-installer-gui"

install -d "$ROOT/usr/share/dawnos"
install -Dm644 "$INSTDIR/assets/logo.txt" \
    "$ROOT/usr/share/dawnos/logo.txt"
install -Dm644 "$INSTDIR/assets/logo-neofetch.txt" \
    "$ROOT/usr/share/dawnos/logo-neofetch.txt"
install -Dm644 "$INSTDIR/assets/wallpaper.png" \
    "$ROOT/usr/share/dawnos/wallpaper.png"

cat > "$ROOT/usr/share/applications/dawnos-install.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=DawnOS 安装器
Name[en]=Install DawnOS
Comment=把 DawnOS 安装到硬盘
Exec=/usr/local/bin/dawnos-installer-gui
Icon=dawnos-logo
Terminal=false
Categories=System;
EOF
install -d "$ROOT/home/dawn/Desktop" "$ROOT/home/dawn/桌面"
cp "$ROOT/usr/share/applications/dawnos-install.desktop" \
   "$ROOT/home/dawn/Desktop/dawnos-install.desktop"
cp "$ROOT/usr/share/applications/dawnos-install.desktop" \
   "$ROOT/home/dawn/桌面/dawnos-install.desktop"
chmod 755 "$ROOT/home/dawn/Desktop/dawnos-install.desktop" \
          "$ROOT/home/dawn/桌面/dawnos-install.desktop"

# neofetch：用你手打的标志，青/紫配色
for NF in "$ROOT/home/dawn/.config/neofetch" "$ROOT/etc/skel/.config/neofetch"; do
    install -d "$NF"
    cat > "$NF/config.conf" <<'EOF'
# DawnOS neofetch：使用 /usr/share/dawnos/logo-neofetch.txt
image_backend="ascii"
image_source="/usr/share/dawnos/logo-neofetch.txt"
ascii_colors=(6 6 5)
EOF
done
chown -R 1000:1000 "$ROOT/home/dawn/.config" "$ROOT/home/dawn/Desktop" \
    "$ROOT/home/dawn/桌面" 2>/dev/null || true

# ---------------------------------------------------------------- 4. 品牌
say "写 DawnOS ${OS_VER} (${OS_CODE}) 品牌信息"
cat > "$ROOT/usr/lib/os-release" <<EOF
PRETTY_NAME="${OS_PRETTY}"
NAME="DawnOS"
VERSION_ID="1.0.0"
VERSION="${OS_VER} (Prism)"
VERSION_CODENAME=${OS_CODE}
ID=dawnos
ID_LIKE=ubuntu debian
HOME_URL="https://dawnos.invalid/"
SUPPORT_URL="https://dawnos.invalid/"
BUG_REPORT_URL="https://dawnos.invalid/"
LOGO=dawnos-logo
EOF

cat > "$ROOT/etc/lsb-release" <<EOF
DISTRIB_ID=DawnOS
DISTRIB_RELEASE=1.0.0
DISTRIB_CODENAME=${OS_CODE}
DISTRIB_DESCRIPTION="${OS_PRETTY}"
EOF

printf '%s \\n \\l\n' "$OS_PRETTY" > "$ROOT/etc/issue"
printf '%s \\n \\l\n' "$OS_PRETTY" > "$ROOT/etc/issue.net"

# rootfs 里原本没有 /etc/default/grub；补上，否则 update-grub 用不到分发版名称和串口参数
if [[ ! -f "$ROOT/etc/default/grub" ]]; then
    cat > "$ROOT/etc/default/grub" <<'EOF'
GRUB_DEFAULT=0
GRUB_TIMEOUT_STYLE=menu
GRUB_TIMEOUT=3
GRUB_DISTRIBUTOR="DawnOS"
GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"
GRUB_CMDLINE_LINUX=""
EOF
fi

# 系统设置「关于本机」用的 logo（占位用破晓岛图标，之后换你的定制图）
install -Dm644 "$SRC/assets/app.png" \
    "$ROOT/usr/share/icons/hicolor/256x256/apps/dawnos-logo.png"

# ---------------------------------------------------------------- 5. 收尾
say "刷新字体/图标缓存"
in_root fc-cache -f >/dev/null 2>&1 || true
in_root gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true

sync
cleanup
trap - EXIT

say "完成，结果核对"
echo "  内核包："
ls -1 "$ROOT/boot"/vmlinuz-* | sed 's/^/    /'
echo "  initrd："
ls -1 "$ROOT/boot"/initrd.img-* | sed 's/^/    /'
echo "  os-release："
grep -E '^(PRETTY_NAME|VERSION|VERSION_CODENAME)=' "$ROOT/usr/lib/os-release" | sed 's/^/    /'
echo "  破晓岛："
du -sh "$ROOT/opt/dawnos/island" | sed 's/^/    /'
ls "$ROOT/home/dawn/.config/autostart/" | sed 's/^/    /'
echo "  依赖抽查："
for f in "$ROOT/usr/lib/python3/dist-packages/PyQt6" \
         "$ROOT/usr/bin/pactl" "$ROOT/usr/sbin/rfkill" \
         "$ROOT/usr/bin/chafa" \
         "$ROOT/usr/local/bin/dawnos-installer-gui" \
         "$ROOT/usr/local/sbin/dawnos-install" \
         "$ROOT/usr/share/dawnos/wallpaper.png" \
         "$ROOT/usr/share/dawnos/logo-neofetch.txt"; do
    [[ -e "$f" ]] && echo "    OK  ${f#$ROOT}" || echo "    缺失 ${f#$ROOT}"
done
if [[ -x "$ROOT/usr/bin/neofetch" || -x "$ROOT/usr/local/bin/neofetch" ]]; then
    echo "    OK  neofetch"
else
    echo "    缺失 neofetch"
fi

cat <<EOF

  下一步：
      pkexec /bin/bash "$REPO_ROOT/build/make-image.sh"
      然后按 make-image.sh 输出的 QEMU 命令启动验证
EOF
