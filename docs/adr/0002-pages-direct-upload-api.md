# 发布到 Cloudflare Pages：直接调上传接口，不用 wrangler

发布阅读页（`publish.py`）用 httpx 直接发 `wrangler pages deploy` 会发的那几个请求，镜像里不装 Node.js 和 wrangler。原因是镜像小，wrangler 连 Node 要多一百多 MB；另外凭据只从 `.env` 读，和大模型凭据一样，不用再管一套 wrangler 的登录状态。

请求顺序、文件哈希、分桶上限、重试都照 wrangler 的源码（`cloudflare/workers-sdk` 仓库的 `packages/wrangler/src/pages/` 下的 `upload.ts`、`deploy.ts`、`constants.ts`，以及 `packages/workers-utils/src/asset-hash.ts`）。哈希是 `blake3(base64(内容) + 扩展名).hex()[:32]`，测试里的期望值用 wrangler 用的 blake3-wasm 核对过。

## Considered Options

- **镜像里装 wrangler**：官方维护，Cloudflare 改了接口它会跟着改。代价是镜像变大，还要固定版本、定期升级。
- **Cloudflare 的 GitHub Action 或 CI 发布**：书和音频都在本机，不进仓库（`data/` 在 .gitignore 里），走不通。

## Consequences

- 上传那组接口（`/pages/assets/check-missing`、`upload`、`upsert-hashes`）Cloudflare 没有正式写进文档，是 wrangler 内部在用。哪天它改了，发布就会报错，要回去读 wrangler 的源码对照着改。建部署（`POST .../deployments`）和建项目是有文档的。
- 没能确认的几点：上传 JWT 多久过期（`publish.py` 按 `exp` 判断，过期、401 或错误码 8000013 时重新换）；服务器会不会校验哈希（所以哈希不换成别的算法）；项目名上限 58 个字符、重名时 subdomain 会加后缀（这两条只有第三方的说法）。网址一律以接口返回的 `subdomain` 为准。
- Pages 对 Range 请求一律回整个文件（200，不回 206）。2026-12-24 实测：Chrome 和 iPhone Safari 都能正常播放每章 mp3，也能跳到任意一句，所以播放器不用改。
- 新增 Python 依赖 `blake3`（有现成的 arm64、x86_64 安装包，不用编译）。
- 阅读页里内嵌的词典数据里有 wordfreq 的词频档（CC BY-SA 4.0，见 0001）。按约定，发布出去的书用 Cloudflare Access 设成只有自己能看，不算对外分发。如果改成公开发布，要重新看授权。
