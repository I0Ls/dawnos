#!/usr/bin/env bash
# =============================================================================
#  临时调试 ISO：在 GRUB 里加一个 systemd.debug-shell=1 的启动项
#
#  启动后按 Ctrl+Alt+F9 可进入 tty9 的免密 root shell，用来查 SDDM/Plasma。
#  只改暂存目录的 grub.cfg，不重压 squashfs。
#
#  用法：
#      sudo /bin/bash main-tools/debug-live.sh
#
#  恢复：把 ~/dawnos/out/dawnos-iso/boot/grub/grub.cfg.bak 覆盖回去，
#        再跑一次 fix-iso-initrd.sh 即可。
# =============================================================================
set -euo pipefail

ISO="${ISO:-$HOME/dawnos/out/dawnos-1.0.0beta-amd64.iso}"
ISO_ROOT="${ISO_ROOT:-$(dirname "$ISO")/dawnos-iso}"
GRUB="$ISO_ROOT/boot/grub/grub.cfg"

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "请用 sudo 运行"
[[ -f "$GRUB" ]] || die "找不到 $GRUB"
[[ -f "$ISO_ROOT/casper/filesystem.squashfs" ]] || die "暂存目录不完整"

say "备份 grub.cfg"
cp -f "$GRUB" "$GRUB.bak"

say "插入 debug shell 启动项"
/usr/bin/python3 - "$GRUB" <<'PY'
import sys
p = sys.argv[1]
text = open(p, encoding="utf-8").read()
if "debug shell" not in text:
    entry = '''menuentry "DawnOS debug shell (tty9)" {
    linux /casper/vmlinuz boot=casper quiet splash console=ttyS0,115200 systemd.debug-shell=1 ---
    initrd /casper/initrd.img
}

'''
    text = 'set default="0"\nset timeout=10\n\n' + entry + text
open(p, "w", encoding="utf-8").write(text)
print("grub.cfg updated")
PY

say "重新生成 ISO"
TMP="$ISO.debug"
rm -f "$TMP"
grub-mkrescue -o "$TMP" "$ISO_ROOT" -- -volid DAWNOS
mv -f "$TMP" "$ISO"

say "完成"
ls -lh "$ISO"
echo
echo "  启动后按 Ctrl+Alt+F9 进入 tty9 root shell。"
echo "  恢复普通 ISO："
echo "      cp $GRUB.bak $GRUB"
echo "      sudo /bin/bash main-tools/fix-iso-initrd.sh"
