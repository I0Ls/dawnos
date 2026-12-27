#!/usr/bin/env bash
# 给已装好的测试盘补上 systemd 需要的运行时目录（安装器旧版本的坑）。
set -euo pipefail

if [[ -n "${SUDO_USER:-}" ]]; then
    REAL_USER="$SUDO_USER"
elif [[ -n "${PKEXEC_UID:-}" ]]; then
    REAL_USER="$(getent passwd "$PKEXEC_UID" | cut -d: -f1)"
else
    REAL_USER="$(id -un)"
fi
USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
IMG="${IMG:-$USER_HOME/dawnos/out/dawnos-target.img}"
TARGET=/mnt/dawnos-target

[[ -f "$IMG" ]] || { echo "没有 $IMG" >&2; exit 1; }
[[ $EUID -eq 0 ]] || { echo "请用 pkexec / sudo 运行" >&2; exit 1; }

LOOP="$(losetup -Pf --show "$IMG")"
cleanup() {
    umount -R "$TARGET" 2>/dev/null || true
    losetup -d "$LOOP" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$TARGET"
mount "${LOOP}p2" "$TARGET"
for d in dev dev/pts proc sys run run/lock tmp mnt media; do
    mkdir -p "$TARGET/$d"
done
chmod 755 "$TARGET/dev" "$TARGET/dev/pts" "$TARGET/run" "$TARGET/run/lock" "$TARGET/mnt" "$TARGET/media"
chmod 555 "$TARGET/proc" "$TARGET/sys"
chmod 1777 "$TARGET/tmp"
sync
echo "目录已补齐：$IMG"
