#!/usr/bin/env bash
# =============================================================================
#  DawnOS r6 — 准备 r6 rootfs（从 r5 rootfs 克隆）
#
#  做四件事：
#    1. 安装 dawnos-branding 1.0.0beta+r6 并重建 7.4.0-dawnos initramfs；
#    2. 写入 GitHub Pages 的 APT 公钥与 sources.list；
#    3. 从这个已签名仓库安装 dawnos-taskmanager 和 dawnos-island；
#    4. 保留 r5 原 rootfs 不动，所有修改只发生在 ~/dawnos/rebuild-r6。
#
#  用法（普通用户，不需要 sudo；需要 unshare -r 用户命名空间）：
#      bash rebuild/prepare-r6.sh
#  然后执行： bash rebuild/repack-r6.sh
# =============================================================================
set -euo pipefail

BASE="${DAWNOS_BASE:-$HOME/dawnos}"
W="$BASE/rebuild-r6"
R="$W/rootfs"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SELF_DIR/.." && pwd)"
BRAND_VERSION="1.0.0beta+r6"
KVER="7.4.0-dawnos"
KEYRING="$REPO_ROOT/docs/apt/dawnos-archive-keyring.gpg"

die() { printf '\033[1;31m!! %s\033[0m\n' "$*" >&2; exit 1; }
say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
command -v dpkg-deb >/dev/null || die "缺少 dpkg-deb"
command -v unshare >/dev/null || die "缺少 unshare（util-linux）"
command -v fakeroot >/dev/null || die "缺少 fakeroot（打包阶段还需要）"
[[ -d "$BASE/rebuild-r5/rootfs" ]] || die "找不到 r5 rootfs：$BASE/rebuild-r5/rootfs"
[[ -f "$KEYRING" ]] || die "缺少 APT 公钥：$KEYRING"
unshare -Ur true 2>/dev/null || die "当前用户不允许 user namespace（unshare -r 失败）"

if [[ ! -d "$R" ]]; then
    if [[ -e "$W" ]]; then
        die "$W 已存在但没有 rootfs；请检查或换 DAWNOS_BASE"
    fi
    mkdir -p "$W"
    say "复制 r5 rootfs 到 r6（保留 r5 原样）"
    cp -a --reflink=auto "$BASE/rebuild-r5/rootfs" "$R"
    cp -a "$BASE/rebuild-r5/original-nonroot-owners.tsv" "$W/original-nonroot-owners.tsv"
fi
[[ -f "$W/original-nonroot-owners.tsv" ]] || die "r6 缺少 original-nonroot-owners.tsv"

say "构建 dawnos-branding $BRAND_VERSION"
rm -rf "$W/pkg"
mkdir -p "$W/pkg"
cp -a "$REPO_ROOT/packages/dawnos-branding" "$W/pkg/dawnos-branding"
P="$W/pkg/dawnos-branding"
find "$P" -type d -exec chmod 0755 {} +
find "$P" -type f -exec chmod 0644 {} +
chmod 0755 "$P/DEBIAN/postinst" "$P/DEBIAN/postrm" \
    "$P/usr/lib/dawnos/ensure-branding" \
    "$P/usr/share/initramfs-tools/hooks/dawnos-ventoy-branding"
DEB="$W/dawnos-branding_${BRAND_VERSION}_all.deb"
dpkg-deb --root-owner-group --build "$P" "$DEB" >/dev/null
sha256sum "$DEB"

say "写入 GitHub Pages APT 源与公钥"
install -d -m 0755 "$R/etc/apt/keyrings" "$R/etc/apt/sources.list.d" \
    "$R/run/systemd/resolve"
install -m 0644 "$KEYRING" "$R/etc/apt/keyrings/dawnos-archive-keyring.gpg"
cat > "$R/etc/apt/sources.list.d/dawnos.list" <<'EOF'
# DawnOS 1.0.0beta (Prism) applications — GitHub Pages signed APT repository
deb [arch=amd64 signed-by=/etc/apt/keyrings/dawnos-archive-keyring.gpg] https://i0ls.github.io/dawnos/apt stable main
EOF
chmod 0644 "$R/etc/apt/sources.list.d/dawnos.list"
cp -f /etc/resolv.conf "$R/run/systemd/resolve/stub-resolv.conf"

cat > "$W/in-chroot-r6.sh" <<'EOF'
#!/bin/bash
# usage: in-chroot-r6.sh command...
W="${DAWNOS_BASE:-$HOME/dawnos}/rebuild-r6"
R="$W/rootfs"
exec unshare -r -m -p -f --mount-proc="$R/proc" bash -c '
R="$1"; shift
mount --bind /dev "$R/dev" 2>/dev/null || true
mount --bind /dev/pts "$R/dev/pts" 2>/dev/null || true
mount --bind /sys "$R/sys" 2>/dev/null || true
exec chroot "$R" /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root TERM=dumb LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive "$@"
' _ "$R" "$@"
EOF
chmod 0755 "$W/in-chroot-r6.sh"
install -m 0644 "$DEB" "$R/tmp/$(basename "$DEB")"

say "安装 r6 品牌包并重建 initramfs"
"$W/in-chroot-r6.sh" dpkg -i "/tmp/$(basename "$DEB")"
rm -f "$R/tmp/$(basename "$DEB")"
"$W/in-chroot-r6.sh" update-initramfs -u -k "$KVER"

say "从 GitHub Pages APT 仓库更新并安装 DawnOS 应用"
"$W/in-chroot-r6.sh" apt-get -o APT::Sandbox::User=root update
"$W/in-chroot-r6.sh" apt-get -o APT::Sandbox::User=root -y --no-install-recommends \
    install dawnos-taskmanager dawnos-island

say "检查安装结果"
dpkg-query --root="$R" -W 'dawnos-branding' 'dawnos-taskmanager' 'dawnos-island'
grep -E '^(PRETTY_NAME|ID_LIKE|HOME_URL|SUPPORT_URL|BUG_REPORT_URL)=' \
    "$R/usr/lib/os-release"
cat "$R/etc/apt/sources.list.d/dawnos.list"

cat <<'EOF'

  r6 rootfs 已准备好。下一步：
      bash rebuild/repack-r6.sh

  隔离验证：
      ./rebuild-r6/in-chroot-r6.sh apt-cache policy dawnos-taskmanager dawnos-island
EOF
