#!/usr/bin/env bash
# =============================================================================
#  DawnOS 1.0.0beta (Prism) r6 — 从 r6 rootfs 重打包 ISO
#
#  前提：~/dawnos/rebuild-r6/rootfs 基于 r5 rootfs，已：
#    · 安装 dawnos-branding 1.0.0beta+r6 并重建 7.4.0-dawnos initramfs；
#    · 预置 GitHub Pages 的 APT keyring 与 sources.list；
#    · 从该仓库安装 dawnos-taskmanager 与 dawnos-island。
#  ~/dawnos/rebuild-r5/iso-root 是 r5 的 ISO 启动暂存树。
#  不使用 sudo：在 fresh fakeroot 会话里恢复原始非 root 属主并压 squashfs。
#
#  用法： bash rebuild/repack-r6.sh
# =============================================================================
set -euo pipefail

BASE="${DAWNOS_BASE:-$HOME/dawnos}"
W="$BASE/rebuild-r6"
R="$W/rootfs"
ORIG_ISO_TREE="$BASE/rebuild-r5/iso-root"
TREE="$W/iso-root"
OUTDIR="$W/out"
NEW_SQ="$W/filesystem.squashfs"
FINAL="$OUTDIR/dawnos-1.0.0beta-r6-amd64.iso"
KVER="7.4.0-dawnos"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SELF_DIR/.." && pwd)"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

[[ -f "$R/boot/vmlinuz-$KVER" && -f "$R/boot/initrd.img-$KVER" ]] || {
    echo "r6 rootfs 缺少 $KVER 内核或 initrd" >&2; exit 1; }
[[ -f "$R/usr/local/sbin/dawnos-install" && -f "$R/usr/local/bin/dawnos-installer-gui" ]] || {
    echo "r6 rootfs 缺少安装器" >&2; exit 1; }
[[ -f "$ORIG_ISO_TREE/boot/grub/grub.cfg" ]] || {
    echo "找不到 r5 ISO 暂存树：$ORIG_ISO_TREE" >&2; exit 1; }
[[ -f "$R/usr/bin/dawnos-taskmanager" && -f "$R/opt/dawnos/island/dawn_island.py" ]] || {
    echo "r6 rootfs 缺少 dawnos-taskmanager 或 dawnos-island" >&2; exit 1; }
[[ -f "$R/etc/apt/keyrings/dawnos-archive-keyring.gpg" ]] || {
    echo "r6 rootfs 缺少 DawnOS APT 公钥" >&2; exit 1; }
grep -q 'i0ls.github.io/dawnos/apt' "$R/etc/apt/sources.list.d/dawnos.list" || {
    echo "r6 rootfs 的 DawnOS APT 源不正确" >&2; exit 1; }
dpkg-query --root="$R" -W -f='${Status}' dawnos-taskmanager 2>/dev/null | grep -q 'install ok installed' || {
    echo "r6 rootfs 的 dawnos-taskmanager 未登记为已安装" >&2; exit 1; }
dpkg-query --root="$R" -W -f='${Status}' dawnos-island 2>/dev/null | grep -q 'install ok installed' || {
    echo "r6 rootfs 的 dawnos-island 未登记为已安装" >&2; exit 1; }

RESTORE="$W/restore-r3-owners.py"
if [[ ! -f "$RESTORE" ]]; then
    RESTORE="$REPO_ROOT/rebuild/restore-r3-owners.py"
fi
[[ -f "$RESTORE" ]] || { echo "找不到 restore-r3-owners.py" >&2; exit 1; }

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
    python3 "$1" "$2" "$3"
    exec mksquashfs "$2" "$4" -comp zstd -Xcompression-level 15 -noappend -wildcards -ef "$5"
' _ "$RESTORE" "$R" "$W/original-nonroot-owners.tsv" "$NEW_SQ" "$EXCL"
stat -c%s "$NEW_SQ" > "$W/filesystem.size"

say "组装 r6 ISO 暂存树（7.4 内核 + 品牌 r6 + APT 应用 rootfs）"
cp -a "$ORIG_ISO_TREE" "$TREE"
cp -f "$R/boot/vmlinuz-$KVER" "$TREE/casper/vmlinuz"
cp -f "$R/boot/initrd.img-$KVER" "$TREE/casper/initrd.img"
cp -f "$NEW_SQ" "$TREE/casper/filesystem.squashfs"
cp -f "$W/filesystem.size" "$TREE/casper/filesystem.size"
printf 'DawnOS 1.0.0beta (Prism) r6 - amd64\n' > "$TREE/.disk/info"

say "更新 GRUB 菜单标签为 r6"
sed -i -E 's/DawnOS 1\.0\.0beta \(Prism\)( r[0-9]+)? — Live/DawnOS 1.0.0beta (Prism) r6 — Live/g' "$TREE/boot/grub/grub.cfg"

say "重建 md5sum.txt"
# 直接写入最终文件名（find 会排除 md5sum.txt），不要用临时文件。
( cd "$TREE" && find . -type f ! -name md5sum.txt -print0 \
    | sort -z | xargs -0 md5sum > md5sum.txt )

say "生成 hybrid ISO（BIOS + UEFI）"
grub-mkrescue -o "$FINAL" "$TREE" -- -volid DAWNOS
( cd "$OUTDIR" && sha256sum "$(basename "$FINAL")" > "$(basename "$FINAL").sha256" )

say "完成"
ls -lh "$FINAL" "$FINAL.sha256"
