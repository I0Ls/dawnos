# 变更记录

## 应用包更新

### dawnos-taskmanager 1.1.0+prism1-1 — 2026-12-27

- 全新布局：联想 Vantage 风格的左侧导航 + 卡片主页，KDE 系统监视器风格的全宽进程页。
- 主页加入设备信息卡、内存环形仪表、CPU/磁盘/交换分区 90 秒趋势图和 CPU 高占用进程列表。
- 设置页支持深色/浅色两套主题与二进制（IEC）/十进制（SI）显示单位，立即生效并自动保存。
- 保留持久 psutil 采样线程、数值排序、多关键词搜索、进程详情和安全结束任务（PID 1 与自身保护）。
- 任务管理器无头测试扩展至 21 项，并打包进签名 APT 仓库。

### dawnos-island 1.0.0beta1+r5-1 — 2026-12-26

- 将 r5 ISO 中已验证的 Linux 版破晓岛源码打包为独立 `.deb`，安装到 `/opt/dawnos/island`。
- 保留 MPRIS 媒体、pactl 音量、nmcli Wi-Fi、rfkill 无线电、lsblk 可移动盘和日历主题。

## DawnOS r5 — 2026-12-26

主题：Ventoy / exFAT U 盘 live 启动兼容。

- `dawnos-branding` r5 将 `ID_LIKE` 设为 `debian`，并通过 initramfs hook 把 DawnOS 的
  `/etc/os-release` 与 `/usr/lib/os-release` 打入 initrd，使 Ventoy 能可靠识别 casper 镜像。
- initrd 加入 `exfat.ko`，并为 casper 的 `is_supported_fs` 增加 exFAT 支持。
- 重新生成 `7.4.0-dawnos` initramfs 并重打包、签名 ISO。
- 在 QEMU 中分别用 Ventoy 1.1.17 和 1.1.18 UEFI runtime 启动到 live 桌面；
  目标 ThinkPad 真机 U 盘启动确认通过。
- ISO：`dawnos-1.0.0beta-r5-amd64.iso`，SHA-256
  `8583c1af5bdf6ae3416a4d01ebb14d5325110620f994b86afd0696dcfcc5a59e`。

## DawnOS r4 — 2026-12-26

- 通过 `dpkg-divert` 保护 DawnOS 品牌文件，避免 `base-files` 包升级后恢复为原 Ubuntu 品牌。
- 修复 live 会话持久品牌和安装后系统的 `/etc/os-release` / neofetch 显示。

## DawnOS r3 — 2026-12-26

- 升级到定制 `7.4.0-dawnos` 内核并重新安装桌面应用。
- 修复 NetworkManager 管理设备、DNS 解析、SSH host key、neofetch 持久品牌和 casper md5 校验静默。
- 预装 Firefox、VLC、mpv、Python 3.14 pip/venv 等桌面组件，更新安装器与 KDE 套件版本。

## DawnOS r2 — 基线之后的安装器修复

- 改进安装器和 live 自动登录，修复 casper/initrd 相关启动问题后重新构建 ISO。

## DawnOS 初始版本 — 2026-12-20

- 以 Ubuntu 26.04 为基础建立 DawnOS 1.0.0beta "Prism" 源码树、品牌层、DawnShell 原型和安装器。
