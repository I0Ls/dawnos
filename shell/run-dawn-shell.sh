#!/usr/bin/env bash
# =============================================================================
#  DawnShell 启动器
#
#  做两件事：
#    1. source ~/dawnos/env.sh，进到 Python 3.12 venv
#    2. 预载系统的 Mesa 库
#
#  为什么第 2 步是必须的：
#    pywlroots 的 manylinux wheel 在 pywlroots.libs/ 里自带了一套 Mesa
#    （libEGL / libgbm / libGLESv2 / libdrm），它们编译时把 DRI 驱动目录写死
#    成 /usr/lib64/dri —— 那是 Fedora 的路径，Ubuntu 上根本不存在。
#    结果就是 EGL 能初始化，但 gbm_create_device() 失败，分配器创建不出来，
#    合成器直接退出。
#
#    LD_PRELOAD 系统同 SONAME 的库后，Mesa 用 /usr/lib/x86_64-linux-gnu/dri，
#    radeonsi 正常，GLES2 渲染可用。pixman 渲染不需要这些，但预载也无害。
#
#  用法：
#      WLR_BACKENDS=wayland ./run-dawn-shell.sh          # 嵌套（KDE 里开窗口）
#      WLR_BACKENDS=wayland WLR_RENDERER=pixman ./run-dawn-shell.sh   # 软件渲染兜底
#      ./run-dawn-shell.sh                               # 真机 TTY（M2）
# =============================================================================
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_SH="${DAWN_ENV_SH:-$HOME/dawnos/env.sh}"

if [[ ! -f "$ENV_SH" ]]; then
    echo "找不到 $ENV_SH，先跑 ./setup-wlroots.sh" >&2
    exit 1
fi
# shellcheck disable=SC1090
source "$ENV_SH"

MESA="/usr/lib/x86_64-linux-gnu"
if [[ -d "$MESA" && -f "$MESA/libEGL.so.1" ]]; then
    export LD_PRELOAD="$MESA/libEGL.so.1:$MESA/libgbm.so.1:$MESA/libGLESv2.so.2:$MESA/libdrm.so.2${LD_PRELOAD:+:$LD_PRELOAD}"
fi

exec python "$HERE/dawn-shell.py" "$@"
