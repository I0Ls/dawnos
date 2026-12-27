#!/usr/bin/env bash
# =============================================================================
#  DawnOS 1.0.0beta (Prism) r5 — 从已准备好的 r5 rootfs 重打包 ISO
#
#  前提：~/dawnos/rebuild-r5/rootfs 已安装 7.4.0-dawnos 内核、软件包、r4
#  的 dawnos-branding 持久品牌包；~/dawnos/rebuild-r2/iso-root 是 r2 的 ISO 暂存树。
#  不使用 sudo：在 fresh fakeroot 会话里恢复原始非 root 属主并压 squashfs。
#
#  用法： bash rebuild/repack-r5.sh
# =============================================================================
set -euo pipefail

BASE="${DAWNOS_BASE:-$HOME/dawnos}"
W="$BASE/rebuild-r5"
R="$W/rootfs"
ORIG_ISO_TREE="$BASE/rebuild-r2/iso-root"
TREE="$W/iso-root"
OUTDIR="$W/out"
NEW_SQ="$W/filesystem.squashfs"
FINAL="$OUTDIR/dawnos-1.0.0beta-r5-amd64.iso"
KVER="7.4.0-dawnos"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SELF_DIR/.." && pwd)"
PATCHDIR="$REPO_ROOT/rootfs-patch"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

[[ -f "$R/boot/vmlinuz-$KVER" && -f "$R/boot/initrd.img-$KVER" ]] || {
    echo "r5 rootfs 缺少 $KVER 内核或 initrd" >&2; exit 1; }
[[ -f "$R/usr/local/sbin/dawnos-install" && -f "$R/usr/local/bin/dawnos-installer-gui" ]] || {
    echo "r5 rootfs 缺少安装器" >&2; exit 1; }
[[ -f "$ORIG_ISO_TREE/boot/grub/grub.cfg" ]] || {
    echo "找不到 r2 ISO 暂存树：$ORIG_ISO_TREE" >&2; exit 1; }

rm -rf "$TREE" "$OUTDIR" "$NEW_SQ"
mkdir -p "$OUTDIR"

EXCL="$W/squashfs-exclude.txt"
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

say "在 fresh fakeroot 中恢复非 root 属主并压缩 filesystem.squashfs（zstd 15）"
fakeroot -- bash -c '
    set -e
    python3 "$1/restore-r3-owners.py" "$2" "$3"
    exec mksquashfs "$2" "$4" -comp zstd -Xcompression-level 15 -noappend -wildcards -ef "$5"
' _ "$W" "$R" "$W/original-nonroot-owners.tsv" "$NEW_SQ" "$EXCL"
stat -c%s "$NEW_SQ" > "$W/filesystem.size"

say "组装 r5 ISO 暂存树（7.4 内核 + 持久品牌 r5 rootfs）"
cp -a "$ORIG_ISO_TREE" "$TREE"
cp -f "$R/boot/vmlinuz-$KVER" "$TREE/casper/vmlinuz"
cp -f "$R/boot/initrd.img-$KVER" "$TREE/casper/initrd.img"
cp -f "$NEW_SQ" "$TREE/casper/filesystem.squashfs"
cp -f "$W/filesystem.size" "$TREE/casper/filesystem.size"
printf 'DawnOS 1.0.0beta (Prism) r5 - amd64\n' > "$TREE/.disk/info"

say "更新 GRUB 菜单标签为 r5（可选外观）"
sed -i -E 's/DawnOS 1\.0\.0beta \(Prism\)( r[0-9]+)? — Live/DawnOS 1.0.0beta (Prism) r5 — Live/g' "$TREE/boot/grub/grub.cfg"

say "重建 md5sum.txt"
# 直接写入最终文件名（find 会排除 md5sum.txt），不要用同目录临时文件：
# casper-md5check 会把临时文件本身也算成一条，重命名后必然 checksum mismatch。
( cd "$TREE" && find . -type f ! -name md5sum.txt -print0 \
    | sort -z | xargs -0 md5sum > md5sum.txt )

say "生成 hybrid ISO（BIOS + UEFI）"
grub-mkrescue -o "$FINAL" "$TREE" -- -volid DAWNOS
( cd "$OUTDIR" && sha256sum "$(basename "$FINAL")" > "$(basename "$FINAL").sha256" )

say "完成"
ls -lh "$FINAL" "$FINAL.sha256"
