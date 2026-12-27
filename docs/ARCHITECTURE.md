# DawnOS 架构概览

DawnOS 目前是“Ubuntu 26.04 基础系统 + KDE Plasma 6 桌面 + 自研 DawnOS 组件”的桌面发行版实验。
它没有从零重写内核和用户态，而是在成熟发行版基础上逐步替换品牌、安装、桌面壳和系统应用。

## 启动链

1. **固件 / Ventoy**：U 盘由 Ventoy（1.1.17 或 1.1.18）提供 ISO 菜单；DawnOS r5 的
   `dawnos-branding` 包在 initrd 中写入 `ID_LIKE=debian`，同时加入 `exfat.ko` 与 casper exFAT 支持。
2. **GRUB + casper**：ISO 是 hybrid 镜像（BIOS + UEFI）。casper 把 squashfs 作为只读根挂载，
   用 tmpfs/overlay 运行 live 系统。
3. **live 会话**：KDE Plasma 6 + SDDM（Wayland）里通过 XWayland 运行破晓岛和桌面的应用；
   `rootfs-patch/` 提供 live 自动登录与 initrd 钩子。
4. **安装**：`installer/dawnos-install.py` 是安装引擎，负责分区、格式化、rsync rootfs、
   创建用户、写 fstab、安装 GRUB 并更新 initramfs；`installer/dawnos-installer-gui.py` 是图形前端。

## 主要目录

| 目录 | 作用 |
|---|---|
| `build/` | 早期 S0–S2 构建脚本：定制内核、最小 rootfs、KDE 桌面、磁盘镜像与安装器测试 |
| `rebuild/` | r2–r5 的 ISO 重打包脚本及原始非 root 属主恢复工具 |
| `main-tools/` | 在准备好的 rootfs 上集成 live/casper、破晓岛、安装器、品牌、签名与调试 |
| `packages/dawnos-branding/` | 通过 dpkg 包维护品牌文件与 initramfs 钩子 |
| `r3-rootfs-overlay/`、`rootfs-patch/` | rootfs / initrd 的覆盖与补丁文件 |
| `dawnos_common/` | 自研桌面组件共享的配置与主题 |
| `desktop/` | 自研面板、壁纸、设置等客户端 |
| `island/` | 破晓岛动态状态胶囊；`island/luguan/` 是 MIT 许可的 Luguan 计算库 |
| `shell/` | DawnShell：基于 pywlroots 的 Wayland 合成器实验（非当前默认桌面） |
| `taskmanager/` | DawnOS 任务管理器（PyQt6） |
| `apt/` | `.deb` 构建、签名 APT 仓库发布、验证和客户端接入 |
| `tests/` | 安装器逻辑测试 |

## 版本与产品标识

- 系统版本：`1.0.0beta`，代号 `Prism`（中文名“破晓岛”）；当前 ISO 修订为 **r6**。
- r6 在 r5 rootfs 上预置 GitHub Pages 的 DawnOS APT 源，并预装 dpkg 管理的
  `dawnos-taskmanager 1.1.0+prism1-1` 与 `dawnos-island 1.0.0beta1+r5-1`。
- r5 live 内核：`7.4.0-dawnos`。
- 桌面：KDE Plasma 6 + SDDM，默认会话为 Plasma Wayland。
- 品牌文件：`/usr/lib/dawnos/` 下的 issue、lsb-release、os-release 等，由
  `packages/dawnos-branding` 与 `ensure-branding` 维护。

## 应用更新通道

系统 ISO 通过 GitHub Releases 分发，体积大的镜像不进入 Git 历史；
破晓岛、任务管理器等自研应用由 `apt/` 打包成标准 `.deb`，发布到 GitHub Pages 上的静态 APT 仓库。
r6 起 `/etc/apt/keyrings/dawnos-archive-keyring.gpg` 与
`/etc/apt/sources.list.d/dawnos.list` 已随系统预置，应用代码更新不需要重新安装整个 ISO。
