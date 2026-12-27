#!/usr/bin/env bash
# =============================================================================
#  DawnOS — S0 内核可复现构建
#  统一版本号、把改动收进补丁队列、产物归位，让"同样输入必得同样输出"。
#
#  用法：
#      ./build-kernel.sh              # 版本号取默认 REV
#      REV=8 ./build-kernel.sh        # 出 7.2.12-dawnos-beta-8
# =============================================================================
set -euo pipefail

SRC="${SRC:-$HOME/linux-7.2.12}"
OUT="${OUT:-$HOME/dawnos/pkgs}"
REV="${REV:-7}"                 # 用户习惯：LOCALVERSION 固定 -dawnos-beta-7
JOBS="${JOBS:-$(nproc)}"
LOCALV="-dawnos-beta-${REV}"
DEBVER="${DEBVER:-1}"           # 与已装的 7.2.12-1 保持一致；重编同名同版本
BASECFG="${BASECFG:-$HOME/dawnos/configs/linux-7.2.12-dawnos-beta-${REV}.config}"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

cd "$SRC" || die "源码树不存在：$SRC"
[[ -f Makefile ]] || die "$SRC 不像内核源码树"
[[ -d .git ]] || die "先建立基线：git init && git add -A && git commit -m baseline"

BASEVER=$(make -s kernelversion)
say "源码 $BASEVER @ $SRC"
say "目标版本 ${BASEVER}${LOCALV}"

# ---- 从基线配置恢复（新 clone 的树没有 .config）
if [[ ! -f .config && -f "$BASECFG" ]]; then
    say "使用基线配置：$BASECFG"
    cp "$BASECFG" .config
fi

# ---- 构建依赖（缺了会以奇怪的方式失败，先装齐）
# 注意：dpkg-deb 属于 dpkg 包，不能拿 `dpkg -s dpkg-deb` 判断；
# dh-python 内核打包其实不需要，别把它列为必需项。
MISSING=""
for c in fakeroot debhelper rsync bc flex bison libelf-dev libssl-dev; do
    dpkg -s "$c" >/dev/null 2>&1 || MISSING="$MISSING $c"
done
command -v dpkg-deb >/dev/null 2>&1 || MISSING="$MISSING dpkg-dev"
if [[ -n "$MISSING" ]]; then
    say "补装构建依赖：$MISSING"
    sudo apt-get update -qq && sudo apt-get install -y $MISSING
fi
command -v quilt >/dev/null 2>&1 \
    || echo "  ! 未安装 quilt，patches/series 会被跳过（sudo apt install quilt）"

# ---- 版本号写进配置（而不是靠命令行覆盖，保证 .config 与产物一致）
scripts/config --set-str LOCALVERSION "$LOCALV"
make -s olddefconfig
grep -q "CONFIG_LOCALVERSION=\"$LOCALV\"" .config \
    || die "LOCALVERSION 没写进去，检查 scripts/config 是否可用"

# ---- 有补丁先打（quilt 的 series）
if [[ -f patches/series ]] && command -v quilt >/dev/null 2>&1; then
    say "应用补丁队列"
    QUILT_PATCHES=patches quilt push -a || die "补丁应用失败（quilt pop -a 可回退）"
fi

# ---- 编译并打包
say "编译（-j$JOBS），这一步很慢"
make -j"$JOBS" bindeb-pkg KDEB_PKGVERSION="$DEBVER"

# ---- 产物归位
mkdir -p "$OUT"
shopt -s nullglob
for f in ../linux-*.deb ../linux-*.changes ../linux-*.buildinfo; do
    [[ -e "$f" ]] && mv -f "$f" "$OUT/"
done
shopt -u nullglob

say "完成，产物在 $OUT"
ls -lh "$OUT"/*"${BASEVER}${LOCALV}"* 2>/dev/null | awk '{print "  " $5 "\t" $9}' || true

cat <<EOF

  验证：
      dpkg -c $OUT/linux-image-*${LOCALV}*_amd64.deb | head
      sudo dpkg -i $OUT/linux-image-*${LOCALV}*_amd64.deb
      sudo update-grub && uname -r   # 重启后应显示 ${BASEVER}${LOCALV}

  回滚：
      sudo dpkg -i <上一版 linux-image .deb> && sudo update-grub
      或者在 GRUB 菜单里直接选旧内核
      git checkout -- .config   # 只回配置文件
EOF
