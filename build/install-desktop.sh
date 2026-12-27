#!/usr/bin/env bash
# =============================================================================
#  DawnOS — 给 S1 rootfs 装 KDE Plasma（成熟桌面，暂时替代自研 DawnShell）
#
#  用法：
#      pkexec /bin/bash build/install-desktop.sh
#      sudo /bin/bash build/install-desktop.sh
#
#  做：
#    · KDE Plasma 6 + SDDM（Wayland 会话）
#    · NetworkManager + plasma-nm
#    · PipeWire / WirePlumber + plasma-pa
#    · Mesa / Xwayland / linux-firmware（amdgpu）
#    · 中文/emoji 字体、portal、polkit KDE agent
#    · GRUB EFI 工具、parted、rsync、whiptail（后面做镜像/安装器用）
#  不做：分区、bootloader 安装；那些在 make-image.sh / 安装器里。
# =============================================================================
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

REL="${REL:-resolute}"
MIRROR="${MIRROR:-http://mirrors.tuna.tsinghua.edu.cn/ubuntu/}"

if [[ -n "${SUDO_USER:-}" ]]; then
    REAL_USER="$SUDO_USER"
elif [[ -n "${PKEXEC_UID:-}" ]]; then
    REAL_USER="$(getent passwd "$PKEXEC_UID" | cut -d: -f1)"
else
    REAL_USER="$(id -un)"
fi
USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
ROOT="${ROOT:-$USER_HOME/dawnos/rootfs}"
DAWN_HOSTNAME="${DAWN_HOSTNAME:-dawnos}"
DAWN_USER="${DAWN_USER:-dawn}"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

if [[ $EUID -eq 0 ]]; then
    as_root() { "$@"; }
else
    as_root() { sudo "$@"; }
fi

[[ -d "$ROOT" ]] || die "rootfs 不存在：$ROOT"
[[ -f "$ROOT/etc/os-release" ]] || die "$ROOT 不像 DawnOS rootfs"

cleanup() {
    for m in dev/pts dev proc sys; do
        if mountpoint -q "$ROOT/$m" 2>/dev/null; then
            as_root umount -l "$ROOT/$m" 2>/dev/null || true
        fi
    done
}
trap cleanup EXIT

say "挂载 /dev /proc /sys"
as_root mount --bind /dev "$ROOT/dev"
as_root mount --bind /dev/pts "$ROOT/dev/pts"
as_root mount -t proc  proc  "$ROOT/proc"
as_root mount -t sysfs sysfs "$ROOT/sys"

# chroot 里 systemd-resolved 没跑，resolv.conf 的 stub 链接会断
as_root rm -f "$ROOT/etc/resolv.conf"
printf 'nameserver 223.5.5.5\nnameserver 119.29.29.29\n' \
    | as_root tee "$ROOT/etc/resolv.conf" >/dev/null

as_root tee "$ROOT/etc/apt/sources.list" >/dev/null <<EOF
deb $MIRROR $REL main restricted universe multiverse
deb $MIRROR $REL-updates main restricted universe multiverse
deb $MIRROR $REL-security main restricted universe multiverse
EOF

in_root() {
    as_root chroot "$ROOT" /usr/bin/env -i \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/root TERM=dumb LANG=C.UTF-8 \
        DEBIAN_FRONTEND=noninteractive "$@"
}

say "apt-get update"
in_root apt-get update -qq

# SDDM 作为默认 DM
echo "sddm shared/default-x-display-manager select sddm" | in_root debconf-set-selections

say "安装 KDE Plasma + 桌面基础（下载较大，走清华源）"
in_root apt-get install -y --no-install-recommends \
    kde-plasma-desktop sddm konsole dolphin kate \
    plasma-nm plasma-pa \
    xdg-desktop-portal xdg-desktop-portal-kde polkit-kde-agent-1 \
    network-manager \
    pipewire wireplumber pipewire-pulse \
    mesa-utils libgl1-mesa-dri libegl-mesa0 libgles2 \
    xwayland \
    fonts-noto-cjk fonts-noto-color-emoji \
    language-pack-kde-zh-hans language-pack-zh-hans \
    linux-firmware \
    grub-efi-amd64-bin grub2-common efibootmgr parted dosfstools rsync \
    whiptail

say "配置桌面会话与网络"
# 用 NetworkManager 管网络；systemd-networkd 退出
in_root systemctl disable systemd-networkd >/dev/null 2>&1 || true
in_root systemctl enable NetworkManager >/dev/null 2>&1 || true
in_root systemctl enable sddm >/dev/null 2>&1 || true
in_root systemctl set-default graphical.target >/dev/null 2>&1 || true

# Wayland 会话文件（Kubuntu 打包曾缺 Type=Application）
SESSION="$ROOT/usr/share/wayland-sessions/plasma.desktop"
if [[ -f "$SESSION" ]] && ! grep -q '^Type=' "$SESSION"; then
    as_root sed -i '1a Type=Application' "$SESSION"
fi
[[ -f "$SESSION" ]] || warn "没找到 plasma.desktop，SDDM 可能没有 Wayland 会话"

# 现场镜像默认自动登录 dawn；安装到硬盘时安装器会删掉这个文件
as_root mkdir -p "$ROOT/etc/sddm.conf.d"
as_root tee "$ROOT/etc/sddm.conf.d/dawnos-live.conf" >/dev/null <<'EOF'
[Autologin]
User=dawn
Session=plasma.desktop
Relogin=true
EOF

say "用户与本地化"
for grp in sudo video render audio input plugdev netdev; do
    in_root usermod -aG "$grp" "$DAWN_USER" >/dev/null 2>&1 || true
done
in_root locale-gen en_US.UTF-8 zh_CN.UTF-8 >/dev/null 2>&1 || true
printf 'LANG=zh_CN.UTF-8\nLANGUAGE=zh_CN:en_US\n' \
    | as_root tee "$ROOT/etc/default/locale" >/dev/null
as_root ln -sf /usr/share/zoneinfo/Asia/Shanghai "$ROOT/etc/localtime"
echo "$DAWN_HOSTNAME" | as_root tee "$ROOT/etc/hostname" >/dev/null

say "清理"
in_root apt-get clean
as_root rm -rf "$ROOT/var/lib/apt/lists"/* 2>/dev/null || true
sync
cleanup
trap - EXIT

say "完成"
as_root du -sh "$ROOT" 2>/dev/null | awk '{print "  rootfs 大小：" $1}'
cat <<EOF

  检查：
      ls $ROOT/usr/share/wayland-sessions/plasma.desktop
      ls $ROOT/usr/bin/sddm
      ls $ROOT/lib/firmware/amdgpu/ | head
      chroot $ROOT dpkg -l plasma-desktop sddm | tail -2

  下一步：
      构建可启动镜像 / 安装器（见 build/make-image.sh）
EOF
