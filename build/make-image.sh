#!/usr/bin/env bash
# =============================================================================
#  DawnOS — S2：把 rootfs 打成可启动磁盘镜像（GPT + EFI + ext4 + GRUB）
#
#  用法：
#      pkexec /bin/bash build/make-image.sh
#      sudo SIZE=16G /bin/bash build/make-image.sh
#
#  产物：~/dawnos/out/dawnos-1.0.0beta-amd64.img（默认 12G，稀疏文件）
#  不会写任何真实磁盘；测试用 QEMU，写 U 盘是单独一步，必须人工确认设备名。
# =============================================================================
set -euo pipefail

if [[ -n "${SUDO_USER:-}" ]]; then
    REAL_USER="$SUDO_USER"
elif [[ -n "${PKEXEC_UID:-}" ]]; then
    REAL_USER="$(getent passwd "$PKEXEC_UID" | cut -d: -f1)"
else
    REAL_USER="$(id -un)"
fi
USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
ROOT="${ROOT:-$USER_HOME/dawnos/rootfs}"
OUT="${OUT:-$USER_HOME/dawnos/out}"
IMG="$OUT/dawnos-1.0.0beta-amd64.img"
SIZE="${SIZE:-12G}"
ESP_MB="${ESP_MB:-512}"
ESP_START=1
ESP_END=$((ESP_START + ESP_MB))
TARGET=/mnt/dawnos-image
LOOP=""

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

if [[ $EUID -eq 0 ]]; then
    as_root() { "$@"; }
else
    as_root() { sudo "$@"; }
fi

[[ -d "$ROOT" ]] || die "rootfs 不存在：$ROOT"
[[ -f "$ROOT/usr/bin/sddm" ]] || warn "rootfs 里没有 sddm，桌面可能没装好"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTDIR="$HERE/../installer"
INSTALLER="$INSTDIR/dawnos-install.py"
INSTALLER_GUI="$INSTDIR/dawnos-installer-gui.py"

say "放入 DawnOS 图形安装器（live 桌面里点“DawnOS 安装器”）"
[[ -f "$INSTALLER" && -f "$INSTALLER_GUI" ]] || die "找不到安装器：$INSTDIR"
as_root install -Dm755 "$INSTALLER" "$ROOT/usr/local/sbin/dawnos-install"
as_root install -Dm755 "$INSTALLER_GUI" "$ROOT/usr/local/bin/dawnos-installer-gui"
as_root install -d "$ROOT/usr/share/dawnos"
for f in logo.txt logo-neofetch.txt wallpaper.png; do
    if [[ -f "$INSTDIR/assets/$f" ]]; then
        as_root install -Dm644 "$INSTDIR/assets/$f" "$ROOT/usr/share/dawnos/$f"
    fi
done
as_root tee "$ROOT/etc/sudoers.d/dawn-live" >/dev/null <<'EOF'
# DawnOS live 环境：允许 dawn 免密运行安装器；安装到硬盘时会被删除
dawn ALL=(ALL) NOPASSWD: ALL
EOF
as_root chmod 440 "$ROOT/etc/sudoers.d/dawn-live"

as_root mkdir -p "$ROOT/usr/share/applications" \
    "$ROOT/home/dawn/Desktop" "$ROOT/home/dawn/桌面"
as_root tee "$ROOT/usr/share/applications/dawnos-install.desktop" >/dev/null <<'EOF'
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
as_root cp "$ROOT/usr/share/applications/dawnos-install.desktop" \
    "$ROOT/home/dawn/Desktop/dawnos-install.desktop"
as_root cp "$ROOT/usr/share/applications/dawnos-install.desktop" \
    "$ROOT/home/dawn/桌面/dawnos-install.desktop"
as_root chmod 755 "$ROOT/home/dawn/Desktop/dawnos-install.desktop" \
    "$ROOT/home/dawn/桌面/dawnos-install.desktop"
as_root chown -R 1000:1000 "$ROOT/home/dawn/Desktop" "$ROOT/home/dawn/桌面" 2>/dev/null || true

for c in parted mkfs.vfat mkfs.ext4 losetup rsync blkid; do
    command -v "$c" >/dev/null 2>&1 || die "缺工具：$c"
done

cleanup() {
    for m in dev/pts dev proc sys boot/efi ""; do
        if [[ -n "$m" ]]; then
            mountpoint -q "$TARGET/$m" 2>/dev/null && as_root umount -l "$TARGET/$m" || true
        else
            mountpoint -q "$TARGET" 2>/dev/null && as_root umount -l "$TARGET" || true
        fi
    done
    if [[ -n "$LOOP" ]]; then
        as_root losetup -d "$LOOP" 2>/dev/null || true
    fi
}
trap cleanup EXIT

as_root mkdir -p "$OUT"
if [[ -e "$IMG" ]]; then
    OLD="$IMG.old.$(date +%Y%m%d-%H%M%S)"
    warn "已有镜像，移到 $OLD"
    as_root mv "$IMG" "$OLD"
fi

say "创建稀疏镜像 $IMG（$SIZE）"
as_root truncate -s "$SIZE" "$IMG"

say "GPT：ESP ${ESP_MB}MiB + root 剩余"
as_root parted -s "$IMG" mklabel gpt
as_root parted -s "$IMG" mkpart ESP fat32 "${ESP_START}MiB" "${ESP_END}MiB"
as_root parted -s "$IMG" set 1 esp on
as_root parted -s "$IMG" mkpart root ext4 "${ESP_END}MiB" 100%

LOOP="$(as_root losetup -Pf --show "$IMG")"
say "loop：$LOOP"
command -v udevadm >/dev/null && as_root udevadm settle || true
as_root partprobe "$LOOP" 2>/dev/null || true
sleep 0.5
ESP_DEV="${LOOP}p1"
ROOT_DEV="${LOOP}p2"
[[ -b "$ESP_DEV" && -b "$ROOT_DEV" ]] || die "loop 分区节点没出现：$ESP_DEV / $ROOT_DEV"

as_root mkfs.vfat -F32 -n DAWNESP "$ESP_DEV" >/dev/null
as_root mkfs.ext4 -F -L DawnOS "$ROOT_DEV" >/dev/null

as_root mkdir -p "$TARGET"
as_root mount "$ROOT_DEV" "$TARGET"
as_root mkdir -p "$TARGET/boot/efi" "$TARGET/dev/pts" "$TARGET/proc" "$TARGET/sys" \
    "$TARGET/run" "$TARGET/tmp" "$TARGET/mnt" "$TARGET/media"
as_root chmod 1777 "$TARGET/tmp"
as_root mount "$ESP_DEV" "$TARGET/boot/efi"

say "复制 rootfs（保留权限/硬链接/ACL）"
as_root rsync -aAX \
    --exclude=/proc --exclude=/sys --exclude=/dev --exclude=/run \
    --exclude=/tmp --exclude=/mnt --exclude=/media --exclude=/lost+found \
    --exclude='/boot/efi/*' \
    "$ROOT/" "$TARGET/"

ROOT_UUID="$(as_root blkid -s UUID -o value "$ROOT_DEV")"
ESP_UUID="$(as_root blkid -s UUID -o value "$ESP_DEV")"
as_root tee "$TARGET/etc/fstab" >/dev/null <<EOF
UUID=$ROOT_UUID  /          ext4  defaults        0 1
UUID=$ESP_UUID   /boot/efi  vfat  umask=0077      0 1
EOF

# 串口日志，方便 QEMU 里看启动过程
if [[ -f "$TARGET/etc/default/grub" ]]; then
    as_root sed -i 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT="quiet splash console=ttyS0,115200"/' \
        "$TARGET/etc/default/grub"
fi

say "挂载伪文件系统"
as_root mount --bind /dev "$TARGET/dev"
as_root mount --bind /dev/pts "$TARGET/dev/pts"
as_root mount -t proc  proc  "$TARGET/proc"
as_root mount -t sysfs sysfs "$TARGET/sys"
printf 'nameserver 223.5.5.5\nnameserver 119.29.29.29\n' \
    | as_root tee "$TARGET/etc/resolv.conf" >/dev/null

say "chroot：GRUB + initramfs + 服务"
as_root chroot "$TARGET" /usr/bin/env -i \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    HOME=/root TERM=dumb LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive \
    bash -c '
        set -e
        grub-install --target=x86_64-efi --efi-directory=/boot/efi \
            --bootloader-id=DawnOS --removable
        update-grub
        update-initramfs -u -k all
        systemctl enable sddm NetworkManager >/dev/null 2>&1 || true
        systemctl set-default graphical.target >/dev/null 2>&1 || true
    '

sync
cleanup
trap - EXIT

say "完成"
as_root chown "$REAL_USER":"$REAL_USER" "$IMG" 2>/dev/null || true
as_root du -sh "$IMG" | awk '{print "  镜像实际占用：" $1}'
as_root ls -lh "$IMG" | awk '{print "  镜像逻辑大小：" $5}'
cat <<EOF

  QEMU 测试（不会碰真实磁盘）：
      cp /usr/share/OVMF/OVMF_VARS_4M.fd /tmp/OVMF_VARS.fd
      qemu-system-x86_64 -enable-kvm -cpu host -m 4096 -smp 2 \\
        -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \\
        -drive if=pflash,format=raw,file=/tmp/OVMF_VARS.fd \\
        -drive file=$IMG,format=raw,if=virtio \\
        -vga std -display gtk

  写 U 盘（务必先确认设备名，不要猜）：
      lsblk -o NAME,SIZE,MODEL,TRAN
      sudo dd if=$IMG of=/dev/sdX bs=16M status=progress conv=fsync
EOF
