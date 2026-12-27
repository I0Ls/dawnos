# DawnOS 1.0.0beta (Prism) r6

r6 在已经验证的 r5 rootfs 上增量构建，重点是让新安装的 DawnOS 开箱就带有
**签名 APT 更新源**和 **DawnOS 任务管理器**。

## 新增与变更

- **预置 APT 源**：GitHub Pages 签名仓库 `https://i0ls.github.io/dawnos/apt`
  （suite `stable`，component `main`，arch `amd64`），同时安装公钥：
  - `/etc/apt/keyrings/dawnos-archive-keyring.gpg`
  - `/etc/apt/sources.list.d/dawnos.list`
- **预装任务管理器**：`dawnos-taskmanager 1.1.0+prism1-1`，从上述仓库安装并由 dpkg 管理。
  包含 Vantage 风格主页、KDE 风格进程页、深浅主题与 IEC/SI 单位。
- **破晓岛纳入包管理**：`dawnos-island 1.0.0beta1+r5-1`，替换原来的文件式安装。
- **品牌包 r6**：`dawnos-branding 1.0.0beta+r6`，`/usr/lib/os-release` 的
  `HOME_URL`、`SUPPORT_URL`、`BUG_REPORT_URL` 指向 GitHub 仓库/Issues，
  并重新生成 `7.4.0-dawnos` initramfs。
- 继承 r5 的 Ventoy 1.1.17/1.1.18、exFAT、initrd `ID_LIKE=debian` 启动修复；
  默认桌面仍为 KDE Plasma 6，内核 `7.4.0-dawnos`。

## 验证结果

- 构建 rootfs 内 `apt-get update` 成功从 GitHub Pages 取回仓库；`apt-get install`
  成功安装两个应用，`dpkg-query` 显示：
  - `dawnos-branding 1.0.0beta+r6 install ok installed`
  - `dawnos-island 1.0.0beta1+r5-1 install ok installed`
  - `dawnos-taskmanager 1.1.0+prism1-1 install ok installed`
- 最终 ISO 的 squashfs 内独立确认以上三个 dpkg 状态、APT 源、公钥、`os-release`、
  任务管理器 `APP_VERSION = "1.1.0"` 以及 `dawnos-taskmanager` 桌面入口。
- QEMU（UEFI + OVMF）：直接启动 ISO 进入 live KDE 桌面。
- QEMU 虚拟 Ventoy 1.1.18 U 盘：菜单只列出 `dawnos-1.0.0beta-r6-amd64.iso`，
  普通模式启动进入 live KDE 桌面。
- live 系统内：`dpkg-query` 看到三个已安装包；`dawnos-taskmanager --version` 输出 1.1.0；
  `apt-get update` 成功；从 GitHub Pages 重新安装 `dawnos-taskmanager 1.1.0+prism1-1` 成功；
  任务管理器在 r6 live 桌面实际启动。

## 资产

- `dawnos-1.0.0beta-r6-amd64.iso`（2,061,668,352 字节，约 1.92 GiB）
- `dawnos-1.0.0beta-r6-amd64.iso.sha256`
- `dawnos-1.0.0beta-r6-amd64.iso.sha256.asc`（GPG 分离签名）
- `dawnos-signing-key.asc`（ISO 发布公钥）
- `VERIFY-SIGNATURE.txt`

ISO SHA-256：

```text
dd329ccb1b0f9c7eca546c7886a2e31a17d900260e788cecd0000e0d420aa6cd
```

ISO 发布公钥指纹：`915C00A01D025131EBA12E9A603A7A43C4BE35C4`。
它只用于 ISO 清单签名，与 APT 仓库签名密钥 `23CE94A6B2F562FAD362EEDE526BAF0BE95C1856`
不同。

## 使用

1. 把 ISO 放入 Ventoy U 盘的数据分区。
2. 从 U 盘启动，在 Ventoy 菜单选择 `dawnos-1.0.0beta-r6-amd64.iso`。
3. 选择 **Boot in normal mode**。
4. 进入 live 桌面后，可从应用菜单启动 **DawnOS 任务管理器**；系统内已带 APT 源，
   直接运行 `sudo apt update && sudo apt upgrade` 即可更新破晓岛和任务管理器。

r6 的启动验证在 QEMU 完成；物理 U 盘由 r5 真机启动验证，r6 需要在目标机器上做最后一次
真机确认。r5 用户如尚未配置源，可先运行
[apt/install-dawnos-apt.sh](https://i0ls.github.io/dawnos/install-dawnos-apt.sh) 的引导。
