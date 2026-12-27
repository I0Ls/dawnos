#!/usr/bin/env bash
# =============================================================================
#  DawnOS 1.0.0beta (Prism) r2 — 无 root 重打包
#
#  从现有 live ISO 里的 filesystem.squashfs 还原 rootfs，替换安装器 / SDDM
#  drop-in / casper 自动登录钩子，再重新压 squashfs 并生成 hybrid ISO。
#  只使用 fakeroot + unsquashfs/mksquashfs + xorriso，不需要 sudo。
#
#  用法（在开发机上）：
#      bash rebuild/rebuild-r2.sh
#
#  说明：内核 vmlinuz-7.3.3-dawnos-beta-7 从原 ISO 原样保留，不重编内核。
# =============================================================================
set -euo pipefail

if [[ -z "${FAKEROOTKEY:-}" ]]; then
    exec fakeroot -- bash "$0" "$@"
fi

BASE="${DAWNOS_BASE:-$HOME/dawnos}"
ORIG_TREE="$BASE/out/dawnos-iso"
WORK="$BASE/rebuild-r2"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SELF_DIR/.." && pwd)"
INSTDIR="${INSTDIR:-$REPO_ROOT/installer}"
PATCHES="${PATCHES:-$REPO_ROOT/rootfs-patch}"
ROOT="$WORK/rootfs"
TREE="$WORK/iso-root"
OUTDIR="$WORK/out"
NEW_SQ="$WORK/filesystem.squashfs"
FINAL="$OUTDIR/dawnos-1.0.0beta-r2-amd64.iso"
KVER="7.3.3-dawnos-beta-7"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

[[ -f "$ORIG_TREE/casper/filesystem.squashfs" ]] || {
    echo "找不到原 rootfs squashfs：$ORIG_TREE/casper/filesystem.squashfs" >&2; exit 1; }
[[ -f "$INSTDIR/dawnos-install.py" && -f "$INSTDIR/dawnos-installer-gui.py" ]] || {
    echo "找不到新版安装器：$INSTDIR" >&2; exit 1; }
[[ -f "$PATCHES/patch-initrd.py" ]] || {
    echo "找不到 rootfs-patch：$PATCHES" >&2; exit 1; }

rm -rf "$WORK"
mkdir -p "$WORK" "$OUTDIR"

say "解包原 filesystem.squashfs（fakeroot 保留 root/dawn 等原始属主）"
unsquashfs -no-progress -d "$ROOT" "$ORIG_TREE/casper/filesystem.squashfs"
[[ -f "$ROOT/boot/vmlinuz-$KVER" ]] || {
    echo "rootfs 里没有内核 $KVER" >&2; exit 1; }

say "替换新版安装器"
install -Dm755 "$INSTDIR/dawnos-install.py"       "$ROOT/usr/local/sbin/dawnos-install"
install -Dm755 "$INSTDIR/dawnos-installer-gui.py" "$ROOT/usr/local/bin/dawnos-installer-gui"

say "修复 live 自动登录配置"
install -Dm644 "$PATCHES/etc/sddm.conf.d/dawnos-live.conf" \
    "$ROOT/etc/sddm.conf.d/dawnos-live.conf"
install -Dm755 "$PATCHES/usr/share/initramfs-tools/scripts/casper-bottom/16dawnos-autologin" \
    "$ROOT/usr/share/initramfs-tools/scripts/casper-bottom/16dawnos-autologin"

say "压缩新 filesystem.squashfs（zstd 15，几分钟）"
cat > "$WORK/exclude.txt" <<'EOF'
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
mksquashfs "$ROOT" "$NEW_SQ" \
    -comp zstd -Xcompression-level 15 -noappend -wildcards \
    -ef "$WORK/exclude.txt"

say "组装新 ISO 暂存树"
cp -a "$ORIG_TREE" "$TREE"
cp -f "$NEW_SQ" "$TREE/casper/filesystem.squashfs"
stat -c%s "$NEW_SQ" > "$TREE/casper/filesystem.size"

say "修补 initrd 里的 16dawnos-autologin（无需 root；其余条目原样保留）"
python3 "$PATCHES/patch-initrd.py" \
    "$ORIG_TREE/casper/initrd.img" \
    "$PATCHES/usr/share/initramfs-tools/scripts/casper-bottom/16dawnos-autologin" \
    "$TREE/casper/initrd.img"

echo "  内核："
sha256sum "$ORIG_TREE/casper/vmlinuz" "$TREE/casper/vmlinuz"
lsinitramfs "$TREE/casper/initrd.img" | grep -q '16dawnos-autologin' \
    && echo "  initrd: 16dawnos-autologin 存在"

say "重建 md5sum.txt"
( cd "$TREE" && find . -type f ! -name md5sum.txt -print0 \
    | sort -z | xargs -0 md5sum > md5sum.txt )

say "生成 hybrid ISO（BIOS + UEFI）"
grub-mkrescue -o "$FINAL" "$TREE" -- -volid DAWNOS
( cd "$OUTDIR" && sha256sum "$(basename "$FINAL")" > "$(basename "$FINAL").sha256" )

say "完成"
ls -lh "$FINAL" "$FINAL.sha256"
echo "  rootfs 目录保留在：$ROOT"
echo "  ISO 暂存树保留在：$TREE"
