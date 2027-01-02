# APT 仓库与更新

DawnOS 自研应用（破晓岛、任务管理器）通过标准 Debian APT 仓库更新。仓库是**静态、只读、
无登录**的，放在 GitHub Pages；ISO 等大文件放在 GitHub Releases。

## 地址

```text
https://i0ls.github.io/dawnos/apt
```

- GitHub Pages 源：`main` 分支的 `/docs` 目录。
- `docs/.nojekyll` 关闭 Jekyll 处理，确保 `.deb`、`Packages.gz`、`InRelease` 原样提供。
- 客户端必须使用 HTTPS，密钥固定为 `/etc/apt/keyrings/dawnos-archive-keyring.gpg`。

## 已安装 DawnOS 的一次性接入

> r6 ISO 已经内置本仓库的公钥与 `sources.list`，并预装了破晓岛和任务管理器；
> 从 r6 开始可以直接 `sudo apt update && sudo apt upgrade`。下面的接入步骤用于 r5 及更早的系统。

```bash
curl -fsSLO https://i0ls.github.io/dawnos/install-dawnos-apt.sh
sudo sh install-dawnos-apt.sh --install
```

脚本会：

1. 优先使用同目录的公钥；否则从仓库 HTTPS 下载；
2. 校验公钥的完整 SHA-256；
3. 写入 `/etc/apt/keyrings/dawnos-archive-keyring.gpg`；
4. 写入 `/etc/apt/sources.list.d/dawnos.list`；
5. 执行 `apt-get update`，带 `--install` 时安装/升级两个应用。

生成的源：

```text
deb [arch=amd64 signed-by=/etc/apt/keyrings/dawnos-archive-keyring.gpg] https://i0ls.github.io/dawnos/apt stable main
```

手工配置时执行：

```bash
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://i0ls.github.io/dawnos/apt/dawnos-archive-keyring.gpg \
  -o /etc/apt/keyrings/dawnos-archive-keyring.gpg
echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/dawnos-archive-keyring.gpg] https://i0ls.github.io/dawnos/apt stable main' \
  | sudo tee /etc/apt/sources.list.d/dawnos.list
sudo apt-get update
```

公钥信任锚 SHA-256：
`786f9883ae7a14e23e2029d04ab7770433d0ef449e55465cdb9129ae948931fd`。

## 包与版本

| 包 | 当前版本 | 内容 |
|---|---|---|
| `dawnos-island` | `1.0.0beta2+r6-1` | 破晓岛（`/opt/dawnos/island`、`/usr/local/bin/dawn-island`）；含“检查更新” |
| `dawnos-taskmanager` | `1.1.0+prism1-1` | 任务管理器（`/opt/dawnos/taskmanager`、`/usr/bin/dawnos-taskmanager`） |

仓库保留破晓岛 `1.0.0beta1+r5-1` 与任务管理器 `1.0.0+prism1-1` 用于回滚；`Packages` 同时索引四个
`.deb`，APT 默认选择版本号更高的破晓岛 1.0.0beta2 与任务管理器 1.1.0。

签名仓库密钥：

- 名称：`DawnOS APT Repository Signing <apt@dawnos.local>`
- 指纹：`23CE94A6B2F562FAD362EEDE526BAF0BE95C1856`
- 公钥：`docs/apt/dawnos-archive-keyring.gpg` 与 `.asc`
- 私钥**不在仓库中**，只保存在发布者本机；不要提交 `.gnupg`。

验证签名仓库：

```bash
curl -fsSLO https://i0ls.github.io/dawnos/apt/dawnos-archive-keyring.gpg
curl -fsSLO https://i0ls.github.io/dawnos/apt/dists/stable/InRelease
gpgv --keyring ./dawnos-archive-keyring.gpg InRelease
```

## 发布新版本

1. 修改 `taskmanager/` 或 `island/`。界面/应用版本在源码 `APP_VERSION`；
   Debian upstream 版本在 `apt/build-deb.py` 的 `SPECS[..]["upstream"]`（任务管理器当前 `1.1.0+prism1`）。
2. 只修 bug 时增大 revision；新上游版本则更新 `upstream`：

   ```bash
   python3 apt/build-deb.py --package dawnos-taskmanager --revision 2
   ```
3. 使用**本机私钥**签名并刷新仓库（Linux 上）：

   ```bash
   GNUPGHOME="$HOME/dawnos-apt-key" \
   python3 apt/publish-apt-repo.py --repo docs/apt \
     --gpg-key 23CE94A6B2F562FAD362EEDE526BAF0BE95C1856
   ```

   `apt/dist/` 放当前要发布的包；旧版本会保留在 `docs/apt/pool`，并被继续索引。
4. 本地独立验收：

   ```bash
   python3 apt/verify-repo.py --repo docs/apt
   ```

   它会解包 `.deb`、逐个核对 MD5 与 `md5sums`、检查 `Packages`/`Packages.gz` 的
   size/SHA-256、`Release` 的四组摘要以及 `InRelease`/`Release.gpg` 的 GPG 签名。
5. 提交并推送 `main`。GitHub Pages 会自动从 `/docs` 发布，通常 1–2 分钟生效。
6. 客户端执行 `sudo apt update && sudo apt upgrade`。

破晓岛 beta2 的“设置 → 关于 → 检查更新”读取的就是本仓库的 `Packages` 索引。它只检查并提示，
不会在后台自动安装；在已配置本源的 DawnOS 上可用
`sudo apt update && sudo apt install --only-upgrade dawnos-island` 实际升级。

GitHub Actions 的 `tests` 工作流会在每次 push/PR 上运行任务管理器测试、安装器测试和
`apt/verify-repo.py --repo docs/apt`。

## ISO Release

ISO 不放进 Git。当前 Release：

```text
https://github.com/I0Ls/dawnos/releases/tag/v1.0.0beta-r6
```

发布下一个 ISO 时创建同名标签和 Release，上传 ISO 与 `.sha256` 文件即可；
GitHub Release 的单文件上限是 2 GiB，当前 r6 ISO 约 1.92 GiB。
