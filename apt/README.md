# DawnOS APT 工具

本目录把破晓岛和任务管理器打包为 Debian 软件包，并生成、签名、验证一个静态 APT 仓库。
仓库地址：<https://i0ls.github.io/dawnos/apt>；完整使用和发布流程见
[docs/APT.md](../docs/APT.md)。

## 文件

| 文件 | 作用 |
|---|---|
| `build-deb.py` | 纯 Python（无 dpkg-deb 依赖）生成 ar + control/data.tar.gz 的标准 `.deb` |
| `publish-apt-repo.py` | 复制 `.deb` 到 pool，生成 Packages(.gz)、Release，并用 GPG 生成 InRelease/Release.gpg |
| `verify-repo.py` | 独立验收：解包 payload、核对 md5sums、索引大小/哈希、四组 Release 摘要和 GPG |
| `install-dawnos-apt.sh` | 客户端一次性配置公钥、sources.list 并可选安装 |
| `dist/` | 当前发布的 `.deb`（任务管理器和破晓岛） |
| `build/` | 打包暂存目录（忽略，不提交） |

## 构建

```bash
python3 apt/build-deb.py --package all
```

当前版本：

- `dawnos-island_1.0.0beta1+r5-1_all.deb`
- `dawnos-taskmanager_1.1.0+prism1-1_all.deb`

单个包：`--package dawnos-island` 或 `--package dawnos-taskmanager`；
`--revision N` 增加 Debian revision。新上游版本需修改 `SPECS[...]["upstream"]` 或使用
`--island-version` / `--taskmanager-version` 传入完整的 Debian 版本。

## 创建或刷新已签名仓库

```bash
GNUPGHOME="$HOME/dawnos-apt-key" \
python3 apt/publish-apt-repo.py --repo docs/apt \
  --gpg-key 23CE94A6B2F562FAD362EEDE526BAF0BE95C1856
```

`publish-apt-repo.py` 会把 `apt/dist` 下的包加入 `--repo` 的 pool，保留旧版本，然后重建索引。
仓库私钥必须保存在本机并排除在 Git 之外。没有私钥时可用 `--no-sign` 仅做测试，不能用于正式客户端。

## 验证

```bash
python3 apt/verify-repo.py --repo docs/apt
```

成功时输出 `ALL CHECKS PASSED`。CI 也会运行这个检查；测试需要 `gpg`/`gpgv`。

## 客户端接入

从 GitHub 获取脚本后：

```bash
curl -fsSLO https://raw.githubusercontent.com/I0Ls/dawnos/main/apt/install-dawnos-apt.sh
sudo sh install-dawnos-apt.sh --install
```

也可以显式传入仓库 URL。脚本会校验公钥 SHA-256，并拒绝不匹配的 keyring。

## 当前 `.deb` 的 SHA-256

- `dawnos-island_1.0.0beta1+r5-1_all.deb`：
  `b4f5827a16e80d6e16e3f0392a7662321d67f87fe33b761353f5fe46de1aeb49`
- `dawnos-taskmanager_1.1.0+prism1-1_all.deb`：
  `f7bac3ca6e0f86d359bf18b4b9a407c3c54838f4821ac7ada319d22ea49f1474`
