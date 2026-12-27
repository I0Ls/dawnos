# ISO 发布签名

每个 ISO 的 SHA-256 清单都带有 DawnOS Release Signing 密钥的 GPG 分离签名。
同一个公钥用于 r5 与 r6：

- 公钥指纹：`915C00A01D025131EBA12E9A603A7A43C4BE35C4`
- 名称：`DawnOS Release Signing <dawnos@localhost>`
- 该密钥**不同于** APT 仓库密钥（指纹 `23CE94A6B2F562FAD362EEDE526BAF0BE95C1856`）

| 版本 | 目录 | ISO SHA-256 |
|---|---|---|
| r6（当前） | `r6/` | `dd329ccb1b0f9c7eca546c7886a2e31a17d900260e788cecd0000e0d420aa6cd` |
| r5 | `r5/` | `8583c1af5bdf6ae3416a4d01ebb14d5325110620f994b86afd0696dcfcc5a59e` |

验证方法见对应目录的 `VERIFY-SIGNATURE.txt`。GitHub Release 附件也包含同样的签名材料。
