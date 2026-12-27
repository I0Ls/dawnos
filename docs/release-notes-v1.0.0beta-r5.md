# DawnOS 1.0.0beta (Prism) r5

这是 DawnOS 的 U 盘 / Ventoy live 启动兼容修复版本。

## 修复内容

- 在 initrd 中内置 DawnOS 的 `/etc/os-release`，并将 `ID_LIKE` 设置为 `debian`，
  使 Ventoy 和历史版本的 casper 镜像识别路径能够正确识别 DawnOS。
- 在 initramfs 中加入 `exfat.ko`，并为 casper 的 `is_supported_fs` 增加 exFAT 支持，
  修复从 exFAT Ventoy 数据分区启动时找不到 live medium 的问题。
- 重新生成 `7.4.0-dawnos` 内核对应的 initramfs，重建并签名 ISO。

## 验证

- QEMU：Ventoy 1.1.17、1.1.18 UEFI runtime 下均可进入 DawnOS live Plasma 桌面。
- 目标 ThinkPad 真机：U 盘 / Ventoy 普通模式启动到桌面。
- 桌面包含破晓岛、DawnOS 安装器、Firefox 等应用。

## 资产

- `dawnos-1.0.0beta-r5-amd64.iso`（2,061,643,776 字节）
- `dawnos-1.0.0beta-r5-amd64.iso.sha256`
- `dawnos-1.0.0beta-r5-amd64.iso.sha256.asc`（对 SHA-256 清单的 GPG 分离签名）
- `dawnos-signing-key.asc`（ISO 发布公钥）
- `VERIFY-SIGNATURE.txt`（验签步骤）

SHA-256：

```text
8583c1af5bdf6ae3416a4d01ebb14d5325110620f994b86afd0696dcfcc5a59e
```

ISO 发布公钥指纹：`915C00A01D025131EBA12E9A603A7A43C4BE35C4`。
该密钥只用于 ISO 清单签名，与 APT 仓库签名密钥 `23CE94A6B2F562FAD362EEDE526BAF0BE95C1856` 不同。

## 使用

1. 把 ISO 放入 Ventoy U 盘的数据分区。
2. 从 U 盘启动，在 Ventoy 菜单选择 `dawnos-1.0.0beta-r5-amd64.iso`。
3. 选择 **Boot in normal mode**。
4. 进入 live 桌面后，可运行 **DawnOS 安装器** 把系统安装到硬盘。

系统为 beta 版本，升级前请备份重要数据。应用更新可通过
[签名 APT 仓库](https://i0ls.github.io/dawnos/apt) 完成，详见
[APT 文档](https://github.com/I0Ls/dawnos/blob/main/docs/APT.md)。
