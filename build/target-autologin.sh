#!/usr/bin/env bash
# 给已装好的测试盘写 SDDM 自动登录（验证 Plasma 能否起来）。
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
cleanup() { umount -R "$TARGET" 2>/dev/null || true; losetup -d "$LOOP" 2>/dev/null || true; }
trap cleanup EXIT

mkdir -p "$TARGET"
mount "${LOOP}p2" "$TARGET"
mkdir -p "$TARGET/etc/sddm.conf.d"
cat > "$TARGET/etc/sddm.conf.d/dawnos-autologin.conf" <<'EOF'
[Autologin]
User=dawn
Session=plasma.desktop
Relogin=false
EOF
sync
echo "已写入自动登录：$IMG"
