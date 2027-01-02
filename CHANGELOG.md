# 变更记录

## 破晓岛 Dawn Island beta2 — 2027-01-02

- 以用户 2027-01-02 更新的 `dawn_island.py` 为基线，合并进 DawnOS Linux 版；保留 Linux 的
  freedesktop 自启动 `.desktop` 写入与 `qapp.setDesktopFileName("dawn-island")`（XWayland / DawnShell app_id）。
- 新版特性：电池显示颜色选择与持久化（`battery_color`）、纯黑玻璃配色、节日动画/撒花与
  “已播放日期”记录、重置节日记录、自选节日预览，以及相关设置页控件。
- 新增 **版本检查**：设置 → 关于 → “检查更新”会异步读取
  `https://i0ls.github.io/dawnos/apt/dists/stable/main/binary-amd64/Packages`，找到 `dawnos-island`
  在仓库中的最高版本（正确处理保留的旧版本），并与 `APP_VERSION` 比较。成功、有新版本或网络失败
  都会在设置页显示明确状态；发现新版本时同时通过破晓岛通知提示。
- `APP_VERSION` 升为 **`beta2`**；Debian 包为 `dawnos-island_1.0.0beta2+r6-1_all.deb`。
- 后台版本检查在工作线程中执行（8 秒超时、带缓存绕过参数），不阻塞界面，失败不会影响主功能。
- 设置页版本检查效果：[docs/screenshots/island-beta2-settings.png](docs/screenshots/island-beta2-settings.png)。

## DawnOS r6 — 2026-12-27

主题：预置 GitHub Pages APT 更新源与任务管理器。

- 基于 r5 rootfs 增量构建，内核仍为 `7.4.0-dawnos`，保留 r5 的 Ventoy/exFAT 启动修复。
- 新增 `dawnos-branding 1.0.0beta+r6`：`/usr/lib/os-release` 的 HOME/SUPPORT/BUG_REPORT URL 指向
  GitHub，并重新生成 initramfs（包含 `ID_LIKE=debian`、`exfat.ko`、casper exFAT 支持）。
- 预置 APT 源与公钥：
  - `/etc/apt/keyrings/dawnos-archive-keyring.gpg`
  - `/etc/apt/sources.list.d/dawnos.list`
  - `https://i0ls.github.io/dawnos/apt stable main`（`arch=amd64`，`signed-by`）
- rootfs 内通过该仓库安装并由 dpkg 管理：
  - `dawnos-taskmanager 1.1.0+prism1-1`
  - `dawnos-island 1.0.0beta1+r5-1`
- 已实测：
  - chroot 内 `apt-get update` 与 `apt-get install dawnos-taskmanager dawnos-island` 成功；
  - ISO 内 `dpkg-query` 三个包状态均为 `install ok installed`；
  - QEMU UEFI 直接启动到 live KDE 桌面；
  - Ventoy 1.1.18 虚拟 U 盘菜单仅显示 r6 并启动到 live 桌面；
  - live 中 `apt-get update` 成功，并从 GitHub Pages 重新安装 `dawnos-taskmanager 1.1.0+prism1-1`；
  - live 桌面实际启动任务管理器成功。
- ISO：`dawnos-1.0.0beta-r6-amd64.iso`，2,061,668,352 字节。
- ISO SHA-256：`dd329ccb1b0f9c7eca546c7886a2e31a17d900260e788cecd0000e0d420aa6cd`。
- 构建脚本：`rebuild/prepare-r6.sh`、`rebuild/repack-r6.sh`。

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
