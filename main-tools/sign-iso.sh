#!/usr/bin/env bash
# =============================================================================
#  DawnOS ISO 发布签名（GPG detached signature）
#
#  签名对象是 ISO 的 SHA256 清单，不是把签名塞进 ISO 里——
#  这是发行版的标准做法：签名文件与 ISO 放在一起，别人用你的公钥验证。
#
#  用法：
#      /bin/bash main-tools/sign-iso.sh [ISO]
#      DAWN_GPG_KEY=<keyid> /bin/bash sign-iso.sh
#
#  第一次运行会问你要不要创建一把 DawnOS 发布密钥（GPG）。
#  普通用户运行即可，不要 sudo（否则会用 root 的 keyring）。
# =============================================================================
set -euo pipefail

ISO="${1:-$HOME/dawnos/out/dawnos-1.0.0beta-amd64.iso}"
OUT="$(dirname "$ISO")"
NAME="$(basename "$ISO")"
SIGDIR="${SIGDIR:-$HOME/dawnos/signatures}"
KEY="${DAWN_GPG_KEY:-}"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -ne 0 ]] || die "请不要用 sudo：GPG 要签到你自己的 keyring"
[[ -f "$ISO" ]] || die "找不到 ISO：$ISO"
command -v gpg >/dev/null 2>&1 || die "缺少 gpg"

# ---------------------------------------------------------------- 选密钥
if [[ -z "$KEY" ]]; then
    KEY="$(gpg --list-secret-keys --with-colons 2>/dev/null \
          | awk -F: '/^sec/{print $5; exit}')"
fi

if [[ -z "$KEY" ]]; then
    say "没有可用的 GPG 私钥，创建一把 DawnOS 发布密钥"
    read -r -p "姓名/标识 [DawnOS Release Signing]: " UID_NAME
    read -r -p "邮箱 [dawnos@localhost]: " UID_MAIL
    UID_NAME="${UID_NAME:-DawnOS Release Signing}"
    UID_MAIL="${UID_MAIL:-dawnos@localhost}"
    read -r -s -p "口令（留空表示不设口令）: " PASS
    echo
    gpg --batch --pinentry-mode loopback --passphrase "$PASS" \
        --quick-generate-key "$UID_NAME <$UID_MAIL>" rsa4096 sign 0
    KEY="$(gpg --list-secret-keys --with-colons \
          | awk -F: '/^sec/{print $5; exit}')"
    [[ -n "$KEY" ]] || die "密钥创建失败"
fi

say "使用密钥 $KEY"
gpg --list-keys "$KEY" | sed 's/^/  /'

# ---------------------------------------------------------------- 生成并签名
mkdir -p "$SIGDIR"

say "生成 SHA256 清单"
( cd "$OUT" && sha256sum "$NAME" ) > "$SIGDIR/$NAME.sha256"
cat "$SIGDIR/$NAME.sha256"

say "签名清单"
gpg --yes --local-user "$KEY" --armor --detach-sign \
    --output "$SIGDIR/$NAME.sha256.asc" "$SIGDIR/$NAME.sha256"

say "导出公钥"
gpg --armor --export "$KEY" > "$SIGDIR/dawnos-signing-key.asc"

# ---------------------------------------------------------------- 验证说明
cat > "$SIGDIR/VERIFY-SIGNATURE.txt" <<EOF
DawnOS ${NAME} 发布签名

公钥：dawnos-signing-key.asc
清单：${NAME}.sha256
签名：${NAME}.sha256.asc

验证步骤：

    gpg --import dawnos-signing-key.asc
    gpg --verify ${NAME}.sha256.asc ${NAME}.sha256
    cd $(dirname "$ISO") && sha256sum -c ${SIGDIR}/${NAME}.sha256

三行都通过，说明 ISO 未被修改，且确实由这把密钥签名。
EOF

say "完成"
ls -lh "$ISO" "$SIGDIR/$NAME.sha256" "$SIGDIR/$NAME.sha256.asc" \
       "$SIGDIR/dawnos-signing-key.asc" "$SIGDIR/VERIFY-SIGNATURE.txt"
