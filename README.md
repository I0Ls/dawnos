# DawnOS · 破晓

![Tests](https://github.com/I0Ls/dawnos/actions/workflows/tests.yml/badge.svg)

DawnOS 是一个基于 **Ubuntu 26.04 LTS** 的桌面 Linux 发行版实验项目（当前：**1.0.0beta "Prism" r6**）。
它保留 KDE Plasma 6 桌面，并加入自研的 **破晓岛 Dawn Island** 动态状态胶囊、DawnShell Wayland 合成器、
图形安装器、任务管理器和完整的 DawnOS 品牌层。

![DawnOS 1.0.0beta r6 桌面](docs/screenshots/dawnos-r6-desktop.png)

## 下载 ISO

- 前往 **[GitHub Releases](https://github.com/I0Ls/dawnos/releases/latest)** 下载
  `dawnos-1.0.0beta-r6-amd64.iso`（r5 仍保留在历史 Release）。
- r6 大小：2,061,668,352 字节（约 1.92 GiB），架构 `amd64`。
- r6 SHA-256：`dd329ccb1b0f9c7eca546c7886a2e31a17d900260e788cecd0000e0d420aa6cd`。

推荐使用 **Ventoy** 启动：把 ISO 复制到 Ventoy U 盘，在菜单中选择 ISO，然后选 **Boot in normal mode**。
r6 继承 r5 的 Ventoy/casper exFAT 修复；r5 已通过真机 U 盘启动，r6 ISO 已通过 QEMU UEFI 直接启动以及
Ventoy 1.1.18 虚拟 U 盘启动验证。

校验下载（Linux Live 环境）：

```bash
sha256sum -c dawnos-1.0.0beta-r6-amd64.iso.sha256
```

r5/r6 的 SHA-256 清单都带有 DawnOS ISO 发布密钥的 GPG 分离签名。r6 的公钥、签名和验签说明在
[docs/iso-signature/r6/](docs/iso-signature/r6/)，Release 也会附带这些文件。ISO 签名密钥指纹：
`915C00A01D025131EBA12E9A603A7A43C4BE35C4`。

## 已安装系统的应用更新（APT）

破晓岛和任务管理器通过已签名的 APT 仓库更新，仓库托管在 GitHub Pages：

```text
https://i0ls.github.io/dawnos/apt
```

**r6 ISO 已经预置这个源和公钥，并预装破晓岛与任务管理器，不需要执行下面的引导。**
在 r5 及更早的已安装系统上做一次接入：

```bash
curl -fsSLO https://i0ls.github.io/dawnos/install-dawnos-apt.sh
sudo sh install-dawnos-apt.sh --install
```

之后发新版本只需要在客户端执行：

```bash
sudo apt update && sudo apt upgrade
# 或只更新 DawnOS 自研应用：
sudo apt install --only-upgrade dawnos-island dawnos-taskmanager
```

破晓岛 beta2 起可在 **设置 → 关于 → 检查更新** 中查询本仓库的最新 `dawnos-island` 版本；
发现更新后会给出提示，但实际安装仍由你执行 APT 命令或系统软件更新。

仓库公钥指纹：`23CE94A6B2F562FAD362EEDE526BAF0BE95C1856`。
密钥、客户端命令、发布流程和故障排查见 **[docs/APT.md](docs/APT.md)**。ISO 大文件放 GitHub Releases，
APT 仓库放 GitHub Pages，两者用途不同，不要用 Release 附件地址直接作为 APT 源。

## 主要组件

| 组件 | 说明 | 位置 |
|---|---|---|
| 系统构建 | 定制 `7.4.0-dawnos` 内核、rootfs 集成、ISO 重打包与签名 | `build/`、`rebuild/`、`main-tools/` |
| 系统品牌 | `dawnos-branding`、os-release/neofetch/initramfs 品牌钩子 | `packages/`、`r3-rootfs-overlay/`、`rootfs-patch/` |
| 图形安装器 | 写入磁盘、用户、fstab、GRUB、initramfs；带 GUI 与 CLI 引擎 | `installer/` |
| 破晓岛 Dawn Island | 顶部动态状态胶囊：资源、音乐、音量、网络、可移动盘、日历主题 | `island/` |
| 任务管理器 | PyQt6；Vantage 风格主页、KDE 风格进程页、深浅主题、IEC/SI 单位 | `taskmanager/` |
| DawnShell | 基于 pywlroots 的 Wayland 合成器实验（当前 ISO 默认桌面仍是 KDE） | `shell/` |
| APT 工具 | 纯 Python `.deb` 构建、签名仓库发布、独立验收、客户端接入 | `apt/` |
| GitHub Pages 仓库 | 当前已签名的静态 APT 仓库，由 `main` 分支 `/docs` 发布 | `docs/apt/` |

![r6 live 桌面中运行的任务管理器](docs/screenshots/dawnos-r6-taskmanager.png)

![任务管理器浅色主题预览](docs/screenshots/taskmanager-light.png)

## 仓库结构

```text
dawnos/
├── apt/                  .deb 打包、仓库签名、验收和客户端脚本
├── build/                内核 / rootfs / 桌面 / 磁盘镜像构建脚本
├── dawnos_common/        公共配置与主题
├── desktop/              自研面板、壁纸与设置组件
├── docs/                 文档、截图；docs/apt 是 GitHub Pages 仓库
├── installer/            DawnOS 安装器
├── island/               破晓岛（其中 luguan/ 使用 MIT 许可证）
├── main-tools/           live rootfs 集成与 ISO 制作/调试/签名脚本
├── packages/             dawnos-branding 包
├── r3-rootfs-overlay/    rootfs 覆盖层
├── rebuild/              r2–r6 ISO 重打包与 r6 rootfs 准备脚本
├── rootfs-patch/         SDDM / initrd 补丁
├── shell/                DawnShell Wayland 合成器
├── taskmanager/          任务管理器与测试
└── tests/                安装器测试
```

## 从源码构建

- **任务管理器**可直接运行和测试：

  ```bash
  QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s taskmanager/tests -v
  python3 taskmanager/taskmanager.py
  ```

- **APT 包**只依赖 Python 标准库即可在 Windows/Linux 上构建 `.deb`：

  ```bash
  python3 apt/build-deb.py --package all
  ```

- **ISO 构建脚本**已完整保留在 `build/`、`rebuild/`、`main-tools/`。r6 使用
  `rebuild/prepare-r6.sh` 从 r5 rootfs 安装品牌包、APT 源和两个应用，再用
  `rebuild/repack-r6.sh` 生成 squashfs/ISO；
  详见 **[docs/BUILDING.md](docs/BUILDING.md)**。完整 rootfs 准备需要 Ubuntu 26.04 开发环境、
  定制内核和大量构建依赖，目前不是一条命令就能在空白机器上完成的构建。

## 项目状态

- 当前为 **beta 开发版本**，面向 x86-64 UEFI/BIOS 机器；默认桌面为 KDE Plasma 6。
- 已知通过：r5 的目标 ThinkPad 真机 U 盘启动；r6 的 QEMU UEFI 直接启动、Ventoy 1.1.18 UEFI 启动，
  以及 live 内 `apt-get update` / 重新安装任务管理器。
- DawnShell 仍是实验组件，ISO 的默认会话不依赖它。
- 本项目是个人/社区衍生项目，**不是 Canonical、Ubuntu 或 KDE 官方发行版**；相关名称和商标归各自所有者。

## 许可证

除另有说明外，DawnOS 原创代码版权归 **I0Ls** 所有，采用 **GPL-2.0-only** 许可证（与 Linux 内核相同），
全文见 [LICENSE](LICENSE)。

- `island/luguan/` 是作者已有的 Luguan 计算库，保留原 **MIT** 许可证，见
  [island/luguan/LICENSE](island/luguan/LICENSE)。
- Ubuntu、KDE、Firefox、VLC 等第三方组件不在本仓库中重新授权，它们保留各自许可证；
  ISO 中包含的第三方包受其原始许可和商标条款约束。

---

**English summary:** DawnOS 1.0.0beta (Prism) is a beta desktop Linux distribution based on
Ubuntu 26.04 LTS, KDE Plasma 6 and a custom 7.4.0-dawnos kernel. The r6 ISO is published in
GitHub Releases and comes with the signed GitHub Pages APT source plus its task manager and
Dawn Island preinstalled. Original DawnOS code is licensed GPL-2.0-only; the bundled
`island/luguan` library remains MIT-licensed.
