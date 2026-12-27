#!/usr/bin/env bash
# =============================================================================
#  DawnShell 环境准备
#
#  两条路径自动选择：
#    A. 快路（30 秒）—— Python 3.8~3.12 时，PyPI 有 manylinux wheel，
#       wlroots 0.17 已内嵌在 wheel 里，不碰系统库，不用编译。
#    B. 慢路（5~15 分钟）—— Python 3.13+ 没有 wheel，必须自己编 wlroots 0.17，
#       装到 ~/.local/wlroots-0.17，用 PKG_CONFIG_PATH 隔离，仍然不碰系统库。
#
#  为什么钉 0.17：pywlroots 的「主.次」版本号 == 它兼容的 wlroots 版本号。
#
#  用法：
#      ./setup-wlroots.sh            # 安装
#      ./setup-wlroots.sh --verify   # 自检
#      PY=python3.12 ./setup-wlroots.sh   # 指定解释器
# =============================================================================
set -euo pipefail

WLR_VER="0.17.0"
PREFIX="${PREFIX:-$HOME/.local/wlroots-$WLR_VER}"
VENV="${VENV:-$HOME/dawnos/venv}"
SRC="${SRC:-$HOME/dawnos/src}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"

# 系统 python3 在 Ubuntu 26.04 上是 3.14，没有 pywlroots wheel；
# 只要机器上有 3.8~3.12，就优先用它走快路。
if [[ -z "${PY:-}" ]]; then
    for _cand in python3.12 python3.11 python3.10 python3.9 python3.8; do
        if command -v "$_cand" >/dev/null 2>&1; then PY="$_cand"; break; fi
    done
fi
PY="${PY:-python3}"

HAS_UV=0
command -v uv >/dev/null 2>&1 && HAS_UV=1

# 统一入口：有 uv 用 uv（不需要 venv 里的 pip / ensurepip），否则用 venv 的 pip
pipi() {
    if [[ $HAS_UV -eq 1 ]]; then
        uv pip install --python "$VENV/bin/python" --index-url "$PIP_INDEX" "$@"
    else
        "$VENV/bin/python" -m pip install --index-url "$PIP_INDEX" "$@"
    fi
}

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m  ✓ %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m  ! %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m  ✗ %s\033[0m\n' "$*" >&2; exit 1; }

export_libs() {
    [[ -n "${PREFIX:-}" ]] || return 0
    export PKG_CONFIG_PATH="$PREFIX/lib/x86_64-linux-gnu/pkgconfig:$PREFIX/lib/pkgconfig:$PREFIX/share/pkgconfig:${PKG_CONFIG_PATH:-}"
    export LD_LIBRARY_PATH="$PREFIX/lib/x86_64-linux-gnu:$PREFIX/lib:${LD_LIBRARY_PATH:-}"
}

# ------------------------------------------------------------------ 自检
if [[ "${1:-}" == "--verify" ]]; then
    [[ -d "$VENV" ]] || die "venv 不存在：$VENV（先跑 ./setup-wlroots.sh）"
    # shellcheck disable=SC1091
    . "$VENV/bin/activate"
    export_libs

    say "Python"
    python -VV

    say "wlroots"
    if pkg-config --exists wlroots 2>/dev/null; then
        ok "pkg-config wlroots $(pkg-config --modversion wlroots)"
    else
        warn "pkg-config 找不到系统 wlroots（走 wheel 快路时这是正常的）"
    fi

    say "绑定自检"
    python - <<'PY'
import wlroots
from wlroots import lib
print("  ✓ wlroots 绑定加载成功")
from wlroots.wlr_types import Scene, XdgShell, Seat, Cursor, OutputLayout
print("  ✓ 核心类型：Scene / XdgShell / Seat / Cursor / OutputLayout")
print("  · Scene.layer_surface_v1_create:",
      "有" if hasattr(Scene, "layer_surface_v1_create") else "无（island 用 app_id 约定，不影响）")
from wlroots.helper import build_compositor
print("  ✓ build_compositor 可用")
PY

    say "EGL / 显卡"
    if command -v eglinfo >/dev/null; then
        eglinfo 2>/dev/null | head -n 12 || warn "eglinfo 执行失败"
    else
        warn "没装 eglinfo，建议：sudo apt install mesa-utils-extra"
    fi

    cat <<EOF

  下一步：
      source $HOME/dawnos/env.sh
      WLR_BACKENDS=wayland python $HOME/dawnos/shell/dawn-shell.py
EOF
    exit 0
fi

# ------------------------------------------------------------------ 前置
say "解释器"
$PY -VV || die "找不到 $PY"
PYVER=$($PY -c 'import sys; print("%d.%d" % sys.version_info[:2])')
ok "Python $PYVER"

WHEEL_OK=0
case "$PYVER" in
    3.8|3.9|3.10|3.11|3.12) WHEEL_OK=1 ;;
    *) warn "Python $PYVER 没有 manylinux wheel，将走源码编译路径" ;;
esac

# ------------------------------------------------------------------ venv
say "创建 venv：$VENV"
mkdir -p "$(dirname "$VENV")"
if [[ ! -x "$VENV/bin/activate" ]]; then
    # python -m venv 失败时会在目标目录留下半成品，先挪走，别让 uv 撞上
    if [[ -d "$VENV" ]]; then
        mv "$VENV" "$VENV.incomplete.$(date +%s)"
    fi
    if ! $PY -m venv "$VENV" 2>/dev/null; then
        [[ $HAS_UV -eq 1 ]] || die "python -m venv 失败（缺 python3-venv/ensurepip），且没有 uv"
        warn "系统缺 python3-venv，改用 uv 创建"
        if [[ -d "$VENV" ]]; then
            mv "$VENV" "$VENV.incomplete.$(date +%s)"
        fi
        uv venv --python "$PY" "$VENV"
    fi
fi
# shellcheck disable=SC1091
. "$VENV/bin/activate"
if [[ $HAS_UV -eq 0 ]]; then
    python -m pip install -q --upgrade pip
fi
ok "venv 就绪：$(python -V 2>&1)"

# ------------------------------------------------------------------ xkbcommon
# PyPI 上的 xkbcommon 从来不提供 wheel，只能本地编译。它需要 Python 头文件；
# Ubuntu 26.04 的系统 python3.12 没装 python3.12-dev（而且 apt 里也没有这个包），
# 所以缺头文件时从清华镜像下载匹配版本的 libpython*-dev，解压到 home 下使用。
ensure_xkbcommon() {
    "$VENV/bin/python" -c "import xkbcommon" 2>/dev/null && { ok "xkbcommon 已可用"; return 0; }

    say "编译 xkbcommon Python 绑定（无 wheel）"
    local pyver ver url dst
    pyver=$($PY -c 'import sys;print("%d.%d" % sys.version_info[:2])')

    if ! $PY -c 'import sysconfig, os, sys; sys.exit(0 if os.path.exists(os.path.join(sysconfig.get_paths()["include"], "Python.h")) else 1)'; then
        say "缺 Python $pyver 头文件，从镜像提取 libpython${pyver}-dev"
        ver=$(dpkg-query -W -f='${Version}' "libpython${pyver}-stdlib" 2>/dev/null || true)
        [[ -n "$ver" ]] || die "查不到 libpython${pyver}-stdlib 版本，无法定位头文件包"
        dst="$HOME/dawnos/py${pyver}-dev"
        mkdir -p "$dst"
        url="https://mirrors.tuna.tsinghua.edu.cn/ubuntu/pool/main/p/python${pyver}/libpython${pyver}-dev_${ver}_amd64.deb"
        wget -q -O "$dst/headers.deb" "$url" || die "下载失败：$url"
        dpkg-deb -x "$dst/headers.deb" "$dst"
        export CFLAGS="-I$dst/usr/include -I$dst/usr/include/python${pyver} -I$dst/usr/include/x86_64-linux-gnu/python${pyver} ${CFLAGS:-}"
        export LDFLAGS="-L$dst/usr/lib/x86_64-linux-gnu ${LDFLAGS:-}"
    fi

    CFLAGS="${CFLAGS:-}" LDFLAGS="${LDFLAGS:-}" pipi --no-binary xkbcommon xkbcommon \
        || die "xkbcommon 编译失败"
}

# ------------------------------------------------------------------ 快路
if [[ $WHEEL_OK -eq 1 ]]; then
    say "快路：预编译 wheel（内嵌 wlroots $WLR_VER）"
    # 1) pywayland 必须钉 0.4.17：0.4.18+ 改了协议模块布局，
    #    pywlroots 0.17 的 `from pywayland...wl_pointer import` 会直接 ImportError。
    # 2) --no-deps 装 pywlroots，否则 pip 会先尝试编译 xkbcommon 而失败。
    if pipi --only-binary=:all: "pywayland==0.4.17" cffi \
       && pipi --only-binary=:all: --no-deps "pywlroots==$WLR_VER"; then
        ensure_xkbcommon
        if "$VENV/bin/python" -c "import wlroots; from wlroots.wlr_types import Scene" 2>/dev/null; then
            ok "wheel 安装成功，跳过 wlroots 编译"
            cat > "$HOME/dawnos/env.sh" <<EOF
# DawnShell 环境（wheel 快路）
export DAWN_VENV="$VENV"
source "\$DAWN_VENV/bin/activate"
EOF
            echo
            ok "完成。source $HOME/dawnos/env.sh 即可使用"
            exit 0
        fi
    fi
    warn "wheel 安装未成功，转源码路径"
fi

# ------------------------------------------------------------------ 依赖
say "安装构建依赖"
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
    build-essential meson ninja-build pkg-config git ca-certificates \
    libwayland-dev wayland-protocols libdrm-dev libgbm-dev libegl1-mesa-dev \
    libgles2-mesa-dev libxkbcommon-dev libinput-dev libpixman-1-dev \
    libseat-dev libudev-dev libxcb1-dev libxcb-render0-dev hwdata \
    python3-dev python3-venv

# ------------------------------------------------------------------ wlroots
CURRENT=""
if pkg-config --exists wlroots 2>/dev/null; then
    CURRENT=$(pkg-config --modversion wlroots)
    say "系统 wlroots：$CURRENT"
fi

if [[ "$CURRENT" == 0.17.* ]]; then
    ok "系统 wlroots 已是 0.17.x，直接复用"
    PREFIX=""
else
    say "编译 wlroots $WLR_VER → $PREFIX"
    mkdir -p "$SRC"
    if [[ ! -d "$SRC/wlroots-$WLR_VER" ]]; then
        git clone --depth 1 --branch "$WLR_VER" \
            https://gitlab.freedesktop.org/wlroots/wlroots.git "$SRC/wlroots-$WLR_VER" \
            || die "wlroots 克隆失败，检查网络"
    fi
    pushd "$SRC/wlroots-$WLR_VER" >/dev/null
    [[ -d build ]] || meson setup build --prefix="$PREFIX" -Dexamples=false -Dxwayland=auto
    ninja -C build -j"$(nproc)"
    ninja -C build install
    popd >/dev/null
    ok "wlroots 安装到 $PREFIX"
fi

# ------------------------------------------------------------------ 源码装
export_libs
say "从源码编译 pywlroots $WLR_VER（cffi 绑定，1~3 分钟）"
pipi --only-binary=:all: "pywayland==0.4.17" cffi || die "pywayland/cffi 安装失败"
pipi --no-binary pywlroots --no-deps "pywlroots==$WLR_VER" \
    || die "pywlroots 编译失败，见上方报错"
ensure_xkbcommon

# ------------------------------------------------------------------ 收尾
export_libs
python -c "import wlroots; from wlroots.wlr_types import Scene; print('  ✓ 绑定 OK')" \
    || die "装完了但导入失败"

cat > "$HOME/dawnos/env.sh" <<EOF
# DawnShell 环境（源码路径）
export DAWN_VENV="$VENV"
EOF

if [[ -n "$PREFIX" ]]; then
    cat >> "$HOME/dawnos/env.sh" <<EOF
export PKG_CONFIG_PATH="$PREFIX/lib/x86_64-linux-gnu/pkgconfig:$PREFIX/lib/pkgconfig:\$PKG_CONFIG_PATH"
export LD_LIBRARY_PATH="$PREFIX/lib/x86_64-linux-gnu:$PREFIX/lib:\$LD_LIBRARY_PATH"
EOF
else
    echo "# 复用系统 wlroots，无需额外路径" >> "$HOME/dawnos/env.sh"
fi

echo 'source "$DAWN_VENV/bin/activate"' >> "$HOME/dawnos/env.sh"

echo
ok "完成。以后每次开终端先跑： source $HOME/dawnos/env.sh"
ok "自检： ./setup-wlroots.sh --verify"
