#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DawnOS 1.0.0beta (Prism) 安装引擎。

两种入口：
    · 终端 TUI：      sudo dawnos-install
    · 图形安装器调用： sudo dawnos-install --config /tmp/dawnos-install.json

图形安装器是 `dawnos-installer-gui.py`；它只负责收集选项，真正动磁盘、
写 fstab、装 GRUB 的都在这里，方便单独测试和无人值守复现。

进度协议（给 GUI 解析）：
    DAWN_PROGRESS <0-100> <消息>

安全：
    · 默认拒绝安装到“当前运行系统所在的磁盘”
    · 交互 / 配置模式都要求输入 ERASE
    · 只接受整块磁盘，不接受分区
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

VERSION = "1.0.0beta"
CODENAME = "prism"
INSTALLER_BUILD = "20261226"
TITLE = f"DawnOS {VERSION} Installer"
TARGET = Path("/mnt/dawnos-target")
LOG = Path("/var/log/dawnos-install.log")
ESP_MB = 512
ESP_START = 1
MIN_SYSTEM_MIB = 6144          # 基础系统 + 文件系统开销的保守估计
USER_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")
HOST_RE = re.compile(
    r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\Z")
LOCALES = ("zh_CN.UTF-8", "en_US.UTF-8")

# casper-bottom 在 Live 根 overlay 里用 dpkg-divert 把这些原程序改名成 *.distrib，
# 再放一个 /bin/true 风格桩（update-initramfs 是 echo...exit 0）。rsync 会把
# 运行期改写一起复制进目标盘，必须在安装目标里撤销，否则以后内核更新不生成 initrd。
CASPER_LIVE_DIVERTS = (
    "/usr/sbin/update-initramfs",
    "/usr/lib/update-notifier/apt-check",
    "/usr/lib/ubuntu-release-upgrader/check-new-release",
    "/usr/lib/ubuntu-release-upgrader/check-new-release-gtk",
    "/usr/sbin/anacron",
)

# 可选组件：值是要 apt 安装的包；island 不需要下载
COMPONENT_PACKAGES = {
    "firewall": ["ufw"],
    "input": ["fcitx5", "fcitx5-chinese-addons", "fcitx5-frontend-qt6"],
    "office": ["libreoffice-writer", "libreoffice-calc", "libreoffice-impress"],
    "dev": ["build-essential", "git", "python3-venv", "python3-dev"],
    "printing": ["cups", "system-config-printer"],
}

ISLAND_DESKTOP = """[Desktop Entry]
Type=Application
Name=Dawn Island
Name[zh_CN]=破晓岛
Comment=Dynamic Island for DawnOS
Exec=/usr/local/bin/dawn-island --auto
Path=/opt/dawnos/island
Icon=dawn-island
Terminal=false
Categories=Utility;
StartupWMClass=dawn-island
"""


class InstallError(RuntimeError):
    pass


def validate_settings(opts):
    """在动任何磁盘之前检查所有用户输入。"""
    opts.hostname = str(getattr(opts, "hostname", "")).strip()
    opts.user = str(getattr(opts, "user", "")).strip()
    opts.timezone = str(getattr(opts, "timezone", "")).strip()
    if not USER_RE.fullmatch(opts.user):
        raise InstallError("用户名不合法：只能用小写字母、数字、下划线或短横线。")
    if len(opts.hostname) > 253 or not HOST_RE.fullmatch(opts.hostname):
        raise InstallError("主机名不合法：每段只能包含字母、数字和内部短横线。")
    password = opts.password or ""
    if not password:
        raise InstallError("密码不能为空")
    if any(ch in password for ch in ":\n\r"):
        raise InstallError("密码不能包含冒号或换行")
    tz = opts.timezone
    if (not tz or tz.startswith("/") or ".." in Path(tz).parts
            or not (Path("/usr/share/zoneinfo") / tz).is_file()):
        raise InstallError(f"时区无效：{tz or '（空）'}")
    if opts.locale not in LOCALES:
        raise InstallError(f"不支持的语言：{opts.locale}")
    try:
        opts.swap_mb = int(getattr(opts, "swap_mb", 0) or 0)
        opts.root_size_mb = int(getattr(opts, "root_size_mb", 0) or 0)
    except (TypeError, ValueError):
        raise InstallError("交换文件或根分区大小不是整数") from None
    if opts.swap_mb < 0 or opts.root_size_mb < 0:
        raise InstallError("交换文件或根分区大小不能为负数")
    comps = opts.components if isinstance(opts.components, list) else [
        c.strip() for c in str(opts.components or "").split(",") if c.strip()]
    unknown = [c for c in comps if c != "island" and c not in COMPONENT_PACKAGES]
    if unknown:
        raise InstallError("未知的系统组件：" + "、".join(unknown))
    opts.components = comps


def log(msg: str):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def progress(pct: int, msg: str):
    log(msg)
    print(f"DAWN_PROGRESS {int(pct)} {msg}", flush=True)


def run(cmd, *, check=True, input_text=None, capture=False):
    log("$ " + " ".join(str(c) for c in cmd))
    kw = {"input": input_text, "text": True}
    if capture:
        kw["stdout"] = subprocess.PIPE
        kw["stderr"] = subprocess.PIPE
    p = subprocess.run([str(c) for c in cmd], **kw)
    if check and p.returncode != 0:
        detail = ""
        if capture:
            detail = (p.stderr or p.stdout or "").strip()
        raise InstallError(
            f"命令失败（{p.returncode}）：{' '.join(map(str, cmd))}\n{detail}")
    return p


def run_rsync(source: Path, target: Path, excludes: list[str]):
    """运行 rsync 并把 progress2 的 0-100 实时映射成 20-65 的安装进度。"""
    cmd = (["rsync", "-aAX", "--numeric-ids", "--no-inc-recursive",
            "--info=progress2", "--outbuf=L"] + excludes
           + [str(source) + "/", str(target) + "/"])
    log("$ " + " ".join(cmd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, bufsize=0)
    tail = ""
    last = -1
    assert p.stdout is not None
    while True:
        chunk = p.stdout.read(4096)
        if not chunk:
            break
        text = tail + chunk.decode("utf-8", "replace")
        parts = re.split(r"[\r\n]+", text)
        tail = parts.pop()
        for part in parts:
            part = part.strip()
            if not part:
                continue
            m = re.search(r"(\d{1,3})%", part)
            if m and ("xfr#" in part or "to-chk" in part or "ir-chk" in part
                      or re.search(r"\d[\d,.]*[kKMGTP]?i?B/s", part)):
                pct = min(100, int(m.group(1)))
                mapped = 20 + int(pct * 45 / 100)
                if mapped != last:
                    last = mapped
                    progress(mapped, f"复制系统文件 {pct}%")
            else:
                log(part)
    if tail.strip():
        log(tail.strip())
    p.stdout.close()
    return p.wait()


# ---------------------------------------------------------------- whiptail TUI
def wt(args, input_text=None) -> tuple[int, str]:
    if not shutil.which("whiptail"):
        raise InstallError("缺少 whiptail，先安装：apt-get install whiptail")
    p = subprocess.run(
        ["whiptail", "--backtitle", TITLE] + args,
        input=input_text, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return p.returncode, (p.stderr or "").strip()


def wt_msg(text: str, title: str = "DawnOS"):
    wt(["--title", title, "--msgbox", text, "18", "74"])


def wt_yesno(text: str, title: str = "确认") -> bool:
    code, _ = wt(["--title", title, "--yesno", text, "16", "74"])
    return code == 0


def wt_input(text: str, default: str = "") -> str:
    code, out = wt(["--title", "DawnOS", "--inputbox", text, "12", "74", default])
    if code != 0:
        raise InstallError("用户取消")
    return out


def wt_password(text: str) -> str:
    code, out = wt(["--title", "密码", "--passwordbox", text, "12", "74"])
    if code != 0:
        raise InstallError("用户取消")
    return out


def wt_checklist(items: list[tuple[str, str, bool]]) -> list[str]:
    """items: (tag, 描述, 默认选中)"""
    args = ["--title", "系统组件", "--checklist",
            "选择要安装的组件（带 * 的需要联网）：", "20", "78", "10"]
    for tag, desc, on in items:
        args += [tag, desc, "ON" if on else "OFF"]
    code, out = wt(args)
    if code != 0:
        raise InstallError("用户取消")
    return [t for t in out.replace('"', " ").split() if t]


# ---------------------------------------------------------------- 设备查询
def _disk_of_mount(path: str) -> str | None:
    try:
        src = subprocess.run(["findmnt", "-n", "-o", "SOURCE", path],
                             capture_output=True, text=True).stdout.strip()
        if not src.startswith("/dev/"):
            return None
        parent = subprocess.run(["lsblk", "-no", "PKNAME", src],
                                capture_output=True, text=True).stdout.strip()
        return "/dev/" + parent if parent else src
    except Exception:  # noqa: BLE001
        return None


def live_disk() -> str | None:
    """当前 live 系统所在的整块磁盘。

    磁盘镜像里 / 直接在 /dev/sdX2；casper ISO 里 / 是 overlay，
    真正的启动介质挂在 /cdrom。两种都要认，避免安装器把启动 U 盘当目标。
    """
    d = _disk_of_mount("/")
    if d:
        return d
    for p in ("/cdrom", "/run/live/medium"):
        if os.path.ismount(p):
            d = _disk_of_mount(p)
            if d:
                return d
    return None


def list_disks() -> list[dict]:
    out = subprocess.run(["lsblk", "-J", "-b", "-d", "-o",
                          "NAME,SIZE,MODEL,TRAN"],
                         capture_output=True, text=True).stdout
    data = json.loads(out or "{}")
    result = []
    for d in data.get("blockdevices", []):
        name = "/dev/" + (d.get("name") or "")
        if not name.startswith("/dev/"):
            continue
        if re.match(r"^/dev/(loop|ram|zram|sr|fd)", name):
            continue
        result.append({
            "path": name,
            "size": int(d.get("size") or 0),
            "model": (d.get("model") or "").strip() or "-",
            "tran": (d.get("tran") or "").strip() or "-",
        })
    return result


def disk_mib(disk: str) -> int:
    try:
        p = subprocess.run(["blockdev", "--getsize64", disk],
                           capture_output=True, text=True)
        return int((p.stdout or "0").strip()) // (1024 * 1024)
    except Exception:  # noqa: BLE001
        return 0


def part_names(disk: str) -> tuple[str, str]:
    suffix = "p" if disk[-1].isdigit() else ""
    return f"{disk}{suffix}1", f"{disk}{suffix}2"


# ---------------------------------------------------------------- 目标系统操作
def in_chroot(cmd, *, input_text=None, check=True, capture=False):
    base = ["chroot", str(TARGET), "/usr/bin/env", "-i",
            "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "HOME=/root", "TERM=dumb", "LANG=C.UTF-8",
            "DEBIAN_FRONTEND=noninteractive"]
    return run(base + list(cmd), input_text=input_text, check=check,
               capture=capture)


def mount_pseudo():
    for src, dst, typ in (
        ("/dev", "dev", "bind"),
        ("/dev/pts", "dev/pts", "bind"),
        ("proc", "proc", "proc"),
        ("sysfs", "sys", "sysfs"),
    ):
        d = TARGET / dst
        d.mkdir(parents=True, exist_ok=True)
        if typ == "bind":
            run(["mount", "--bind", src, str(d)], check=False)
        else:
            run(["mount", "-t", typ, src, str(d)], check=False)


def unmount_all():
    for m in ("dev/pts", "dev", "proc", "sys", "boot/efi", ""):
        p = TARGET / m if m else TARGET
        if os.path.ismount(p):
            run(["umount", "-l", str(p)], check=False)


def target_id(user: str) -> tuple[int, int]:
    try:
        r = in_chroot(["id", "-u", user], capture=True, check=False)
        uid = int((r.stdout or "1000").strip())
    except Exception:  # noqa: BLE001
        uid = 1000
    try:
        r = in_chroot(["id", "-g", user], capture=True, check=False)
        gid = int((r.stdout or "1000").strip())
    except Exception:  # noqa: BLE001
        gid = 1000
    return uid, gid


def set_island_autostart(user: str, enabled: bool):
    home = TARGET / "home" / user
    d = home / ".config/autostart"
    f = d / "dawn-island.desktop"
    if enabled:
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(ISLAND_DESKTOP, encoding="utf-8")
        uid, gid = target_id(user)
        run(["chown", "-R", f"{uid}:{gid}", str(d)], check=False)
    else:
        f.unlink(missing_ok=True)


def restore_live_diversions():
    """撤销 casper Live 钩子对目标系统系统工具做的 dpkg-divert 桩。"""
    restored = []
    cleaned = []
    for rel in CASPER_LIVE_DIVERTS:
        orig = TARGET / rel.lstrip("/")
        saved = Path(str(orig) + ".distrib")
        if not (saved.exists() or saved.is_symlink()):
            # 有些钩子（apt-check / release upgrader）所在软件包本来就没装：
            # casper 仍留下了一条指向不存在文件的 LOCAL diversion 记录。
            # 若不清掉，将来安装对应软件包时文件会被写去 *.distrib。
            probe = in_chroot(["dpkg-divert", "--listpackage", rel],
                              capture=True, check=False)
            if (probe.stdout or "").strip():
                r = in_chroot(["dpkg-divert", "--remove", "--quiet", rel],
                              check=False)
                if r.returncode == 0:
                    cleaned.append(rel)
            continue
        # 先去掉 casper 放的桩（普通文件或 -> /bin/true 的符号链接），
        # 再让 dpkg-divert 把真正的原程序改回来，并同时清掉 diversion 记录。
        try:
            if orig.exists() or orig.is_symlink():
                orig.unlink()
        except OSError as exc:
            log(f"恢复 {rel} 时无法移除 Live 桩：{exc}")
            continue
        r = in_chroot(["dpkg-divert", "--rename", "--remove", "--quiet", rel],
                      check=False)
        if r.returncode == 0 and (orig.exists() or orig.is_symlink()):
            restored.append(rel)
        else:
            log(f"!! 恢复 Live 改写的 {rel} 失败（dpkg-divert rc={r.returncode}）")
            # 至少先把原程序还原到正确路径；记录清理可在目标系统里再处理。
            try:
                if not (orig.exists() or orig.is_symlink()):
                    saved.rename(orig)
            except OSError as exc:
                log(f"!! 兜底还原 {rel} 失败：{exc}")
    if restored:
        log("已恢复 Live 临时改写的系统工具：" + ", ".join(restored))
    else:
        log("目标系统没有需要恢复的 Live 临时 dpkg-divert")
    if cleaned:
        log("已清理没有原文件的 Live 临时 diversion 记录：" + ", ".join(cleaned))


def create_swapfile(mb: int):
    if mb <= 0:
        return
    sp = TARGET / "swapfile"
    progress(73, f"创建 {mb} MiB 交换文件")
    run(["fallocate", "-l", f"{mb}M", str(sp)])
    os.chmod(sp, 0o600)
    run(["mkswap", str(sp)], check=False)
    with open(TARGET / "etc/fstab", "a", encoding="utf-8") as f:
        f.write("/swapfile  none  swap  sw  0 0\n")


def update_env_file(path: Path, values: dict[str, str]):
    """只替换指定键，保留 /etc/environment 里原有的其他设置。"""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    keys = set(values)
    kept = [ln for ln in lines
            if not any(ln.startswith(k + "=") for k in keys)]
    kept += [f"{k}={v}" for k, v in values.items()]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")


def apply_components(opts):
    comps = list(dict.fromkeys(opts.components or ["island"]))

    # 破晓岛只涉及自启动开关，不需要联网
    set_island_autostart(opts.user, "island" in comps)

    pkgs: list[str] = []
    for c in comps:
        pkgs += COMPONENT_PACKAGES.get(c, [])
    if not pkgs:
        return

    progress(78, "安装可选组件（需要联网）")
    probe = in_chroot(["getent", "hosts", "mirrors.tuna.tsinghua.edu.cn"],
                      capture=True, check=False)
    if probe.returncode != 0:
        log("!! 目标系统解析不到软件源，跳过可选组件：" + " ".join(pkgs))
        return
    if in_chroot(["apt-get", "update"], check=False).returncode != 0:
        log("!! apt-get update 失败，跳过可选组件")
        return
    if in_chroot(["apt-get", "install", "-y", "--no-install-recommends"]
                 + pkgs, check=False).returncode != 0:
        log("!! 部分可选组件安装失败，基础系统不受影响")

    if "firewall" in comps:
        in_chroot(["ufw", "--force", "enable"], check=False)
    if "input" in comps:
        update_env_file(TARGET / "etc/environment", {
            "GTK_IM_MODULE": "fcitx",
            "QT_IM_MODULE": "fcitx",
            "SDL_IM_MODULE": "fcitx",
            "XMODIFIERS": "@im=fcitx",
        })


def save_install_record(opts):
    """把安装日志和一份不含密码的摘要写进目标系统，重启后也能查。"""
    try:
        logdir = TARGET / "var/log"
        logdir.mkdir(parents=True, exist_ok=True)
        if LOG.is_file():
            shutil.copyfile(LOG, logdir / "dawnos-install.log")
        record = {
            "installer": f"{VERSION} build {INSTALLER_BUILD}",
            "kernel": "7.4.0-dawnos",
            "disk": opts.disk,
            "root_size_mb": int(getattr(opts, "root_size_mb", 0) or 0),
            "swap_mb": int(getattr(opts, "swap_mb", 0) or 0),
            "hostname": opts.hostname,
            "user": opts.user,
            "timezone": opts.timezone,
            "locale": opts.locale,
            "autologin": bool(opts.autologin),
            "components": list(opts.components or []),
            "completed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        (logdir / "dawnos-install.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log(f"!! 无法把安装记录写入目标系统：{e}")


# ---------------------------------------------------------------- 安装主流程
def do_install(opts):
    if getattr(opts, "dry_run", False):
        log("DRY-RUN：只打印计划，不动磁盘")
        print(json.dumps({
            "disk": opts.disk,
            "source": opts.source,
            "hostname": opts.hostname,
            "user": opts.user,
            "timezone": opts.timezone,
            "locale": opts.locale,
            "autologin": bool(opts.autologin),
            "components": opts.components,
            "swap_mb": int(getattr(opts, "swap_mb", 0) or 0),
            "root_size_mb": int(getattr(opts, "root_size_mb", 0) or 0),
        }, ensure_ascii=False, indent=2))
        return

    if os.geteuid() != 0:
        raise InstallError("安装引擎需要 root 权限（请通过 sudo / pkexec 运行）")
    validate_settings(opts)
    disk = opts.disk
    source = Path(opts.source)
    if not disk:
        raise InstallError("没有指定磁盘")
    if not disk.startswith("/dev/") or not os.path.exists(disk):
        raise InstallError(f"磁盘不存在：{disk}")
    if not source.is_dir():
        raise InstallError(f"源 rootfs 不存在：{source}")
    if os.path.ismount(TARGET):
        raise InstallError(f"{TARGET} 已经挂载，先卸载（上次安装可能中断）")

    progress(2, "检查目标磁盘")
    if not opts.force:
        ld = live_disk()
        if ld and os.path.realpath(ld) == os.path.realpath(disk):
            raise InstallError(f"拒绝安装到当前运行系统所在的磁盘：{disk}")

    if not opts.noninteractive and not opts.unattended:
        code, _ = wt(["--title", "危险操作", "--yesno",
                      f"即将清空整块磁盘：\n\n  {disk}\n\n"
                      "上面的分区和数据都会丢失。继续？", "14", "74"])
        if code != 0:
            raise InstallError("用户取消")
        word = wt_input("输入 ERASE 以确认清空磁盘：", "")
        if word.strip() != "ERASE":
            raise InstallError("确认词不正确，已取消")
    elif not opts.force:
        if getattr(opts, "erase", "") != "ERASE":
            raise InstallError("配置模式缺少 ERASE 确认")

    mounted = subprocess.run(["lsblk", "-no", "MOUNTPOINT", disk],
                             capture_output=True, text=True).stdout.strip()
    if mounted:
        raise InstallError(f"磁盘 {disk} 上有已挂载的分区，先卸载：\n{mounted}")

    # 分区方案：ESP 512 MiB + root 剩余（或指定大小）
    root_end = "100%"
    total = disk_mib(disk)
    swap_mb = int(opts.swap_mb or 0)
    root_size_mb = int(opts.root_size_mb or 0)
    available = total - (ESP_START + ESP_MB)
    if total and available < MIN_SYSTEM_MIB:
        raise InstallError(
            f"磁盘太小：{total} MiB，至少需要 {MIN_SYSTEM_MIB + ESP_START + ESP_MB} MiB")
    if total and available < MIN_SYSTEM_MIB + swap_mb:
        raise InstallError(
            f"磁盘空间不足：系统至少需要 {MIN_SYSTEM_MIB} MiB，"
            f"再加 {swap_mb} MiB 交换文件；当前可用 {available} MiB。"
            "可减少交换文件、改用更大的磁盘。")
    if root_size_mb:
        end = ESP_START + ESP_MB + root_size_mb
        if root_size_mb < MIN_SYSTEM_MIB + swap_mb:
            raise InstallError(
                f"root 分区 {root_size_mb} MiB 太小：至少需要 "
                f"{MIN_SYSTEM_MIB} MiB 系统空间 + {swap_mb} MiB 交换文件。")
        if total and end >= total - 1:
            raise InstallError(
                f"root 分区 {root_size_mb} MiB 放不下（磁盘 {total} MiB）")
        root_end = f"{end}MiB"

    esp_dev, root_dev = part_names(disk)
    log(f"目标：{disk} → {esp_dev} + {root_dev}（root 到 {root_end}）")

    progress(8, "写入 GPT 分区表")
    run(["wipefs", "-a", disk], check=False)
    run(["parted", "-s", disk, "--",
         "mklabel", "gpt",
         "mkpart", "ESP", "fat32", f"{ESP_START}MiB", f"{ESP_START + ESP_MB}MiB",
         "set", "1", "esp", "on",
         "mkpart", "root", "ext4", f"{ESP_START + ESP_MB}MiB", root_end])
    run(["partprobe", disk], check=False)
    deadline = time.time() + 15
    while time.time() < deadline and not (
            os.path.exists(esp_dev) and os.path.exists(root_dev)):
        time.sleep(0.5)
        run(["partprobe", disk], check=False)
        if shutil.which("udevadm"):
            run(["udevadm", "settle", "--timeout=2"], check=False)
    if not os.path.exists(esp_dev) or not os.path.exists(root_dev):
        raise InstallError(f"分区节点没出现：{esp_dev} / {root_dev}")

    progress(14, "格式化分区")
    run(["mkfs.vfat", "-F32", "-n", "DAWNESP", esp_dev])
    run(["mkfs.ext4", "-F", "-L", "DawnOS", root_dev])

    TARGET.mkdir(parents=True, exist_ok=True)
    run(["mount", root_dev, str(TARGET)])
    (TARGET / "boot/efi").mkdir(parents=True, exist_ok=True)
    run(["mount", esp_dev, str(TARGET / "boot/efi")])

    progress(20, "复制系统文件（这一步最久）")
    ex = ["--exclude=/proc", "--exclude=/sys", "--exclude=/dev",
          "--exclude=/run", "--exclude=/tmp", "--exclude=/mnt",
          "--exclude=/media", "--exclude=/lost+found",
          "--exclude=/cdrom", "--exclude=/rofs", "--exclude=/cow",
          "--exclude=/boot/efi/*", "--exclude=/swapfile"]
    rc = run_rsync(source, TARGET, ex)
    if rc != 0:
        raise InstallError("rsync 复制失败，检查磁盘空间或源目录")
    progress(65, "系统文件复制完成")

    progress(66, "写入挂载表与运行时目录")
    for rel, mode in (("dev", 0o755), ("dev/pts", 0o755),
                      ("proc", 0o555), ("sys", 0o555),
                      ("run", 0o755), ("run/lock", 0o755),
                      ("tmp", 0o1777), ("mnt", 0o755), ("media", 0o755)):
        q = TARGET / rel
        q.mkdir(parents=True, exist_ok=True)
        os.chmod(q, mode)

    root_uuid = run(["blkid", "-s", "UUID", "-o", "value", root_dev],
                    capture=True).stdout.strip()
    esp_uuid = run(["blkid", "-s", "UUID", "-o", "value", esp_dev],
                   capture=True).stdout.strip()
    (TARGET / "etc/fstab").write_text(
        f"UUID={root_uuid}  /          ext4  defaults    0 1\n"
        f"UUID={esp_uuid}   /boot/efi  vfat  umask=0077  0 1\n",
        encoding="utf-8")

    # live 专用的免密 sudo、自动登录、casper 配置、安装图标不带到新系统
    for rel in ("etc/sudoers.d/dawn-live",
                "etc/sudoers.d/casper",
                "etc/sddm.conf",
                "etc/casper.conf",
                "etc/sddm.conf.d/dawnos-live.conf",
                "usr/share/applications/dawnos-install.desktop"):
        (TARGET / rel).unlink(missing_ok=True)
    for pat in ("home/*/Desktop/dawnos-install.desktop",
                "home/*/桌面/dawnos-install.desktop"):
        for q in TARGET.glob(pat):
            q.unlink(missing_ok=True)

    if opts.autologin:
        conf = TARGET / "etc/sddm.conf.d/dawnos-autologin.conf"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text(
            "[Autologin]\n"
            f"User={opts.user}\n"
            "Session=plasma.desktop\n"
            "Relogin=false\n", encoding="utf-8")

    (TARGET / "etc/resolv.conf").write_text(
        "nameserver 223.5.5.5\nnameserver 119.29.29.29\n", encoding="utf-8")
    (TARGET / "etc/hostname").write_text(opts.hostname + "\n", encoding="utf-8")
    (TARGET / "etc/hosts").write_text(
        f"127.0.0.1\tlocalhost\n127.0.1.1\t{opts.hostname}\n", encoding="utf-8")

    mount_pseudo()

    progress(70, "创建用户与本地化")
    # Live 镜像里有一个临时账户 dawn（密码 dawn、带 sudo 组）。如果安装时
    # 选择了别的用户名，绝不能把这个已知密码的 Live 账户留在新系统里。
    if opts.user != "dawn":
        r = in_chroot(["userdel", "-r", "dawn"], check=False)
        if r.returncode == 0:
            log("已移除 Live 临时账户 dawn")
        else:
            log("!! 移除 Live 临时账户 dawn 失败，改为锁定该账户")
            in_chroot(["usermod", "-L", "-s", "/usr/sbin/nologin", "dawn"],
                      check=False)

    exists = in_chroot(["id", "-u", opts.user], check=False,
                       capture=True).returncode == 0
    if not exists:
        in_chroot(["useradd", "-m", "-s", "/bin/bash", "-G",
                   "sudo,video,render,audio,input,plugdev,netdev", opts.user])
    else:
        in_chroot(["usermod", "-aG",
                   "sudo,video,render,audio,input,plugdev,netdev", opts.user])

    if ":" in opts.password or "\n" in opts.password:
        raise InstallError("密码不能包含冒号或换行")
    if not opts.password:
        raise InstallError("密码不能为空")
    in_chroot(["chpasswd"], input_text=f"{opts.user}:{opts.password}\n")

    in_chroot(["locale-gen", opts.locale, "en_US.UTF-8"], check=False)
    (TARGET / "etc/default/locale").write_text(
        f"LANG={opts.locale}\n", encoding="utf-8")
    tzpath = TARGET / "usr/share/zoneinfo" / opts.timezone
    if tzpath.exists():
        (TARGET / "etc/localtime").unlink(missing_ok=True)
        (TARGET / "etc/localtime").symlink_to(
            "/usr/share/zoneinfo/" + opts.timezone)

    (TARGET / "etc/machine-id").unlink(missing_ok=True)
    in_chroot(["systemd-machine-id-setup"], check=False)

    create_swapfile(int(getattr(opts, "swap_mb", 0) or 0))
    apply_components(opts)
    restore_live_diversions()

    # 不要多台机器共用镜像里打包的 SSH 主机密钥：安装时现场生成一套。
    if (TARGET / "usr/bin/ssh-keygen").exists():
        ssh_dir = TARGET / "etc/ssh"
        if ssh_dir.is_dir():
            for key in ssh_dir.glob("ssh_host_*_key*"):
                try:
                    key.unlink()
                except OSError:
                    pass
        in_chroot(["ssh-keygen", "-A"], check=False)
        log("已为目标系统重新生成 SSH 主机密钥")

    progress(86, "安装 GRUB（EFI）")
    grub_args = ["grub-install", "--target=x86_64-efi",
                 "--efi-directory=/boot/efi", "--bootloader-id=DawnOS"]
    primary_ok = in_chroot(grub_args, check=False).returncode == 0
    if not primary_ok:
        log("GRUB NVRAM 安装失败，继续安装可移动介质回退引导")
    # 无论 NVRAM 条目是否成功，都再安装一份 EFI/BOOT/BOOTX64.EFI。
    # OVMF 清空启动项、换主板或变量存储被重置后，固件靠这个回退路径仍能启动。
    removable_ok = in_chroot([
        "grub-install", "--target=x86_64-efi",
        "--efi-directory=/boot/efi", "--removable"], check=False).returncode == 0
    if not removable_ok:
        log("!! EFI removable 回退引导安装失败")
    if not (primary_ok or removable_ok):
        raise InstallError("GRUB（EFI）安装失败：NVRAM 条目和 removable 回退都没有成功")
    if Path(TARGET / "boot/efi/EFI/BOOT/BOOTX64.EFI").is_file():
        log("EFI 回退引导已就位：/boot/efi/EFI/BOOT/BOOTX64.EFI")

    progress(92, "生成引导菜单与 initramfs")
    in_chroot(["update-grub"], check=False)
    in_chroot(["update-initramfs", "-u", "-k", "all"], check=False)
    in_chroot(["systemctl", "enable", "sddm", "NetworkManager"], check=False)
    in_chroot(["systemctl", "set-default", "graphical.target"], check=False)
    in_chroot(["apt-get", "clean"], check=False)

    progress(98, "写入安装记录")
    save_install_record(opts)
    run(["sync"])
    unmount_all()
    progress(100, "安装完成")


# ---------------------------------------------------------------- 交互 / 配置
def interactive(opts):
    if os.geteuid() != 0:
        raise InstallError("请用 sudo / root 运行")
    disks = list_disks()
    if not disks:
        raise InstallError("没有找到可安装的磁盘")
    ld = live_disk() or ""
    menu = []
    for d in disks:
        if ld and os.path.realpath(d["path"]) == os.path.realpath(ld):
            continue
        size = f"{d['size'] / (1024 ** 3):.1f}G"
        menu += [d["path"], f"{size:>7}  {d['tran']:<4}  {d['model']}"]
    if not menu:
        raise InstallError("没有可用的目标磁盘（只剩下当前系统盘）")
    code, chosen = wt(["--title", "选择目标磁盘", "--menu",
                       "选择要安装 DawnOS 的整块磁盘（会被清空）：",
                       "18", "78", "10"] + menu)
    if code != 0:
        raise InstallError("用户取消")
    opts.disk = chosen
    opts.hostname = wt_input("主机名：", "dawnos")
    opts.user = wt_input("用户名：", "dawn")
    while True:
        p1 = wt_password("为用户设置密码：")
        p2 = wt_password("再输一次：")
        if p1 == p2 and p1:
            opts.password = p1
            break
        wt_msg("两次密码不一致或为空，重试。")
    opts.timezone = wt_input("时区（如 Asia/Shanghai）：", "Asia/Shanghai")
    opts.locale = wt_input("语言（如 zh_CN.UTF-8）：", "zh_CN.UTF-8")
    opts.components = wt_checklist([
        ("island", "破晓岛（开机自启，无需联网）", True),
        ("firewall", "防火墙 ufw *", False),
        ("input", "中文输入法 fcitx5 *", False),
        ("office", "LibreOffice 办公套件 *", False),
        ("dev", "开发工具链 *", False),
        ("printing", "打印机支持 *", False),
    ]) or ["island"]
    swap = wt_input("交换文件大小（MiB，0 表示不创建）：", "4096")
    try:
        opts.swap_mb = max(0, int(swap))
    except ValueError:
        opts.swap_mb = 0
    opts.autologin = wt_yesno("安装后自动登录到桌面？\n\n"
                              "选“是”开机直接进 Plasma（锁屏仍可用）；"
                              "选“否”显示 SDDM 登录界面。")
    wt_msg("即将开始安装。\n\n"
           f"目标磁盘：{opts.disk}\n主机名：{opts.hostname}\n用户：{opts.user}\n"
           f"时区：{opts.timezone}\n语言：{opts.locale}\n"
           f"组件：{', '.join(opts.components)}\n\n"
           "安装过程中不要断电。")
    do_install(opts)


def load_config(opts):
    path = Path(opts.config)
    if not path.is_file():
        raise InstallError(f"配置文件不存在：{path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("disk", "source", "hostname", "user", "password",
                "timezone", "locale", "autologin", "components",
                "swap_mb", "root_size_mb", "erase", "force"):
        if key in data:
            setattr(opts, key, data[key])
    opts.noninteractive = True


def main() -> int:
    ap = argparse.ArgumentParser(description=f"DawnOS {VERSION} installer")
    ap.add_argument("--config", help="图形安装器传入的 JSON 配置")
    ap.add_argument("--unattended", action="store_true")
    ap.add_argument("--disk")
    ap.add_argument("--source", default="/")
    ap.add_argument("--hostname", default="dawnos")
    ap.add_argument("--user", default="dawn")
    ap.add_argument("--password", default="")
    ap.add_argument("--timezone", default="Asia/Shanghai")
    ap.add_argument("--locale", default="zh_CN.UTF-8")
    ap.add_argument("--components", default="island",
                    help="逗号分隔：island,firewall,input,office,dev,printing")
    ap.add_argument("--swap-mb", type=int, default=0)
    ap.add_argument("--root-size-mb", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印安装计划，不动磁盘（测试用）")
    ap.add_argument("--force", action="store_true",
                    help="跳过“当前系统盘”检查（仅测试）")
    ap.add_argument("--no-autologin", action="store_true",
                    help="安装后不自动登录，显示 SDDM 登录界面")
    opts = ap.parse_args()
    opts.autologin = not opts.no_autologin
    opts.components = [c.strip() for c in str(opts.components).split(",") if c.strip()]
    opts.noninteractive = False
    opts.erase = ""

    try:
        if opts.config:
            load_config(opts)
            do_install(opts)
        elif opts.unattended:
            if not opts.password:
                raise InstallError("无人值守模式必须提供 --password")
            do_install(opts)
        else:
            interactive(opts)
        if not getattr(opts, "dry_run", False):
            print("\nDawnOS 安装完成。拔掉安装介质后重启即可。")
        return 0
    except InstallError as e:
        log(f"安装失败：{e}")
        try:
            unmount_all()
        except Exception:  # noqa: BLE001
            pass
        print(f"\n安装失败：{e}", file=sys.stderr)
        print(f"日志：{LOG}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
