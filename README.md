# 书搭子（readbuddy）

把英文 EPUB 翻译成中英对照的静态网页：一段英文配一段中文，难词和重点表达放在右侧边注，每章末尾汇总复习，任何单词都能点开查意思；真正难读的句子有结构解析；还能生成英文朗读，边听边看。生成的网页用浏览器直接打开即可（包括 `file://`），也可以一键发布到 Cloudflare Pages 在手机上读。

![对照阅读：原文、译文和右侧难词边注](docs/images/reader.png)

| 长难句解析 | 听读模式 |
|---|---|
| ![长难句解析：结构分块、主干、逐层意思](docs/images/long-sentence.png) | ![听读模式：当前句高亮，底部播放条](docs/images/listen.png) |

## 使用须知

- 这是个人学英语的工具。翻译要调用大模型，**费用由你自己的 API 账户承担**；每次开跑前都会先估算并让你确认。
- 有版权的书只供自己阅读。发布到网上时务必按「发布到网上」第 4 步加访问限制，不要公开传播译文。
- 朗读默认用微软 Edge 朗读的非官方接口（[edge-tts](https://github.com/rany2/edge-tts)），免费但没有保证，可能限流或失效。也可以另起一个本地朗读引擎 Kokoro（见下面「本地朗读引擎 Kokoro」），不联网，但很慢、占 CPU。

## 前置条件

- Docker，以及 Docker Compose **2.24 或更新**（`compose.yml` 里用了 `env_file` 的 `required: false` 写法）。Linux、macOS 都可以；Windows 建议在 WSL2 里用。
- 一个大模型接口：Claude（官方或兼容 Anthropic 协议的中转），或 OpenAI 兼容接口。
- 开发容器（`./dev`）以 uid 1000 运行。Linux 上如果你的用户 uid 不是 1000（`id -u` 查看），容器会写不进 `data/`、`out/`：要么先 `mkdir -p data out && sudo chown 1000 data out`，要么把 `compose.dev.yml` 里的 `user: "1000:1000"` 改成你自己的 uid 和 gid。macOS 的 Docker Desktop 不受影响。

不用 Docker 也可以：Python 3.12 以上，`pip install .`，再装 spaCy 英文小模型（`pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl`），要合成 m4b 时另装 ffmpeg。之后把下文的 `./dev python -m readbuddy` 换成 `readbuddy`，数据目录用环境变量 `READBUDDY_DATA` 指定（默认 `./data`）。

## 快速开始

```bash
cp .env.example .env                         # 填上大模型凭据（见下）
docker compose -f compose.dev.yml build      # 构建开发镜像，第一次需要
./dev python -m readbuddy fetch-dict         # 下载 ECDICT 词库（约 63 MB）、短语表和 CEFR-J 词表，只需一次
./dev python -m readbuddy ping               # 测试大模型连接

# 找一本书试试，例如 Project Gutenberg 上公版的《傲慢与偏见》
mkdir -p books && curl -L -o books/pride.epub https://www.gutenberg.org/ebooks/1342.epub3.images
./dev python -m readbuddy translate books/pride.epub --dry-run              # 只看章节列表和费用预估
./dev python -m readbuddy translate books/pride.epub --chapters 2-3         # 先试两章
```

结果在 `out/pride/index.html`，用浏览器打开。想在网页上操作（上传、选章、看进度），见「网页界面」。

**大概花多少钱**：用默认模型（正文 claude-sonnet-5-5、专名和标题 claude-haiku-5-5），整本《傲慢与偏见》（约 71 万英文字符）预估翻译 $13~25，加上长难句解析再加 $3~5。试译两章通常不到 $1。实际以你的接口计费为准。

### 大模型凭据

凭据只从环境变量读，**不要写进仓库**。所有可用的变量和说明都在 [`.env.example`](.env.example) 里，复制成 `.env` 再填：

- **Claude**：填 `ANTHROPIC_API_KEY`（或 `ANTHROPIC_AUTH_TOKEN`）；走中转时再填 `ANTHROPIC_BASE_URL`。开发容器也会自动带上宿主机已有的这三个环境变量。
- **OpenAI 兼容接口**（newapi、one-api 等）：`READBUDDY_LLM_PROVIDER=openai`，填 `READBUDDY_LLM_BASE_URL`（要带 `/v1`）和 `READBUDDY_LLM_API_KEY`。**同时必须改 `READBUDDY_LLM_MODEL_LIGHT` 和 `READBUDDY_LLM_MODEL_HEAVY`**：默认值是 Claude 的模型名，别的接口里通常没有。不在内置价目表里的模型，费用预估只显示 token 数。
- **Jev**（`READBUDDY_JEV_*`）：作者自用的长难句打分接口，**一般不用配**。不配时由翻译模型完成判定和解析，功能一样，只是贵一点。

## 使用

```bash
./dev python -m readbuddy translate books/pride.epub --chapters 2-3   # 先试两章
./dev python -m readbuddy translate books/pride.epub                  # 整本书
./dev python -m readbuddy render out/pride/book.json                  # 只改了样式时重新生成网页，不花钱
./dev python -m readbuddy long books/pride.epub                       # 已经翻好的章节补做长难句解析（不重新翻译）
./dev python -m readbuddy audio out/pride                             # 已翻译的章节生成英文朗读（免费，edge-tts）
./dev python -m readbuddy publish out/pride                           # 阅读页连同朗读发布到 Cloudflare Pages（见下面「发布到网上」）
```

- 开跑前会先估算费用，确认后才开始（加 `--yes` 跳过确认，加 `--dry-run` 只估算）。
- Gutenberg 等版本常把书名页、序言放在目录第一项，试译前先用 `--dry-run` 看看章节列表再挑章。
- 每次 AI 调用都缓存在 `data/llm-cache/`，中断后重跑同一条命令会从断点继续；翻译失败的段落标为「待翻译」，下次运行自动补上。
- 结果在 `out/<书名>/`：打开 `index.html` 开始读；`report.json` 里有用量、待翻译和可疑段落。
- 翻译时默认顺带做长难句解析（加 `--no-long` 关掉）：程序先免费挑出候选句，再由 AI 判定、解析，宁缺毋滥，没有难句的章一句都不标。费用在预估里单独一行。阅读页里点句末的「析」展开解析，章末有「本章长难句」。
- `audio` 生成英文朗读：每章一个 mp3 和句子时间表；加 `--m4b` 再把所有已有音频的章节合成整本带章节的 `audio/book.m4b`（放手机里听）。阅读页顶栏点「朗读」进入听读模式：当前句高亮、跟着滚动，点词照常查词（声音不停），点句子左边的 ▶ 或查词弹窗里的「从这句读」从那里开始读，可调 0.75–1.5 倍速，空格暂停、← → 跳句；一章读完就停在这一章。`--voice en-GB-OliverNeural` 换音色（`--voice af_heart` 这样带下划线的是 Kokoro 的音色，要先配好 Kokoro；下次沿用；`--voice ai` 让 AI 按书的内容挑一个并说明理由），`--chapters` 只做几章（每章记自己的音色，只重做几章时换音色不影响别的章）。按段缓存在 `data/tts-cache/`，中断或新翻译了章节后重跑只补没做的。用的是微软 Edge 朗读的非官方接口，偶尔会限流（自动重试）。
- 翻译时加了 `--no-long` 的书，之后可以用 `long` 补做长难句：只处理已翻译、还没做过长难句的章节（`-o` 指向原来的输出目录，`--chapters` 可以只做几章），结果合并进 book.json 并重新生成网页。

## 网页界面

在网页上上传 EPUB、看章节清单和费用预估、勾选章节翻译、看进度、暂停或继续、直接阅读，以后再分次补翻。命令行照常可用。

```bash
mkdir -p data                       # 第一次启动前先建好（属主要是 uid 1000＝容器里的用户，不是的话 sudo chown 1000 data）；
                                    # 不建的话 docker 会建成 root 的，服务写不进去
docker compose up -d --build        # 常驻运行（restart: unless-stopped），dockge 里也可以直接用这个 compose.yml
```

- 只监听宿主机的 `127.0.0.1:8781`，没有登录。在自己电脑上用 SSH 端口转发访问：`ssh -L 8781:127.0.0.1:8781 <服务器>`，然后打开 http://127.0.0.1:8781 。
- 如果转发后用的不是 `127.0.0.1` / `localhost` 这个名字，要把它写进 `.env` 的 `READBUDDY_ALLOWED_HOSTS`（逗号分隔），否则会被拒绝。
- 大模型凭据和模型名只从 `.env` 读（和命令行同一份），网页上只显示、不修改。改了 `.env` 之后在仓库目录执行 `docker compose up -d`，compose 会自动重建容器、读到新值（`docker compose restart` 不会重新读 .env）。
- 数据都在 `./data`：词库和翻译缓存与命令行共用；每本书在 `data/books/<编号>/`（原书、预览、book.json、阅读页 `site/`）。第一次使用前先在「设置」里点「重建词库」，或运行 `./dev python -m readbuddy fetch-dict`。
- 同一时间只翻一本书，其余排队。「暂停」会等当前这一批翻完再停，已翻完的章节马上能读；服务重启时没跑完的任务显示「已中断」，点「继续」接着翻（已翻过的批次走缓存，不重复花钱）。
- 「开始翻译」上方的「同时解析长难句」默认勾上，长难句的候选数和预估费用单独一行。已经翻好的章节可以点「补做长难句解析」（只处理还没做过长难句的章节，同样可以暂停和继续）；章节表里做过的章节显示「长难句 N」。配置了 Jev 时，设置页显示它的主机名和模型名，「测试连接」一起测。
- 「下载阅读页 zip」得到的网页解开后用浏览器直接打开（`file://`）就能读。zip 不带朗读音频（太大）。
- 详情页的「有声 · 英文朗读」：勾上「只生成勾选的章节」就只做章节表里勾选的已译章节（章节表里有音频的章标「有声」），不勾就做全部已译章节；选音色（下拉框列出微软的全部美式和英式音色，按「适合读小说 / 对话风格 / 多语言版 / 通用 / 英式 / 童声」分组，带微软给的音色描述；配了 Kokoro 时再多一组 Kokoro 的 28 个英语音色，按官方等级排序；「试听」用这个音色读正文里的一句；
  「AI 推荐」让轻量模型根据书的内容挑一个并写理由，约 $0.01，之后默认选中）、「生成朗读」（有声任务单独排队，不挡别的书翻译；同一本书翻译和生成朗读不能同时做；可以「停止」，停下后再点接着做）。整本 m4b 按需合成：点「合成整本 m4b」（几分钟），好了再「下载」；
  之后有章节重新生成，旧的 m4b 自动作废，要的时候再合成一次。朗读的状态和翻译状态分开记；重新翻译后旧的音频保留，新翻的章节再点一次「更新朗读」。
- 详情页的「发布到网上」：见下一节。
- 开发时也可以直接在开发容器里起服务：`docker compose -f compose.dev.yml run --rm -p 127.0.0.1:8781:8781 dev python -m readbuddy serve --host 0.0.0.0`。

## 本地朗读引擎 Kokoro（可选）

[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)（开源权重，Apache 2.0）在本机合成，不联网、不会被限流，语气比 edge 的对话风格音色克制，适合沉重的书。代价是慢：4 核 ARM、没有 GPU 的机器上约比实时快 1.4 倍，一本 2.5 小时的书要合成近 2 小时。它跑在单独的容器里（镜像约 3GB，含 PyTorch 和模型），默认不启动：

```bash
docker compose --profile kokoro up -d --build     # 第一次构建要下载 PyTorch 和模型，几分钟到十几分钟
echo 'READBUDDY_KOKORO_URL=http://kokoro:8000' >> .env
docker compose up -d                              # 重启 web，让它读到新配置
docker compose exec kokoro python smoke.py        # 可选：冒烟测试
```

之后详情页的音色下拉框里多一组 Kokoro 音色（`af_heart` 等，标着官方等级，只有 `af_heart` 是 A，`af_bella` A-，`af_nicole`、`bf_emma` B-，其余多是 C、D），「AI 推荐」也会把它们算进候选。每本书选一个音色就选定了引擎；换引擎后这本书已生成的章节要重新生成。Kokoro 容器限制用 2 个 CPU（`compose.yml` 里的 `cpus` 和 `KOKORO_THREADS`），不影响网页。设置了地址却连不上时，生成或试听会报错「Kokoro 服务连不上」，不会悄悄换成 edge。设计见 [docs/design/2026-12-25-kokoro.md](docs/design/2026-12-25-kokoro.md)。

## 发布到网上（Cloudflare Pages）

把阅读页连同每章朗读传到 Cloudflare Pages（免费），手机上打开网址就能读、能听。本机的网页服务不用放到网上。

1. 在 Cloudflare 控制台建一个 API 令牌（My Profile → API Tokens → Create Token → Custom token），权限只给 **Account → Cloudflare Pages → Edit**。
2. 在 `.env` 里填 `CLOUDFLARE_API_TOKEN` 和 `CLOUDFLARE_ACCOUNT_ID`（控制台首页右侧的「账户 ID」），然后在仓库目录执行 `docker compose up -d`。可以在「设置」里点「测试连接」。
3. 在书的详情页点「发布…」：第一次会弹确认框，项目名默认是书的编号，可以改（小写字母、数字、连字符，最多 58 个字符），**发布后不能再改**。命令行用 `./dev python -m readbuddy publish out/<书名>`，第一次会先显示摘要再问 y/N，`--project` 换项目名，`--yes` 不问。
4. **发布后任何拿到网址的人都能看。** 只给自己看的话，在 Cloudflare 控制台 Zero Trust → Access → Applications 给这个网址加一条规则，只允许你的邮箱登录（免费）。有版权的书一定要这样做。

- 每本书一个 Pages 项目，网址一般是 `https://<项目名>.pages.dev`。名字被别人占用时 Cloudflare 会加后缀，以发布结果里的网址为准。
- 只传有变化的文件：补翻了几章或者补做了朗读，再点「重新发布」很快。本地比线上新时，详情页会提示可以重新发布。
- 上传的是离线版的阅读页（没有「返回书架」链接）、图片和每章朗读。不带整本 m4b，它太大。Pages 单个文件最大 25 MB，按现在的音质，一章朗读超过约 73 分钟就会超过；超过的章照常发布，只是不带朗读，章节表里会标「音频超过 25 MB，发布时不带」。
- 发布不排在翻译任务后面，点了马上开始。但这本书有任务在排队或进行中时不能发布，发布时这本书也不能开始别的任务。
- 程序不会删除线上的项目。删除本地的书也不影响线上，要下线就去 Cloudflare 控制台删项目。
- 直接调 Pages 的上传接口，不用 wrangler，理由见 `docs/adr/0002-pages-direct-upload-api.md`。

## 开发

```bash
./dev pytest -q
```

设计文档、决策记录和调研见 [`docs/`](docs/README.md)。

## 数据来源

- 词典：[ECDICT](https://github.com/skywind3000/ECDICT)（MIT）。
- 短语定级用到 PHRASE List（`data/phrase-list.tsv`，由 `fetch-dict` 从 [Norbert Schmitt 的网站](https://www.norbertschmitt.co.uk/)下载）：Martinez, R., & Schmitt, N. (2012). A Phrasal Expressions List. *Applied Linguistics*, 33(3), 299–320.
- 单词等级用到 CEFR-J 词表（`data/cefrj.csv`，由 `fetch-dict` 从 [olp-en-cefrj](https://github.com/openlanguageprofiles/olp-en-cefrj) 下载）：The CEFR-J Wordlist Version 1.5. Compiled by Yukio Tono, Tokyo University of Foreign Studies.
- 词频分档用 [wordfreq](https://github.com/rspeer/wordfreq)，它的数据按 CC BY-SA 4.0 授权。
