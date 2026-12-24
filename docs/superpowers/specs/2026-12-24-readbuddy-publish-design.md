# readbuddy · 发布到 Cloudflare Pages 设计文档

日期：2026-12-24
状态：已实现（`src/readbuddy/publish.py`，命令行 `readbuddy publish`，网页详情页「发布到网上」、设置页「发布」）

## 1. 目标

把生成好的阅读页（中英对照网页 + 每章英文朗读）发布到 Cloudflare Pages，手机、别的电脑上直接打开网址就能读、能听。
本机的网页服务照旧只在本机跑，只把静态的阅读页传上去。

## 2. 已定决策

| # | 项 | 决定 |
|---|---|---|
| Q1 | 组织 | 每本书一个 Pages 项目（`<项目名>.pages.dev`），各自发布、各自设访问权限 |
| Q2 | 私密 | 由用户在 Cloudflare 控制台给项目设 Access（邮箱登录）；程序只上传，界面上提示「记得设 Access」 |
| Q3 | 上传方式 | Python（httpx）直接调 Pages 的 Direct Upload 接口，不装 Node/wrangler（镜像小）；理由和代价见 `docs/adr/0002-pages-direct-upload-api.md` |
| Q4 | 入口 | 核心逻辑在 `publish.py`；命令行 `readbuddy publish`；网页详情页「发布到网上」 |
| Q5 | 内容 | 阅读页 + 每章 mp3 和句子时间表；**不带**整本 m4b（多半超过单文件 25 MiB） |
| Q6 | 触发 | 只手动发布；本地比线上新时详情页提示「有更新，可以重新发布」 |
| Q7 | 书架链接 | 不直接传 `site/`：在临时目录用 `shelf=''` 重新生成一份（同离线 zip），复制图片和音频后上传 |
| Q8 | 项目名 | 默认 = 书的编号（不合规的字符换成 `-`，截到 58 个字符、去掉结尾的 `-`）；第一次发布要用户确认（可改），之后固定，记在 meta.json；项目不存在就自动建；网址以接口返回的 `subdomain` 为准（重名时 Cloudflare 会加后缀） |
| Q9 | 凭据 | `.env` 的 `CLOUDFLARE_API_TOKEN`（权限只要 Account → Cloudflare Pages → Edit）、`CLOUDFLARE_ACCOUNT_ID`；设置页显示是否已配置，可「测试连接」；没配置时发布按钮灰掉 |
| Q10 | 执行 | 网页上的发布不进翻译队列，单独起线程马上做；这本书有任务在排队或进行中时不让发布，发布中也不让这本书开始新任务、不让删除 |
| Q11 | 「有更新」 | 比较 `book.json`、`site/audio/` 里文件的最新修改时间和上次发布时间，不逐个算哈希 |
| Q12 | 下线 | 不做「删除线上项目」；删除本地的书也不动线上 |
| Q13 | 依赖 | 新增 `blake3`（和 wrangler 算一样的文件哈希） |
| Q14 | 超大音频 | 单章 mp3 超过 25 MiB（48 kbps 约 73 分钟）：照常发布，这一章不带音频（页面上就没有「朗读」）；章节表、确认框、发布结果都提示 |
| Q15 | 确认框 | 只第一次发布弹：项目名（可改）、要上传的章数和有音频的章数、总大小、会跳过的音频、Access 提示；以后点一下直接发 |
| Q16 | 命令行确认 | 第一次发布（没有记下的项目名、也没给 `--project`）先显示同样的摘要再问 y/N，`--yes` 跳过 |
| Q17 | ADR | 记下「直接调接口、不用 wrangler」以及没确认过的几点 |
| Q18 | 验证 | pytest 用假的 Cloudflare 接口（httpx.MockTransport）；交付前用真令牌发布一次现有的书 |

## 3. 上传流程（照 wrangler `pages deploy`）

1. `GET /accounts/{acct}/pages/projects/{name}`；不存在（错误码 8000007 / 404）就 `POST /accounts/{acct}/pages/projects` `{"name", "production_branch": "main"}`。
2. `GET .../projects/{name}/upload-token` → JWT（后面三步用它，不用 API 令牌）。
3. 每个文件的哈希 = `blake3(base64(内容) + 扩展名去掉点).hex()[:32]`；`POST /pages/assets/check-missing` `{"hashes"}` → 服务器没有的。
4. 缺的文件按大小从大到小分桶（每桶原始字节 ≤ 40 MiB、≤ 2000 个），`POST /pages/assets/upload` `[{"key", "value": base64, "metadata": {"contentType"}, "base64": true}]`。
5. `POST /pages/assets/upsert-hashes` `{"hashes": 全部}`（失败只记一笔，不中断）。
6. `POST .../projects/{name}/deployments`，multipart 文本字段 `manifest` = `{"/路径": 哈希}` → 部署（生产分支）。

JWT 过期（`exp` 已过、401 或错误码 8000013）就重新换一个再试；网络错误和 5xx 退避重试（2^n 秒，最多 5 次）。

## 4. 存放

- 网页：meta.json 的 `publish`：`project`、`url`、`at`（上次成功发布的时间）、`state`（running / done / error）、`message`、`progress`、`skipped`（不带音频的章）、`files`、`uploaded`。
- 命令行：输出目录里的 `publish.json`（`project`、`url`、`at`）。
