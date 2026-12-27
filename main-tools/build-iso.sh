#!/usr/bin/env bash
# =============================================================================
#  DawnOS 1.0.0beta (Prism) — 生成可启动 live ISO
#
#  做法：
#    1. 往 rootfs 里装 casper，写 /etc/casper.conf（live 用户 dawn）
#    2. 用 casper 钩子重建 7.4.0 的 initramfs
#    3. 把 rootfs 压成 squashfs
#    4. grub-mkrescue 生成 hybrid ISO（BIOS + UEFI）
#
#  用法：
#      sudo /bin/bash main-tools/build-iso.sh
#
#  产物：
#      ~/dawnos/out/dawnos-1.0.0beta-amd64.iso
#      ~/dawnos/out/dawnos-iso/      （暂存目录，约 2G，可删）
# =============================================================================
set -euo pipefail

ROOT="${ROOT:-$HOME/dawnos/rootfs}"
OUT="${OUT:-$HOME/dawnos/out}"
ISO_ROOT="$OUT/dawnos-iso"
ISO="$OUT/dawnos-1.0.0beta-amd64.iso"
KVER="7.4.0-dawnos"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 sudo 运行"
[[ -d "$ROOT/etc" ]] || die "rootfs 不存在：$ROOT"
[[ -f "$ROOT/boot/vmlinuz-$KVER" ]] || die "rootfs 里没有内核 $KVER"
[[ -f "$ROOT/usr/bin/sddm" ]] || die "rootfs 里没有 sddm"

# ---------------------------------------------------------------- chroot
cleanup_mounts() {
    for m in dev/pts dev proc sys; do
        mountpoint -q "$ROOT/$m" 2>/dev/null && umount -l "$ROOT/$m" || true
    done
}
trap cleanup_mounts EXIT

say "挂载伪文件系统"
mountpoint -q "$ROOT/dev"     || mount --bind /dev "$ROOT/dev"
mountpoint -q "$ROOT/dev/pts" || mount --bind /dev/pts "$ROOT/dev/pts"
mountpoint -q "$ROOT/proc"    || mount -t proc  proc  "$ROOT/proc"
mountpoint -q "$ROOT/sys"     || mount -t sysfs sysfs "$ROOT/sys"

rm -f "$ROOT/etc/resolv.conf"
printf 'nameserver 223.5.5.5\nnameserver 119.29.29.29\n' \
    > "$ROOT/etc/resolv.conf"

in_root() {
    chroot "$ROOT" /usr/bin/env -i \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/root TERM=dumb LANG=C.UTF-8 \
        DEBIAN_FRONTEND=noninteractive "$@"
}

say "安装 casper + Xorg（SDDM 默认需要 X11 display server）"
in_root apt-get update -qq
in_root apt-get install -y --no-install-recommends casper xserver-xorg

say "写 /etc/casper.conf（live 用户 dawn）"
cat > "$ROOT/etc/casper.conf" <<'EOF'
# DawnOS live 会话
export USERNAME="dawn"
export USERFULLNAME="DawnOS Live User"
export HOST="dawnos"
# 注意：casper-helpers 只在 BUILD_SYSTEM 为 Debian/Ubuntu 时给 modprobe 加 -q。
# 设成 DawnOS 会让它传入空参数（modprobe "" ...）直接失败。
# 系统身份由 /etc/os-release 决定，这里保持 Ubuntu 只是兼容 casper。
export BUILD_SYSTEM="Ubuntu"
EOF

# casper 自带的 15autologin 会写 Session=plasma.desktop。
# 2026-12-20 实测修正：SDDM 的 Session 必须是会话文件名 plasma.desktop；
# 之前这里误写成 "plasma"，加上 $USERNAME 在 casper 钩子里不是 "dawn"，
# 两者一起导致 Live 停在 SDDM 登录界面。16dawnos-autologin 在 15 之后写最终值。
AUTO="$ROOT/usr/share/initramfs-tools/scripts/casper-bottom/16dawnos-autologin"
cat > "$AUTO" <<'EOF'
#!/bin/sh
PREREQ=""
DESCRIPTION="DawnOS SDDM autologin"

prereqs() { echo "$PREREQ"; }

case $1 in
prereqs) prereqs; exit 0 ;;
esac

. /scripts/casper-functions
log_begin_msg "$DESCRIPTION"

cat > /root/etc/sddm.conf <<CONF
[Autologin]
User=dawn
Session=plasma.desktop
Relogin=true
CONF

log_end_msg
EOF
chmod 755 "$AUTO"

# 旧 rootfs 里的 drop-in 也是 Session=plasma，一并校正。
# 它在 /etc/sddm.conf.d 中，优先级高于上面生成的 /etc/sddm.conf。
LIVE_DROPIN="$ROOT/etc/sddm.conf.d/dawnos-live.conf"
if [[ -f "$LIVE_DROPIN" ]]; then
    sed -i -E 's/^Session=plasma\r?$/Session=plasma.desktop/' "$LIVE_DROPIN"
    # TCG/慢机器的冷启动里 Plasma 可能比 user@1000 早就绪，先失败一次。
    # Live 环境允许 SDDM 自动重试，避免掉回 greeter 要求人工密码。
    sed -i -E 's/^Relogin=false\r?$/Relogin=true/' "$LIVE_DROPIN"
fi

# casper 在 initramfs 早期就 modprobe overlay；这时 udev 可能还没稳定，
# 偶发失败会直接 panic。让 initramfs 启动阶段就预加载，彻底避开时序问题。
MODS="$ROOT/etc/initramfs-tools/modules"
grep -qx 'overlay' "$MODS" 2>/dev/null || echo 'overlay' >> "$MODS"

say "重建 $KVER 的 initramfs（带 casper）"
in_root update-initramfs -u -k "$KVER"

if command -v lsinitramfs >/dev/null 2>&1; then
    INITRD="$ROOT/boot/initrd.img-$KVER"
    LIST="$(lsinitramfs "$INITRD" 2>/dev/null || true)"
    for pat in 'scripts/casper' '16dawnos-autologin' 'etc/casper.conf' \
               'overlay.ko' 'loop.ko' 'sr_mod.ko' 'isofs.ko'; do
        if grep -q "$pat" <<< "$LIST"; then
            echo "    OK  initramfs: $pat"
        else
            warn "initramfs 缺少：$pat"
        fi
    done
    grep -q 'scripts/casper' <<< "$LIST" \
        || die "initramfs 里没有 casper，检查 update-initramfs 输出"
fi

cleanup_mounts
trap - EXIT

# ---------------------------------------------------------------- squashfs
say "准备暂存目录 $ISO_ROOT"
rm -rf "$ISO_ROOT"
mkdir -p "$ISO_ROOT/casper" "$ISO_ROOT/boot/grub" "$ISO_ROOT/.disk"

cp "$ROOT/boot/vmlinuz-$KVER"     "$ISO_ROOT/casper/vmlinuz"
cp "$ROOT/boot/initrd.img-$KVER"  "$ISO_ROOT/casper/initrd.img"

cat > "$ISO_ROOT/.disk/info" <<'EOF'
DawnOS 1.0.0beta (Prism) - amd64
EOF

say "压缩 rootfs → filesystem.squashfs（zstd 15，几分钟）"
EXCL="$(mktemp /tmp/dawnos-excl.XXXXXX)"
cat > "$EXCL" <<'EOF'
proc/*
sys/*
dev/*
run/*
tmp/*
mnt/*
media/*
lost+found
swapfile
boot/efi/*
var/cache/apt/archives/*
var/lib/apt/lists/*
EOF

mksquashfs "$ROOT" "$ISO_ROOT/casper/filesystem.squashfs" \
    -comp zstd -Xcompression-level 15 -noappend -wildcards \
    -ef "$EXCL"

stat -c%s "$ISO_ROOT/casper/filesystem.squashfs" \
    > "$ISO_ROOT/casper/filesystem.size"

# ---------------------------------------------------------------- GRUB
say "写 GRUB 菜单"
cat > "$ISO_ROOT/boot/grub/grub.cfg" <<'EOF'
set default="0"
set timeout=10

menuentry "DawnOS 1.0.0beta (Prism) — Live" {
    linux /casper/vmlinuz boot=casper quiet splash console=ttyS0,115200 ---
    initrd /casper/initrd.img
}

menuentry "DawnOS 1.0.0beta (Prism) — Live (safe graphics)" {
    linux /casper/vmlinuz boot=casper nomodeset quiet splash ---
    initrd /casper/initrd.img
}

menuentry "DawnOS 1.0.0beta (Prism) — Live (verbose)" {
    linux /casper/vmlinuz boot=casper console=ttyS0,115200 ---
    initrd /casper/initrd.img
}
EOF

say "生成 md5sum.txt（casper-md5check 用）"
( cd "$ISO_ROOT" && find . -type f ! -name md5sum.txt -exec md5sum {} + > md5sum.txt )

say "生成 hybrid ISO（BIOS + UEFI）"
rm -f "$ISO"
grub-mkrescue -o "$ISO" "$ISO_ROOT" -- -volid DAWNOS

say "完成"
ls -lh "$ISO"
echo
echo "  写入 U 盘（先确认设备名，不要猜）："
echo "      lsblk -o NAME,SIZE,MODEL,TRAN"
echo "      sudo dd if=$ISO of=/dev/sdX bs=16M status=progress conv=fsync"
echo
echo "  QEMU 里当光盘启动："
echo "      qemu-system-x86_64 -enable-kvm -cpu host -m 4096 -smp 2 \\"
echo "        -cdrom $ISO -boot d"
