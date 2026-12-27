#!/usr/bin/env bash
# 用一个 loop 镜像端到端测试安装器（不碰真实磁盘）。
#   pkexec /bin/bash build/test-installer.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -n "${SUDO_USER:-}" ]]; then
    REAL_USER="$SUDO_USER"
elif [[ -n "${PKEXEC_UID:-}" ]]; then
    REAL_USER="$(getent passwd "$PKEXEC_UID" | cut -d: -f1)"
else
    REAL_USER="$(id -un)"
fi
USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
ROOT="${ROOT:-$USER_HOME/dawnos/rootfs}"
IMG="${IMG:-$USER_HOME/dawnos/out/dawnos-target.img}"
SIZE="${SIZE:-12G}"
PASS="${PASS:-test123}"

[[ -d "$ROOT" ]] || { echo "rootfs 不存在：$ROOT" >&2; exit 1; }
[[ $EUID -eq 0 ]] || { echo "请用 pkexec / sudo 运行" >&2; exit 1; }

mkdir -p "$(dirname "$IMG")"
truncate -s "$SIZE" "$IMG"
LOOP="$(losetup -Pf --show "$IMG")"
trap 'losetup -d "$LOOP" 2>/dev/null || true' EXIT
echo "测试目标：$LOOP -> $IMG"

python3 "$HERE/../installer/dawnos-install.py" \
    --unattended \
    --disk "$LOOP" \
    --source "$ROOT" \
    --hostname dawnos \
    --user dawn \
    --password "$PASS" \
    --timezone Asia/Shanghai \
    --locale zh_CN.UTF-8 \
    --force

sync
chown "$REAL_USER":"$REAL_USER" "$IMG" 2>/dev/null || true
echo "安装器测试完成：$IMG"
echo "QEMU 启动它："
echo "  DISPLAY_MODE=none ./build/run-qemu.sh $IMG"
