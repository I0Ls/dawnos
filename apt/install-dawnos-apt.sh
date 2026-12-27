#!/bin/sh
# One-time bootstrap for an installed DawnOS (run as root).
# Usage: sudo sh install-dawnos-apt.sh [REPO_URL] [--install]
# Default REPO_URL is the public DawnOS APT repository on GitHub Pages.
set -eu

# Trust anchor for the public keyring. Keep this in sync if the repository
# signing key is ever rotated; DAWNOS_APT_KEY_SHA256 can override it locally.
KEYRING_SHA256="${DAWNOS_APT_KEY_SHA256:-786f9883ae7a14e23e2029d04ab7770433d0ef449e55465cdb9129ae948931fd}"

REPO_URL="${DAWNOS_APT_REPO_URL:-https://i0ls.github.io/dawnos/apt}"
DO_INSTALL=0
for arg in "$@"; do
    case "$arg" in
        --install) DO_INSTALL=1 ;;
        http://*|https://*) REPO_URL="$arg" ;;
        *)
            echo "用法: sudo sh $0 [REPO_URL] [--install]" >&2
            exit 2
            ;;
    esac
done
case "$REPO_URL" in
    */) REPO_URL=${REPO_URL%/} ;;
esac

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TMPKEY=
if [ -f "$SCRIPT_DIR/dawnos-archive-keyring.gpg" ]; then
    KEY_SRC="$SCRIPT_DIR/dawnos-archive-keyring.gpg"
elif [ -f "$SCRIPT_DIR/repo/dawnos-archive-keyring.gpg" ]; then
    KEY_SRC="$SCRIPT_DIR/repo/dawnos-archive-keyring.gpg"
else
    TMPKEY=$(mktemp)
    python3 - "$REPO_URL/dawnos-archive-keyring.gpg" "$TMPKEY" <<'PY'
import sys, urllib.request
urllib.request.urlretrieve(sys.argv[1], sys.argv[2])
PY
    KEY_SRC="$TMPKEY"
fi

# Never silently trust a key fetched over plain HTTP (or a corrupted copy).
# The key is a long-lived trust anchor, not a package; compare its full
# SHA-256 with the value baked into this bootstrap script.
if command -v sha256sum >/dev/null 2>&1; then
    KEY_ACTUAL=$(sha256sum "$KEY_SRC")
    KEY_ACTUAL=${KEY_ACTUAL%% *}
else
    KEY_ACTUAL=$(python3 - "$KEY_SRC" <<'PY'
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PY
)
fi
if [ "$KEY_ACTUAL" != "$KEYRING_SHA256" ]; then
    echo "错误：仓库公钥 SHA-256 不匹配，已拒绝安装。" >&2
    echo "期望 $KEYRING_SHA256" >&2
    echo "实际 $KEY_ACTUAL" >&2
    if [ -n "$TMPKEY" ]; then rm -f "$TMPKEY"; fi
    exit 1
fi

install -d -m 0755 /etc/apt/keyrings
install -m 0644 "$KEY_SRC" /etc/apt/keyrings/dawnos-archive-keyring.gpg
if [ -n "$TMPKEY" ]; then rm -f "$TMPKEY"; fi

cat > /etc/apt/sources.list.d/dawnos.list <<EOF
# DawnOS 1.0.0beta (Prism) applications — managed by DawnOS APT repository
deb [arch=amd64 signed-by=/etc/apt/keyrings/dawnos-archive-keyring.gpg] $REPO_URL stable main
EOF
chmod 0644 /etc/apt/sources.list.d/dawnos.list

echo ">>> apt-get update"
apt-get update
echo ">>> 仓库中可用："
apt-cache policy dawnos-island dawnos-taskmanager
if [ "$DO_INSTALL" = "1" ]; then
    apt-get install -y dawnos-island dawnos-taskmanager
    echo ">>> 已安装。破晓岛下次登录自动启动；也可立即运行："
    echo "    dawn-island --auto &"
    echo "    dawnos-taskmanager &"
else
    echo ">>> 仅配置了仓库。安装/更新命令："
    echo "    sudo apt install dawnos-island dawnos-taskmanager"
    echo "    sudo apt update && sudo apt upgrade"
fi
