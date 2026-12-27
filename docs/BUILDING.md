# 构建与验证

本仓库包含 DawnOS 各阶段的构建脚本。**它不是从空白机器一键重现 ISO 的流水线**：
r5 的构建依赖 Ubuntu 26.04 开发机、已准备的 rootfs、定制内核和 `~/dawnos` 下的中间产物。
脚本已经去除个人用户名和挂载盘路径，默认路径为 `$HOME/dawnos/...`，可用环境变量覆盖。

## 1. 任务管理器（最简单）

Linux 依赖：`python3-pyqt6`、`python3-psutil`（建议 `fonts-noto-cjk`）。

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s taskmanager/tests -v
QT_QPA_PLATFORM=xcb python3 taskmanager/taskmanager.py
```

Windows 开发预览可用任意带 PyQt6、psutil 的 Python 3.12；测试同样使用 `QT_QPA_PLATFORM=offscreen`。

## 2. APT 包与仓库

`apt/build-deb.py` 只用 Python 标准库，在 Windows/Linux 上都能生成标准 Debian `ar` 包：

```bash
python3 apt/build-deb.py --package all
```

产物在 `apt/dist/`。签名发布、更新版本号与 GitHub Pages 部署见 [APT.md](APT.md)。

## 3. 安装器测试

```bash
python3 -m unittest discover -s tests -v
```

`tests/test_installer.py` 覆盖安装器辅助逻辑。真正写 loop/分区需要 root 和
`main-tools/test-install-loop.sh` 中的工具（`parted`、`mkfs.*`、`rsync`、`grub-install` 等）。

## 4. 重建 ISO

### r6（当前发布版）

r6 在 r5 的已验证 rootfs 上只做增量修改：

- `dawnos-branding` 升级为 `1.0.0beta+r6`，`/usr/lib/os-release` 的首页/支持/缺陷地址指向 GitHub，
  并重新生成 `7.4.0-dawnos` initramfs；
- 预置 `https://i0ls.github.io/dawnos/apt` 的 APT keyring 与 `sources.list.d/dawnos.list`；
- 通过该 GitHub Pages 仓库安装 `dawnos-taskmanager 1.1.0+prism1-1` 和
  `dawnos-island 1.0.0beta1+r5-1`，两者由 dpkg 管理；
- 原 r5 rootfs 和 r5 ISO 保持不动，r6 使用独立的 `~/dawnos/rebuild-r6`。

入口脚本（在 Ubuntu 26.04 开发机上、普通用户执行；需要 `unshare -r` 用户命名空间）：

```bash
sudo apt-get install -y dpkg-dev fakeroot squashfs-tools grub-common \
  grub-pc-bin grub-efi-amd64-bin xorriso mtools dosfstools e2fsprogs python3

bash rebuild/prepare-r6.sh   # 复制 r5 rootfs，装 r6 品牌包、APT 源和两个应用
bash rebuild/repack-r6.sh    # 压 squashfs、组装 hybrid ISO
```

前提布局（默认 `DAWNOS_BASE=$HOME/dawnos`）：

```text
~/dawnos/
├── rebuild-r5/
│   ├── rootfs/                    r5 rootfs（只读来源，不会被修改）
│   └── iso-root/                  r5 ISO 启动树（boot/、EFI/ 等）
└── rebuild-r6/
    ├── rootfs/                    由 prepare-r6.sh 从 r5 复制并增量配置
    ├── original-nonroot-owners.tsv  r5 的非 root 属主清单（用于 fakeroot）
    └── out/                        最终 ISO 与 SHA-256
```

`prepare-r6.sh` 会构建品牌包、写入 keyring/sources.list，并在 rootless chroot 中运行
`dpkg -i`、`update-initramfs -u -k 7.4.0-dawnos`、`apt-get update` 和
`apt-get install dawnos-taskmanager dawnos-island`。`repack-r6.sh` 会检查这三个包的
dpkg 登记状态，随后在 fresh `fakeroot` 中恢复原始非 root 属主、以 zstd 15 压缩
`filesystem.squashfs`，复用 r5 ISO 启动树，替换内核/initrd/squashfs，重算 `md5sum.txt`，
用 `grub-mkrescue` 生成 BIOS+UEFI hybrid ISO。

输出：`~/dawnos/rebuild-r6/out/dawnos-1.0.0beta-r6-amd64.iso` 与同名 `.sha256`。

### r5（上一代基线）

入口：`rebuild/repack-r5.sh`。脚本在 `fakeroot` 中恢复原始非 root 属主、以 zstd 15 压缩
`filesystem.squashfs`，复用 r2 ISO 暂存树的 GRUB/EFI 启动文件，替换 7.4 内核/initrd/squashfs，
重算 `md5sum.txt`，用 `grub-mkrescue` 生成 BIOS+UEFI hybrid ISO。

前提布局（默认 `DAWNOS_BASE=$HOME/dawnos`）：

```text
~/dawnos/
├── rebuild-r2/iso-root/          r2 ISO 启动树（boot/、EFI/ 等）
└── rebuild-r5/
    ├── rootfs/                   已安装 7.4.0-dawnos 内核、initrd、KDE、安装器、破晓岛、品牌包
    └── original-nonroot-owners.tsv  打包前的非 root 属主清单
```

还需要 r2 的 `original-nonroot-owners.tsv` 等历史中间产物；这些大文件不在 Git 仓库中，
需要从上一代构建目录保留。`rebuild/rebuild-r2.sh` 可以从初始 ISO 恢复 r2 rootfs。

在 Ubuntu 26.04 开发机上安装依赖（脚本不修改宿主机根分区）：

```bash
sudo apt-get install -y fakeroot squashfs-tools grub-common grub-pc-bin \
  grub-efi-amd64-bin xorriso mtools dosfstools e2fsprogs python3
bash rebuild/repack-r5.sh
```

r5 脚本会根据 `rootfs/boot/vmlinuz-7.4.0-dawnos`、安装器文件和 r2 启动树做前置检查。
输出在 `~/dawnos/rebuild-r5/out/dawnos-1.0.0beta-r5-amd64.iso`，同时写入 `.sha256`。

### 更早的构建阶段

| 脚本 | 用途 |
|---|---|
| `build/build-kernel.sh` | 在 `$HOME/linux-7.2.12` 内核源码上统一版本/补丁并构建；早期 S0 脚本 |
| `build/bootstrap.sh` | 建立可启动的最小 Ubuntu rootfs（S1） |
| `build/install-desktop.sh` | 向 S1 rootfs 安装 KDE Plasma 6、SDDM、PipeWire 等 |
| `build/make-image.sh` | 把 rootfs 写入 GPT/EFI/ext4 磁盘镜像；用于 QEMU/安装循环测试 |
| `main-tools/integrate-rootfs.sh` | 把旧内核升级到 7.3.3、安装破晓岛/安装器/品牌（历史阶段） |
| `main-tools/build-iso.sh` | 在准备好的 rootfs 上安装 casper、生成 initrd/squashfs/hybrid ISO |
| `main-tools/debug-live.sh`、`fix-iso-initrd.sh`、`fix-live-password.sh` | live 启动调试与 initrd 修复 |
| `main-tools/sign-iso.sh` | 对 ISO 的 SHA-256 清单做 GPG 分离签名；需要自己的发布密钥 |
| `main-tools/test-install-loop.sh` | 用 loop 设备验证安装引擎（需 root） |

这些脚本保留的是各阶段的真实做法；不同版本的默认内核号、包名和 `~/dawnos` 中间目录可能不同。
完整的内核源码补丁与 Ubuntu 软件包准备不在本 Git 历史中，ISO 产物则通过 Releases 提供。

## 5. 处理后的路径约定

- 源码/脚本不再包含原作者用户名、内部主机名、内网 IP 或挂载盘绝对路径。
- `rebuild/` 中的脚本从仓库根定位 `installer/`、`rootfs-patch/`；`main-tools/` 中需要仓库资源的
  路径也通过脚本自身位置推导。
- `ROOT`、`BASE`、`DAWNOS_BASE` 等仍可用环境变量覆盖，便于把构建树放在任意位置。
