#!/usr/bin/env bash
# =============================================================================
#  给 live 用户设置固定密码：dawn / dawn
#
#  背景：casper 创建的 live 用户密码为空/锁定，PAM 不接受空密码，
#        所以停在 SDDM 登录界面时无法登录。
#  做法：加一个 casper-bottom 脚本（在 25adduser 之后运行）设置密码，
#        重建 initramfs，再从暂存目录重新生成 ISO（不重压 squashfs）。
#
#  用法：
#      sudo /bin/bash main-tools/fix-live-password.sh
# =============================================================================
set -euo pipefail

ROOT="${ROOT:-$HOME/dawnos/rootfs}"
ISO="${ISO:-$HOME/dawnos/out/dawnos-1.0.0beta-amd64.iso}"
ISO_ROOT="${ISO_ROOT:-$(dirname "$ISO")/dawnos-iso}"
KVER="7.3.3-dawnos-beta-7"
LIVE_USER="dawn"
LIVE_PASS="dawn"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 sudo 运行"
[[ -f "$ROOT/boot/vmlinuz-$KVER" ]] || die "rootfs 里没有 $KVER"
[[ -f "$ISO_ROOT/casper/filesystem.squashfs" ]] || die "暂存目录不完整"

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

say "写 casper-bottom 密码脚本"
PWD_SCRIPT="$ROOT/usr/share/initramfs-tools/scripts/casper-bottom/26dawnos-password"
cat > "$PWD_SCRIPT" <<EOF
#!/bin/sh
PREREQ=""
DESCRIPTION="DawnOS live password"

prereqs() { echo "\$PREREQ"; }

case \$1 in
prereqs) prereqs; exit 0 ;;
esac

. /scripts/casper-functions
log_begin_msg "\$DESCRIPTION"

echo "${LIVE_USER}:${LIVE_PASS}" | chroot /root chpasswd

log_end_msg
EOF
chmod 755 "$PWD_SCRIPT"

say "重建 $KVER 的 initramfs"
chroot "$ROOT" /usr/bin/env -i \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    HOME=/root TERM=dumb LANG=C.UTF-8 \
    update-initramfs -u -k "$KVER"

INITRD="$ROOT/boot/initrd.img-$KVER"
D=$(mktemp -d /tmp/initrd-pwd.XXXXXX)
unmkinitramfs "$INITRD" "$D" >/dev/null 2>&1 || true
if [[ -f "$D/scripts/casper-bottom/26dawnos-password" ]]; then
    say "initramfs 里已包含 26dawnos-password"
else
    warn_msg="!! initramfs 里没找到密码脚本，继续但可能不生效"
    printf '\033[1;33m%s\033[0m\n' "$warn_msg"
fi

cleanup
trap - EXIT

say "更新暂存目录的 initrd"
cp -f "$INITRD" "$ISO_ROOT/casper/initrd.img"
ls -lh "$ISO_ROOT/casper/initrd.img"

say "更新 md5sum.txt"
( cd "$ISO_ROOT" && find . -type f ! -name md5sum.txt -exec md5sum {} + > md5sum.txt )

say "重新生成 ISO"
TMP="$ISO.pwd"
rm -f "$TMP"
grub-mkrescue -o "$TMP" "$ISO_ROOT" -- -volid DAWNOS
mv -f "$TMP" "$ISO"

say "完成"
ls -lh "$ISO"
echo
echo "  live 登录：  用户 ${LIVE_USER} / 密码 ${LIVE_PASS}"
echo "  重新签名：   /bin/bash main-tools/sign-iso.sh"
