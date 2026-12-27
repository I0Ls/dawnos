#!/usr/bin/env bash
# =============================================================================
#  快修：让 live ISO 的 initramfs 预加载 overlay
#
#  背景：casper 在 initramfs 早期 modprobe overlay，偶发失败会 panic：
#        /cow format specified as 'overlay' and no support found
#  做法：把 overlay 写进 /etc/initramfs-tools/modules，重建 initramfs，
#        然后只替换 ISO 里的 /casper/initrd.img，不重压 squashfs。
#
#  用法：
#      sudo /bin/bash main-tools/fix-iso-initrd.sh
# =============================================================================
set -euo pipefail

ROOT="${ROOT:-$HOME/dawnos/rootfs}"
ISO="${ISO:-$HOME/dawnos/out/dawnos-1.0.0beta-amd64.iso}"
KVER="7.3.3-dawnos-beta-7"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 sudo 运行"
[[ -f "$ISO" ]] || die "找不到 ISO：$ISO"
[[ -f "$ROOT/boot/vmlinuz-$KVER" ]] || die "rootfs 里没有 $KVER"

cleanup() {
    for m in dev/pts dev proc sys; do
        mountpoint -q "$ROOT/$m" 2>/dev/null && umount -l "$ROOT/$m" || true
    done
}
trap cleanup EXIT

say "挂载伪文件系统"
mountpoint -q "$ROOT/dev"     || mount --bind /dev "$ROOT/dev"
mountpoint -q "$ROOT/dev/pts" || mount --bind /dev/pts "$ROOT/dev/pts"
mountpoint -q "$ROOT/proc"    || mount -t proc  proc  "$ROOT/proc"
mountpoint -q "$ROOT/sys"     || mount -t sysfs sysfs "$ROOT/sys"

say "修正 /etc/casper.conf（BUILD_SYSTEM 必须是 Debian/Ubuntu）"
cat > "$ROOT/etc/casper.conf" <<'EOF'
export USERNAME="dawn"
export USERFULLNAME="DawnOS Live User"
export HOST="dawnos"
export BUILD_SYSTEM="Ubuntu"
EOF
cat "$ROOT/etc/casper.conf"

say "把 overlay 写进 initramfs 预加载列表"
MODS="$ROOT/etc/initramfs-tools/modules"
grep -qx 'overlay' "$MODS" 2>/dev/null || echo 'overlay' >> "$MODS"
cat "$MODS"

say "重建 $KVER 的 initramfs"
chroot "$ROOT" /usr/bin/env -i \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    HOME=/root TERM=dumb LANG=C.UTF-8 \
    update-initramfs -u -k "$KVER"

INITRD="$ROOT/boot/initrd.img-$KVER"
lsinitramfs "$INITRD" 2>/dev/null | grep -q 'overlay\.ko' \
    || die "新 initramfs 里没有 overlay.ko"
say "新 initramfs 检查通过"

cleanup
trap - EXIT

ISO_ROOT="$(dirname "$ISO")/dawnos-iso"
[[ -f "$ISO_ROOT/casper/filesystem.squashfs" ]] \
    || die "找不到暂存目录 $ISO_ROOT，请重新跑 build-iso.sh"
[[ -f "$ISO_ROOT/boot/grub/grub.cfg" ]] \
    || die "暂存目录里缺 GRUB 配置"

say "把新 initrd 放回暂存目录"
cp -f "$INITRD" "$ISO_ROOT/casper/initrd.img"
ls -lh "$ISO_ROOT/casper/initrd.img"

say "用暂存目录重新生成 ISO（squashfs 不重压）"
TMP_ISO="$ISO.new"
rm -f "$TMP_ISO"
grub-mkrescue -o "$TMP_ISO" "$ISO_ROOT" -- -volid DAWNOS
mv -f "$TMP_ISO" "$ISO"

say "完成"
ls -lh "$ISO"
echo
echo "  可以重新在 QEMU 里试："
echo "      qemu-system-x86_64 -enable-kvm -cpu host -m 2048 -smp 1 \\"
echo "        -cdrom $ISO -boot d -vga std"
