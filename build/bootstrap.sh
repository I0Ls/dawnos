#!/usr/bin/env bash
# =============================================================================
#  DawnOS — S1 bootstrap
#
#  在 Ubuntu 里构建一个能启动的最小 rootfs，内核用你自己编的 7.2.12。
#  不重启、不动分区、不碰 GRUB；先用 systemd-nspawn 验证。
#
#  用法（任选其一）：
#      ./bootstrap.sh                         # 普通用户，脚本内部按需 sudo
#      sudo ./bootstrap.sh                    # 已经 root
#      pkexec /bin/bash ./bootstrap.sh        # 图形授权（没有终端也能跑）
#
#  产物：~/dawnos/rootfs/
#  已有 rootfs 不会被删除，会改名为 rootfs.old.<时间戳>。
# =============================================================================
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

REL="${REL:-resolute}"
MIRROR="${MIRROR:-http://mirrors.tuna.tsinghua.edu.cn/ubuntu/}"

# 真实用户：sudo 用 SUDO_USER，pkexec 用 PKEXEC_UID；直接 root 才落到 root
if [[ -n "${SUDO_USER:-}" ]]; then
    REAL_USER="$SUDO_USER"
elif [[ -n "${PKEXEC_UID:-}" ]]; then
    REAL_USER="$(getent passwd "$PKEXEC_UID" | cut -d: -f1)"
else
    REAL_USER="$(id -un)"
fi
USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"

BASE="${BASE:-$USER_HOME/dawnos}"
ROOT="$BASE/rootfs"
KDEB_DIR="${KDEB_DIR:-$BASE/pkgs}"
DAWN_HOSTNAME="${DAWN_HOSTNAME:-dawnos}"
DAWN_USER="${DAWN_USER:-dawn}"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

if [[ $EUID -eq 0 ]]; then
    as_root() { "$@"; }
else
    as_root() { sudo "$@"; }
fi

# ---------------------------------------------------------------- 前置检查
[[ -n "$USER_HOME" ]] || die "找不到用户 $REAL_USER 的主目录"
say "真实用户：$REAL_USER（$USER_HOME）"
say "构建目录：$BASE"

KERNEL_DEB=$(ls -1 "$KDEB_DIR"/linux-image-*-dawnos-*_amd64.deb 2>/dev/null \
             | grep -v -- '-dbg' | sort -V | tail -n1 || true)
[[ -n "$KERNEL_DEB" ]] || die "在 $KDEB_DIR 找不到 linux-image-*-dawnos-*_amd64.deb"
say "内核包：$(basename "$KERNEL_DEB")"

MISSING=()
command -v debootstrap   >/dev/null 2>&1 || MISSING+=(debootstrap)
command -v systemd-nspawn >/dev/null 2>&1 || MISSING+=(systemd-container)
if ((${#MISSING[@]})); then
    say "安装主机构建工具：${MISSING[*]}"
    as_root apt-get update -qq
    as_root apt-get install -y --no-install-recommends "${MISSING[@]}"
fi

# ---------------------------------------------------------------- 清理旧根
if [[ -e "$ROOT" ]]; then
    OLD="$ROOT.old.$(date +%Y%m%d-%H%M%S)"
    warn "已有 rootfs，移到 $OLD（不删除）"
    as_root mv "$ROOT" "$OLD"
fi
as_root mkdir -p "$ROOT"

cleanup() {
    for m in dev/pts dev proc sys; do
        if mountpoint -q "$ROOT/$m" 2>/dev/null; then
            as_root umount -l "$ROOT/$m" 2>/dev/null || true
        fi
    done
}
trap cleanup EXIT

# ---------------------------------------------------------------- debootstrap
say "debootstrap → $ROOT（$REL，minbase）"
as_root debootstrap --arch=amd64 --variant=minbase \
    --include=systemd,systemd-sysv,udev,kmod,dbus,sudo,apt-utils,\
ca-certificates,iproute2,iputils-ping,less,nano,initramfs-tools,linux-base,locales \
    "$REL" "$ROOT" "$MIRROR"

# ---------------------------------------------------------------- chroot 环境
say "挂载 /dev /proc /sys"
as_root mount --bind /dev "$ROOT/dev"
as_root mount --bind /dev/pts "$ROOT/dev/pts"
as_root mount -t proc  proc  "$ROOT/proc"
as_root mount -t sysfs sysfs "$ROOT/sys"

# 清华源 + main/universe；S1 的 apt 要用
as_root tee "$ROOT/etc/apt/sources.list" >/dev/null <<EOF
deb $MIRROR $REL main restricted universe multiverse
deb $MIRROR $REL-updates main restricted universe multiverse
deb $MIRROR $REL-security main restricted universe multiverse
EOF

# chroot 里不要用 127.0.0.53（systemd-resolved 还没跑）
printf 'nameserver 223.5.5.5\nnameserver 119.29.29.29\n' \
    | as_root tee "$ROOT/etc/resolv.conf" >/dev/null

in_root() {
    as_root chroot "$ROOT" /usr/bin/env -i \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/root TERM=dumb LANG=C.UTF-8 \
        DEBIAN_FRONTEND=noninteractive "$@"
}

say "rootfs 内 apt-get update"
in_root apt-get update -qq

say "安装网络/固件相关包"
in_root apt-get install -y --no-install-recommends \
    systemd-resolved wpasupplicant iw wireless-regdb pciutils usbutils

# ---------------------------------------------------------------- 内核
say "安装你自己的内核"
as_root cp "$KERNEL_DEB" "$ROOT/tmp/"
if ! in_root dpkg -i "/tmp/$(basename "$KERNEL_DEB")"; then
    warn "内核 dpkg 报依赖问题，尝试 apt-get -f install"
    in_root apt-get -f install -y --no-install-recommends
fi
as_root rm -f "$ROOT/tmp/"*.deb

KVER=$(ls -1 "$ROOT/lib/modules" 2>/dev/null | grep dawnos | tail -n1 || true)
[[ -n "$KVER" ]] || die "内核模块目录没生成，检查 deb 是否完整"
say "内核模块：/lib/modules/$KVER"
[[ -f "$ROOT/lib/modules/$KVER/kernel/drivers/net/wireless/realtek/rtw88/rtw88_8812au.ko" ]] \
    || warn "没找到 rtw88_8812au.ko，WiFi 可能不可用"

# ---------------------------------------------------------------- 固件/重试
say "复制 rtw88 固件与 USB 重枚举服务"
as_root mkdir -p "$ROOT/lib/firmware/rtw88"
as_root cp -a /lib/firmware/rtw88/. "$ROOT/lib/firmware/rtw88/"
for f in regulatory.db regulatory.db.p7s; do
    [[ -f "/lib/firmware/$f" ]] && as_root cp -a "/lib/firmware/$f" "$ROOT/lib/firmware/"
done
for f in /usr/local/sbin/rtl8812au-retry.sh \
         /etc/systemd/system/rtl8812au-retry.service \
         /etc/systemd/system/rtl8812au-retry.timer; do
    if [[ -f "$f" ]]; then
        as_root install -m "$([[ "$f" == *.sh ]] && echo 755 || echo 644)" \
            "$f" "$ROOT$f"
    else
        warn "缺 $f，跳过这项重试服务"
    fi
done
if [[ -f "$ROOT/etc/systemd/system/rtl8812au-retry.service" ]]; then
    as_root sed -i \
        's|^Documentation=.*|Documentation=file:/usr/local/sbin/rtl8812au-retry.sh|' \
        "$ROOT/etc/systemd/system/rtl8812au-retry.service"
fi

# ---------------------------------------------------------------- 品牌
say "写入 DawnOS 身份"
as_root tee "$ROOT/usr/lib/os-release" >/dev/null <<'EOF'
PRETTY_NAME="DawnOS 0.1 (First Light)"
NAME="DawnOS"
VERSION_ID="0.1"
VERSION="0.1 (First Light)"
VERSION_CODENAME=firstlight
ID=dawnos
ID_LIKE=ubuntu debian
HOME_URL="https://dawnos.invalid/"
EOF
as_root ln -sf ../usr/lib/os-release "$ROOT/etc/os-release"

echo "$DAWN_HOSTNAME" | as_root tee "$ROOT/etc/hostname" >/dev/null
printf '127.0.0.1\tlocalhost\n127.0.1.1\t%s\n' "$DAWN_HOSTNAME" \
    | as_root tee "$ROOT/etc/hosts" >/dev/null

# ---------------------------------------------------------------- 用户/本地化
if ! in_root id "$DAWN_USER" >/dev/null 2>&1; then
    say "创建用户 $DAWN_USER"
    in_root useradd -m -s /bin/bash -G sudo "$DAWN_USER"
fi
if [[ -t 0 ]]; then
    say "为 $DAWN_USER 设置密码"
    in_root passwd "$DAWN_USER"
else
    warn "非交互环境，跳过密码设置；进 rootfs 后执行：passwd $DAWN_USER"
fi

say "本地化与时区"
in_root locale-gen en_US.UTF-8 zh_CN.UTF-8 >/dev/null 2>&1 || true
printf 'LANG=C.UTF-8\n' | as_root tee "$ROOT/etc/default/locale" >/dev/null
as_root ln -sf /usr/share/zoneinfo/Asia/Shanghai "$ROOT/etc/localtime"

# ---------------------------------------------------------------- 网络
say "配置 systemd-networkd + WiFi 助手"
as_root mkdir -p "$ROOT/etc/systemd/network"
as_root tee "$ROOT/etc/systemd/network/20-dawnos.network" >/dev/null <<'EOF'
[Match]
Name=en* wl*

[Network]
DHCP=yes
EOF

as_root tee "$ROOT/usr/local/sbin/dawnos-wifi" >/dev/null <<'EOF'
#!/bin/sh
# 用法: dawnos-wifi <SSID> <密码>
set -eu
if [ "$#" -ne 2 ]; then
    echo "用法: dawnos-wifi <SSID> <密码>" >&2
    exit 2
fi
iface=$(ls /sys/class/net | grep '^wl' | head -n1 || true)
if [ -z "$iface" ]; then
    echo "没有找到无线接口 wl*（先确认 rtw88_8812au 已绑定）" >&2
    exit 1
fi
mkdir -p /etc/wpa_supplicant
umask 077
wpa_passphrase "$1" "$2" > "/etc/wpa_supplicant/wpa_supplicant-$iface.conf"
systemctl enable --now "wpa_supplicant@$iface"
echo "已配置 $iface；等几秒后看：ip addr show $iface"
EOF
as_root chmod 755 "$ROOT/usr/local/sbin/dawnos-wifi"

in_root systemctl enable systemd-networkd systemd-resolved >/dev/null 2>&1 || true
if [[ -f "$ROOT/etc/systemd/system/rtl8812au-retry.timer" ]]; then
    in_root systemctl enable rtl8812au-retry.timer >/dev/null 2>&1 || true
fi

# ---------------------------------------------------------------- 收尾
in_root systemd-machine-id-setup >/dev/null 2>&1 || true
sync

# 先卸掉 /proc /sys，否则 du 会撞上正在消失的 fd，返回 1 把脚本带崩
cleanup
trap - EXIT

say "完成"
as_root du -sh "$ROOT" 2>/dev/null | awk '{print "  rootfs 大小：" $1}'
cat <<EOF

  下一步（不重启、不动分区）：

      sudo systemd-nspawn -D $ROOT /bin/bash      # 只看 rootfs，跑个 shell
      sudo systemd-nspawn -D $ROOT --boot         # 完整启动到 getty
      sudo systemd-nspawn -D $ROOT --boot --network-veth   # 带独立网卡启动

  进了 rootfs 之后：

      passwd $DAWN_USER
      uname -r                                    # 应为 $KVER
      cat /etc/os-release                         # 应为 DawnOS 0.1
      dawnos-wifi "你的SSID" "你的密码"           # 配 WiFi（接口出现后）

  内核模块检查（在主机上就能看，不需要 root）：
      ls $ROOT/lib/modules/$KVER/kernel/drivers/net/wireless/realtek/rtw88/
      ls $ROOT/lib/firmware/rtw88/

EOF
