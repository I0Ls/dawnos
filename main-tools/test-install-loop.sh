#!/usr/bin/env bash
# =============================================================================
#  DawnOS 安装引擎的 loop 设备实测
#
#  在宿主机上把 ~/dawnos/rootfs 装进一块 12G 的镜像文件，不启 QEMU。
#  用来验证：分区 → 格式化 → rsync → 用户/fstab → GRUB → initramfs。
#
#  用法：
#      sudo /bin/bash main-tools/test-install-loop.sh
#
#  产物：
#      $HOME/dawnos/out/dawnos-target-test.img
# =============================================================================
set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SELF_DIR/.." && pwd)"

IMG="${IMG:-$HOME/dawnos/out/dawnos-target-test.img}"
SRC="${SRC:-$HOME/dawnos/rootfs}"
ENGINE="${ENGINE:-$REPO_ROOT/installer/dawnos-install.py}"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 sudo 运行"
[[ -f "$ENGINE" ]] || die "找不到安装引擎：$ENGINE"
[[ -d "$SRC/etc" ]] || die "找不到 rootfs：$SRC"

say "准备测试盘 $IMG"
if [[ ! -e "$IMG" ]]; then
    truncate -s 12G "$IMG"
fi
ls -lh "$IMG"

if mountpoint -q /mnt/dawnos-target; then
    die "/mnt/dawnos-target 已挂载，先手动卸载"
fi

LOOP="$(losetup -f --show "$IMG")"
[[ -n "$LOOP" ]] || die "没有可用的 loop 设备"
say "loop：$LOOP"

cleanup() {
    umount -R /mnt/dawnos-target 2>/dev/null || true
    losetup -d "$LOOP" 2>/dev/null || true
}
trap cleanup EXIT

say "运行安装引擎（低优先级，避免影响桌面）"
nice -n 19 ionice -c 3 /usr/bin/python3 "$ENGINE" \
    --unattended \
    --disk "$LOOP" \
    --source "$SRC" \
    --password test123 \
    --force \
    --hostname dawnos-test \
    --components island \
    --swap-mb 0

sync
say "完成"
echo "  测试盘：$IMG"
echo "  用户：dawn / test123"
echo "  主机名：dawnos-test"
