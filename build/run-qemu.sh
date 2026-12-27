#!/usr/bin/env bash
# 用 QEMU + OVMF 启动 DawnOS 镜像；默认开窗口，DISPLAY_MODE=none 则无头。
#   ./run-qemu.sh [镜像]
set -euo pipefail

IMG="${1:-$HOME/dawnos/out/dawnos-1.0.0beta-amd64.img}"
[[ -f "$IMG" ]] || { echo "镜像不存在：$IMG" >&2; exit 1; }

VARS="$(mktemp /tmp/dawnos-OVMF_VARS.XXXXXX.fd)"
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$VARS"
MON="/tmp/dawnos-qemu-mon.sock"
SERIAL="/tmp/dawnos-serial.log"
rm -f "$MON" "$SERIAL"
cleanup() { rm -f "$VARS"; }
trap cleanup EXIT

MODE="${DISPLAY_MODE:-gtk}"
if [[ "${GPU:-gl}" == "std" ]]; then
    GPU_ARGS=(-vga std -display "$MODE")
elif [[ "$MODE" == "vnc" ]]; then
    # VNC 后台显示：有 surface，monitor screendump 可用
    GPU_ARGS=(-vga std -display "vnc=:1")
elif [[ "$MODE" == "none" ]]; then
    GPU_ARGS=(-device virtio-vga-gl -display egl-headless)
else
    GPU_ARGS=(-device virtio-vga-gl -display "gtk,gl=on")
fi

exec qemu-system-x86_64 \
    -enable-kvm -cpu host -m 4096 -smp 2 \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,file="$VARS" \
    -drive file="$IMG",format=raw,if=virtio \
    "${GPU_ARGS[@]}" \
    -monitor "unix:$MON,server,nowait" \
    -serial "file:$SERIAL"
