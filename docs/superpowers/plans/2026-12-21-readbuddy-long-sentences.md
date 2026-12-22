# 书搭子（readbuddy）v2.1 长难句解析 Implementation Plan

> **执行方式：** 从 `main` 开一个新分支（如 `feat/long-sentences`），由**一个子代理按顺序做完 Task 1~11**：每个任务照步骤先写测试、确认失败、再写实现，跑**全部**测试通过后提交，然后才做下一个；不并行、不跳步、不合并任务。11 个任务都提交后，对整个分支（`main..HEAD`）做**一次** `code-review`，按结论改完再合并。Task 12 是实测（真的调用大模型和 Jev，会花钱），由主控手动做，不派给子代理。步骤用复选框（`- [ ]`）跟踪。

**Goal:** 先修两处会影响长难句初筛和边注的老问题（章首花体首字母丢字母；单词等级偏高），再给真正难读的英文句子做 B 方案解析（结构分块着色、主干、逐层意思、难点、怎么读懂）：翻译时顺带做，已经翻好的书可以补做（命令行 `long`、网页「补做长难句解析」）；宁缺毋滥，没有难句就一句都不标，也不设上限。

**Architecture:** ⓪ 顺带修复（Task 1~3）：`extract.py` 把段首「替代文字是单个字母」的花体首字母图片拼回正文；`ecdict.Dictionary.level` 改成考试标签、CEFR-J、wordfreq 取较低的一档（ADR 0001），AI 补充的注释词先还原成原形再定级；`enrich.finalize` 每次重新生成阅读页时按现在的规则重算全书单词等级（不花钱）。① `sentences.py`：在 `nlp.analyze` 已有的那一遍 spaCy 里顺手给每句算指标、认 11 种结构（否定倒装含 Only + 状语），选出**候选句**写进 `Para.lscand`（不写进 book.json）。② `jev.py`：可选的 Jev 逐句判定，一个请求问 worth（朴素问法 W0）和 level（分级描述 L2）两个问题，综合分 =（worth + score ÷ 4）÷ 2 ≥ 0.46 才算值得（httpx，最多 4 个请求同时在路上，结果进 `llm-cache/`，单句失败改由主模型判定，连续失败 5 次后本次任务不再请求）。③ `longsent.py`：候选句按章分批（每批 ≤8 句）交给主模型（heavy）判定并讲解，或只讲解 Jev 判为值得的句子（讲解时主模型仍可以说「否」）；程序校验 `chunks` 拼回原句，结果写进 `Para.analyses`，章节记 `Chapter.long=True`。④ `render.py` + `reader.js/css`：句末「析」按钮、服务端生成的**解析**面板（逐层意思带「作用」小标签）、章末「本章长难句」。⑤ `cost.estimate_long`：按候选数单独估算。⑥ `pipeline.run(long=…, judge=…)` 翻完接着做；`pipeline.run_long` **补做**（只处理已翻译、`long=False` 的章节）。⑦ 命令行 `translate --no-long`、新子命令 `long`；网页任务 `kind=long`、勾选项、补做按钮、章节表「长难句 N」、设置页显示 Jev 和 CEFR-J 词表。

**Tech Stack:** 同前几版：Python 3.13、pydantic 2、spaCy 3.8 + `en_core_web_sm`、anthropic SDK 1.x、httpx（Jev 用，已是依赖）、FastAPI、pytest；前端原生 HTML/CSS/JS。**只新增一个依赖 `wordfreq>=3.1`**（单词词频分档，数据随包安装、不连网；数据授权 CC BY-SA 4.0）。CEFR-J 词表是数据文件，由 `fetch-dict` / 网页「重建词库」下载到 `data/cefrj.csv`。

**依据：**
- 规格 `docs/superpowers/specs/2026-12-21-readbuddy-long-sentences-design.md`（v2.1：§3.3 候选条件、§4.1 Jev 判定、§4.2 主模型判定和讲解、§5 数据、§6 网页显示、§9 顺带修复）；已认可的样例页 `mockup/long-sentence.html`（阅读页的类名 `ls`、`panel`、`ck main/sub/mod/ins`、`legend`、`trunk`、`layers`、`point`、`how` 和配色都照它来）。
- 单词定级的决策 `docs/adr/0001-cefrj-first-word-levels.md`；术语 `GLOSSARY.md`（**候选句**、**长难句**、**解析**、**补做**、**等级**，代码注释、提示词和界面文案都照它用词）。
- 实验和校准：`docs/research/2026-12-21-long-sentence-judging.md`（问法原文在 `docs/research/2026-12-21-long-sentence-judging-prompts.py` 的 `W0`、`L2`）、`docs/research/2026-12-21-pride-calibration.md`（阈值 0.46、初筛加「≥25 词且 ≥1 个从句」、首字母 bug）、`docs/research/2026-12-21-pride-external-long-sentences.md`。

## Global Constraints

- 宿主机没有 pip，**所有 Python 命令都在开发容器里跑**：`./dev <命令>`（例：`./dev pytest -q`、`./dev python -m readbuddy ...`）；`./dev` 只挂载项目目录。宿主机有 `node`，JS 语法检查用 `node --check <文件>`（在宿主机跑，不加 `./dev`）。
- **Task 2 改了 `docker/Dockerfile.dev`（加 wordfreq）**：改完先 `docker compose -f compose.dev.yml build` 重建开发镜像，之后的 `./dev` 才有 wordfreq。运行镜像 `docker/Dockerfile` 用 `pip install .`，依赖从 `pyproject.toml` 来，不用改。
- `anthropic>=1.17,<2` 不动（2.x 会发 `anthropic-version 2026-10-21`，sub2api 只认 `2023-06-01`）。除 wordfreq 外**不加别的依赖**：Jev 用已有的 `httpx`，CEFR-J 词表用标准库 `csv` 读。
- **单词等级**（ADR 0001，`Dictionary.level(key, upos='')`）：各来源取较低的一档。考试标签：词条本身没有时借原形的，但只限真正的变形（ECDICT `exchange` 的 `1:` 里有过去式 p、过去分词 d、三单 3、复数 s、比较级 r、最高级 t；只有现在分词 i 时要语境词性是 VERB/AUX）。CEFR-J 能查到（只按原词查，不借原形；A1→基础 0、A2→高考 1、B1→四级 2、B2→六级 3）：CEFR-J 档和考试标签取较低。CEFR-J 查不到：考试标签和 wordfreq 档取较低（常量 `ZIPF_BANDS`：≥4.5 四级、4.0~4.5 六级、3.5~4.0 考研、3.0~3.5 雅思/托福、2.5~3.0 GRE、<2.5 或查不到 超纲）。不再用 ECDICT 的 frq/bnc 名次，也不用牛津 3000/柯林斯星级兜底；**熟词僻义和短语的等级不变**（短语照旧用 PHRASE List 名次，`freq_level`、`FREQ_BANDS` 保留给它）。没有 `data/cefrj.csv` 时照常运行，只是不用 CEFR-J。
- Jev 配置只从环境变量 / `.env` 读，**三项都有值才启用**：`READBUDDY_JEV_BASE_URL`（完整接口地址，如 `https://host/v1/systemone`，直接 POST 到这里）、`READBUDDY_JEV_API_KEY`、`READBUDDY_JEV_MODEL`。
- Jev 请求：`POST {BASE_URL}`，请求头 `Authorization: Bearer <key>`、`Content-Type: application/json`、`User-Agent: readbuddy/<版本>`（中转对 Python 默认 UA 回 403）；请求体 `{"model": m, "state": 句子原文, "questions": jev.QUESTIONS}`，`QUESTIONS` 是 `{"worth": W0, "level": L2}`，**逐字照抄** `docs/research/2026-12-21-long-sentence-judging-prompts.py` 里的 `W0`（noul，朴素问法）和 `L2`（score，五档各写典型结构），不要改写。
- Jev 返回：`answers.worth.noul`（0~1）、`answers.level.score`（0~4）、`usage.input_tokens`。综合分 =（worth + score ÷ 4）÷ 2，**综合分 ≥ 0.46（常量 `JEV_PASS`）才算值得**；不设交给主模型复核的灰区。等级 = `clamp(2 + 四舍五入(score), 2, 7)`，不加偏移（四舍五入用 `floor(x + 0.5)`，不用 Python 的银行家舍入）。价格每百万输入 token $0.042（常量 `JEV_PRICE_IN`），输出免费；推荐问法平均约 580 输入 token/句。
- Jev 并发最多 4 个请求（`JEV_WORKERS`）；单句失败（超时、非 200、格式不对）改由主模型判定；连续失败 5 次（`JEV_MAX_FAILS`）后本次任务剩下的句子全部由主模型判定，进度信息里只提示一次「Jev 不可用，已改用主模型判定」。
- 主模型讲解 Jev 判为值得的句子时，**仍可以回答 worth=false**，这句不显示。两套提示词都写明：只是长但结构平铺的、口语对话、**只靠一个词组或固定说法卡住**的句子（如 not half so … as）不算长难句。
- **不设上限**：每章、每本书的长难句数量都不封顶（`MAX_LONG_BATCH=8` 只是每批几句）；花费靠预估里单独一行和「同时解析长难句」勾选项控制。
- **任何时候不打印、不记录、不缓存 API 令牌**：Jev 的报错只写状态码，不带响应正文；设置页、测试连接只显示主机名和模型名。
- 没有 `analyses`、`long` 字段的旧 book.json、没有 `role` 的旧逐层意思都必须照样能读（默认空列表 / `False` / 空串）。
- 界面文案照规格：句末按钮「析」（`title="长难句解析"`）；面板标题「长难句」，小节「结构」「主干」「逐层意思」「难点」「怎么读懂」，图例「主干」「从句」「修饰成分」「插入语」；章末小节「本章长难句」；详情页勾选项「同时解析长难句」、按钮「补做长难句解析」、章节表状态「长难句 N」；设置页「CEFR-J 词表」。
- 逐层意思：每层第一行英文片段，第二行「作用」小标签（`<span class="tag">`，和边注里「熟词僻义」同一个样式）加中文意思；作用为空不显示标签。结构分块配色：主干 = 正文色、加粗、2px 下划线；从句 `#2F5D8A`；修饰成分 `#3F7A4A`；插入语 `#8A6A2F` 虚线；夜间用对应亮色（`#8DB4DE`、`#8CC49A`、`#D2B274`）。
- 中文文字上**不加竖线，也不用「— | •」之类的分隔符**；只用系统字体；阅读页必须能用 `file://` 直接打开（解析面板由服务端生成进 HTML，不用 fetch）。
- 转义：阅读页和网页里所有来自 EPUB 或大模型的文字一律 `esc()`；内联 JSON 一律 `_js_json()`；`web.js` 只用 `textContent`，不用 `innerHTML`。
- 测试：一律用 `tests/helpers.py` 的小 EPUB、ECDICT 小样本、CEFR-J 小样本（`CEFRJ_CSV`）、`FakeLLM`，Jev 用 `httpx.MockTransport`，**不连网、不调真模型**（wordfreq 的数据在包里，不连网）。`conftest.py` 的 `dic` 夹具没有 CEFR-J 词表（等于「文件缺失」的情形），要 CEFR-J 的用例自己建 `Dictionary(db, cefrj_path)`。仓库的 `.env` 里有真的 Jev 配置，`tests/conftest.py` 的自动夹具会清掉 `READBUDDY_JEV_*`（Task 4 加）。
- 已有机制保留：翻译缓存键 `build_prompt(batch, [], glossary, dic)` 不变（但单词等级变了，候选难词那一行会变，旧书重翻不会命中旧缓存）；长难句的缓存键同理只由本批原文和程序指标决定（不含段落译文）；`unify_phrase_levels`、`finalize`、图片只写已翻章节用到的、`site/` 整个重建，都照旧。
- 改已有文件的步骤都是「把 A 替换为 B」的逐字替换块（由脚本从跑通的副本生成，旧文本在套用时的文件里唯一），按给出的顺序用 Edit 工具套用；新文件给的是完整内容，照抄。
- 每个任务结束都要跑全部测试并提交，提交信息末尾空一行再加 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。
- 真实调用大模型和 Jev 只在 Task 12（由主控按步骤手动做，不派给子代理），总花费上限 $2。

## 文件结构

```
src/readbuddy/
├── extract.py        # 改（Task 1）：段首花体首字母图片（alt 是单个字母）拼回正文
├── ecdict.py         # 改（Task 2）：CEFR-J 词表（下载、读取）、wordfreq 分档、真正变形的判定、新的 level、lemma
├── translate.py      # 改（Task 2）：候选难词按语境词性定级；AI 补充的单词先还原原形再定级
├── enrich.py         # 改（Task 3）：relevel（重算全书单词等级），finalize 开头调用
├── model.py          # 改：LongCand（不写进 book.json）、Chunk、Layer（含 role）、Analysis；Para.analyses、Para.lscand；Chapter.long
├── sentences.py      # 新：程序初筛（指标、11 种结构标签、is_candidate、candidates(doc)）
├── nlp.py            # 改：analyze 顺手写 p.lscand
├── llm/client.py     # 改：cache_read / cache_write 抽成模块函数（Jev 共用）；total_usage
├── llm/__init__.py   # 改：导出上面三个
├── jev.py            # 新：JevSettings、JevJudge、Verdict、combined_score、jev_level、make_judge、jev_ping、问法和常量
├── longsent.py       # 新：提示词、LongOut 等输出格式、chunks 校验、LongAnalyzer、analyze_chapters
├── render.py         # 改：「析」按钮、解析面板（逐层意思带作用标签）、章末「本章长难句」
├── assets/reader.js  # 改：展开/收起面板、难度筛选含按钮、章末跳回并展开
├── assets/reader.css # 改：样例页的样式 + 夜间配色
├── cost.py           # 改：estimate_long、long_counts 和系数
├── pipeline.py       # 改：preview 加每章 long / long_cost；_graft 接上解析；run(long, judge)；run_long；_save
├── cli.py            # 改：fetch-dict 也下 CEFR-J、缺词表时提示；translate --no-long、预估多一行；新子命令 long；ping 同时测 Jev
└── web/
    ├── jobs.py       # 改：重建词库也下 CEFR-J；kind=long、submit_long、暂停/继续、meta 的 long / with_long、Jev 用量
    ├── app.py        # 改：设置接口报告 CEFR-J；TranslateIn.long、POST /api/books/{id}/long、章节的 long_done、设置和测试连接带 Jev
    ├── pages.py      # 改：设置页「CEFR-J 词表」；勾选项、补做按钮、章节表「长难句 N」、设置页的 Jev
    └── assets/web.js, web.css   # 改：长难句费用一行、补做按钮、进度里的长难句阶段和提示
pyproject.toml, docker/Dockerfile.dev   # 改（Task 2）：加 wordfreq
tests/
├── conftest.py       # 改：自动清掉 READBUDDY_JEV_*
├── helpers.py        # 改：ECDICT 小样本加定级用的词、CEFRJ_CSV；LONG_BODY、long_answer、web_responder 会答 LongOut
├── test_sentences.py, test_jev.py, test_longsent.py, test_pipeline_long.py, test_cli_long.py, test_web_long.py   # 新
└── test_extract.py, test_ecdict.py, test_translate.py, test_enrich.py, test_pipeline.py, test_cli.py,
    test_web_api.py, test_web_jobs.py, test_web_pages.py, test_model.py, test_render.py, test_cost.py   # 追加或改用例
README.md             # 改：CEFR-J / wordfreq 升级说明和数据来源；Jev 配置、long 命令、--no-long、网页的补做
```

## 规格里没说死、本计划的取舍

上一版计划（382 → 470）在副本里跑通过，并用 agent-browser 截图核对过阅读页的观感。这一版先在副本里把 Task 1~3 写好、把 Task 4~11 按新规格改好，每个任务一次提交、每步跑全部测试；再在另一个干净副本里按本文件逐个任务套用（替换块、新文件都照抄），每个任务后跑全部测试（382 → 383 → 391 → 394 → 418 → 434 → 448 → 453 → 456 → 469 → 478 → 488），`node --check` 过了两个 JS 文件。实测数字（候选数、战时日记的定级变化）是在副本里用真实的书和词库算的，不花钱。以下取舍都基于这些核对：

**顺带修复（Task 1~3）**

1. **花体首字母只认最窄的情形**：`<img>`、`alt` 正好是一个英文字母、位于文字块的最前面（前面没有看得见的文字），而且后面还有正文。满足时把字母拼回正文（「OT all that」→「NOT all that」），这张图不再当插图、也不拷进阅读页；只有一张图没有正文（`<p><img alt="M"/></p>`）或图在句中时，照旧当插图。后果：《傲慢与偏见》第 2 章起每章少一个图片段，段落编号前移一位（如 `c3-p3` 变成 `c3-p2`），`out/` 里命令行的旧输出这些章接不上旧译文，要重翻；网页书架上的战时日记没有这种图，不受影响。
2. **「真正的变形」怎么判**：用 ECDICT 的 `exchange`：`0:` 是原形，`1:` 是变形类型；有 p、d、3、s、r、t 之一就算；只有 i（-ing）时要看 spaCy 的语境词性，VERB/AUX 才算（名词化的 the shelling 不算）；原形就是自己的（excited 是 `0:excited/1:dp`）不算。实测：longing 自己有六级标签，不借；shelling 作名词不借，按词频（Zipf 3.18）是雅思/托福；excited CEFR-J A1 → 基础；comes 是三单 → 借 come 的标签 → 基础。
3. **AI 补充的注释词「先还原成原形」**：`Dictionary.lemma(key, upos)` 把真正的变形换成有释义的原形（comes → come、rang → ring），`make_note` 和 Task 3 的重算都用它，词条显示原形；候选难词（`candidate_words`）也按语境词性定级。
4. **牛津 3000 / 柯林斯星级的兜底也不用了**：ADR 只列了考试标签、CEFR-J、wordfreq 三个来源，规格说「都没有 → 超纲」。代价是 cannot 这类没标签、不在 CEFR-J 的常用词按词频算四级（以前算基础），只在难度选「四级及以上」时看得到。`Dictionary.legacy`（旧库缺这两列）照旧检测，只影响提示文字。
5. **CEFR-J 词表**：存 `data/cefrj.csv`（钉死 v1.5 的 raw 地址），`fetch-dict` 和网页「重建词库」都会下载（已下载就跳过；下载到的内容解析不出词条就报错、不留文件）。`Dictionary` 打开时读词库同目录的 `cefrj.csv`；没有或读不了就不用 CEFR-J：命令行翻译时提示一次，设置页显示「没有（单词等级只按考试标签和词频定）」，但**不算「需要重建」**（和短语表一样是可选的）。词头里用 `/` 分开的异体（OK/okay）各算一个；同一个词几个词性取最低一档；C1 及以上（v1.5 本来就没有）不认。
6. **wordfreq**：分档写成常量 `ZIPF_BANDS`，查不到（Zipf 0）自然落在「<2.5 → 超纲」；按词缓存（`lru_cache`），第一次查时才载入数据。规格说分档「实施时用战时日记全书注释词抽查后微调」：副本里抽查过（见取舍 8，掉下去的都是 thousands、app、combat 这类常用词，没有新冒出来的），分档照规格原样，不改。
7. **自动重新定级放在 `enrich.finalize` 开头（`relevel`）**：`finalize` 是每次生成阅读页都要走的一步（`run` 和后面的 `run_long` 都经过它），所以翻译、补翻、补做都会重算，`pipeline` 不用另加调用。重算范围：非熟词僻义的单词词条和短语的子条目（极少数由熟词僻义变成的子条目也会被重算，可以接受）；词头不在词库里的不动；短语本身的等级不动。重算后低于 `MIN_NOTE_LEVEL`（四级）的词条**保留**（等级如实记，难度下拉框最低是四级，所以看不到；以后规则再变还能恢复），但不再算重点表达（和 `unify_phrase_levels` 同一条规则）。
8. **战时日记的定级变化**（副本里用真实 book.json、ECDICT、CEFR-J v1.5 算的）：默认「六级及以上」时显示的 436 个单词词头里，CEFR-J 能精确查到、因此掉到六级以下的是 **72** 个（就是 ADR 里的数）；再加上 wordfreq（comes、getting、thousands、app 等 17 个）和变形还原（rang、fled、geese、louder 等 17 个），全部规则一起是 **106** 个掉到六级以下，**没有新冒出来的**。Task 12 Step 2 由主控复核这几个数。
9. **测试里的 ECDICT 小样本**：`universal` 原来故意没有标签（测「无标签按名次」），现在改成真 ECDICT 的标签（`gk …`，高考），否则它按词频算六级，熟词僻义候选的几个用例会变；另外加了 cute、excited、come/comes、ring/rang、get/getting、shell/shelling、long/longing，数据照抄真 ECDICT。

**长难句（Task 4~11）**

10. **`Chapter.long`（规格 §5 没有）**：要区分「做过、一句都没标」和「还没做过」，否则「宁缺毋滥」的章节每次补做都会重跑、网页也没法显示「长难句 0」。默认 `False`，旧 book.json 照样能读。
11. **`Layer.role`**（规格 §5）：提示词要求 `zh` 只写意思、不写作用，也不用破折号、括号补充作用；程序只去掉首尾空白，不再清洗。渲染时作用为空（旧数据）不显示标签。逐层意思的 `role` 和结构分块 `chunks[].role`（main/sub/mod/ins）同名但在不同对象里，提示词分开写清楚。
12. **候选句在 `nlp.analyze` 那一遍 spaCy 里顺手算**（`Para.lscand`，和 `phrases`、`tokpos` 一样不写进 book.json），不另跑一遍。补做时（命令行 `long BOOK.epub`、网页的 `source.epub`）重新 `prepare` 一次即可拿到；不需要「从 book.json 重新断句」的代码路径。
13. **结构标签是启发式规则**：`en_core_web_sm` 的依存分析常出错（如把 *The dinner finished* 的 finished 标成 VBD、把 *However little known …* 标成 csubj），规则按实测结果写，每种标签至少一正一反的用例都过了。Only + 状语的倒装：句首 only 后面紧跟 after/by/if/in/then/when/once/until/through/with/on/at/because/later/now 之一，后面**某处**有「助动词 + 挂在同一个谓语上的主语」即算（状语本身可以很长，如 *Only when the guests had gone was she …*）；原来 `NEG_OPENERS` 里的 only then / only when 并进这条。新候选条件「≥25 词且 ≥1 个从句」是常量 `MID_WORDS=25`。实测候选数：《傲慢与偏见》正文第 1、2 章 10、12 句（全书约 2170 句），战时日记全书 223 句。
14. **Jev 判为不值得的句子直接跳过**，不再交给主模型；Jev 判为值得的用 `SYSTEM_EXPLAIN`（等级用 Jev 的；主模型仍可回答 worth=false），Jev 没判出来的单独成批用 `SYSTEM_JUDGE`（主模型判定并讲解）。两种提示词的输出格式相同（`LongOut`），「不算长难句」的几条（`_NOT_HARD`）两边共用一段文字。
15. **综合分**：`Verdict` 多存一个 `combined`，`test_combined_score_threshold_and_level` 里有「只看 worth 会判反」的两个例子（worth 0.2、score 3.0 过；worth 0.62、score 0.4 不过）。阈值常量叫 `JEV_PASS`（原来的 `JEV_WORTH` 不再有）。
16. **「连续失败 5 次以上」= 第 5 次连续失败时停用**；成功一次清零。4 个请求并发时「连续」是近似的，已经在路上的请求照常完成。最多 4 个并发由 `JevJudge` 里的信号量保证（各章并行时也不超过 4 个）。
17. **用量**：Jev 有自己的 `Usage`（不和大模型客户端共用一把锁），进度事件、`report.json`、网页 meta 的累计用量都用 `total_usage(llm.usage, judge.usage)` 加起来；Jev 的调用次数也算进「调用 N 次」。
18. **暂停的语义**：长难句以章为单位，一章做完才写入并记 `long=True`；中途暂停的章保持「没做过」。翻译任务（顺带做长难句）在长难句阶段被暂停时，翻好的章节照样写入，任务算「已暂停」，kind 改成 long、chapters 是还没做长难句的章节，「继续」只补做这些章的长难句（代码审查后改：原来算「已完成」，暂停后没法继续）。
19. **缓存键**：主模型的缓存键是不含段落译文的提示词（`build_long_prompt(items, with_zh=False)`），和翻译一样保证续跑命中；Jev 的缓存键是（模型名、句子、整个 `QUESTIONS`）的哈希，存在同一个 `llm-cache/`，值只有 `{worth, score}`——问法改了任何一个字都不会命中旧缓存（有用例）。
20. **费用系数是估计值**（`cost.py` 里 `LONG_IN=330`、`LONG_SYSTEM=1100`、`LONG_OUT_YES=1200`、`LONG_OUT_NO=40`、`PASS_RATE=0.3`、`JEV_IN=580`），Task 12 用两次实测校准。preview.json 里每章存 `long`（候选数）和 `long_cost`；有没有配置 Jev 在**分析时**定下（`preview['jev']`），之后改 `.env` 要点「重新分析」预估才会变（实际判定照新的 `.env` 走）。
21. **命令行 `long` 也带 `--yes`、`--dry-run`**（规格只列了 `-o`、`--chapters`），和 `translate` 一样先显示预估、确认后才花钱。`--chapters` 里还没翻译的章节直接跳过。
22. **网页**：「同时解析长难句」放在页面底部固定的汇总条里、「开始翻译」按钮的上方，后面跟一行长难句的候选数和预估；「补做长难句解析（N 章，约 $a～$b）」放在汇总条下面，只有翻过章节时才出现，都做过了就灰掉。长难句费用数据放在每行复选框的 `data-lc`、`data-lcost` 上（不改 `<tr>` 的属性，已有的页面测试不用改）。补做任务运行时徽章仍显示「翻译中」（共用状态），进度文字是「解析长难句 · 已完成 n / N 章」。旧的 meta.json 没有 `long`：所有已翻章节都算可以补做，`run_long` 再按 book.json 里的 `ch.long` 把关。
23. **测试连接**：配置了 Jev 时两项都测，结果用「；」接成一句（如「连接正常：… ；Jev 连接正常：jev-latest @ host，0.5 秒（示例句综合分 0.6x、等级 4）」）；两项都正常才算正常。
24. **阅读页**：「本章长难句」放在「本章重点表达」和「本章词汇」之间；列表项和「析」按钮一样按难度筛选（`data-lv`），按钮被筛掉时自动收起它的面板。没有长难句的章这一节不出现；只有长难句、没有词条的章也会有复习区。
25. **校验之外的宽容**：AI 返回的 id 不在本批里的忽略；`tags` 为空时用程序给的（最多 3 个）；`trunk`、`layers`、`point`、`how` 为空时网页上不出现对应小节；ContentBlocked 只跳过这一批；拿不到合格回答时不走缓存重问一次，还不行这一批就不标（不报错）。
26. **任务顺序**：顺带修复放最前（Task 1~3），因为长难句的初筛要用修好的正文、实测要看修好的边注；长难句部分渲染（Task 7）和费用预估（Task 8）放在 pipeline（Task 9）前面，因为 pipeline 的测试要检查生成的阅读页，`preview` 要用 `estimate_long`。

---
### Task 1: 花体首字母拼回正文（extract.py）

**Files:**
- Modify: `src/readbuddy/extract.py`
- Test: `tests/test_extract.py`（追加）

**Interfaces:**
- Consumes: 已有的 `_text`、`_walk`、`_finish`、`HAS_LETTER`、`_ln`。
- Produces: 常量 `CAP = '\ue001'`（私用区占位符，和 `SENT` 同一套做法）；`_cap_letter(e) -> str`（`<img>` 的 alt 是单个英文字母时返回这个字母，否则空串）；`_text(el, refs=None, path='', found=None, caps: list | None = None)`（给了 `caps` 时，块里第一张单字母 alt 的图换成 `CAP`，图追加进 `caps`）；`_drop_cap(raw, caps) -> str`（图在块首、后面还有正文：把字母拼回去、`caps` 留着这张图；否则去掉占位符、清空 `caps`）。`_walk` 的叶子块分支：先算文字，再输出图片段，`caps` 里的图不再输出。
- 行为：`<p><span class="letra"><img alt="N" …/></span>OT all that …</p>` → 一段正文「NOT all that …」，没有图片段；只有图片、或图片不在段首时照旧是插图。

- [ ] **Step 1: 写失败的测试**

`tests/test_extract.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_extract.py 修改 1/1**：把

```python
    assert [q.src for ch in book.chapters for q in ch.paras if q.kind == 'image'] == ['images/ok.png']
```

替换为：

```python
    assert [q.src for ch in book.chapters for q in ch.paras if q.kind == 'image'] == ['images/ok.png']


def test_drop_cap_letter_spliced_back(tmp_path):
    body = ('<h2>CHAPTER III.</h2><p class="nind"><span class="letra">\n<img alt="N" src="img/n.png"/></span>OT all that '
            'Mrs. Bennet could ask was sufficient.</p>'
            '<p><img alt="M" src="img/m.png"/></p>'                                     # 只有图：照旧是插图
            '<p>The sign <img alt="x" src="img/x.png"/> means stop.</p>')                 # 不在段首：照旧是插图
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('Chapter III', 'c1.xhtml')],
                  images={'img/n.png': b'N', 'img/m.png': b'M', 'img/x.png': b'X'})
    book, images = extract(Epub.load(p))
    paras = book.chapters[0].paras
    assert [(x.kind, x.en or x.src) for x in paras] == [
        ('text', 'NOT all that Mrs. Bennet could ask was sufficient.'), ('image', 'images/m.png'),
        ('image', 'images/x.png'), ('text', 'The sign means stop.')]
    assert set(images) == {'images/m.png', 'images/x.png'}                             # 首字母图不再拷进阅读页
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_extract.py 2>&1 | tail -3`
Expected: `test_drop_cap_letter_spliced_back` 失败（第一段还是图片 `images/n.png`，正文还是「OT all that…」），`1 failed, 61 passed`。

- [ ] **Step 3: 改 `extract.py`**

`src/readbuddy/extract.py` 共 6 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/extract.py 修改 1/6**：把

```python
SENT = '\ue000'                              # 抽文字时脚注编号的占位符（私用区字符）
```

替换为：

```python
SENT = '\ue000'                              # 抽文字时脚注编号的占位符（私用区字符）
CAP = '\ue001'                               # 抽文字时花体首字母图片的占位符（私用区字符）
```

**src/readbuddy/extract.py 修改 2/6**：把

```python
def _text(el, refs: _Refs | None = None, path: str = '', found: list | None = None) -> str:
    """块的文字（空白规范化）。给了 refs 和 found 时，脚注引用换成占位符 SENT，引用信息按顺序追加到 found。"""
```

替换为：

```python
def _cap_letter(e) -> str:
    """花体首字母图片的替代文字：<img> 的 alt 是单个英文字母（如《傲慢与偏见》章首的 <img alt="N">）；不是就返回空串。"""
    alt = (e.get('alt') or '').strip() if isinstance(e.tag, str) and _ln(e) == 'img' else ''
    return alt if len(alt) == 1 and alt.isascii() and alt.isalpha() else ''


def _text(el, refs: _Refs | None = None, path: str = '', found: list | None = None,
          caps: list | None = None) -> str:
    """块的文字（空白规范化）。给了 refs 和 found 时，脚注引用换成占位符 SENT，引用信息按顺序追加到 found。
    给了 caps 时，块里第一张替代文字是单个字母的图片换成占位符 CAP，图片追加到 caps（由调用方决定是不是花体首字母）。"""
```

**src/readbuddy/extract.py 修改 3/6**：把

```python
            out.append(SENT)
```

替换为：

```python
            out.append(SENT)
        elif caps is not None and not caps and _cap_letter(e):
            caps.append(e)
            out.append(CAP)
```

**src/readbuddy/extract.py 修改 4/6**：把

```python
def _walk(el, path: str, ep: Epub, blocks: list[dict], anchors: dict, skipped_anchors: set, refs: _Refs) -> None:
```

替换为：

```python
def _drop_cap(raw: str, caps: list) -> str:
    """处理 _text 留下的占位符 CAP：图片在块的最前面、后面还有正文时是花体首字母，把字母拼回正文
    （「<img alt="N">OT all that」→「NOT all that」），caps 里留着这张图（不再当插图）；否则去掉占位符、清空 caps，
    图片照旧当插图。"""
    if not caps:
        return raw
    before, _, after = raw.partition(CAP)
    if not before.strip() and HAS_LETTER.search(after):
        return _cap_letter(caps[0]) + after
    caps.clear()
    return before + after


def _walk(el, path: str, ep: Epub, blocks: list[dict], anchors: dict, skipped_anchors: set, refs: _Refs) -> None:
```

**src/readbuddy/extract.py 修改 5/6**：把

```python
    if _is_leaf(el):
```

替换为：

```python
    if _is_leaf(el):
        found: list[dict] = []
        caps: list = []
        raw = _drop_cap(_text(el, refs, path, found, caps), caps)
```

**src/readbuddy/extract.py 修改 6/6**：把

```python
            if _ln(d) in ('img', 'image') and _image_src(d):
                blocks.append({'kind': 'image', 'path': ep.resolve(path, _image_src(d))})
        found: list[dict] = []
        text, marks, back = _finish(_text(el, refs, path, found), found)
```

替换为：

```python
            if _ln(d) in ('img', 'image') and _image_src(d) and not any(d is c for c in caps):
                blocks.append({'kind': 'image', 'path': ep.resolve(path, _image_src(d))})
        text, marks, back = _finish(raw, found)
```

- [ ] **Step 4: 跑测试，确认通过；用真书核对**

Run: `./dev pytest -q tests/test_extract.py 2>&1 | tail -1`
Expected: `62 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `383 passed`

Run（`books/` 不进仓库，没有这个文件就跳过这一条）:
```bash
./dev python -c "
from readbuddy.epub import Epub
from readbuddy.extract import extract
book, _ = extract(Epub.load('books/pride.epub'))
for ch in book.chapters[2:4]:
    p = next(q for q in ch.paras if q.kind == 'text')
    print(p.id, p.en[:30])
"
```
Expected:
```
c3-p2 MR. BENNET was among the earli
c4-p2 NOT all that Mrs. Bennet, howe
```

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/extract.py tests/test_extract.py
git commit -m "fix: 章首花体首字母图片拼回正文（不再丢字母）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 单词等级纠偏（CEFR-J、wordfreq、真正的变形）

**Files:**
- Modify: `pyproject.toml`、`docker/Dockerfile.dev`（加 `wordfreq>=3.1`）
- Modify: `src/readbuddy/ecdict.py`、`src/readbuddy/translate.py`
- Modify: `src/readbuddy/cli.py`、`src/readbuddy/web/jobs.py`、`src/readbuddy/web/app.py`、`src/readbuddy/web/pages.py`（下载 CEFR-J、报告它在不在）
- Modify: `README.md`（升级说明、数据来源）
- Test: `tests/helpers.py`、`tests/test_ecdict.py`、`tests/test_translate.py`、`tests/test_cli.py`、`tests/test_web_api.py`、`tests/test_web_jobs.py`、`tests/test_web_pages.py`

**Interfaces:**
- Consumes: 已有的 `Dictionary.entry / resolve`、`LEVEL_TAGS`、`BEYOND`、`Para.tokpos`（`nlp.analyze` 写的 `[词起始偏移, spaCy 词性]`）、`MIN_NOTE_LEVEL`。
- Produces（`ecdict`）：`CEFRJ_URL`（`https://raw.githubusercontent.com/openlanguageprofiles/olp-en-cefrj/master/cefrj-vocabulary-profile-1.5.csv`）、`CEFRJ_FILE='cefrj.csv'`、`CEFR_LEVELS={'A1': 0, 'A2': 1, 'B1': 2, 'B2': 3}`、`ZIPF_BANDS=[(4.5, 2), (4.0, 3), (3.5, 4), (3.0, 5), (2.5, 6)]`、`INFLECTIONS=frozenset('pd3srt')`、`VERB_POS`；`zipf_level(word) -> int`；`load_cefrj(path) -> dict[str, int]`；`fetch_cefrj(data_dir) -> Path`（失败抛 `RuntimeError('下载 CEFR-J 词表失败：…')`）；`Dictionary(db_path, cefrj_path=None)`（默认读同目录的 `cefrj.csv`，属性 `cefrj: dict[str, int]`，没有或读不了是 `{}`）；`Dictionary.inflection_base(key, upos='') -> str | None`、`.lemma(key, upos='') -> str`、`.exam_level(key) -> int | None`、`.level(key, upos='') -> int`（新规则，见 Global Constraints）。删掉 `COLLINS_BASIC`、`COLLINS_ONE_LEVEL`；`FREQ_BANDS`、`freq_level` 保留（只给短语用）。
- Produces（`translate`）：`candidate_words` 按 `p.tokpos` 的语境词性定级；`make_note` 对非熟词僻义的单词先 `dic.lemma(key, upos)` 再 `dic.level(lemma, upos)`，词条的 `lemma` 是还原后的原形。
- Produces（入口）：`fetch-dict` 依次 `fetch`、`fetch_list`、`fetch_cefrj`；网页「重建词库」同样；`GET /api/settings` 的 `dict` 多一个 `cefrj: bool`（不影响 `needs_rebuild`）；设置页多一行「CEFR-J 词表」；命令行翻译时没有词表就提示一次。

- [ ] **Step 1: 加依赖，重建开发镜像**

`pyproject.toml` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**pyproject.toml 修改 1/1**：把

```toml
    "python-multipart>=0.0.9", # 上传文件
```

替换为：

```toml
    "python-multipart>=0.0.9", # 上传文件
    "wordfreq>=3.1",           # 单词等级的词频档（数据 CC BY-SA 4.0）
```

`docker/Dockerfile.dev` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**docker/Dockerfile.dev 修改 1/1**：把

```dockerfile
RUN pip install --no-cache-dir "lxml>=5" "pydantic>=2.7" "anthropic>=1.17,<2" "httpx>=0.27" "spacy>=3.8,<3.9" "pytest>=8" "fastapi>=0.115" "uvicorn>=0.30" "python-multipart>=0.0.9" \
```

替换为：

```dockerfile
RUN pip install --no-cache-dir "lxml>=5" "pydantic>=2.7" "anthropic>=1.17,<2" "httpx>=0.27" "spacy>=3.8,<3.9" "pytest>=8" "fastapi>=0.115" "uvicorn>=0.30" "python-multipart>=0.0.9" "wordfreq>=3.1" \
```

Run: `docker compose -f compose.dev.yml build 2>&1 | tail -1 && ./dev python -c "from wordfreq import zipf_frequency as z; print(z('excited', 'en'), z('shelling', 'en'))"`
Expected: 镜像建好，最后一行 `4.74 3.18`

- [ ] **Step 2: 写失败的测试**

ECDICT 小样本加几个定级用的词（数据照抄真 ECDICT），`universal` 改成真实的标签；加 CEFR-J 小样本 `CEFRJ_CSV`。

`tests/helpers.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/helpers.py 修改 1/2**：把

```python
    ('universal', '', 'a. 宇宙的, 全世界的, 普遍的, 一般的, 普通的, 全体的\\n[医] 通用的', '', 900, 1000, ''),
```

替换为：

```python
    ('universal', '', 'a. 宇宙的, 全世界的, 普遍的, 一般的, 普通的, 全体的\\n[医] 通用的', 'gk cet4 cet6 ky toefl ielts',
     2968, 2642, 's:universals'),
```

**tests/helpers.py 修改 2/2**：把

```python
    ('m', '', '[计] 尾数, 主要', '', 34055, 4442, ''),
]
```

替换为：

```python
    ('m', '', '[计] 尾数, 主要', '', 34055, 4442, ''),
    # 定级用（和真 ECDICT 一致）：没有标签的变形（comes、rang、getting、shelling）、名词化的 -ing 词、新词
    ('cute', '', 'a. 可爱的, 聪明的', 'ielts', 11929, 4345, 't:cutest/r:cuter'),
    ('excited', '', 'a. 兴奋的, 激动的', '', 4106, 3426, 'd:excited/0:excited/1:dp/p:excited'),
    ('come', '', 'vi. 过来, 来, 到达', 'zk gk ielts', 65, 70, 'p:came/i:coming/3:comes/d:come/0:come/1:d'),
    ('comes', '', 'v. 来自；从…来（come的三单形式）', '', 0, 0, '0:come/1:3'),
    ('ring', '', 'n. 环, 铃\\nv. 按铃, 打电话', 'zk gk toefl', 1305, 1678, 'p:rang/s:rings/i:ringing/d:rung/3:rings'),
    ('rang', '', 'ring的过去式', '', 0, 0, '0:ring/1:pd'),
    ('get', '', 'vt. 得到, 获得, 变成', 'zk gk ielts', 41, 39, 'd:got/p:got/i:getting/3:gets'),
    ('getting', '', 'n. 采煤, 采掘；获得', '', 0, 0, '0:get/1:i'),
    ('shell', '', 'n. 贝壳, 炮弹\\nvt. 去壳, 炮击', 'cet4 cet6 ky toefl ielts gre', 2687, 2560,
     's:shells/i:shelling/d:shelled/p:shelled/3:shells'),
    ('shelling', '', 'n. 去壳, 炮轰', '', 17534, 16755, '0:shell/1:i/i:shelling'),
    ('long', '', 'a. 长的, 长久的\\nvi. 渴望', 'zk gk toefl', 217, 254, 'r:longer/t:longest/p:longed/i:longing/d:longed'),
    ('longing', '', 'n. 渴望, 热望\\na. 渴望的', 'cet6 toefl gre', 8159, 8143, '0:long/1:i/i:longing/s:longings'),
]
# CEFR-J 词表小样本（和 v1.5 的格式一样；bogus 那行是 C1，不认）
CEFRJ_CSV = ('headword,pos,CEFR,CoreInventory 1,CoreInventory 2,Threshold\n'
             'come,verb,A1,,,\ncute,adjective,A1,,,\nexcited,adjective,A1,,,\nOK/okay,adjective,A1,,,\n'
             'OK/okay,adverb,A1,,,\nimpatiently,adverb,B2,,,\nshell,noun,A2,,,\nshell,verb,B2,,,\n'
             'truth,noun,A2,"News, lifestyles and current affairs",,\nbogus,adjective,C1,,,\n')
```

`tests/test_ecdict.py`：原来的 `test_levels`、`test_level_fallback_oxford_collins`、`test_legacy_db_uses_old_rules` 按新规则重写，加 CEFR-J、wordfreq、变形和下载的用例（Zipf 值都避开了分档边界）。

`tests/test_ecdict.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_ecdict.py 修改 1/2**：把

```python
import pytest
from helpers import write_legacy_db

from readbuddy.ecdict import BEYOND, Dictionary, freq_level


def test_levels(dic):
    assert dic.level('truth') == 0          # 中考词
    assert dic.level('fortune') == 1        # 高考
    assert dic.level('impatiently') == 2    # 四级
    assert dic.level('universally') == 4    # 考研
    assert dic.level('chaise') == BEYOND    # 没有词表标签、词频低
    assert dic.level('okay') == 0           # 没有词表标签、但很常用
    assert dic.level('aback') == 5          # 无标签、词频 11826 → 5 档
    assert dic.level('universal') == 0      # 无标签、词频 900 → 基础
    assert dic.level('zzzz') == BEYOND
```

替换为：

```python
from pathlib import Path

import pytest
from helpers import CEFRJ_CSV, write_legacy_db

from readbuddy.ecdict import BEYOND, CEFRJ_URL, ZIPF_BANDS, Dictionary, fetch_cefrj, freq_level, load_cefrj, zipf_level


def test_levels_without_cefrj(dic):
    """没有 CEFR-J 词表（data/cefrj.csv）：考试标签和 wordfreq 词频档取较低，不报错。"""
    assert dic.cefrj == {}
    assert dic.level('truth') == 0          # 中考词
    assert dic.level('fortune') == 1        # 高考
    assert dic.level('impatiently') == 2    # 四级（词频档是 GRE，取较低）
    assert dic.level('universally') == 4    # 考研
    assert dic.level('cute') == 2           # 标签是雅思，但很常用（Zipf 4.65 → 四级）
    assert dic.level('excited') == 2        # 没有标签：按 wordfreq（Zipf 4.74），不再按 ECDICT 的词频名次
    assert dic.level('chaise') == 6         # 没有标签，Zipf 2.64 → GRE
    assert dic.level('zzzz') == BEYOND      # 都查不到 → 超纲


def test_zipf_bands():
    assert ZIPF_BANDS == [(4.5, 2), (4.0, 3), (3.5, 4), (3.0, 5), (2.5, 6)]
    assert [zipf_level(w) for w in ('the', 'texted', 'shelling', 'chaise', 'zzzz')] == [2, 5, 5, 6, BEYOND]


def test_levels_with_cefrj(dic_path, tmp_path):
    cj = tmp_path / 'cj.csv'
    cj.write_text(CEFRJ_CSV, encoding='utf-8')
    d = Dictionary(dic_path, cj)
    try:
        assert d.cefrj['ok'] == d.cefrj['okay'] == 0 and 'bogus' not in d.cefrj     # 异体各算一个；C1 不认
        assert d.cefrj['shell'] == 1                                                # 几个词性取最低的一档
        assert d.level('cute') == 0 and d.level('excited') == 0                     # A1：比考试标签、词频都低
        assert d.level('impatiently') == 2                                          # B2（六级），考试标签四级更低
        assert d.level('truth') == 0                                                # A2（高考），考试标签中考更低
        assert d.level('comes') == 0                # CEFR-J 只按原词查（comes 查不到）；没有标签，借原形 come 的
        assert d.level('shelling', 'NOUN') == 5     # 名词化的 -ing：不借 shell 的 CEFR-J 和标签，按词频（Zipf 3.18）
        assert d.level('chaise') == 6               # CEFR-J 查不到：考试标签和词频
    finally:
        d.close()


def test_cefrj_file_next_to_db_and_broken_file(dic_path):
    (dic_path.parent / 'cefrj.csv').write_text(CEFRJ_CSV, encoding='utf-8')
    d = Dictionary(dic_path)                                    # 默认读词库同目录的 cefrj.csv
    assert d.level('cute') == 0
    d.close()
    (dic_path.parent / 'cefrj.csv').write_bytes(b'\xff\xfe\x00garbage')
    d = Dictionary(dic_path)                                    # 读不了：不用 CEFR-J，不报错
    assert d.cefrj == {} and d.level('cute') == 2
    d.close()


def test_inflection_base_and_lemma(dic):
    assert dic.inflection_base('comes') == 'come' and dic.lemma('comes') == 'come'     # 三单
    assert dic.inflection_base('rang') == 'ring' and dic.level('rang') == 0            # 过去式：借 ring 的标签
    assert dic.inflection_base('getting', 'AUX') == 'get'                              # -ing 当动词用才算变形
    assert dic.inflection_base('getting') is None and dic.inflection_base('getting', 'NOUN') is None
    assert dic.inflection_base('shelling', 'NOUN') is None and dic.lemma('shelling', 'NOUN') == 'shelling'
    assert dic.inflection_base('longing', 'NOUN') is None and dic.level('longing', 'NOUN') == 3   # 自己的标签：六级
    assert dic.inflection_base('excited', 'ADJ') is None and dic.lemma('excited') == 'excited'   # 原形就是自己
    assert dic.inflection_base('truth') is None and dic.lemma('Truth') == 'truth'
    assert dic.lemma('zzzz') == 'zzzz'
```

**tests/test_ecdict.py 修改 2/2**：把

```python
def test_level_fallback_oxford_collins(dic):
    assert dic.level('cannot') == 0          # 没标签、没名次，牛津 3000 → 基础
    assert dic.level('a.m.') == 0            # 柯林斯 2 星 → 基础
    assert dic.level('perchance') == 4       # 柯林斯 1 星 → 考研
    assert dic.level('hastily') == BEYOND    # 都没有 → 超纲
    assert dic.level('chaise') == BEYOND     # 有名次的照旧按名次分档（名次 40000）
    assert dic.entry('can').oxford == 1 and dic.entry('can').collins == 2


def test_legacy_db_uses_old_rules(tmp_path):
    d = Dictionary(write_legacy_db(tmp_path / 'old.db'))
    try:
        assert d.legacy
        assert d.level('cannot') == BEYOND and d.level('truth') == 0     # 不报错，没名次的照旧算超纲
        assert d.entry('can').collins == 0
    finally:
        d.close()
```

替换为：

```python
def test_oxford_collins_not_used_for_levels(dic):
    assert dic.entry('can').oxford == 1 and dic.entry('can').collins == 2      # 两列照样读
    assert dic.level('cannot') == 2          # 没标签：按词频（Zipf 5.11 → 四级），不再因为牛津 3000 算基础
    assert dic.level('hastily') == 5         # 没标签：Zipf 3.30 → 雅思/托福


def test_legacy_db_still_levels(tmp_path):
    d = Dictionary(write_legacy_db(tmp_path / 'old.db'))
    try:
        assert d.legacy
        assert d.level('cannot') == 2 and d.level('truth') == 0          # 旧库照样定级（定级不用 oxford、collins）
        assert d.entry('can').collins == 0
    finally:
        d.close()


def test_load_cefrj(tmp_path):
    p = tmp_path / 'c.csv'
    p.write_text('\ufeff' + CEFRJ_CSV + 'broken line without columns\n,noun,A1,,,\n', encoding='utf-8')
    cj = load_cefrj(p)
    assert cj['come'] == 0 and cj['impatiently'] == 3 and cj['shell'] == 1 and '' not in cj and 'bogus' not in cj


def test_fetch_cefrj(tmp_path, monkeypatch, capsys):
    import urllib.error

    import readbuddy.ecdict as ecdict
    urls = []

    def fake(url, path):
        urls.append(url)
        Path(path).write_text(CEFRJ_CSV, encoding='utf-8')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', fake)
    p = fetch_cefrj(tmp_path / 'd')
    assert p == tmp_path / 'd' / 'cefrj.csv' and load_cefrj(p)['cute'] == 0 and urls == [CEFRJ_URL]
    assert CEFRJ_URL.endswith('olp-en-cefrj/master/cefrj-vocabulary-profile-1.5.csv')
    fetch_cefrj(tmp_path / 'd')                                     # 已下载：跳过
    assert len(urls) == 1 and 'CEFR-J 词表' in capsys.readouterr().err

    def boom(url, path):
        raise urllib.error.URLError('no route')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', boom)
    with pytest.raises(RuntimeError, match='下载 CEFR-J 词表失败'):
        fetch_cefrj(tmp_path / 'e')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', lambda url, path: Path(path).write_text('<html>', 'utf-8'))
    with pytest.raises(RuntimeError, match='没有词条'):
        fetch_cefrj(tmp_path / 'e')                                 # 下载到的不是词表（网页等）：不留文件
    assert not list((tmp_path / 'e').iterdir())
```

`tests/test_translate.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_translate.py 修改 1/1**：把

```python
    assert n.start == EN1.index('universally') and n.level == 4 and n.lemma == 'universally'
```

替换为：

```python
    assert n.start == EN1.index('universally') and n.level == 4 and n.lemma == 'universally'


def test_make_note_lemmatizes_inflections_before_leveling(dic):
    en = 'Nadya comes in. The shelling began, so we rang them, excited.'
    tokpos = [(en.index(w), u) for w, u in (('comes', 'AUX'), ('shelling', 'NOUN'), ('rang', 'NOUN'), ('excited', 'ADJ'))]
    p = para('c1-p1', en, tokpos=tokpos)
    note = lambda w: make_note(p, NoteOut(text=w, lemma=w, kind='word', gloss='义'), [], dic)   # noqa: E731
    assert note('comes') is None and note('rang') is None        # spaCy 没还原的变形：按原形 come、ring（基础）定级，不出词条
    n = note('shelling')
    assert (n.lemma, n.level) == ('shelling', 5)                 # 名词化的 -ing：不借 shell 的标签，按词频
    assert note('excited').level == 2                            # 没有标签（测试词库没有 CEFR-J）：按词频，四级
    assert [k for _, k, _ in candidate_words(p, dic)] == ['shelling', 'excited']
```

`tests/test_cli.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_cli.py 修改 1/1**：把

```python
def test_translate_without_phrase_list_hints(env, monkeypatch, capsys):
```

替换为：

```python
def test_cefrj_hint_and_fetch_dict(env, monkeypatch, capsys):
    from helpers import CEFRJ_CSV
    tmp_path, epub = env
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '没有 CEFR-J 词表' in capsys.readouterr().err                   # 没有也照样能跑，只提示
    (tmp_path / 'data' / 'cefrj.csv').write_text(CEFRJ_CSV, encoding='utf-8')
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert 'CEFR-J' not in capsys.readouterr().err
    calls = []
    for name in ('fetch', 'fetch_list', 'fetch_cefrj'):
        monkeypatch.setattr(cli, name, lambda d, name=name: calls.append(name))
    assert cli.main(['fetch-dict']) == 0 and calls == ['fetch', 'fetch_list', 'fetch_cefrj']


def test_translate_without_phrase_list_hints(env, monkeypatch, capsys):
```

`tests/test_web_api.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_web_api.py 修改 1/1**：把

```python
    assert s['dict'] == {'ecdict': True, 'legacy': False, 'needs_rebuild': False, 'phrase_list': False} and s['rebuild']['state'] == 'idle'
```

替换为：

```python
    assert s['dict'] == {'ecdict': True, 'legacy': False, 'needs_rebuild': False, 'phrase_list': False,
                         'cefrj': False} and s['rebuild']['state'] == 'idle'
```

`tests/test_web_jobs.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_web_jobs.py 修改 1/1**：把

```python
    assert env.q.submit_rebuild_dict() and not env.q.submit_rebuild_dict()
    assert env.q.dict_status['state'] == 'queued'
    env.q.run_pending()
    assert calls == ['ecdict', 'phrases'] and env.q.dict_status['state'] == 'done'
```

替换为：

```python
    monkeypatch.setattr(jobs, 'fetch_cefrj', lambda d: calls.append('cefrj'))
    assert env.q.submit_rebuild_dict() and not env.q.submit_rebuild_dict()
    assert env.q.dict_status['state'] == 'queued'
    env.q.run_pending()
    assert calls == ['ecdict', 'phrases', 'cefrj'] and env.q.dict_status['state'] == 'done'
```

`tests/test_web_pages.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_web_pages.py 修改 1/1**：把

```python
    assert 'claude-sonnet-5-5' in html and 'api.anthropic.com' in html and '测试连接' in html and '重建词库' in html
```

替换为：

```python
    assert 'claude-sonnet-5-5' in html and 'api.anthropic.com' in html and '测试连接' in html and '重建词库' in html
    assert '<dt>CEFR-J 词表</dt><dd>没有（单词等级只按考试标签和词频定）</dd>' in html
```

- [ ] **Step 3: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_ecdict.py tests/test_translate.py tests/test_cli.py tests/test_web_api.py tests/test_web_jobs.py tests/test_web_pages.py 2>&1 | tail -8`
Expected: 收集阶段报错 `ImportError: cannot import name 'CEFRJ_URL' from 'readbuddy.ecdict'`（`1 error during collection`）。去掉 `tests/test_ecdict.py` 再跑，`test_translate`、`test_cli`、`test_web_*` 里新加和改过的用例各自失败。

- [ ] **Step 4: 改 `ecdict.py`（CEFR-J、wordfreq、变形、新的定级）**

`src/readbuddy/ecdict.py` 共 7 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/ecdict.py 修改 1/7**：把

```python
"""ECDICT 词库（MIT，https://github.com/skywind3000/ECDICT）：下载 CSV → 建 SQLite → 查等级、音标、短释义、原形。"""
from __future__ import annotations

import csv
```

替换为：

```python
"""ECDICT 词库（MIT，https://github.com/skywind3000/ECDICT）：下载 CSV → 建 SQLite → 查等级、音标、短释义、原形。

单词等级（docs/adr/0001-cefrj-first-word-levels.md）：考试标签、CEFR-J 词表、wordfreq 词频档取较低的一档。
"""
from __future__ import annotations

import csv
import functools
```

**src/readbuddy/ecdict.py 修改 2/7**：把

```python
LEVEL_TAGS = {'zk': 0, 'gk': 1, 'cet4': 2, 'cet6': 3, 'ky': 4, 'toefl': 5, 'ielts': 5, 'gre': 6}
LEVEL_NAMES = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'}
BEYOND = 7
# 无考试标签的词按词频（frq/bnc 取较小的非零排名）定级：(排名上限, 等级)，超出最后一档 → 超纲
FREQ_BANDS = [(3000, 0), (6000, 3), (10000, 4), (15000, 5), (25000, 6)]
# 既没有考试标签、也没有词频名次的词（cannot、a.m.）：牛津 3000 或柯林斯 ≥2 星算基础，柯林斯 1 星算考研
COLLINS_BASIC = 2
COLLINS_ONE_LEVEL = 4
```

替换为：

```python
# CEFR-J Wordlist v1.5（东京外国语大学投野研究室，注明出处可免费用）：A1~B2 约 7800 词
CEFRJ_URL = ('https://raw.githubusercontent.com/openlanguageprofiles/olp-en-cefrj/master/'
             'cefrj-vocabulary-profile-1.5.csv')
CEFRJ_FILE = 'cefrj.csv'       # 放在词库同一个目录（data/）
LEVEL_TAGS = {'zk': 0, 'gk': 1, 'cet4': 2, 'cet6': 3, 'ky': 4, 'toefl': 5, 'ielts': 5, 'gre': 6}
LEVEL_NAMES = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'}
BEYOND = 7
CEFR_LEVELS = {'A1': 0, 'A2': 1, 'B1': 2, 'B2': 3}     # CEFR-J 档 → 等级
# CEFR-J 查不到的词按 wordfreq 的 Zipf 词频分档：(Zipf 下限, 等级)，低于最后一档（含查不到）→ 超纲
ZIPF_BANDS = [(4.5, 2), (4.0, 3), (3.5, 4), (3.0, 5), (2.5, 6)]
# PHRASE List 短语按名次定级：(名次上限, 等级)，超出最后一档 → 超纲（单词不再用 ECDICT 的词频名次）
FREQ_BANDS = [(3000, 0), (6000, 3), (10000, 4), (15000, 5), (25000, 6)]
# ECDICT exchange 的「1:」字段里算真正变形的类型：过去式、过去分词、三单、复数、比较级、最高级。
# 现在分词（i）要看语境词性：当动词用才算（名词化的 longing、shelling 不算）
INFLECTIONS = frozenset('pd3srt')
VERB_POS = ('VERB', 'AUX')
```

**src/readbuddy/ecdict.py 修改 3/7**：把

```python
    """按词频名次分档（FREQ_BANDS）；名次 ≤0 或超出最后一档 → 超纲。单词和 PHRASE List 短语共用。"""
```

替换为：

```python
    """按名次分档（FREQ_BANDS）；名次 ≤0 或超出最后一档 → 超纲。只给 PHRASE List 短语用。"""
```

**src/readbuddy/ecdict.py 修改 4/7**：把

```python
                return level
    return BEYOND
```

替换为：

```python
                return level
    return BEYOND


@functools.lru_cache(maxsize=65536)
def zipf_level(word: str) -> int:
    """wordfreq 的 Zipf 词频分档（ZIPF_BANDS）；低于最后一档或查不到 → 超纲。"""
    from wordfreq import zipf_frequency        # 第一次查时才载入词频数据
    z = zipf_frequency(word, 'en')
    return next((level for low, level in ZIPF_BANDS if z >= low), BEYOND)


def load_cefrj(path) -> dict[str, int]:
    """读 CEFR-J 词表 CSV（列 headword、pos、CEFR）→ {小写词: 等级}。词头里用 / 分开的异体（adviser/advisor）各算一个；
    同一个词有几个词性时取最低的一档。读不了、格式不对的行跳过。"""
    out: dict[str, int] = {}
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            level = CEFR_LEVELS.get((r.get('CEFR') or '').strip().upper())
            if level is None:
                continue
            for w in (r.get('headword') or '').split('/'):
                w = w.strip().lower()
                if w:
                    out[w] = min(level, out.get(w, level))
    return out
```

**src/readbuddy/ecdict.py 修改 5/7**：把

```python
class Dictionary:
    def __init__(self, db_path):
        if not Path(db_path).exists():
            raise FileNotFoundError(f'找不到词库 {db_path}，请先运行：python -m readbuddy fetch-dict')
```

替换为：

```python
def fetch_cefrj(data_dir) -> Path:
    """下载 CEFR-J 词表（约 230 KB，已下载就跳过），返回 CSV 路径。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / CEFRJ_FILE
    if not path.exists():
        print('下载 CEFR-J 词表（约 230 KB）…', file=sys.stderr)
        part = path.with_suffix('.part')
        try:
            urllib.request.urlretrieve(CEFRJ_URL, part)
            if not load_cefrj(part):
                raise OSError('文件里没有词条')
            os.replace(part, path)
        except (OSError, ValueError, csv.Error) as e:   # 含 URLError / HTTPError / 磁盘写入错误 / 内容不对
            try:
                part.unlink()
            except OSError:
                pass
            raise RuntimeError(f'下载 CEFR-J 词表失败：{e}。请检查网络后重试') from None
    print(f'CEFR-J 词表：{len(load_cefrj(path))} 词 → {path}', file=sys.stderr)
    return path


class Dictionary:
    def __init__(self, db_path, cefrj_path=None):
        """cefrj_path 默认是词库同目录的 cefrj.csv；没有这个文件（或读不了）时不用 CEFR-J，只按考试标签和词频定级。"""
        if not Path(db_path).exists():
            raise FileNotFoundError(f'找不到词库 {db_path}，请先运行：python -m readbuddy fetch-dict')
        cefrj_path = Path(db_path).with_name(CEFRJ_FILE) if cefrj_path is None else Path(cefrj_path)
        try:
            self.cefrj = load_cefrj(cefrj_path)
        except (OSError, ValueError, csv.Error):
            self.cefrj = {}
```

**src/readbuddy/ecdict.py 修改 6/7**：把

```python
        # v1.3 之前建的库没有 oxford、collins 两列：照旧规则定级（没名次 = 超纲），由命令行提示重建
```

替换为：

```python
        # v1.3 之前建的库没有 oxford、collins 两列：照样能用（定级不用这两列），由命令行提示重建
```

**src/readbuddy/ecdict.py 修改 7/7**：把

```python
    def level(self, key: str) -> int:
        e = self.entry(key)
        if e is None:
            return BEYOND
        lv = [LEVEL_TAGS[t] for t in e.tags if t in LEVEL_TAGS]
        if lv:
            return min(lv)
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        if ranks:
            return freq_level(min(ranks))
        if e.oxford or e.collins >= COLLINS_BASIC:
            return 0
        return COLLINS_ONE_LEVEL if e.collins == 1 else BEYOND
```

替换为：

```python
    def inflection_base(self, key: str, upos: str = '') -> str | None:
        """key 是另一个词的真正变形（时态、复数、比较级、分词）时返回那个原形，否则 None。依据 ECDICT 的 exchange：
        「0:」是原形，「1:」是变形类型；只是现在分词（i）时还要看语境词性 upos，当动词用才算变形，
        名词化的 -ing 词（the shelling）不算。原形就是自己（excited）或词库里没有原形的，返回 None。"""
        e = self.entry(key)
        if e is None:
            return None
        fields = dict(part.split(':', 1) for part in e.exchange.split('/') if ':' in part)
        base, kinds = fields.get('0', '').lower(), set(fields.get('1', ''))
        if not base or base == key.lower() or self.entry(base) is None:
            return None
        return base if kinds & INFLECTIONS or ('i' in kinds and upos in VERB_POS) else None

    def lemma(self, key: str, upos: str = '') -> str:
        """词条用的原形：真正的变形（comes、rang、landmarks）换成有释义的原形，其他照旧。"""
        base = self.inflection_base(key, upos)
        be = self.entry(base) if base else None
        return base if be is not None and be.translation else key.lower()

    def exam_level(self, key: str) -> int | None:
        """词条本身的考试标签里最低的一档；没有标签返回 None。"""
        e = self.entry(key)
        levels = [LEVEL_TAGS[t] for t in e.tags if t in LEVEL_TAGS] if e is not None else []
        return min(levels) if levels else None

    def level(self, key: str, upos: str = '') -> int:
        """单词等级：各来源取较低的一档（docs/adr/0001-cefrj-first-word-levels.md）。
        - 考试标签：词条本身没有时，借原形的，但只限真正的变形（见 inflection_base，-ing 词要看语境词性 upos）；
        - CEFR-J 能查到（只按原词查，不借原形）：CEFR-J 档和考试标签取较低；
        - CEFR-J 查不到：考试标签和 wordfreq 词频档取较低；都没有 → 超纲。"""
        k = key.lower()
        exam = self.exam_level(k)
        if exam is None:
            base = self.inflection_base(k, upos)
            exam = self.exam_level(base) if base else None
        other = self.cefrj.get(k)
        if other is None:
            other = zipf_level(k)
        return other if exam is None else min(exam, other)
```

- [ ] **Step 5: 改 `translate.py`（按语境词性定级；AI 补充的单词先还原原形）**

`src/readbuddy/translate.py` 共 3 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/translate.py 修改 1/3**：把

```python
    """（原文形式, 词典词头, 等级）：四级及以上、按词头去重、避开专名。"""
    lem = dict(p.lem)
```

替换为：

```python
    """（原文形式, 词典词头, 等级）：四级及以上、按词头去重、避开专名。"""
    lem, tokpos = dict(p.lem), dict(p.tokpos)
```

**src/readbuddy/translate.py 修改 2/3**：把

```python
        lv = dic.level(key)
```

替换为：

```python
        lv = dic.level(key, tokpos.get(s, ''))
```

**src/readbuddy/translate.py 修改 3/3**：把

```python
        level = dic.level(key)
        if level < MIN_NOTE_LEVEL:
            return None
        lemma = key
```

替换为：

```python
        upos = dict(p.tokpos).get(s, '')
        lemma = dic.lemma(key, upos)       # spaCy 没还原的变形（comes、rang）先换成原形，再定级
        level = dic.level(lemma, upos)
        if level < MIN_NOTE_LEVEL:
            return None
```

- [ ] **Step 6: 入口：fetch-dict / 重建词库下载 CEFR-J，命令行提示，设置页显示**

`src/readbuddy/cli.py` 共 4 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/cli.py 修改 1/4**：把

```python
from .ecdict import Dictionary, fetch
```

替换为：

```python
from .ecdict import Dictionary, fetch, fetch_cefrj
```

**src/readbuddy/cli.py 修改 2/4**：把

```python
        print('提示：词库是旧版（缺牛津 3000 和柯林斯星级），cannot 这类没有词频名次的词会被当成超纲；'
              '运行 python -m readbuddy fetch-dict 重建（已下载的文件不会重新下载）', file=sys.stderr)
```

替换为：

```python
        print('提示：词库是旧版（缺牛津 3000 和柯林斯星级）；'
              '运行 python -m readbuddy fetch-dict 重建（已下载的文件不会重新下载）', file=sys.stderr)
    if not dic.cefrj:
        print(f'提示：没有 CEFR-J 词表 {data / "cefrj.csv"}，单词等级只按考试标签和词频定（cute、excited 这类常用词会偏高）；'
              f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
```

**src/readbuddy/cli.py 修改 3/4**：把

```python
    sub.add_parser('fetch-dict', help='下载 ECDICT 和 PHRASE List 并建词库（只需一次）')
```

替换为：

```python
    sub.add_parser('fetch-dict', help='下载 ECDICT、PHRASE List 和 CEFR-J 词表并建词库（只需一次）')
```

**src/readbuddy/cli.py 修改 4/4**：把

```python
            fetch_list(data)
```

替换为：

```python
            fetch_list(data)
            fetch_cefrj(data)
```

`src/readbuddy/web/jobs.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/jobs.py 修改 1/2**：把

```python
from ..ecdict import Dictionary, fetch
```

替换为：

```python
from ..ecdict import Dictionary, fetch, fetch_cefrj
```

**src/readbuddy/web/jobs.py 修改 2/2**：把

```python
            fetch_list(self.data)
```

替换为：

```python
            fetch_list(self.data)
            fetch_cefrj(self.data)
```

`src/readbuddy/web/app.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/app.py 修改 1/1**：把

```python
                        'phrase_list': (data / 'phrase-list.tsv').exists()},
```

替换为：

```python
                        'phrase_list': (data / 'phrase-list.tsv').exists(), 'cefrj': (data / 'cefrj.csv').exists()},
```

`src/readbuddy/web/pages.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/pages.py 修改 1/1**：把

```python
            f'<dt>短语表</dt><dd>{"有" if d["phrase_list"] else "没有"}</dd></dl>'
            '<p class="hint">重建会下载 ECDICT（约 63 MB）和 PHRASE List（已下载的不会重新下载），排在翻译任务后面做。</p>'
```

替换为：

```python
            f'<dt>短语表</dt><dd>{"有" if d["phrase_list"] else "没有"}</dd>'
            f'<dt>CEFR-J 词表</dt><dd>{"有" if d.get("cefrj") else "没有（单词等级只按考试标签和词频定）"}</dd></dl>'
            '<p class="hint">重建会下载 ECDICT（约 63 MB）、PHRASE List 和 CEFR-J 词表（已下载的不会重新下载），'
            '排在翻译任务后面做。</p>'
```

- [ ] **Step 7: 更新 README（升级说明、数据来源）**

`README.md` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**README.md 修改 1/2**：把

````markdown
./dev python -m readbuddy fetch-dict         # 下载 ECDICT 词库（约 63 MB，只需一次）
./dev python -m readbuddy ping               # 测试大模型连接
```

从 v1.3 之前的版本升级后，要重新运行一次 `./dev python -m readbuddy fetch-dict`：v1.3 的词库多了牛津 3000 和柯林斯星级两列（oxford、collins），旧词库能用，但没有名次的常见词（如 cannot）会被当成超纲。已下载的文件不会重新下载。
````

替换为：

````markdown
./dev python -m readbuddy fetch-dict         # 下载 ECDICT 词库（约 63 MB）、短语表和 CEFR-J 词表，只需一次
./dev python -m readbuddy ping               # 测试大模型连接
```

从 v1.3 之前的版本升级后，要重新运行一次 `./dev python -m readbuddy fetch-dict`：v1.3 的词库多了牛津 3000 和柯林斯星级两列（oxford、collins）。已下载的文件不会重新下载。

单词等级改成「考试标签、CEFR-J、wordfreq 词频取较低的一档」（理由见 `docs/adr/0001-cefrj-first-word-levels.md`）之后：先重建开发镜像（`docker compose -f compose.dev.yml build`，新增依赖 wordfreq），再运行一次 `fetch-dict`（或在网页「设置」里点「重建词库」）下载 CEFR-J 词表。没有这个词表也能用，只是 cute、excited 这类常用词的等级会偏高。已经翻好的书不用重新翻译：以后每次重新生成阅读页（补翻、补做长难句）都会按新规则重算全书单词的等级，不花钱。
````

**README.md 修改 2/2**：把

```markdown
设计文档：`docs/superpowers/specs/2026-12-20-readbuddy-design.md`。
```

替换为：

```markdown
设计文档：`docs/superpowers/specs/2026-12-20-readbuddy-design.md`。

## 数据来源

- 词典：[ECDICT](https://github.com/skywind3000/ECDICT)（MIT）。
- 单词等级用到 CEFR-J 词表（`data/cefrj.csv`，由 `fetch-dict` 从 [olp-en-cefrj](https://github.com/openlanguageprofiles/olp-en-cefrj) 下载）：The CEFR-J Wordlist Version 1.5. Compiled by Yukio Tono, Tokyo University of Foreign Studies.
- 词频分档用 [wordfreq](https://github.com/rspeer/wordfreq)，它的数据按 CC BY-SA 4.0 授权。
```

- [ ] **Step 8: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_ecdict.py tests/test_translate.py tests/test_cli.py tests/test_web_api.py tests/test_web_jobs.py tests/test_web_pages.py 2>&1 | tail -1`
Expected: `165 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `391 passed`

- [ ] **Step 9: 提交**

```bash
git add pyproject.toml docker/Dockerfile.dev src/readbuddy/ecdict.py src/readbuddy/translate.py src/readbuddy/cli.py \
  src/readbuddy/web/jobs.py src/readbuddy/web/app.py src/readbuddy/web/pages.py README.md tests/helpers.py \
  tests/test_ecdict.py tests/test_translate.py tests/test_cli.py tests/test_web_api.py tests/test_web_jobs.py \
  tests/test_web_pages.py
git commit -m "fix: 单词等级改为考试标签、CEFR-J、wordfreq 取较低（ADR 0001）；变形先还原原形

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: 重新生成阅读页时自动重算单词等级（enrich.relevel）

**Files:**
- Modify: `src/readbuddy/enrich.py`
- Test: `tests/test_enrich.py`、`tests/test_pipeline.py`（追加）

**Interfaces:**
- Consumes: `Dictionary.lemma / level / entry`（Task 2）；`translate.MIN_NOTE_LEVEL`（函数内导入，避免循环导入）；`Note`、`Part`、`Para.tokpos`。
- Produces: `enrich.relevel(book, dic) -> None`：非熟词僻义的单词词条和短语子条目，词头在词库里的，按语境词性换成原形、重算等级；整条（连子条目）低于 `MIN_NOTE_LEVEL` 的词条清掉重点表达（`key`、`usage`、例句）；熟词僻义、短语本身的等级、词库里没有的词头都不动。`finalize(book, dic)` 开头先调 `relevel`，所以 `pipeline.run`（翻译、补翻）和之后的 `run_long`（补做长难句，Task 9）每次重新生成阅读页都会重算，不调用大模型。

- [ ] **Step 1: 写失败的测试**

`tests/test_enrich.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_enrich.py 修改 1/2**：把

```python
from readbuddy.enrich import finalize
from readbuddy.model import Book, Chapter, Para
```

替换为：

```python
from readbuddy.enrich import finalize, relevel
from readbuddy.model import Book, Chapter, Note, Para, Part
```

**tests/test_enrich.py 修改 2/2**：把

```python
    assert p.wpos == []
```

替换为：

```python
    assert p.wpos == []


def test_relevel_words_and_parts(dic):
    en = 'Nadya comes in. The shelling began, so we took possession of it, longing for peace.'
    at = en.index
    notes = [
        Note(text='comes', start=at('comes'), lemma='comes', kind='word', level=7, gloss='来', key=True, usage='u',
             example_en='e', example_zh='例'),                                        # 旧数据：变形当成超纲
        Note(text='shelling', start=at('shelling'), lemma='shelling', kind='word', level=6, gloss='炮击'),
        Note(text='took possession of', start=at('took'), lemma='take possession of', kind='phrase', level=4, gloss='占有',
             parts=[Part(text='possession', start=at('possession'), lemma='possession', level=6, gloss='拥有')]),
        Note(text='longing', start=at('longing'), lemma='longing', kind='word', level=6, gloss='渴望', rare=True),
        Note(text='Nadya', start=0, lemma='nadya', kind='word', level=7, gloss='娜佳'),       # 词库里没有：不动
    ]
    p = Para(id='c1-p1', en=en, sents=[(0, len(en))], notes=notes,
             tokpos=[(at('comes'), 'AUX'), (at('shelling'), 'NOUN'), (at('longing'), 'NOUN')])
    relevel(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])]), dic)
    comes, shelling, phrase, longing, nadya = p.notes
    assert (comes.lemma, comes.level, comes.key, comes.usage) == ('come', 0, False, '')   # 换成原形；低于四级不再算重点
    assert (shelling.lemma, shelling.level) == ('shelling', 5)                          # 名词化的 -ing：按词频
    assert (phrase.level, phrase.parts[0].level) == (4, 2)                              # 短语不动，子条目重算
    assert (longing.level, longing.rare) == (6, True)                                   # 熟词僻义不动
    assert (nadya.lemma, nadya.level) == ('nadya', 7)


def test_finalize_relevels(dic):
    en = 'The shelling began.'
    p = Para(id='c1-p1', en=en, notes=[Note(text='shelling', start=4, lemma='shelling', kind='word', level=6, gloss='炮击')])
    finalize(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])]), dic)
    assert p.notes[0].level == 5
```

`tests/test_pipeline.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_pipeline.py 修改 1/1**：把

```python
    assert f'class="shelf" href="{SHELF_HREF}" hidden' in (site / 'c1.html').read_text('utf-8')
```

替换为：

```python
    assert f'class="shelf" href="{SHELF_HREF}" hidden' in (site / 'c1.html').read_text('utf-8')


def test_regenerating_site_relevels_stored_words(setup):
    _run(setup, ['c1'], FakeLLM(responder))
    bj = setup[0] / 'bk' / 'book.json'
    book = Book.load(bj)
    note = book.chapters[0].paras[0].notes[0]
    assert (note.lemma, note.level) == ('universally', 4)
    note.level = 7                                                   # 按旧规则定的等级
    book.save(bj)
    llm = FakeLLM(responder)
    _run(setup, ['c2'], llm)                                         # 补翻别的章：全书单词按现在的规则重算
    assert Book.load(bj).chapters[0].paras[0].notes[0].level == 4
    assert all(c[2] != 'BatchOut' or '[c1-' not in c[1] for c in llm.calls)     # c1 没有重翻
    assert '"lv": 4' in (setup[0] / 'bk' / 'site' / 'c1.html').read_text('utf-8')
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_enrich.py tests/test_pipeline.py 2>&1 | tail -3`
Expected: 收集阶段报错 `ImportError: cannot import name 'relevel' from 'readbuddy.enrich'`。单独跑 `tests/test_pipeline.py`：`test_regenerating_site_relevels_stored_words` 失败（`assert 7 == 4`，等级没有重算），其余 15 个通过。

- [ ] **Step 3: 改 `enrich.py`**

`src/readbuddy/enrich.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/enrich.py 修改 1/2**：把

```python
"""④ 把正文每个单词解析成词典词头，并收集本书小词典（网页点词查义用）。"""
```

替换为：

```python
"""④ 按现在的规则重算单词等级，把正文每个单词解析成词典词头，并收集本书小词典（网页点词查义用）。"""
```

**src/readbuddy/enrich.py 修改 2/2**：把

```python
def finalize(book: Book, dic: Dictionary) -> None:
    """写入 p.lem（词头）、p.wpos（词性能让弹窗换一行释义打头的词）和 book.dictionary（每词最多 4 行释义）。"""
```

替换为：

```python
def relevel(book: Book, dic: Dictionary) -> None:
    """按现在的规则（Dictionary.level）重算全书单词词条和短语子条目的等级，不调用大模型。
    每次重新生成阅读页都会调用（翻译、补翻、补做长难句），已经翻好的书不用重翻就能用上新规则。
    - spaCy 没还原的变形（comes、rang）顺手换成原形（Dictionary.lemma），语境词性取 p.tokpos；
    - 熟词僻义（等级是 AI 按语境给的）和短语本身的等级不动；词头不在词库里的（换过词库）不动；
    - 重算后整条（连子条目）低于 MIN_NOTE_LEVEL 的词条不再算重点表达（和 unify_phrase_levels 同一条规则）。"""
    from .translate import MIN_NOTE_LEVEL      # translate 也引用本模块的上游，放函数内避免循环导入
    for ch in book.chapters:
        for p in ch.paras:
            if p.kind != 'text' or not p.notes:
                continue
            tokpos = dict(p.tokpos)
            for n in p.notes:
                words = [n] if n.kind == 'word' and not n.rare else []
                for x in words + list(n.parts):
                    if dic.entry(x.lemma) is None:
                        continue
                    upos = tokpos.get(x.start, '')
                    x.lemma = dic.lemma(x.lemma, upos)
                    x.level = dic.level(x.lemma, upos)
                if not n.rare and n.max_level() < MIN_NOTE_LEVEL:
                    n.key, n.usage, n.example_en, n.example_zh = False, '', '', ''


def finalize(book: Book, dic: Dictionary) -> None:
    """先按现在的规则重算单词等级（relevel），再写入 p.lem（词头）、p.wpos（词性能让弹窗换一行释义打头的词）
    和 book.dictionary（每词最多 4 行释义）。"""
    relevel(book, dic)
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_enrich.py tests/test_pipeline.py 2>&1 | tail -1`
Expected: `22 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `394 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/enrich.py tests/test_enrich.py tests/test_pipeline.py
git commit -m "feat: 重新生成阅读页时按现在的规则重算全书单词等级

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 4: 数据模型 + 程序初筛（sentences.py）

**Files:**
- Modify: `src/readbuddy/model.py`（`LongCand`、`Chunk`、`Layer`、`Analysis`；`Para.analyses`、`Para.lscand`；`Chapter.long`）
- Create: `src/readbuddy/sentences.py`
- Modify: `src/readbuddy/nlp.py`（`analyze` 写 `p.lscand`）
- Modify: `tests/conftest.py`（自动清掉 `READBUDDY_JEV_*`）
- Test: `tests/test_sentences.py`（新）、`tests/test_model.py`（追加）

**Interfaces:**
- Consumes: `model.WORD_RE`；`nlp.get_nlp()`、`nlp.analyze(book, phrases=None)`（已有）。
- Produces: `model.LongCand(sent: int, words: int, clauses: int, depth: int, subj: int, gap: int, coord: float, tags: list[str] = [])`；`model.Chunk(text: str, role: Literal['main','sub','mod','ins'])`；`model.Layer(en: str, zh: str, role: str = '')`；`model.Analysis(sent: int, level: int, tags: list[str] = [], words: int, chunks: list[Chunk], trunk_en: str, trunk_zh: str, layers: list[Layer], point: str, how: str)`；`Para.analyses: list[Analysis] = []`（写进 book.json）；`Para.lscand: list[LongCand]`（`exclude=True`，`nlp.analyze` 填）；`Chapter.long: bool = False`。
- Produces: `sentences` 的标签常量 `CONCESSIVE='让步倒装'`、`NEG_INV='否定倒装'`、`SUBJ_INV='虚拟倒装'`、`CLEFT='强调句'`、`ABSOLUTE='独立主格'`、`PARTICIPLE='前置分词状语'`、`LONG_SUBJ='长主语'`、`INTERRUPT='插入语隔断'`、`NESTED='多层嵌套'`、`COMPARE='比较结构'`、`SO_THAT='so/such…that 结果状语'`，`TAGS`、`STRONG`、`NEG_OPENERS`、`ONLY_ADVERBIALS`、`MIN_WORDS=20`、`MID_WORDS=25`、`LONG_WORDS=40`、`FLAT_COORD=0.15`、`LONG_SUBJ_WORDS=8`；`features(sent: spacy.tokens.Span, k: int) -> LongCand`；`is_candidate(c: LongCand) -> bool`；`candidates(doc: spacy.tokens.Doc) -> list[LongCand]`（`sent` 是 `doc.sents` 的下标，和 `p.sents` 一致）。
- 规格 v2.1 的两处初筛改动：否定倒装含 Only + 状语（*Only after the war ended did he return*，助动词不必紧跟状语，见取舍 13）；候选条件多一条「≥25 词且 ≥1 个从句」。

- [ ] **Step 1: 写失败的测试**

`tests/conftest.py` 加一个自动夹具（仓库的 `.env` 里有真的 Jev 配置，`./dev` 会载入；每个测试都清掉，要测 Jev 的用例自己给配置和假接口）。

`tests/conftest.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/conftest.py 修改 1/1**：把

```python
    d.close()
```

替换为：

```python
    d.close()


@pytest.fixture(autouse=True)
def _no_jev(monkeypatch):
    """./dev 会载入 .env：清掉 READBUDDY_JEV_*，测试里一律不连真的 Jev（要测 Jev 的用例自己给配置和假接口）。"""
    import os
    for k in list(os.environ):
        if k.startswith('READBUDDY_JEV_'):
            monkeypatch.delenv(k)
```

新建 `tests/test_sentences.py`：

```python
"""长难句的程序初筛：结构标签（每种至少一个正例、一个反例）、指标、成为候选的条件。"""
import pytest

from readbuddy import sentences as S
from readbuddy.model import Book, Chapter, LongCand, Para
from readbuddy.nlp import analyze, get_nlp

PRIDE = ('However little known the feelings or views of such a man may be on his first entering a neighbourhood, '
         'this truth is so well fixed in the minds of the surrounding families, that he is considered as the '
         'rightful property of some one or other of their daughters.')
FLAT = ('We bought apples, oranges, pears, bananas, grapes, plums, cherries, lemons, limes, melons, peaches, apricots, '
        'figs, dates, nuts, walnuts, almonds, chestnuts, and berries, and then we went home and slept and ate and '
        'talked and laughed and sang and danced all night.')
DIALOGUE = '“My dear Mr. Bennet,” said his lady to him one day, “have you heard that Netherfield Park is let at last?”'


def feats(text: str) -> LongCand:
    return S.features(next(get_nlp()(text).sents), 0)


@pytest.mark.parametrize('tag, yes, no', [
    (S.CONCESSIVE, 'Whatever the reason may be, we must go.', 'However, he did not come.'),
    (S.CONCESSIVE, PRIDE, 'Whatever you want is fine.'),
    (S.NEG_INV, 'Never had she seen such a crowd.', 'Hardly anyone came to the party.'),
    (S.NEG_INV, 'Not only did he lie, but he also stole.', 'Little children play in the park.'),
    (S.NEG_INV, 'Only after the war ended did he return home.', 'Only after the war ended, he returned home.'),
    (S.NEG_INV, 'Only when the guests had gone was she able to rest.', 'Only a few people came to the party.'),
    (S.NEG_INV, 'Only then did I realise the truth.', 'Only then he smiled at her.'),
    (S.SUBJ_INV, 'Had I known the truth, I would have stayed.', 'Had you seen it before?'),
    (S.CLEFT, 'It was John who broke the window.', 'It is clear that he is wrong.'),
    (S.CLEFT, 'It was in London that I first met her.', 'It was such a cold day that we stayed in.'),
    (S.ABSOLUTE, 'The dinner finished, the guests went home.', 'When the dinner finished, the guests went home.'),
    (S.ABSOLUTE, 'He stood by the door, his hands trembling with cold.', 'He went home, tired and hungry.'),
    (S.PARTICIPLE, 'Walking along the river, she saw a boat.', 'Walking is good for you.'),
    (S.LONG_SUBJ, 'The old man who had lived in the cottage by the river for many years finally left.', 'The man left.'),
    (S.INTERRUPT, 'The plan, however, failed.', 'My father finally recovered, which was good.'),
    (S.NESTED, 'The man who lives next door to the woman that you met yesterday is my uncle.',
     'The man who lives next door is my uncle.'),
    (S.COMPARE, 'The more you read, the more you learn.', 'He ran as soon as possible.'),
    (S.COMPARE, 'He ran as fast as he could.', 'He ran fast.'),
    (S.SO_THAT, 'He was so tired that he fell asleep.', 'I left early so that I could sleep.'),
])
def test_tag_positive_and_negative(tag, yes, no):
    assert tag in feats(yes).tags
    assert tag not in feats(no).tags


def test_metrics_of_pride_sentence():
    c = feats(PRIDE)
    assert c.words == 48 and c.clauses >= 2 and c.depth >= 2 and c.coord < 0.15
    assert S.CONCESSIVE in c.tags and S.SO_THAT in c.tags
    assert S.is_candidate(c)


def test_flat_list_dialogue_and_short_sentences_are_not_candidates():
    flat = feats(FLAT)
    assert flat.words >= 40 and flat.coord >= S.FLAT_COORD and not S.is_candidate(flat)
    assert not S.is_candidate(feats(DIALOGUE))
    assert not S.is_candidate(feats('Mr. Bennet went home at last.'))


def test_candidate_rules():
    base = dict(sent=0, clauses=0, depth=0, subj=1, gap=1, coord=0.0, tags=[])
    assert S.is_candidate(LongCand(**{**base, 'words': 6, 'tags': [S.NEG_INV]}))           # 强结构：多短都算
    assert not S.is_candidate(LongCand(**{**base, 'words': 6, 'tags': [S.PARTICIPLE]}))     # 弱结构不够
    assert S.is_candidate(LongCand(**{**base, 'words': 20, 'clauses': 2}))
    assert not S.is_candidate(LongCand(**{**base, 'words': 19, 'clauses': 2}))
    assert S.is_candidate(LongCand(**{**base, 'words': 20, 'tags': [S.LONG_SUBJ]}))
    assert S.is_candidate(LongCand(**{**base, 'words': 20, 'tags': [S.INTERRUPT]}))
    assert S.is_candidate(LongCand(**{**base, 'words': 25, 'clauses': 1}))                  # 很长、只有一个从句
    assert not S.is_candidate(LongCand(**{**base, 'words': 24, 'clauses': 1}))
    assert not S.is_candidate(LongCand(**{**base, 'words': 39, 'clauses': 0}))
    assert S.is_candidate(LongCand(**{**base, 'words': 40, 'coord': 0.1}))
    assert not S.is_candidate(LongCand(**{**base, 'words': 40, 'coord': 0.2}))


def test_analyze_fills_lscand_with_sentence_index():
    en = 'She left. ' + PRIDE + ' He laughed.'
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en=en)])])
    analyze(book)
    p = book.chapters[0].paras[0]
    assert [c.sent for c in p.lscand] == [1]
    a, b = p.sents[1]
    assert p.en[a:b] == PRIDE
    assert 'lscand' not in p.model_dump_json()                         # 只在构建时用，不写进 book.json
```

`tests/test_model.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_model.py 修改 1/1**：把

```python
        'Mr', 'Bennet', 'Mr', 'Bennet', 'him', 'She', 'Ph', 'D', 'a', 'The']              # 只认单字母分段的缩写
```

替换为：

```python
        'Mr', 'Bennet', 'Mr', 'Bennet', 'him', 'She', 'Ph', 'D', 'a', 'The']              # 只认单字母分段的缩写


def test_analyses_roundtrip_and_old_book_json(tmp_path):
    from readbuddy.model import Analysis, Chunk, Layer, LongCand
    a = Analysis(sent=0, level=4, tags=['让步倒装'], words=5, chunks=[Chunk(text='Hello there.', role='main')],
                 trunk_en='Hello', trunk_zh='你好', layers=[Layer(en='Hello', zh='你好', role='主干')], point='难点', how='读法')
    p = Para(id='c1-p1', en='Hello there.', sents=[(0, 12)], analyses=[a],
             lscand=[LongCand(sent=0, words=2, clauses=0, depth=0, subj=1, gap=0, coord=0.0)])
    b = Book(title='T', chapters=[Chapter(id='c1', title='I', long=True, paras=[p])])
    b.save(tmp_path / 'book.json')
    text = (tmp_path / 'book.json').read_text('utf-8')
    assert 'lscand' not in text and '"long": true' in text
    back = Book.load(tmp_path / 'book.json')
    assert back.chapters[0].long and back.chapters[0].paras[0].analyses == [a]
    old = '{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "x"}]}]}'
    (tmp_path / 'old.json').write_text(old, encoding='utf-8')
    ob = Book.load(tmp_path / 'old.json')                                  # 没有 analyses、long 的旧 book.json
    assert ob.chapters[0].long is False and ob.chapters[0].paras[0].analyses == []
    assert Layer.model_validate({'en': 'a', 'zh': '甲'}).role == ''         # 没有 role 的旧解析
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_sentences.py tests/test_model.py 2>&1 | tail -3`
Expected: 收集阶段报错 `ModuleNotFoundError: No module named 'readbuddy.sentences'`（test_model 的新用例报 `ImportError: cannot import name 'Analysis'`）。

- [ ] **Step 3: 改数据模型**

`src/readbuddy/model.py` 共 3 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/model.py 修改 1/3**：把

```python
class NoteRef(BaseModel):
```

替换为：

```python
class LongCand(BaseModel):
    """程序初筛选出的长难句候选（只在构建时用，不写进 book.json）。sent 是 p.sents 的下标。"""
    sent: int
    words: int                     # 词数（WORD_RE）
    clauses: int                   # 从句数
    depth: int                     # 从句嵌套深度
    subj: int                      # 主句主语的词数
    gap: int                       # 主语开头到主句谓语之间的词数
    coord: float                   # conj、cc 在全句（不含标点）里的比例
    tags: list[str] = []           # 结构标签（sentences.TAGS 里的）


class Chunk(BaseModel):
    text: str
    role: Literal['main', 'sub', 'mod', 'ins']     # 主干、从句、修饰成分、插入语


class Layer(BaseModel):
    en: str                        # 原文片段
    zh: str                        # 这一层的中文意思（不含作用）
    role: str = ''                 # 作用，2~4 个字（让步、时间、主干、结果）；旧数据没有时为空


class Analysis(BaseModel):
    """一句长难句的解析（B 方案）。sent 是 p.sents 的下标，网页按它把「析」按钮放在句末。"""
    sent: int
    level: int                     # 2~7，和词汇共用 ecdict.LEVEL_NAMES
    tags: list[str] = []
    words: int
    chunks: list[Chunk]
    trunk_en: str
    trunk_zh: str
    layers: list[Layer]
    point: str
    how: str


class NoteRef(BaseModel):
```

**src/readbuddy/model.py 修改 2/3**：把

```python
    backref: str = ''              # 注释段落：引用它的正文段落 id（网页在段首显示 ↩）
    phrases: list[PhraseCand] = Field(default_factory=list, exclude=True)   # 候选短语，nlp.analyze 填
    tokpos: list[tuple[int, str]] = Field(default_factory=list, exclude=True)   # [词起始偏移, spaCy 词性]，nlp.analyze 填
```

替换为：

```python
    backref: str = ''              # 注释段落：引用它的正文段落 id（网页在段首显示 ↩）
    analyses: list[Analysis] = []  # 长难句解析，按 sent 排序；旧的 book.json 没有这个键，照样能读
    phrases: list[PhraseCand] = Field(default_factory=list, exclude=True)   # 候选短语，nlp.analyze 填
    tokpos: list[tuple[int, str]] = Field(default_factory=list, exclude=True)   # [词起始偏移, spaCy 词性]，nlp.analyze 填
    lscand: list[LongCand] = Field(default_factory=list, exclude=True)        # 长难句候选，nlp.analyze 填
```

**src/readbuddy/model.py 修改 3/3**：把

```python
    paras: list[Para] = []
```

替换为：

```python
    paras: list[Para] = []
    long: bool = False             # 做过长难句解析（哪怕一句都没标出）；补做时跳过这些章
```

- [ ] **Step 4: 写 `src/readbuddy/sentences.py`**

注意：spaCy 的 `Token` 每次取（`t.head`、`span.root`）都是新对象，**比较只能按下标 `t.i`，不能用 `is`**（用 `is` 会在 `_depth` 里死循环）。

```python
"""③′ 长难句的程序初筛（免费）：用 spaCy 依存树给每个句子算指标、认结构，挑出交给 AI 判定的候选句。

候选只是交给 AI 判定的范围，宽一点没关系；真正决定标不标的是 AI（或 Jev）。
结构标签是自写的规则（不依赖外部语法表），只用 en_core_web_sm 的词性、依存关系和词形。
"""
from __future__ import annotations

from .model import WORD_RE, LongCand

CONCESSIVE = '让步倒装'
NEG_INV = '否定倒装'
SUBJ_INV = '虚拟倒装'
CLEFT = '强调句'
ABSOLUTE = '独立主格'
PARTICIPLE = '前置分词状语'
LONG_SUBJ = '长主语'
INTERRUPT = '插入语隔断'
NESTED = '多层嵌套'
COMPARE = '比较结构'
SO_THAT = 'so/such…that 结果状语'
TAGS = (CONCESSIVE, NEG_INV, SUBJ_INV, CLEFT, ABSOLUTE, PARTICIPLE, LONG_SUBJ, INTERRUPT, NESTED, COMPARE, SO_THAT)
STRONG = frozenset({CONCESSIVE, NEG_INV, SUBJ_INV, CLEFT, ABSOLUTE})    # 有一个就成为候选

CLAUSE_DEPS = frozenset({'advcl', 'relcl', 'ccomp', 'csubj', 'csubjpass', 'acl'})
SUBJ_DEPS = ('nsubj', 'nsubjpass', 'csubj', 'csubjpass')
WH_EVER = frozenset({'whatever', 'whoever', 'whichever', 'wherever', 'whenever'})
NEG_OPENERS = (('not', 'only'), ('no', 'sooner'), ('not', 'until'),
               ('never',), ('seldom',), ('hardly',), ('scarcely',), ('rarely',), ('little',), ('nowhere',),
               ('nor',), ('neither',))
# Only + 状语开头的倒装（Only after the war ended did he return）：only 后面紧跟的词
ONLY_ADVERBIALS = frozenset({'after', 'by', 'if', 'in', 'then', 'when', 'once', 'until', 'through', 'with', 'on',
                             'at', 'because', 'later', 'now'})
BREAKS = frozenset({',', '—', '–', '--', '(', ')'})
QUOTES = frozenset('"“”‘’\'')
LONG_SUBJ_WORDS = 8
MIN_WORDS = 20                 # 结构复杂（从句、长主语、插入语）的句子至少这么多词才成为候选
MID_WORDS = 25                 # 这么长、有一个从句就成为候选（校准时发现「很长、只有一个从句」的难句常被漏掉）
LONG_WORDS = 40                # 没有特别结构、但很长的句子
FLAT_COORD = 0.15              # 并列占比不低于这个就算平铺的列举句


def _is_clause(t) -> bool:
    if t.dep_ == 'acl':
        return t.pos_ in ('VERB', 'AUX')
    if t.dep_ == 'xcomp':
        return any(c.dep_ in ('nsubj', 'nsubjpass') for c in t.children)
    return t.dep_ in CLAUSE_DEPS


def _depth(t) -> int:
    """t 到句子根之间有几层从句（spaCy 的 Token 每次取都是新对象，只能按下标比）。"""
    n = 0
    while t.head.i != t.i:
        if _is_clause(t):
            n += 1
        t = t.head
    return n


def _words(span) -> int:
    return len(WORD_RE.findall(span.text))


def _toks(sent):
    """去掉句首的引号，返回 token 列表。"""
    toks = list(sent)
    while toks and toks[0].text in QUOTES:
        toks = toks[1:]
    return toks


def _concessive(toks) -> bool:
    if len(toks) < 3:
        return False
    a, b = toks[0].lower_, toks[1]
    if a == 'however':
        return b.pos_ in ('ADJ', 'ADV') and b.text not in BREAKS
    if a == 'no' and b.lower_ == 'matter':
        return True
    return a in WH_EVER and toks[0].head.dep_ in ('advcl', 'ccomp') and ',' in toks[0].sent.text


def _is_subject(t) -> bool:
    return t.dep_ in ('nsubj', 'nsubjpass') or t.pos_ in ('PRON', 'PROPN')


def _only_inversion(toks) -> bool:
    """Only + 状语开头，后面某处助动词提到了主语前面（Only when the guests had gone was she able to rest）。
    状语本身可以很长，所以不要求助动词紧跟在状语后面；主语必须挂在这个助动词所在的谓语上。"""
    if len(toks) < 4 or toks[0].lower_ != 'only' or toks[1].lower_ not in ONLY_ADVERBIALS:
        return False
    for aux, subj in zip(toks[2:], toks[3:]):
        verb = aux.i if aux.dep_ == 'ROOT' else aux.head.i
        if aux.pos_ == 'AUX' and _is_subject(subj) and subj.head.i == verb:
            return True
    return False


def _neg_inversion(toks) -> bool:
    low = [t.lower_ for t in toks]
    for op in NEG_OPENERS:
        n = len(op)
        if tuple(low[:n]) == op and len(toks) > n + 1:
            aux, subj = toks[n], toks[n + 1]
            if aux.pos_ == 'AUX' and _is_subject(subj):
                return True
    return _only_inversion(toks)


def _subj_inversion(toks, sent) -> bool:
    if len(toks) < 3 or toks[0].lower_ not in ('had', 'were', 'should'):
        return False
    if sent.text.rstrip(' "”’\'').endswith('?') or ',' not in sent.text:
        return False
    return toks[1].dep_ in ('nsubj', 'nsubjpass') or toks[1].pos_ in ('PRON', 'PROPN')


def _cleft(toks) -> bool:
    if len(toks) < 5 or toks[0].lower_ != 'it' or toks[1].lemma_ != 'be':
        return False
    if toks[2].pos_ == 'ADJ':                       # It is clear that …（形式主语，不是强调句）
        return False
    for t in toks[2:9]:
        if t.text in BREAKS or t.lower_ in ('so', 'such'):    # It was such a cold day that …（结果状语）
            return False
        if t.lower_ in ('that', 'who', 'whom') and t.i > toks[2].i:
            return True
    return False


def _segments(sent):
    """按逗号、破折号切开的片段（token 列表，不含分隔符）。"""
    seg, out = [], []
    for t in sent:
        if t.text in BREAKS:
            if seg:
                out.append(seg)
            seg = []
        elif not t.is_punct:
            seg.append(t)
    if seg:
        out.append(seg)
    return out


def _absolute(sent) -> bool:
    segs = _segments(sent)
    if len(segs) < 2:
        return False
    for i, seg in enumerate(segs):
        if not 2 <= len(seg) <= 12 or any(t.dep_ == 'ROOT' for t in seg):
            continue
        if any(t.dep_ in ('mark', 'cc') or t.pos_ in ('SCONJ', 'CCONJ', 'AUX', 'ADP') or t.tag_ in ('WDT', 'WP', 'WRB')
               for t in seg[:2]):
            continue
        if any(t.dep_ == 'mark' or t.tag_ in ('WDT', 'WP', 'WP$', 'WRB') or t.pos_ == 'AUX' for t in seg):
            continue
        first = seg[0]
        if first.pos_ in ('VERB', 'ADV', 'ADP') or (first.pos_ == 'PRON' and first.tag_ != 'PRP$'):
            continue
        tags_ok = ('VBG', 'VBN', 'VBD') if i == 0 else ('VBG', 'VBN')      # 句首片段：小模型常把 finished 标成 VBD
        for j, t in enumerate(seg[1:], 1):
            if t.tag_ in tags_ok and any(x.pos_ in ('NOUN', 'PROPN') for x in seg[:j]):
                return True
    return False


def _participle(toks, sent) -> bool:
    return bool(toks) and toks[0].tag_ in ('VBG', 'VBN') and ',' in sent.text and toks[0].dep_ != 'ROOT'


def _main_subject(root):
    return next((c for c in root.children if c.dep_ in SUBJ_DEPS), None)


def _interrupted(root, subj) -> bool:
    if subj is None or subj.i > root.i:
        return False
    between = root.doc[subj.left_edge.i:root.i]
    return sum(1 for t in between if t.text in BREAKS) >= 2


def _compare(toks) -> bool:
    low = [t.lower_ for t in toks]
    text = ' '.join(low)
    if ' no more ' in f' {text} ' and 'than' in low or ' no less ' in f' {text} ' and 'than' in low:
        return True
    if low[:1] == ['the'] and len(low) > 1 and (low[1] in ('more', 'less') or toks[1].tag_ in ('JJR', 'RBR')):
        return ', the ' in ' '.join(t.text for t in toks).lower()
    for i in range(len(toks) - 2):
        if low[i] == 'as' and low[i + 2] == 'as' and toks[i + 1].pos_ in ('ADJ', 'ADV'):
            if any(t.dep_ in ('nsubj', 'nsubjpass') for t in toks[i + 3:i + 7]):
                return True
    return False


def _so_that(toks) -> bool:
    for i, t in enumerate(toks[:-1]):
        nxt = toks[i + 1]
        if (t.lower_ == 'so' and nxt.pos_ in ('ADJ', 'ADV') and nxt.lower_ != 'that') or t.lower_ == 'such':
            if any(x.lower_ == 'that' and x.pos_ in ('SCONJ', 'PRON') and x.dep_ != 'det' for x in toks[i + 2:]):
                return True
    return False


def features(sent, k: int) -> LongCand:
    """一个 spaCy 句子（Span）的指标和结构标签。k 是它在段落 p.sents 里的下标。"""
    toks = _toks(sent)
    root = sent.root
    words = _words(sent)
    clauses = sum(1 for t in sent if _is_clause(t))
    depth = max((_depth(t) for t in sent), default=0)
    subj = _main_subject(root)
    subj_words = _words(sent.doc[subj.left_edge.i:subj.right_edge.i + 1]) if subj is not None else 0
    gap = len(WORD_RE.findall(sent.doc[subj.left_edge.i:root.i].text)) if subj is not None and subj.i < root.i else 0
    content = [t for t in sent if not t.is_punct]
    coord = sum(1 for t in content if t.dep_ in ('conj', 'cc')) / max(1, len(content))
    tags = []
    if _concessive(toks):
        tags.append(CONCESSIVE)
    if _neg_inversion(toks):
        tags.append(NEG_INV)
    if _subj_inversion(toks, sent):
        tags.append(SUBJ_INV)
    if _cleft(toks):
        tags.append(CLEFT)
    if _absolute(sent):
        tags.append(ABSOLUTE)
    if _participle(toks, sent):
        tags.append(PARTICIPLE)
    if subj_words >= LONG_SUBJ_WORDS:
        tags.append(LONG_SUBJ)
    if _interrupted(root, subj):
        tags.append(INTERRUPT)
    if depth >= 2:
        tags.append(NESTED)
    if _compare(toks):
        tags.append(COMPARE)
    if _so_that(toks):
        tags.append(SO_THAT)
    return LongCand(sent=k, words=words, clauses=clauses, depth=depth, subj=subj_words, gap=gap,
                    coord=round(coord, 3), tags=tags)


def is_candidate(c: LongCand) -> bool:
    if STRONG & set(c.tags):
        return True
    if c.words >= MIN_WORDS and (c.clauses >= 2 or c.depth >= 2 or LONG_SUBJ in c.tags or INTERRUPT in c.tags):
        return True
    if c.words >= MID_WORDS and c.clauses >= 1:
        return True
    return c.words >= LONG_WORDS and c.coord < FLAT_COORD


def candidates(doc) -> list[LongCand]:
    """一段（spaCy Doc）里的候选句；sent 是 doc.sents 的下标（和 nlp.analyze 写入的 p.sents 一致）。"""
    return [c for c in (features(s, k) for k, s in enumerate(doc.sents)) if is_candidate(c)]
```

- [ ] **Step 5: `nlp.analyze` 写入候选**

`src/readbuddy/nlp.py` 共 3 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/nlp.py 修改 1/3**：把

```python
from .phrases import PhraseIndex, find_phrases
```

替换为：

```python
from .phrases import PhraseIndex, find_phrases
from .sentences import candidates
```

**src/readbuddy/nlp.py 修改 2/3**：把

```python
def analyze(book: Book, phrases: PhraseIndex | None = None) -> dict[str, Candidate]:
    """给每个文字段写入 sents、lem、tokpos（给了 phrases 时还写入候选短语 p.phrases），并返回专名候选（带称谓，如 Mr. Bennet）。"""
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
```

替换为：

```python
def analyze(book: Book, phrases: PhraseIndex | None = None) -> dict[str, Candidate]:
    """给每个文字段写入 sents、lem、tokpos、lscand（长难句候选；给了 phrases 时还写入候选短语 p.phrases），
    并返回专名候选（带称谓，如 Mr. Bennet）。"""
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
```

**src/readbuddy/nlp.py 修改 3/3**：把

```python
        p.tokpos = [(t.idx, t.pos_) for t in doc if t.text[:1].isalpha()]     # 含 a.m. 这类整体成词的缩写
        if phrases is not None:
```

替换为：

```python
        p.tokpos = [(t.idx, t.pos_) for t in doc if t.text[:1].isalpha()]     # 含 a.m. 这类整体成词的缩写
        p.lscand = candidates(doc)
        if phrases is not None:
```

- [ ] **Step 6: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_sentences.py tests/test_model.py tests/test_nlp.py 2>&1 | tail -1`
Expected: `37 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `418 passed`

- [ ] **Step 7: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/sentences.py src/readbuddy/nlp.py tests/conftest.py tests/test_sentences.py tests/test_model.py
git commit -m "feat: 长难句数据模型和程序初筛（指标、结构标签、候选）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Jev 客户端（jev.py）；缓存读写抽成公共函数

**Files:**
- Modify: `src/readbuddy/llm/client.py`（`cache_read`、`cache_write`、`total_usage`；`BaseLLM._get/_put` 改为调用它们，行为不变）
- Modify: `src/readbuddy/llm/__init__.py`
- Create: `src/readbuddy/jev.py`
- Test: `tests/test_jev.py`（新）；`tests/test_llm.py` 不改，必须全过

**Interfaces:**
- Consumes: `readbuddy.__version__`（`'0.1.0'`）；`llm.Usage`。
- Produces: `llm.cache_read(cache_dir: Path | None, key: str) -> dict | None`；`llm.cache_write(cache_dir: Path | None, key: str, value) -> None`；`llm.total_usage(*items: Usage | None) -> Usage`（新对象，各字段相加，`None` 跳过）。
- Produces: `jev.JEV_PASS=0.46`、`JEV_PRICE_IN=0.042`、`JEV_WORKERS=4`、`JEV_MAX_FAILS=5`、`JEV_TIMEOUT=30.0`、`JEV_DOWN='Jev 不可用，已改用主模型判定'`、`USER_AGENT`、`WORTH_Q`、`LEVEL_Q`、`CRITERIA`、`QUESTIONS`（逐字照抄 research 的 `W0`、`L2`）、`PING_SENTENCE`；`class JevError(RuntimeError)`；`@dataclass JevSettings(base_url='', api_key='', model='')`，`JevSettings.from_env(env=None)`、`.enabled -> bool`、`.host -> str`；`@dataclass Verdict(worth: bool, level: int, p: float, score: float, combined: float)`；`jev_level(score: float) -> int`；`combined_score(p, score) -> float`（`(p + score / 4) / 2`）；`verdict(p, score) -> Verdict`（`worth = combined ≥ JEV_PASS`）；`class JevJudge(settings, cache_dir=None, transport=None)`：属性 `usage: Usage`、`disabled: bool`，方法 `judge(sentence, use_cache=True) -> Verdict`（失败抛 `JevError`）、`try_judge(sentence) -> Verdict | None`、`judge_many(sentences: list[str]) -> list[Verdict | None]`（按输入顺序）、`take_notice() -> bool`（停用后只返回一次 True）；`make_judge(settings, cache_dir, transport=None) -> JevJudge | None`（没配置返回 None）；`jev_ping(settings, transport=None) -> tuple[bool, str]`（说明里只有模型名、主机名和示例句的综合分、等级）。

- [ ] **Step 1: 写失败的测试**

新建 `tests/test_jev.py`：

```python
"""Jev（假接口，不连网）：配置、请求格式和请求头、worth 阈值和等级换算、缓存、出错、连续失败后停用、并发上限。"""
import json
import threading
import time

import httpx
import pytest

from readbuddy import __version__
from readbuddy.jev import (CRITERIA, JEV_DOWN, JEV_MAX_FAILS, JEV_PASS, JEV_PRICE_IN, JEV_WORKERS, LEVEL_Q, QUESTIONS,
                           WORTH_Q, JevError, JevJudge, JevSettings, combined_score, jev_level, jev_ping, make_judge,
                           verdict)
from readbuddy.llm import Usage, total_usage

KEY = 'SECRET-JEV-KEY-123'
S = JevSettings(base_url='https://jev.example.com/v1/systemone', api_key=KEY, model='jev-latest')


def ok_body(worth=0.62, score=3.06, inp=500):
    return {'model': 'jev-1.14.0',
            'answers': {'worth': {'type': 'noul', 'noul': worth},
                        'level': {'type': 'score', 'score': score, 'confidence': 0.23, 'legend': {}, 'probabilities': {}}},
            'usage': {'input_tokens': inp, 'output_tokens': 79}}


def judge_with(handler, tmp_path=None):
    return JevJudge(S, tmp_path, transport=httpx.MockTransport(handler))


def test_settings_from_env_needs_all_three():
    env = {'READBUDDY_JEV_BASE_URL': ' https://h.example/v1/systemone ', 'READBUDDY_JEV_API_KEY': 'k',
           'READBUDDY_JEV_MODEL': 'jev-latest'}
    s = JevSettings.from_env(env)
    assert s.enabled and s.base_url == 'https://h.example/v1/systemone' and s.host == 'h.example'
    for k in env:
        assert not JevSettings.from_env({**env, k: ''}).enabled
    assert make_judge(JevSettings(), None) is None                      # 没配置：完全不调用 Jev


def test_request_format_and_headers():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        return httpx.Response(200, json=ok_body())
    v = judge_with(handler).judge('A hard sentence.')
    req = seen[0]
    assert req.method == 'POST' and str(req.url) == S.base_url
    assert req.headers['authorization'] == f'Bearer {KEY}'
    assert req.headers['user-agent'] == f'readbuddy/{__version__}'          # 不能用 Python 默认的 UA（中转回 403）
    assert req.headers['content-type'] == 'application/json'
    body = json.loads(req.content)
    assert body['model'] == 'jev-latest' and body['state'] == 'A hard sentence.'
    q = body['questions']
    assert q == QUESTIONS and set(q) == {'worth', 'level'}                  # 一个请求问两个问题
    assert q['worth'] == {'type': 'noul', 'instructions': WORTH_Q} and 'CET-6 level struggle' in WORTH_Q
    assert q['level'] == {'type': 'score', 'instructions': LEVEL_Q, 'criteria': CRITERIA}
    assert 'GRAMMATICAL STRUCTURE (not vocabulary, not length alone)' in LEVEL_Q
    assert [c.split(':')[0] for c in CRITERIA] == ['CET-4', 'CET-6', 'Postgraduate exam (考研)', 'IELTS/TOEFL', 'GRE']
    assert v.worth and v.level == 5 and v.p == 0.62 and v.score == 3.06


def test_combined_score_threshold_and_level():
    assert JEV_PASS == 0.46
    assert combined_score(0.6, 2.0) == pytest.approx(0.55)
    assert verdict(0.6, 1.4).worth and not verdict(0.5, 1.6).worth           # 0.475 过；0.45 不过
    assert verdict(0.2, 3.0).worth and not verdict(0.62, 0.4).worth          # 两个分互相补：只看 worth 会判反
    assert verdict(0.67, 2.98).combined == pytest.approx(0.7075)
    assert [jev_level(x) for x in (0.22, 0.53, 1.77, 2.34, 2.5, 2.98, 3.06, -1, 9)] == [2, 3, 4, 4, 5, 5, 5, 2, 7]


def test_usage_and_cache(tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=ok_body(inp=500))
    j = judge_with(handler, tmp_path)
    j.judge('One.')
    j.judge('One.')                                                    # 第二次走缓存
    assert len(calls) == 1
    assert (j.usage.calls, j.usage.cached, j.usage.input_tokens, j.usage.output_tokens) == (1, 1, 500, 79)
    assert j.usage.cost == pytest.approx(500 * JEV_PRICE_IN / 1e6)
    files = list(tmp_path.glob('*.json'))
    assert len(files) == 1 and KEY not in files[0].read_text('utf-8')
    j2 = JevJudge(JevSettings(S.base_url, S.api_key, 'jev-other'), tmp_path, transport=httpx.MockTransport(handler))
    j2.judge('One.')                                                   # 换模型：缓存键不同
    assert len(calls) == 2
    j.judge('Two.')                                                    # 换句子：缓存键不同
    assert len(calls) == 3


def test_cache_key_covers_question_set(tmp_path, monkeypatch):
    import readbuddy.jev as jev
    j = JevJudge(S, tmp_path)
    before = j._key('One.')
    monkeypatch.setitem(jev.QUESTIONS, 'level', {**QUESTIONS['level'], 'criteria': CRITERIA[:4]})
    assert j._key('One.') != before                                   # 改了问法（哪怕只是一档的说明）就不命中旧缓存


@pytest.mark.parametrize('resp', [
    httpx.Response(500, text='boom'), httpx.Response(403, text='forbidden'), httpx.Response(200, text='not json'),
    httpx.Response(200, json={'answers': {}}), httpx.Response(200, json={'answers': {'worth': {'noul': 'x'},
                                                                                     'level': {'score': 1}}}),
])
def test_bad_responses_raise_without_key(resp):
    j = judge_with(lambda req: resp)
    with pytest.raises(JevError) as e:
        j.judge('One.')
    assert KEY not in str(e.value)
    assert j.try_judge('One.') is None and j.usage.failed == 1


def test_timeout_is_jev_error():
    def handler(req):
        raise httpx.ReadTimeout('slow', request=req)
    with pytest.raises(JevError):
        judge_with(handler).judge('One.')


def test_consecutive_failures_disable_and_notice_once():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(502)
    j = judge_with(handler)
    assert j.judge_many([f'S{i}.' for i in range(JEV_MAX_FAILS + 3)]) == [None] * (JEV_MAX_FAILS + 3)
    assert j.disabled and len(calls) <= JEV_MAX_FAILS + JEV_WORKERS        # 停用后不再请求（在路上的几个除外）
    n = len(calls)
    assert j.try_judge('More.') is None and len(calls) == n
    assert j.take_notice() and not j.take_notice()
    assert JEV_DOWN == 'Jev 不可用，已改用主模型判定'


def test_success_resets_failure_count():
    state = {'n': 0}

    def handler(req):
        state['n'] += 1
        return httpx.Response(200, json=ok_body()) if state['n'] % 4 == 0 else httpx.Response(500)
    j = judge_with(handler)
    for i in range(12):
        j.try_judge(f'S{i}.')
    assert not j.disabled and not j.take_notice()


def test_at_most_four_requests_in_flight():
    lock, state = threading.Lock(), {'now': 0, 'max': 0}

    def handler(req):
        with lock:
            state['now'] += 1
            state['max'] = max(state['max'], state['now'])
        time.sleep(0.02)
        with lock:
            state['now'] -= 1
        return httpx.Response(200, json=ok_body())
    j = judge_with(handler)
    out = j.judge_many([f'S{i}.' for i in range(12)])
    assert all(v is not None and v.worth for v in out) and state['max'] <= JEV_WORKERS == 4


def test_ping_shows_host_and_model_only():
    ok, msg = jev_ping(S, transport=httpx.MockTransport(lambda req: httpx.Response(200, json=ok_body())))
    assert ok and 'jev-latest @ jev.example.com' in msg and KEY not in msg and '/v1/systemone' not in msg
    assert '综合分 0.69、等级 5' in msg
    ok, msg = jev_ping(S, transport=httpx.MockTransport(lambda req: httpx.Response(401)))
    assert not ok and '401' in msg and KEY not in msg


def test_total_usage_adds_up():
    a, b = Usage(calls=1, input_tokens=10, cost=0.5), Usage(calls=2, cached=1, input_tokens=5, cost=0.25)
    t = total_usage(a, None, b)
    assert (t.calls, t.cached, t.input_tokens, t.cost) == (3, 1, 15, 0.75)
    assert (a.calls, b.calls) == (1, 2)                                 # 不改原来的
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_jev.py 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'readbuddy.jev'`

- [ ] **Step 3: 缓存读写抽成模块函数，加 `total_usage`**

`src/readbuddy/llm/client.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/llm/client.py 修改 1/2**：把

```python
class BaseLLM:
```

替换为：

```python
def total_usage(*items: Usage | None) -> Usage:
    """几份用量加起来（大模型 + Jev），返回新的 Usage；None 跳过。"""
    out = Usage()
    for u in items:
        if u is not None:
            for k in out.__dict__:
                setattr(out, k, getattr(out, k) + getattr(u, k))
    return out


def cache_read(cache_dir: Path | None, key: str) -> dict | None:
    """读缓存（llm-cache/<key>.json）；没有、读不了、损坏都当作没命中。"""
    if cache_dir is None:
        return None
    p = Path(cache_dir) / f'{key}.json'
    try:
        v = json.loads(p.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None                                         # 缓存损坏 → 当作没命中
    return v if isinstance(v, dict) else None


def cache_write(cache_dir: Path | None, key: str, value) -> None:
    """写缓存：唯一临时名 + 替换（并发写同一个 key 不会互相踩）；写不进去就算了（缓存只是省钱用的）。"""
    if cache_dir is None:
        return
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=cache_dir, prefix=f'{key}.',
                                         suffix='.tmp', delete=False) as f:
            tmp = f.name
            f.write(json.dumps(value, ensure_ascii=False))
        os.replace(tmp, Path(cache_dir) / f'{key}.json')
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


class BaseLLM:
```

**src/readbuddy/llm/client.py 修改 2/2**：把

```python
    def _get(self, key: str):
        if self.cache_dir is None:
            return None
        p = self.cache_dir / f'{key}.json'
        try:
            v = json.loads(p.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return None                                     # 缓存损坏 → 当作没命中
        return v if isinstance(v, dict) else None

    def _put(self, key: str, value) -> None:
        if self.cache_dir is not None:
            p = self.cache_dir / f'{key}.json'
            tmp = None
            try:                                            # 唯一临时名：并发写同一个 key 不会互相踩
                with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.cache_dir, prefix=f'{key}.',
                                                 suffix='.tmp', delete=False) as f:
                    tmp = f.name
                    f.write(json.dumps(value, ensure_ascii=False))
                os.replace(tmp, p)
            except OSError:
                if tmp:                                     # 缓存只是省钱用的，写不进去就算了
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
```

替换为：

```python
    def _get(self, key: str):
        return cache_read(self.cache_dir, key)

    def _put(self, key: str, value) -> None:
        cache_write(self.cache_dir, key, value)
```

`src/readbuddy/llm/__init__.py` 整个替换为：

```python
from .client import (AnthropicLLM, BaseLLM, ContentBlocked, LLMError, OpenAICompatLLM, Usage, cache_read, cache_write,
                     make_llm, price_of, total_usage)
from .settings import LLMSettings

__all__ = ['AnthropicLLM', 'BaseLLM', 'ContentBlocked', 'LLMError', 'LLMSettings', 'OpenAICompatLLM', 'Usage',
           'cache_read', 'cache_write', 'make_llm', 'price_of', 'total_usage']
```

- [ ] **Step 4: 写 `src/readbuddy/jev.py`**

```python
"""可选的长难句判定接口 Jev：逐句问两个问题，值不值得解析（worth，0~1）和语法结构的难度（level，0~4 分），
两者合成综合分决定标不标（依据 docs/research/2026-12-21-long-sentence-judging.md、2026-12-21-pride-calibration.md）。

配置只从环境变量读（`.env`），三项都有值才启用：
- READBUDDY_JEV_BASE_URL：完整的接口地址（如 https://host/v1/systemone），直接 POST 到这里
- READBUDDY_JEV_API_KEY：令牌（请求头 Authorization: Bearer …；不写进日志、缓存和报错）
- READBUDDY_JEV_MODEL：模型名（如 jev-latest）

单句失败返回 None，由调用方改用主模型判定；连续失败 JEV_MAX_FAILS 次后本次任务剩下的句子都不再请求。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import __version__
from .llm import Usage, cache_read, cache_write

JEV_PASS = 0.46                # 综合分 =（worth + score ÷ 4）÷ 2，不低于这个值才算值得解析（《傲慢与偏见》校准）
JEV_PRICE_IN = 0.042           # 每百万输入 token 的价格（美元）；输出免费
JEV_WORKERS = 4                # 最多同时发几个请求
JEV_MAX_FAILS = 5              # 连续失败这么多次，本次任务剩下的句子都改由主模型判定
JEV_TIMEOUT = 30.0
JEV_DOWN = 'Jev 不可用，已改用主模型判定'
USER_AGENT = f'readbuddy/{__version__}'          # 中转会拦 Python 默认的 UA（返回 403）
# 问法逐字照抄实验（docs/research/2026-12-21-long-sentence-judging-prompts.py）：worth 是朴素的 W0，level 是 L2
WORTH_Q = ("Would a Chinese reader at CET-6 level struggle to parse this sentence's grammatical structure on first "
           "reading? Sentences that are merely long but flat (lists, chains of 'and') or casual dialogue do not count.")
LEVEL_Q = ("Rate the difficulty of this sentence's GRAMMATICAL STRUCTURE (not vocabulary, not length alone) for a "
           "Chinese learner of English, by the exam level whose reading passages typically contain sentences this hard.")
CRITERIA = [
    'CET-4: simple or compound sentences, at most one ordinary subordinate clause; flat lists and dialogue',
    'CET-6: two or three ordinary clauses (relative, object, adverbial), participle phrases, passives; '
    'linear and readable on first pass',
    'Postgraduate exam (考研): classic long difficult sentence: nested clauses, insertions between subject and verb, '
    'long subjects, common inversion; the reader must stop and analyse',
    'IELTS/TOEFL: dense academic or literary sentence combining several devices (inversion plus nested clauses plus '
    'insertions), long-distance dependencies',
    'GRE: highly compressed, multiple embeddings, ellipsis, rare constructions; meaning hinges on subtle logic',
]
QUESTIONS = {'worth': {'type': 'noul', 'instructions': WORTH_Q},
             'level': {'type': 'score', 'instructions': LEVEL_Q, 'criteria': CRITERIA}}
PING_SENTENCE = ('However little known the feelings or views of such a man may be on his first entering a '
                 'neighbourhood, this truth is so well fixed in the minds of the surrounding families, that he is '
                 'considered as the rightful property of some one or other of their daughters.')


class JevError(RuntimeError):
    """单句请求失败（超时、连不上、非 200、返回格式不对）。说明里不带令牌。"""


@dataclass
class JevSettings:
    base_url: str = ''
    api_key: str = ''
    model: str = ''

    @classmethod
    def from_env(cls, env=None) -> 'JevSettings':
        env = os.environ if env is None else env
        return cls(*(str(env.get(f'READBUDDY_JEV_{k}') or '').strip() for k in ('BASE_URL', 'API_KEY', 'MODEL')))

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    @property
    def host(self) -> str:
        return urlparse(self.base_url).hostname or ''


@dataclass
class Verdict:
    worth: bool                # 综合分 ≥ JEV_PASS
    level: int                 # 2~7
    p: float                   # worth 的原始概率
    score: float               # level 的原始分（0~4）
    combined: float            # 综合分 =（p + score ÷ 4）÷ 2


def jev_level(score: float) -> int:
    """Jev 的 0~4 分 → 词汇等级：2 + 四舍五入，截到 2~7，不加偏移。"""
    return min(7, max(2, 2 + math.floor(score + 0.5)))


def combined_score(p: float, score: float) -> float:
    """两个问题的平均：worth 的概率和 level 分（0~4，除以 4 折成 0~1）。"""
    return (p + score / 4) / 2


def verdict(p: float, score: float) -> Verdict:
    c = combined_score(p, score)
    return Verdict(worth=c >= JEV_PASS, level=jev_level(score), p=p, score=score, combined=c)


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(v)
    return float(v)


class JevJudge:
    def __init__(self, settings: JevSettings, cache_dir=None, transport=None):
        self.settings = settings
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.http = httpx.Client(timeout=JEV_TIMEOUT, transport=transport,
                                 headers={'Authorization': f'Bearer {settings.api_key}',
                                          'Content-Type': 'application/json', 'User-Agent': USER_AGENT})
        self.usage = Usage()
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(JEV_WORKERS)
        self._fails = 0
        self.disabled = False                      # 连续失败后置位：本次任务不再请求
        self._noticed = False

    def _key(self, sentence: str) -> str:
        blob = json.dumps(['jev', self.settings.model, sentence, QUESTIONS], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def judge(self, sentence: str, use_cache: bool = True) -> Verdict:
        """判定一句；失败抛 JevError。结果按（模型、句子、问题）缓存。"""
        key = self._key(sentence)
        if use_cache:
            hit = cache_read(self.cache_dir, key)
            if hit is not None:
                try:
                    v = verdict(_num(hit['worth']), _num(hit['score']))
                except (KeyError, ValueError):
                    pass                            # 缓存坏了 → 重新问
                else:
                    with self._lock:
                        self.usage.cached += 1
                    return v
        body = {'model': self.settings.model, 'state': sentence, 'questions': QUESTIONS}
        with self._slots:
            try:
                r = self.http.post(self.settings.base_url, json=body)
            except httpx.HTTPError as e:
                raise JevError(f'连不上 Jev（{type(e).__name__}）') from None
        if r.status_code != 200:
            raise JevError(f'Jev 接口出错（{r.status_code}）')
        try:
            data = r.json()
            answers = data['answers']
            p = _num(answers['worth']['noul'])
            score = _num(answers['level']['score'])
        except (ValueError, KeyError, TypeError):
            raise JevError('Jev 返回了无法识别的内容') from None
        usage = data.get('usage') if isinstance(data.get('usage'), dict) else {}
        inp = usage.get('input_tokens') if isinstance(usage.get('input_tokens'), int) else 0
        out = usage.get('output_tokens') if isinstance(usage.get('output_tokens'), int) else 0
        with self._lock:
            self.usage.calls += 1
            self.usage.input_tokens += inp
            self.usage.output_tokens += out
            self.usage.cost += inp * JEV_PRICE_IN / 1e6
        cache_write(self.cache_dir, key, {'worth': p, 'score': score})
        return verdict(p, score)

    def try_judge(self, sentence: str) -> Verdict | None:
        """判定一句；失败或已停用返回 None（由主模型判定）。连续失败 JEV_MAX_FAILS 次后停用。"""
        if self.disabled:
            return None
        try:
            v = self.judge(sentence)
        except JevError:
            with self._lock:
                self._fails += 1
                self.usage.failed += 1
                if self._fails >= JEV_MAX_FAILS:
                    self.disabled = True
            return None
        with self._lock:
            self._fails = 0
        return v

    def judge_many(self, sentences: list[str]) -> list[Verdict | None]:
        """并发判定（最多 JEV_WORKERS 个请求同时在路上），结果按输入顺序。"""
        if not sentences:
            return []
        with ThreadPoolExecutor(max_workers=min(JEV_WORKERS, len(sentences))) as ex:
            return list(ex.map(self.try_judge, sentences))

    def take_notice(self) -> bool:
        """停用后第一次调用返回 True（进度信息里只提示一次）。"""
        with self._lock:
            if self.disabled and not self._noticed:
                self._noticed = True
                return True
            return False


def make_judge(settings: JevSettings, cache_dir, transport=None) -> JevJudge | None:
    """没配置 Jev 时返回 None（完全不调用 Jev）。"""
    return JevJudge(settings, cache_dir, transport) if settings.enabled else None


def jev_ping(settings: JevSettings, transport=None) -> tuple[bool, str]:
    """测试 Jev 连接（不走缓存），返回（是否正常, 中文说明）。说明里只有模型名和主机名。"""
    t0 = time.time()
    try:
        v = JevJudge(settings, None, transport).judge(PING_SENTENCE, use_cache=False)
    except JevError as e:
        return False, f'Jev 连接失败：{e}（{settings.model} @ {settings.host}）'
    return True, (f'Jev 连接正常：{settings.model} @ {settings.host}，{time.time() - t0:.1f} 秒'
                  f'（示例句综合分 {v.combined:.2f}、等级 {v.level}）')
```

- [ ] **Step 5: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_jev.py tests/test_llm.py 2>&1 | tail -1`
Expected: `59 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `434 passed`

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/llm/client.py src/readbuddy/llm/__init__.py src/readbuddy/jev.py tests/test_jev.py
git commit -m "feat: 可选的 Jev 长难句判定客户端（两个问题合成综合分、并发上限、缓存、失败停用）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 主模型判定和讲解（longsent.py）

**Files:**
- Create: `src/readbuddy/longsent.py`
- Test: `tests/test_longsent.py`（新）

**Interfaces:**
- Consumes: `model.Analysis / Chunk / Layer / LongCand / Para / Chapter`（Task 4）；`jev.JEV_DOWN`、`JevJudge`（Task 5，鸭子类型：`judge_many(list[str])`、`take_notice()`、`usage`）；`llm.ContentBlocked`；`ecdict.LEVEL_NAMES`；大模型客户端的 `ask(tier, system, content, schema, max_tokens=…, use_cache=…, cache_key=…, meta=…)`（`tests/helpers.FakeLLM` 同签名）。
- Produces: `MAX_LONG_BATCH=8`、`LONG_MAX_TOKENS=16000`、`ROLES`、`SYSTEM_JUDGE`、`SYSTEM_EXPLAIN`（两者共用「不算长难句」的 `_NOT_HARD`；`SYSTEM_EXPLAIN` 允许回答 worth=false）；输出格式 `ChunkOut(text, role='mod')`、`LayerOut(en, zh, role='')`、`SentOut(id, worth, level=0, tags=[], chunks=[], trunk_en='', trunk_zh='', layers=[], point='', how='')`、`LongOut(items: list[SentOut])`；`@dataclass Item(p: Para, c: LongCand, level: int = 0)`，属性 `id`（`c{n}-p{m}-s{k}`）、`text`；`chapter_items(ch) -> list[Item]`；`metrics_line(c) -> str`；`build_long_prompt(items, with_zh=True) -> str`；`chunks_match(chunks, text) -> bool`；`make_analysis(it, o: SentOut) -> Analysis | None`；`class LongAnalyzer(llm, judge=None, stop=None, notice=None)`，`analyze_chapter(ch) -> bool`（做完写 `p.analyses`、`ch.long=True` 并返回 True；被 stop 停下返回 False、什么都不改）；`analyze_chapters(chapters, llm, *, judge=None, workers=1, stop=None, progress=None, notice=None) -> None`（各章并行；`progress(ch)` 每做完一章一次；`notice(str)` 只会收到 `JEV_DOWN`；`LLMError` 照常抛出）。

- [ ] **Step 1: 写失败的测试**

新建 `tests/test_longsent.py`：

```python
"""长难句的 AI 判定和讲解：提示词、chunks 校验、主模型判定、Jev 判定（假接口）、失败改由主模型、暂停。"""
import re
import threading

import httpx
from helpers import FakeLLM

from readbuddy.jev import JEV_DOWN, JevJudge, JevSettings
from readbuddy.llm import ContentBlocked
from readbuddy.longsent import (MAX_LONG_BATCH, SYSTEM_EXPLAIN, SYSTEM_JUDGE, ChunkOut, Item, LayerOut, LongAnalyzer,
                                LongOut, SentOut, analyze_chapters, build_long_prompt, chapter_items, chunks_match,
                                make_analysis)
from readbuddy.model import Chapter, LongCand, Para
from readbuddy.translate import BatchOut

HARD = 'However little known his views may be, this truth is so well fixed, that he is considered as property.'
EASY = 'She said that she would come home and that he would cook and that they would eat, sing and dance.'
CHUNKS = [('However little known his views may be,', 'sub'), ('this truth is so well fixed,', 'main'),
          ('that he is considered as property.', 'sub')]
ID = re.compile(r'^\[(c\d+-p\d+-s\d+)\]$', re.M)


def cand(sent=0, tags=('让步倒装',)):
    return LongCand(sent=sent, words=19, clauses=2, depth=2, subj=2, gap=2, coord=0.0, tags=list(tags))


def chapter(*texts, cid='c1'):
    paras = []
    for i, t in enumerate(texts, 1):
        paras.append(Para(id=f'{cid}-p{i}', en=t, zh=f'译文{i}', sents=[(0, len(t))], lscand=[cand()]))
    return Chapter(id=cid, title='I', paras=paras + [Para(id=f'{cid}-px', kind='image', src='a.png')])


def good(sid, level=4, worth=True):
    return SentOut(id=sid, worth=worth, level=level, tags=['让步倒装', 'so…that'],
                   chunks=[ChunkOut(text=t, role=r) for t, r in CHUNKS] if worth else [],
                   trunk_en='this truth is fixed' if worth else '', trunk_zh='这条真理扎根' if worth else '',
                   layers=[LayerOut(en='However … may be', zh='不管多么不为人知', role='让步')] if worth else [],
                   point='难点' if worth else '', how='读法' if worth else '')


def responder_yes_for_hard(tier, content, schema, use_cache):
    """主模型：HARD 句值得、其他不值得。"""
    assert schema is LongOut and tier == 'heavy'
    items = []
    for sid in ID.findall(content):
        block = content.split(f'[{sid}]')[1]
        items.append(good(sid) if block.lstrip().startswith('However') else good(sid, worth=False))
    return LongOut(items=items)


def test_prompt_and_cache_key():
    ch = chapter(HARD)
    items = chapter_items(ch)
    full, key = build_long_prompt(items), build_long_prompt(items, with_zh=False)
    assert '[c1-p1-s0]' in full and HARD in full and '（所在段落的译文）译文1' in full
    assert '程序指标：19 词，从句 2 个，嵌套 2 层' in full and '程序识别的结构：让步倒装' in full
    assert '译文1' not in key and HARD in key                     # 缓存键只由本批原文和程序指标决定
    items[0].level = 4
    assert '难度（已定）：考研' in build_long_prompt(items)


def test_chunks_match_ignores_space_and_punctuation():
    assert chunks_match([ChunkOut(text=t) for t, _ in CHUNKS], HARD)
    assert chunks_match([ChunkOut(text='However little known his views may be'), ChunkOut(text=HARD[39:])], HARD)
    assert not chunks_match([ChunkOut(text='However little known his views may be,')], HARD)        # 缺了后半句
    assert not chunks_match([], HARD)


def test_make_analysis_validates_and_clamps():
    it = Item(chapter(HARD).paras[0], cand())
    o = good('c1-p1-s0', level=9)
    o.chunks[0].role = 'clause'
    a = make_analysis(it, o)
    assert a.level == 7 and a.chunks[0].role == 'mod' and a.words == 19 and a.sent == 0
    assert [(x.en, x.zh, x.role) for x in a.layers] == [('However … may be', '不管多么不为人知', '让步')]
    assert make_analysis(it, good('c1-p1-s0', level=1)).level == 2
    bad = good('c1-p1-s0')
    bad.chunks = bad.chunks[:2]
    assert make_analysis(it, bad) is None                           # 拼不回原句：丢弃，不报错
    it.level = 5
    assert make_analysis(it, good('c1-p1-s0', level=3)).level == 5    # Jev 定的等级优先


def test_main_model_judges_and_explains():
    ch = chapter(HARD, EASY)
    llm = FakeLLM(responder_yes_for_hard)
    assert LongAnalyzer(llm).analyze_chapter(ch)
    assert ch.long and [len(p.analyses) for p in ch.paras] == [1, 0, 0]
    a = ch.paras[0].analyses[0]
    assert a.level == 4 and a.trunk_zh == '这条真理扎根' and [c.role for c in a.chunks] == ['sub', 'main', 'sub']
    assert len(llm.calls) == 1 and llm.calls[0][2] == 'LongOut'
    tier, content, _, use_cache, key = llm.calls[0]
    assert '译文1' in content and '译文1' not in key


def test_system_prompts():
    assert '宁缺毋滥' in SYSTEM_JUDGE and '不要为了凑数' in SYSTEM_JUDGE and '平铺' in SYSTEM_JUDGE
    assert '初步判定为值得解析' in SYSTEM_EXPLAIN and 'worth=false' in SYSTEM_EXPLAIN and 'chunks' in SYSTEM_EXPLAIN
    for s in (SYSTEM_JUDGE, SYSTEM_EXPLAIN):
        assert '固定说法' in s and 'not half so' in s                   # 只靠一个词组卡住的不算长难句
        assert 'role 是这一层在句中的作用' in s and '不要用破折号、括号补充作用' in s


def test_no_candidates_no_call_but_marked_done():
    ch = Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='Short.', sents=[(0, 6)])])
    llm = FakeLLM(responder_yes_for_hard)
    assert LongAnalyzer(llm).analyze_chapter(ch) and ch.long and llm.calls == []


def test_batches_of_eight():
    ch = chapter(*[HARD] * (MAX_LONG_BATCH + 2))
    llm = FakeLLM(responder_yes_for_hard)
    LongAnalyzer(llm).analyze_chapter(ch)
    assert len(llm.calls) == 2 and all(len(p.analyses) == 1 for p in ch.paras if p.kind == 'text')


def test_unparseable_answer_retried_once_then_skipped():
    ch = chapter(HARD)
    llm = FakeLLM(lambda *a: None)
    assert LongAnalyzer(llm).analyze_chapter(ch) and ch.paras[0].analyses == []
    assert [c[3] for c in llm.calls] == [True, False]
    wrong = FakeLLM(lambda *a: BatchOut(paras=[]))                   # 形状不对的回答也当没拿到
    assert LongAnalyzer(wrong).analyze_chapter(chapter(HARD))


def test_content_blocked_skips_batch():
    def boom(*a):
        return ContentBlocked('拦下')
    ch = chapter(HARD)
    assert LongAnalyzer(FakeLLM(boom)).analyze_chapter(ch) and ch.long and ch.paras[0].analyses == []


def test_stop_leaves_chapter_untouched():
    ch = chapter(HARD)
    ch.paras[0].analyses = []
    stop = threading.Event()
    stop.set()
    llm = FakeLLM(responder_yes_for_hard)
    assert not LongAnalyzer(llm, stop=stop).analyze_chapter(ch)
    assert not ch.long and llm.calls == []


def jev(handler):
    s = JevSettings(base_url='https://jev.example.com/v1/systemone', api_key='k', model='jev-latest')
    return JevJudge(s, None, transport=httpx.MockTransport(handler))


def body(worth, score):
    return {'answers': {'worth': {'noul': worth}, 'level': {'score': score}}, 'usage': {'input_tokens': 400}}


def test_with_jev_only_worthy_sentences_go_to_main_model():
    import json

    def handler(req):
        state = json.loads(req.content)['state']
        return httpx.Response(200, json=body(0.67, 2.98) if state.startswith('However') else body(0.21, 0.53))
    ch = chapter(HARD, EASY)
    seen = []

    def resp(tier, content, schema, use_cache):
        seen.append(content)
        return LongOut(items=[good(i, level=3) for i in ID.findall(content)])
    llm = FakeLLM(resp)
    judge = jev(handler)
    assert LongAnalyzer(llm, judge).analyze_chapter(ch)
    assert len(seen) == 1 and '[c1-p1-s0]' in seen[0] and '[c1-p2-s0]' not in seen[0]
    assert '难度（已定）：雅思/托福' in seen[0]
    assert ch.paras[0].analyses[0].level == 5 and ch.paras[1].analyses == []        # 等级用 Jev 的：2 + round(2.98)
    assert judge.usage.calls == 2 and judge.usage.input_tokens == 800


def test_with_jev_main_model_can_still_say_no():
    ch = chapter(HARD, EASY)

    def resp(tier, content, schema, use_cache):
        return LongOut(items=[good(i, level=3, worth=i == 'c1-p1-s0') for i in ID.findall(content)])
    llm = FakeLLM(resp)
    assert LongAnalyzer(llm, jev(lambda req: httpx.Response(200, json=body(0.67, 2.98)))).analyze_chapter(ch)
    assert llm.calls and [len(p.analyses) for p in ch.paras if p.kind == 'text'] == [1, 0]   # 两句都过了 Jev，主模型否了一句


def test_jev_failure_falls_back_to_main_model_judging():
    def handler(req):
        return httpx.Response(500)
    systems = []

    class Spy(FakeLLM):
        def ask(self, tier, system, content, schema, **kw):
            systems.append(system)
            return super().ask(tier, system, content, schema, **kw)
    llm = Spy(responder_yes_for_hard)
    notices = []
    ch = chapter(*[HARD] * 6)
    judge = jev(handler)
    analyze_chapters([ch], llm, judge=judge, notice=notices.append)
    assert systems == [SYSTEM_JUDGE]                                     # 全部交给主模型判定
    assert all(len(p.analyses) == 1 for p in ch.paras if p.kind == 'text')
    assert notices == [JEV_DOWN] and judge.disabled


def test_analyze_chapters_parallel_progress_and_error():
    chs = [chapter(HARD, cid=f'c{i}') for i in range(1, 4)]
    done = []
    analyze_chapters(chs, FakeLLM(responder_yes_for_hard), workers=2, progress=lambda ch: done.append(ch.id))
    assert sorted(done) == ['c1', 'c2', 'c3'] and all(ch.long for ch in chs)
    from readbuddy.llm import LLMError

    def fail(*a):
        return LLMError('额度用完')
    chs = [chapter(HARD, cid='c9')]
    try:
        analyze_chapters(chs, FakeLLM(fail))
    except LLMError as e:
        assert '额度' in str(e)
    else:
        raise AssertionError('LLMError 应该抛出来')
    assert not chs[0].long
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_longsent.py 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'readbuddy.longsent'`

- [ ] **Step 3: 写 `src/readbuddy/longsent.py`**

```python
"""③′ 长难句的 AI 判定和讲解：候选句按章分批交给主模型（配置了 Jev 时先由 Jev 逐句判定，主模型讲解时仍可以说「否」），
校验后写进 Para.analyses，并把章节标记为做过（Chapter.long）。每章、每本书都不设数量上限。"""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from pydantic import BaseModel

from .ecdict import LEVEL_NAMES
from .jev import JEV_DOWN
from .llm import ContentBlocked
from .model import Analysis, Chapter, Chunk, Layer, LongCand, Para

MAX_LONG_BATCH = 8             # 每批最多几句
LONG_MAX_TOKENS = 16000
ROLES = ('main', 'sub', 'mod', 'ins')

_RULES = """读者是母语为中文、英语水平在六级左右的成年人，在读英文原著。

【输出】每个句子输出一项，id 原样照抄。值得解析的句子（worth=true）还要给出：
- level：语法结构的难度，2=四级，3=六级，4=考研，5=雅思/托福，6=GRE，7=超纲；
- tags：结构标签（如 让步倒装、否定倒装、虚拟倒装、强调句、独立主格、前置分词状语、长主语、插入语隔断、多层嵌套、
  比较结构、so/such…that 结果状语）。优先沿用程序给的，可以修正或补充，最多 3 个；
- chunks：把**整句原文**按顺序切成若干块，拼起来必须和原句一字不差（标点跟着前一块）。每块的 role 是
  main（主干：主语、谓语和必要的宾语、表语）、sub（从句）、mod（修饰成分：介词短语、分词短语、状语等）、
  ins（插入语）之一；
- trunk_en：主干的英文骨架（去掉修饰，可以用括号保留关键小词，如 this truth is (so well) fixed）；trunk_zh：主干的中文意思；
- layers：按阅读顺序逐层拆开（2~5 层），每层 en 是原文片段（中间可以用 … 省略），zh 是这一层的中文意思，
  role 是这一层在句中的作用，2~4 个字（如 让步、时间、条件、原因、主干、结果、插入）。zh 里只写意思，不写作用，
  也不要用破折号、括号补充作用（例：en「However little known … may be」，zh「不管他的心思多么不为人知」，role「让步」）；
- point：难点（不超过 80 字），说清楚为什么第一遍读不顺；
- how：怎么读懂（不超过 80 字），给出读这类句子的顺序或方法。
不值得解析的句子只回答 worth=false，其他字段留空。所有说明用简体中文，引号用弯引号“”。"""

_NOT_HARD = """- 只是长、但结构平铺的句子（并列、列举、一串经历）不解析；对话里口语化的长句一般不解析；
- 只靠一个词组或固定说法卡住的句子（如 not half so … as「远不如」）不算长难句，查一下这个说法就懂，交给边注的重点表达。"""

SYSTEM_JUDGE = """你在给一本英文书挑长难句并讲解。

【判定】先逐句判断值不值得解析，宁缺毋滥：
- 只有六级左右的中文读者第一遍读不顺结构的句子才值得解析（倒装、长主语、多层从句嵌套、插入语把主谓隔开等）；
""" + _NOT_HARD + """
- 程序给的指标和结构标签只是提示，可能不准；
- 一批里没有值得解析的句子，就全部回答 worth=false，不要为了凑数而解析。

""" + _RULES

SYSTEM_EXPLAIN = """你在给一本英文书讲解长难句。下面每一句都已经初步判定为值得解析、难度也已定好，请回答 worth=true 并给出解析。
如果你认为某句其实不值得解析，就回答 worth=false、其他字段留空，这句不会显示：
""" + _NOT_HARD + """

""" + _RULES


class ChunkOut(BaseModel):
    text: str
    role: str = 'mod'


class LayerOut(BaseModel):
    en: str
    zh: str
    role: str = ''


class SentOut(BaseModel):
    id: str
    worth: bool
    level: int = 0
    tags: list[str] = []
    chunks: list[ChunkOut] = []
    trunk_en: str = ''
    trunk_zh: str = ''
    layers: list[LayerOut] = []
    point: str = ''
    how: str = ''


class LongOut(BaseModel):
    items: list[SentOut]


@dataclass
class Item:
    p: Para
    c: LongCand
    level: int = 0             # Jev 定的等级；0 = 由主模型定

    @property
    def id(self) -> str:
        return f'{self.p.id}-s{self.c.sent}'

    @property
    def text(self) -> str:
        a, b = self.p.sents[self.c.sent]
        return self.p.en[a:b].strip()


def chapter_items(ch: Chapter) -> list[Item]:
    """一章的候选句（按书中顺序）。候选的句子下标超出 p.sents 的跳过。"""
    return [Item(p, c) for p in ch.paras if p.kind == 'text' for c in p.lscand if 0 <= c.sent < len(p.sents)]


def metrics_line(c: LongCand) -> str:
    return f'{c.words} 词，从句 {c.clauses} 个，嵌套 {c.depth} 层，主语 {c.subj} 词，主语到谓语隔 {c.gap} 词'


def build_long_prompt(items: list[Item], with_zh: bool = True) -> str:
    """with_zh=False：不附段落译文（缓存键用，只由本批原文和程序指标决定）。"""
    lines: list[str] = []
    for it in items:
        lines.append(f'[{it.id}]')
        lines.append(it.text)
        if with_zh and it.p.zh:
            lines.append(f'（所在段落的译文）{it.p.zh}')
        lines.append(f'程序指标：{metrics_line(it.c)}')
        if it.c.tags:
            lines.append('程序识别的结构：' + '，'.join(it.c.tags))
        if it.level:
            lines.append(f'难度（已定）：{LEVEL_NAMES[it.level]}')
        lines.append('')
    return '\n'.join(lines).strip()


def _norm(s: str) -> str:
    """比对用：去掉空白和标点（含引号、破折号、省略号）。"""
    return re.sub(r'[\W_]+', '', s)


def chunks_match(chunks: list[ChunkOut], text: str) -> bool:
    return bool(chunks) and _norm(''.join(c.text for c in chunks)) == _norm(text)


def make_analysis(it: Item, o: SentOut) -> Analysis | None:
    """校验一项：chunks 拼起来必须等于原句（忽略空白和标点），否则丢弃。level 截到 2~7，未知 role 当 mod。"""
    text = it.text
    if not chunks_match(o.chunks, text):
        return None
    level = it.level or min(7, max(2, o.level or 3))
    chunks = [Chunk(text=c.text.strip(), role=c.role if c.role in ROLES else 'mod') for c in o.chunks if c.text.strip()]
    tags = [t.strip() for t in o.tags if t.strip()][:3] or list(it.c.tags[:3])
    return Analysis(sent=it.c.sent, level=level, tags=tags, words=it.c.words, chunks=chunks,
                    trunk_en=o.trunk_en.strip(), trunk_zh=o.trunk_zh.strip(),
                    layers=[Layer(en=x.en.strip(), zh=x.zh.strip(), role=x.role.strip())
                            for x in o.layers if x.en.strip() or x.zh.strip()],
                    point=o.point.strip(), how=o.how.strip())


def _norm_id(i: str) -> str:
    return i.strip().strip('[]').strip()


class LongAnalyzer:
    def __init__(self, llm, judge=None, stop: threading.Event | None = None,
                 notice: Callable[[str], None] | None = None):
        """judge：JevJudge 或 None（不用 Jev）；stop：外部的停止标志；notice(文字)：要提示用户的事（只会是 JEV_DOWN）。"""
        self.llm, self.judge, self.stop, self.notice = llm, judge, stop, notice

    def halted(self) -> bool:
        return self.stop is not None and self.stop.is_set()

    def _ask(self, items: list[Item], explain: bool) -> dict[str, Analysis]:
        """一批：问主模型，返回 {句子 id: 解析}（只含值得解析、且通过校验的）。拿不到合格回答时重问一次（不走缓存）。"""
        system = SYSTEM_EXPLAIN if explain else SYSTEM_JUDGE
        content, key = build_long_prompt(items), build_long_prompt(items, with_zh=False)
        out = None
        for use_cache in (True, False):
            meta: dict = {}
            try:
                out = self.llm.ask('heavy', system, content, LongOut, max_tokens=LONG_MAX_TOKENS, use_cache=use_cache,
                                   cache_key=key, meta=meta)
            except ContentBlocked:
                return {}
            if isinstance(out, LongOut) or meta.get('cached'):
                break
        if not isinstance(out, LongOut):
            return {}
        by_id = {it.id: it for it in items}
        found: dict[str, Analysis] = {}
        for o in out.items:
            it = by_id.get(_norm_id(o.id))
            if it is None or it.id in found or not o.worth:     # 讲解时主模型也可以说「否」
                continue
            a = make_analysis(it, o)
            if a is not None:
                found[it.id] = a
        return found

    def analyze_chapter(self, ch: Chapter) -> bool:
        """判定并讲解一章的候选句。做完返回 True（写入 p.analyses、ch.long=True）；中途被 stop 停下返回 False，什么都不改。"""
        items = chapter_items(ch)
        explain: list[Item] = []
        rest = items
        if self.judge is not None and items and not self.halted():
            verdicts = self.judge.judge_many([it.text for it in items])
            if self.judge.take_notice() and self.notice is not None:
                self.notice(JEV_DOWN)
            rest = []
            for it, v in zip(items, verdicts):
                if v is None:
                    rest.append(it)                  # Jev 没判出来：交给主模型判定
                elif v.worth:
                    it.level = v.level
                    explain.append(it)
        found: dict[str, Analysis] = {}
        for group, is_explain in ((explain, True), (rest, False)):
            for i in range(0, len(group), MAX_LONG_BATCH):
                if self.halted():
                    return False
                found.update(self._ask(group[i:i + MAX_LONG_BATCH], is_explain))
        for p in ch.paras:
            if p.kind == 'text':
                p.analyses = sorted((a for k, a in found.items() if k.rsplit('-s', 1)[0] == p.id), key=lambda a: a.sent)
        ch.long = True
        return True


def analyze_chapters(chapters: list[Chapter], llm, *, judge=None, workers: int = 1,
                     stop: threading.Event | None = None, progress: Callable[[Chapter], None] | None = None,
                     notice: Callable[[str], None] | None = None) -> None:
    """各章并行做长难句（最多 workers 章同时做）。progress(章)：每做完一章调一次（可能从多个线程同时调用）。
    LLMError 照常抛出（和翻译一样让整次运行停下），已做完的章节保留结果。"""
    an = LongAnalyzer(llm, judge, stop, notice)
    failed = threading.Event()

    def one(ch: Chapter) -> None:
        if failed.is_set() or an.halted():
            return
        try:
            done = an.analyze_chapter(ch)
        except BaseException:
            failed.set()
            raise
        if done and progress is not None:
            progress(ch)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(one, ch) for ch in chapters]
        errors = []
        for f in futs:
            try:
                f.result()
            except BaseException as e:              # noqa: BLE001  先等所有章停下，再抛第一个错误
                errors.append(e)
        if errors:
            raise errors[0]
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_longsent.py 2>&1 | tail -1`
Expected: `14 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `448 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/longsent.py tests/test_longsent.py
git commit -m "feat: 长难句的主模型判定和讲解（分批、chunks 校验、Jev 判定与回退）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: 阅读页：「析」按钮、解析面板、章末「本章长难句」

**Files:**
- Modify: `src/readbuddy/render.py`
- Modify: `src/readbuddy/assets/reader.js`、`src/readbuddy/assets/reader.css`
- Test: `tests/test_render.py`（追加）

**Interfaces:**
- Consumes: `model.Analysis / Chunk`（Task 4）；`ecdict.LEVEL_NAMES`；已有的 `esc`、`render_en`、`review_html`、`chapter_html`。
- Produces: `render.analyses_of(p: Para) -> dict[int, Analysis]`（下标超出断句范围的丢掉）；`ls_button(pid: str, a: Analysis) -> str`；`analysis_html(pid: str, a: Analysis) -> str`（面板 id `{pid}-a{sent}`）；`LEGEND`；`sentence_start(text: str, words: int = 8) -> str`；`long_list_html(longs: list[tuple[str, Analysis, str]]) -> str`；`review_html(keys, vocab, longs=None)`（多一个可选参数，没有词条但有长难句时也输出复习区）。`render_en` 在第 k 句的 `</span>` 后面紧跟按钮；`chapter_html` 把面板放在段落那一行里、边注之后。
- Produces（前端约定）：按钮 `<button type="button" class="ls" data-lv="…" aria-expanded="false" aria-controls="{pid}-a{k}" title="长难句解析">析</button>`；面板 `<section class="panel" id="{pid}-a{k}" hidden aria-label="长难句解析">`；逐层意思每层 `<li><span class="en" lang="en">英文</span><span class="cn"><span class="tag">作用</span>中文</span></li>`（作用为空时没有 `.tag`）；章末 `<ol class="lslist"><li data-lv="…"><a class="lsjump" href="#{pid}-s{k}" data-a="{pid}-a{k}" lang="en">…</a>…`。`reader.js` 的 `setLs(button, open)`。

- [ ] **Step 1: 写失败的测试**

`tests/test_render.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_render.py 修改 1/1**：把

```python
    assert "location.protocol === 'http:'" in js
```

替换为：

```python
    assert "location.protocol === 'http:'" in js


def long_book():
    from readbuddy.model import Analysis, Chunk, Layer
    s1 = 'A <b>bold</b> start, it goes on.'
    en = 'Short one. ' + s1
    a = Analysis(sent=1, level=4, tags=['让步倒装', '<i>x</i>'], words=7,
                 chunks=[Chunk(text='A <b>bold</b> start', role='sub'), Chunk(text=', it goes on.', role='main')],
                 trunk_en='it goes on', trunk_zh='它继续',
                 layers=[Layer(en='A … start', zh='开头<script>', role='让<b>步'), Layer(en='it goes on', zh='它继续')],
                 point='难点 <b>', how='先找主干')
    bad = a.model_copy(update={'sent': 5})                          # 下标超出断句范围：不显示
    p = Para(id='c1-p1', en=en, zh='短的。', sents=[(0, 10), (11, len(en))], analyses=[a, bad], status='ok')
    p2 = Para(id='c1-p2', en='Plain.', zh='平。', sents=[(0, 6)], status='ok')
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p, p2]),
                                     Chapter(id='c2', title='II', paras=[Para(id='c2-p1', en='End.', zh='完。',
                                                                            sents=[(0, 4)], status='ok')])])


def test_render_long_button_after_sentence():
    h = render_en(long_book().chapters[0].paras[0])
    btn = ('<button type="button" class="ls" data-lv="4" aria-expanded="false" aria-controls="c1-p1-a1" '
           'title="长难句解析">析</button>')
    assert h.count('class="ls"') == 1 and h.endswith(f'<span class="w">on</span>.</span>{btn}')   # 紧跟在第二句的 .s 后面
    assert h.index('id="c1-p1-s0"') < h.index('id="c1-p1-s1"') < h.index(btn)


def test_render_long_panel_and_review(tmp_path):
    render_book(long_book(), tmp_path, 'b')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    panel = re.search(r'<section class="panel" id="c1-p1-a1" hidden aria-label="长难句解析">.*?</section>', c1).group(0)
    assert '<span class="tag k">考研</span><span class="tag">让步倒装</span>' in panel and '7 词' in panel
    assert '<span class="ck sub">A &lt;b&gt;bold&lt;/b&gt; start</span><span class="ck main">, it goes on.</span>' in panel
    assert '<b>' not in panel and '<script>' not in panel and '&lt;i&gt;x&lt;/i&gt;' in panel     # 所有文字都转义
    assert '<i class="main"></i>主干' in panel and '<i class="ins"></i>插入语' in panel
    assert '<span class="sv" lang="en">it goes on</span>　→　它继续' in panel
    assert ('<ol class="layers"><li><span class="en" lang="en">A … start</span><span class="cn">'
            '<span class="tag">让&lt;b&gt;步</span>开头&lt;script&gt;</span></li>'
            '<li><span class="en" lang="en">it goes on</span><span class="cn">它继续</span></li></ol>') in panel   # 没有作用就没有标签
    assert not any(c in panel for c in '—|•')                         # 不用破折号、竖线之类的分隔符
    assert '<div class="sec point"><div class="h">难点</div>难点 &lt;b&gt;</div>' in panel
    assert '<div class="sec how"><div class="h">怎么读懂</div>先找主干</div>' in panel
    assert c1.count('class="panel"') == 1                            # 超出范围的那条不显示
    row = re.search(r'<div class="row" id="c1-p1">.*?</section></div>', c1).group(0)
    assert row.index('<aside class="notes">') < row.index('<section class="panel"')     # 面板在段落那一行里、边注之后
    review = c1[c1.index('<section class="review"'):]
    assert '本章长难句' in review and '本章词汇' not in review            # 没有词条也出现长难句小节
    assert ('<li data-lv="4"><a class="lsjump" href="#c1-p1-s1" data-a="c1-p1-a1" lang="en">'
            'A &lt;b&gt;bold&lt;/b&gt; start, it goes on.</a><span class="tag">考研</span></li>') in review
    c2 = (tmp_path / 'c2.html').read_text('utf-8')
    assert '本章长难句' not in c2 and 'class="ls"' not in c2 and 'class="review"' not in c2


def test_long_section_after_key_cards_before_vocab(tmp_path):
    from readbuddy.model import Analysis, Chunk
    book = sample_book()
    p = book.chapters[0].paras[0]
    p.analyses = [Analysis(sent=0, level=3, words=6, chunks=[Chunk(text=p.en[:30], role='main')], trunk_en='',
                           trunk_zh='', layers=[], point='', how='')]
    render_book(book, tmp_path, 'pride')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert c1.index('本章重点表达') < c1.index('本章长难句') < c1.index('本章词汇')
    panel = re.search(r'<section class="panel".*?</section>', c1).group(0)
    assert '主干' in panel and 'class="trunk"' not in panel and '逐层意思' not in panel and '难点' not in panel


def test_sentence_start():
    from readbuddy.render import sentence_start
    assert sentence_start('one two three') == 'one two three'
    assert sentence_start('a b c d e f g h i j') == 'a b c d e f g h …'


def test_reader_assets_handle_long_sentences():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    css = resources.files('readbuddy').joinpath('assets', 'reader.css').read_text('utf-8')
    assert '.ls[data-lv]' in js and '.lslist li[data-lv]' in js and 'function setLs' in js and '.lsjump' in js
    assert "aria-expanded" in js and 'panel.hidden = !open' in js
    assert '--c-sub: #2F5D8A' in css and '--c-mod: #3F7A4A' in css and '--c-ins: #8A6A2F' in css
    assert '[data-theme="night"] { --c-main: var(--ink); --c-sub: #8DB4DE' in css
    assert '.panel { grid-column: 1 / -1;' in css and '.ck.ins {' in css and 'border-bottom-style: dashed' in css
    assert '.ls.off, .lslist li.off { display: none; }' in css and 'ol.layers .cn .tag {' in css
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_render.py 2>&1 | tail -3`
Expected: 5 个新用例失败（`ImportError: cannot import name 'sentence_start'`、断言里找不到 `class="ls"` 等），原有 21 个通过。

- [ ] **Step 3: 改 `render.py`**

`src/readbuddy/render.py` 共 9 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/render.py 修改 1/9**：把

```python
from .ecdict import LEVEL_NAMES, best_sense
from .model import WORD_RE, Book, Chapter, Note, NoteRef, Para, Part
```

替换为：

```python
from .ecdict import LEVEL_NAMES, best_sense
from .model import WORD_RE, Analysis, Book, Chapter, Chunk, Note, NoteRef, Para, Part
```

**src/readbuddy/render.py 修改 2/9**：把

```python
def render_en(p: Para, targets: Container[str] | None = None,
```

替换为：

```python
def analyses_of(p: Para) -> dict[int, Analysis]:
    """句子下标 → 解析；下标超出断句范围的丢掉（没有断句时整段算一句）。"""
    n = len(p.sents) or 1
    return {a.sent: a for a in p.analyses if 0 <= a.sent < n}


def ls_button(pid: str, a: Analysis) -> str:
    """句末的「析」按钮：data-lv 给难度筛选用，aria-controls 指向下面的解析面板。"""
    return (f'<button type="button" class="ls" data-lv="{a.level}" aria-expanded="false" '
            f'aria-controls="{pid}-a{a.sent}" title="长难句解析">析</button>')


def _chunks_html(chunks: list[Chunk]) -> str:
    """原句分块着色：块之间补一个空格，以标点开头的块紧贴前一块。"""
    out = []
    for i, c in enumerate(chunks):
        sep = '' if i == 0 or re.match(r'[,.;:!?’”)\]…—]', c.text) else ' '
        out.append(f'{sep}<span class="ck {c.role}">{esc(c.text)}</span>')
    return ''.join(out)


LEGEND = ('<div class="legend"><span><i class="main"></i>主干</span><span><i class="sub"></i>从句</span>'
          '<span><i class="mod"></i>修饰成分</span><span><i class="ins"></i>插入语</span></div>')


def analysis_html(pid: str, a: Analysis) -> str:
    """长难句解析面板（默认隐藏，点句末的「析」展开）。所有文字都转义；空的小节不出现。"""
    tags = ''.join(f'<span class="tag">{esc(t)}</span>' for t in a.tags)
    h = (f'<section class="panel" id="{pid}-a{a.sent}" hidden aria-label="长难句解析">'
         f'<div class="ph"><span class="t">长难句</span><span class="tag k">{LEVEL_NAMES[a.level]}</span>{tags}'
         f'<span class="tag">{a.words} 词</span></div>'
         f'<div class="sec"><div class="h">结构</div><div class="struct" lang="en">{_chunks_html(a.chunks)}</div>'
         f'{LEGEND}</div>')
    if a.trunk_en or a.trunk_zh:
        h += (f'<div class="sec"><div class="h">主干</div><div class="trunk"><span class="sv" lang="en">'
              f'{esc(a.trunk_en)}</span>　→　{esc(a.trunk_zh)}</div></div>')
    if a.layers:                # 每层：第一行英文片段，第二行「作用」小标签（没有就不显示）加中文意思，不用分隔符
        items = ''.join(f'<li><span class="en" lang="en">{esc(x.en)}</span><span class="cn">'
                        + (f'<span class="tag">{esc(x.role)}</span>' if x.role else '') + f'{esc(x.zh)}</span></li>'
                        for x in a.layers)
        h += f'<div class="sec"><div class="h">逐层意思</div><ol class="layers">{items}</ol></div>'
    if a.point:
        h += f'<div class="sec point"><div class="h">难点</div>{esc(a.point)}</div>'
    if a.how:
        h += f'<div class="sec how"><div class="h">怎么读懂</div>{esc(a.how)}</div>'
    return h + '</section>'


def sentence_start(text: str, words: int = 8) -> str:
    """章末列表里显示的句子开头：前 words 个词，后面还有就加省略号。"""
    parts = text.split()
    return ' '.join(parts[:words]) + (' …' if len(parts) > words else '')


def render_en(p: Para, targets: Container[str] | None = None,
```

**src/readbuddy/render.py 修改 3/9**：把

```python
    sense = sense_marks(p, dictionary) if dictionary else {}
    marks = ([(n.start, n.start + len(n.text), 'n', i, n) for i, n in enumerate(p.notes)]
```

替换为：

```python
    sense = sense_marks(p, dictionary) if dictionary else {}
    ls = analyses_of(p)
    marks = ([(n.start, n.start + len(n.text), 'n', i, n) for i, n in enumerate(p.notes)]
```

**src/readbuddy/render.py 修改 4/9**：把

```python
        out.append('</span>')
        pos = max(pos, se)
```

替换为：

```python
        out.append('</span>')
        if k in ls:
            out.append(ls_button(p.id, ls[k]))
        pos = max(pos, se)
```

**src/readbuddy/render.py 修改 5/9**：把

```python
def review_html(keys: list[tuple[str, Note]], vocab: dict[str, tuple[str, Note]]) -> str:
    if not vocab:
        return ''
```

替换为：

```python
def long_list_html(longs: list[tuple[str, Analysis, str]]) -> str:
    """章末「本章长难句」：（段落 id, 解析, 句子原文）→ 句子开头和等级，点了跳回原文并展开解析。"""
    items = ''.join(
        f'<li data-lv="{a.level}"><a class="lsjump" href="#{pid}-s{a.sent}" data-a="{pid}-a{a.sent}" lang="en">'
        f'{esc(sentence_start(text))}</a><span class="tag">{LEVEL_NAMES[a.level]}</span></li>'
        for pid, a, text in longs)
    return f'<h2><span aria-hidden="true">■</span>本章长难句</h2><ol class="lslist">{items}</ol>'


def review_html(keys: list[tuple[str, Note]], vocab: dict[str, tuple[str, Note]],
                longs: list[tuple[str, Analysis, str]] | None = None) -> str:
    if not vocab and not longs:
        return ''
```

**src/readbuddy/render.py 修改 6/9**：把

```python
        h += f'<h2><span aria-hidden="true">■</span>本章重点表达</h2><div class="cards">{cards}</div>'
    rows = ''.join(
```

替换为：

```python
        h += f'<h2><span aria-hidden="true">■</span>本章重点表达</h2><div class="cards">{cards}</div>'
    if longs:
        h += long_list_html(longs)
    if not vocab:
        return h + '</section>'
    rows = ''.join(
```

**src/readbuddy/render.py 修改 7/9**：把

```python
    keys: list[tuple[str, Note]] = []
    for p in ch.paras:
```

替换为：

```python
    keys: list[tuple[str, Note]] = []
    longs: list[tuple[str, Analysis, str]] = []
    for p in ch.paras:
```

**src/readbuddy/render.py 修改 8/9**：把

```python
              else '<p class="zh pending" lang="zh-CN">（待翻译）</p>')
        rows.append(f'<div class="row" id="{p.id}"><div class="pair"><p class="en" lang="en">{back}{render_en(p, paras, book.dictionary)}</p>{zh}</div>'
                    f'<aside class="notes">{"".join(aside)}</aside></div>')
```

替换为：

```python
              else '<p class="zh pending" lang="zh-CN">（待翻译）</p>')
        ls = analyses_of(p)
        spans = p.sents or [(0, len(p.en))]
        for k in sorted(ls):
            longs.append((p.id, ls[k], p.en[spans[k][0]:spans[k][1]]))
        panels = ''.join(analysis_html(p.id, ls[k]) for k in sorted(ls))
        rows.append(f'<div class="row" id="{p.id}"><div class="pair"><p class="en" lang="en">{back}{render_en(p, paras, book.dictionary)}</p>{zh}</div>'
                    f'<aside class="notes">{"".join(aside)}</aside>{panels}</div>')
```

**src/readbuddy/render.py 修改 9/9**：把

```python
            + '\n'.join(rows) + '\n'
            + review_html(keys, vocab) + '\n'
            f'<nav class="chapnav">{prev_link}{next_link}</nav>\n</main>\n'
```

替换为：

```python
            + '\n'.join(rows) + '\n'
            + review_html(keys, vocab, longs) + '\n'
            f'<nav class="chapnav">{prev_link}{next_link}</nav>\n</main>\n'
```

- [ ] **Step 4: 改 `reader.js`（展开/收起、难度筛选、章末跳回）**

`src/readbuddy/assets/reader.js` 共 4 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/assets/reader.js 修改 1/4**：把

```javascript
// 书搭子阅读页交互：难度筛选、中文显示模式、底色、字号、目录、正文与边注联动、点词弹窗、阅读进度。
// 数据：window.RB_CH（本章词条、专名、脚注，书名页没有）、window.RB_DICT（本书小词典）。
```

替换为：

```javascript
// 书搭子阅读页交互：难度筛选、中文显示模式、底色、字号、目录、正文与边注联动、点词弹窗、长难句解析、阅读进度。
// 数据：window.RB_CH（本章词条、专名、脚注，书名页没有）、window.RB_DICT（本书小词典）。
```

**src/readbuddy/assets/reader.js 修改 2/4**：把

```javascript
    // 短语的 data-lv 已取「短语级别」和「最高子词级别」中较大的；子条目（.part）按自己的级别单独显示或隐藏
    $$('.v[data-lv], .note[data-lv], .part[data-lv], .vocab tr[data-lv]').forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
    const c = $('#vcount');
```

替换为：

```javascript
    // 短语的 data-lv 已取「短语级别」和「最高子词级别」中较大的；子条目（.part）按自己的级别单独显示或隐藏
    $$('.v[data-lv], .note[data-lv], .part[data-lv], .vocab tr[data-lv], .ls[data-lv], .lslist li[data-lv]')
      .forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
    $$('.ls.off[aria-expanded="true"]').forEach(b => setLs(b, false));      // 按钮被筛掉时收起它的解析
    const c = $('#vcount');
```

**src/readbuddy/assets/reader.js 修改 3/4**：把

```javascript
    applyLevel(+level.value);
  }
```

替换为：

```javascript
    applyLevel(+level.value);
  }

  // ---- 长难句：句末「析」展开或收起解析面板（面板由服务端生成，这里只切换 hidden）----
  function setLs(b, open) {
    const panel = document.getElementById(b.getAttribute('aria-controls') || '');
    if (!panel) return;
    panel.hidden = !open;
    b.setAttribute('aria-expanded', String(open));
    b.previousElementSibling?.classList.toggle('open', open);         // 句子本身轻微着色
  }
```

**src/readbuddy/assets/reader.js 修改 4/4**：把

```javascript
    }
    if (lookup(t)) return;
```

替换为：

```javascript
    }
    const ls = t.closest('.ls');
    if (ls) { setLs(ls, ls.getAttribute('aria-expanded') !== 'true'); hidePop(); return; }
    const jump = t.closest('.lsjump');
    if (jump) {                                 // 章末「本章长难句」：跳回原文并展开解析
      e.preventDefault();
      const b = $$('.ls').find(x => x.getAttribute('aria-controls') === jump.dataset.a);
      if (b) {
        setLs(b, true);
        (b.previousElementSibling || b).scrollIntoView({behavior: reduceMotion ? 'auto' : 'smooth', block: 'center'});
        b.focus({preventScroll: true});
      }
      return;
    }
    if (lookup(t)) return;
```

- [ ] **Step 5: 改 `reader.css`（照样例页，加夜间配色）**

`src/readbuddy/assets/reader.css` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/assets/reader.css 修改 1/2**：把

```css
[data-theme="night"] { color-scheme: dark; }
```

替换为：

```css
[data-theme="night"] { color-scheme: dark; }
/* 长难句结构分块：主干、从句、修饰成分、插入语（夜间换成对应的亮色） */
[data-theme="paper"], [data-theme="white"] { --c-main: var(--ink); --c-sub: #2F5D8A; --c-mod: #3F7A4A; --c-ins: #8A6A2F; }
[data-theme="night"] { --c-main: var(--ink); --c-sub: #8DB4DE; --c-mod: #8CC49A; --c-ins: #D2B274; }
```

**src/readbuddy/assets/reader.css 修改 2/2**：把

```css
/* 章末复习 */
```

替换为：

```css
/* 长难句：句末「析」、解析面板（横跨正文和边注两栏，默认隐藏）、章末列表 */
.ls { all: unset; cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
  font-family: var(--font-zh); font-size: .62rem; font-weight: 600; color: var(--accent);
  border: 1px solid color-mix(in srgb, var(--accent) 60%, transparent); border-radius: 4px;
  padding: 0 .3em; margin-left: .25em; line-height: 1.4; vertical-align: .25em; }
.ls:hover, .ls[aria-expanded="true"] { background: var(--accent); color: var(--bg); }
.ls:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.ls.off, .lslist li.off { display: none; }
.s.open { background: color-mix(in srgb, var(--accent) 7%, transparent); border-radius: 3px; }
.panel { grid-column: 1 / -1; margin-top: .9rem; background: var(--panel); border-radius: 10px;
  padding: 1.1rem 1.3rem 1.2rem; font-size: .86rem; line-height: 1.75; }
.panel[hidden] { display: none; }
.panel .ph { display: flex; flex-wrap: wrap; align-items: baseline; gap: .4rem .6rem; margin-bottom: .8rem; }
.panel .ph .t { font-weight: 600; }
.panel .ph .tag { margin-left: 0; }
.panel .sec { margin-top: 1rem; }
.panel .sec > .h { font-size: 12px; letter-spacing: .12em; color: var(--muted); font-weight: 600; margin-bottom: .35rem; }
.struct { font-family: var(--font-en); font-size: 1.02rem; line-height: 1.9; }
.ck { border-bottom: 2px solid; padding-bottom: 1px; }
.ck.main { border-color: var(--c-main); font-weight: 600; }
.ck.sub { border-color: var(--c-sub); color: var(--c-sub); }
.ck.mod { border-color: var(--c-mod); color: var(--c-mod); }
.ck.ins { border-color: var(--c-ins); color: var(--c-ins); border-bottom-style: dashed; }
.legend { display: flex; flex-wrap: wrap; gap: .4rem 1rem; font-size: 12px; color: var(--muted); margin-top: .4rem; }
.legend i { display: inline-block; width: 1.2em; height: 0; border-bottom: 2px solid; vertical-align: middle; margin-right: .3em; }
.legend i.main { border-color: var(--c-main); }
.legend i.sub { border-color: var(--c-sub); }
.legend i.mod { border-color: var(--c-mod); }
.legend i.ins { border-color: var(--c-ins); border-bottom-style: dashed; }
.trunk .sv { font-family: var(--font-en); font-weight: 600; }
ol.layers { margin: .2rem 0 0; padding-left: 1.3em; }
ol.layers li { margin: .25rem 0; }
ol.layers .en { font-size: .95rem; line-height: 1.6; display: block; }
ol.layers .cn { color: var(--zh); }
ol.layers .cn .tag { margin: 0 .45em 0 0; }
.panel .how { border-left: 3px solid var(--accent); padding-left: .8em; }
.lslist { margin: 0 0 3rem; padding-left: 1.3em; font-size: .85rem; }
.lslist li { margin: .35rem 0; }
.lslist a { font-family: var(--font-en); color: var(--ink); text-decoration: none; }
.lslist a:hover { color: var(--accent); }

/* 章末复习 */
```

- [ ] **Step 6: 跑测试和 JS 语法检查**

Run: `./dev pytest -q tests/test_render.py 2>&1 | tail -1`
Expected: `26 passed`

Run: `node --check src/readbuddy/assets/reader.js && echo ok`
Expected: `ok`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `453 passed`

- [ ] **Step 7: 提交**

```bash
git add src/readbuddy/render.py src/readbuddy/assets/reader.js src/readbuddy/assets/reader.css tests/test_render.py
git commit -m "feat: 阅读页长难句（句末「析」、解析面板、章末本章长难句）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: 长难句费用预估（cost.estimate_long）

**Files:**
- Modify: `src/readbuddy/cost.py`
- Test: `tests/test_cost.py`（追加）

**Interfaces:**
- Consumes: `jev.JEV_PRICE_IN`（Task 5）；`longsent.MAX_LONG_BATCH`（Task 6）；`Para.lscand`（Task 4）；已有的 `SPREAD`、`price_of`。
- Produces: 系数 `LONG_IN=330`、`LONG_SYSTEM=1100`、`LONG_OUT_YES=1200`、`LONG_OUT_NO=40`、`PASS_RATE=0.3`、`JEV_IN=580`；`estimate_long(counts: list[int], settings: LLMSettings, jev: bool = False) -> dict`，键 `cands、batches、input_tokens、output_tokens、jev_tokens、jev、model、cost_usd、cost_exact、cost_low、cost_high`（重模型没有价目时四个费用都是 None）；`long_counts(book: Book) -> list[int]`（各章候选数）。

- [ ] **Step 1: 写失败的测试**

`tests/test_cost.py` 共 1 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/test_cost.py 修改 1/1**：把

```python
    assert estimate(_book(), LLMSettings(provider='openai', model_heavy='x'))['cost_exact'] is None
```

替换为：

```python
    assert estimate(_book(), LLMSettings(provider='openai', model_heavy='x'))['cost_exact'] is None


def test_estimate_long_main_model():
    from readbuddy.cost import estimate_long
    e = estimate_long([8, 2], LLMSettings(model_heavy='claude-sonnet-5-5'))
    # 2 批；输入 10×330 + 2×1100 = 5500；输出 10×(0.3×1200 + 0.7×40) = 3880；sonnet $2/$10 每百万
    assert (e['cands'], e['batches'], e['input_tokens'], e['output_tokens'], e['jev_tokens']) == (10, 2, 5500, 3880, 0)
    assert e['cost_exact'] == round((5500 * 2 + 3880 * 10) / 1e6, 6) and not e['jev']
    assert e['cost_low'] == round(e['cost_exact'] * 0.7, 2) and e['cost_high'] == round(e['cost_exact'] * 1.3, 2)


def test_estimate_long_with_jev():
    from readbuddy.cost import estimate_long
    e = estimate_long([8, 2], LLMSettings(model_heavy='claude-sonnet-5-5'), jev=True)
    # 判定：10 句 × 580 token × $0.042；讲解：3 句（30%）、2 批：输入 3×330 + 2×1100、输出 3×1200
    assert (e['batches'], e['input_tokens'], e['output_tokens'], e['jev_tokens']) == (2, 3190, 3600, 5800)
    assert e['cost_exact'] == round((3190 * 2 + 3600 * 10 + 5800 * 0.042) / 1e6, 6) and e['jev']


def test_estimate_long_unpriced_and_counts():
    from readbuddy.cost import estimate_long, long_counts
    from readbuddy.model import LongCand
    assert estimate_long([3], LLMSettings(provider='openai', model_heavy='x'))['cost_usd'] is None
    assert estimate_long([], LLMSettings())['cost_exact'] == 0
    c = LongCand(sent=0, words=40, clauses=0, depth=0, subj=1, gap=0, coord=0.0)
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='x', lscand=[c, c]),
                                                                       Para(id='c1-p2', kind='image', src='a')]),
                                     Chapter(id='c2', title='II', paras=[])])
    assert long_counts(book) == [2, 0]
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_cost.py 2>&1 | tail -3`
Expected: 3 个新用例失败：`ImportError: cannot import name 'estimate_long'`

- [ ] **Step 3: 改 `cost.py`**

`src/readbuddy/cost.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/cost.py 修改 1/2**：把

```python
from .glossary import CHUNK
from .llm import LLMSettings, price_of
from .model import Book
```

替换为：

```python
from .glossary import CHUNK
from .jev import JEV_PRICE_IN
from .llm import LLMSettings, price_of
from .longsent import MAX_LONG_BATCH
from .model import Book
```

**src/readbuddy/cost.py 修改 2/2**：把

```python
            'cost_high': None if cost is None else round(cost * (1 + SPREAD), 2)}
```

替换为：

```python
            'cost_high': None if cost is None else round(cost * (1 + SPREAD), 2)}


# ---------- 长难句（③′）----------
# 候选数由程序免费算出，所以预估比较准；每句的 token 数是估计值，实测后校准（见实施计划 Task 12）。
LONG_IN = 330                 # 每个候选句的输入 token：原句、段落译文、程序指标和结构标签
LONG_SYSTEM = 1100            # 每批的系统提示（含输出格式）
LONG_OUT_YES = 1200           # 值得解析的句子：分块、主干、逐层意思、难点、怎么读懂（含模型思考）
LONG_OUT_NO = 40              # 判为不值得的句子只回一个「否」
PASS_RATE = 0.3               # 预计通过比例（值得解析的候选占多少），实测后校准
JEV_IN = 580                  # Jev 每句的输入 token（推荐问法 W0 + L2，实验平均约 573）


def estimate_long(counts: list[int], settings: LLMSettings, jev: bool = False) -> dict:
    """counts：各章的候选句数。jev=True：判定按 Jev 价格算，讲解按「候选数 × PASS_RATE」算。"""
    cands = sum(counts)
    if jev:
        passed = [n * PASS_RATE for n in counts]
        batches = sum(math.ceil(n / MAX_LONG_BATCH) for n in passed)
        llm_in = sum(passed) * LONG_IN + batches * LONG_SYSTEM
        llm_out = sum(passed) * LONG_OUT_YES
        jev_in = cands * JEV_IN
    else:
        batches = sum(math.ceil(n / MAX_LONG_BATCH) for n in counts)
        llm_in = cands * LONG_IN + batches * LONG_SYSTEM
        llm_out = cands * (PASS_RATE * LONG_OUT_YES + (1 - PASS_RATE) * LONG_OUT_NO)
        jev_in = 0
    hp = price_of(settings.model_heavy) if settings.provider == 'anthropic' else None
    cost = None if hp is None else (llm_in * hp[0] + llm_out * hp[1] + jev_in * JEV_PRICE_IN) / 1e6
    return {'cands': cands, 'batches': batches, 'input_tokens': int(llm_in), 'output_tokens': int(llm_out),
            'jev_tokens': int(jev_in), 'jev': jev, 'model': settings.model_heavy,
            'cost_usd': None if cost is None else round(cost, 2),
            'cost_exact': None if cost is None else round(cost, 6),
            'cost_low': None if cost is None else round(cost * (1 - SPREAD), 2),
            'cost_high': None if cost is None else round(cost * (1 + SPREAD), 2)}


def long_counts(book: Book) -> list[int]:
    """各章的长难句候选数（要先跑过 nlp.analyze）。"""
    return [sum(len(p.lscand) for p in ch.paras if p.kind == 'text') for ch in book.chapters]
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_cost.py 2>&1 | tail -1`
Expected: `7 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `456 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/cost.py tests/test_cost.py
git commit -m "feat: 长难句费用预估（按候选数，区分有无 Jev）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: pipeline：翻译时顺带做、补做（run_long）、合并、预览

**Files:**
- Modify: `src/readbuddy/pipeline.py`
- Modify: `tests/helpers.py`（`PRIDE_LONG`、`LONG_BODY`、`LONG_SENT`、`long_answer`；`web_responder` 会答 `LongOut`）
- Test: `tests/test_pipeline_long.py`（新）；已有的 `tests/test_pipeline.py` 不改，必须全过

**Interfaces:**
- Consumes: `longsent.analyze_chapters`、`longsent.LongOut`（Task 6）；`cost.estimate_long`、`cost.long_counts`（Task 8）；`llm.total_usage`（Task 5）；`jev.JevJudge`（测试里用假接口）；渲染（Task 7）。
- Produces: `preview(prep, settings, jev: bool = False) -> dict`：每章多 `long`（候选数）、`long_cost`（`estimate_long([n], settings, jev)['cost_exact']`），顶层多 `jev`；`_graft` 同时接上 `p.analyses` 和 `ch.long`；`_save(site, prep, dic, site_dir, book_json, slug, web)`；`run(..., long: bool = False, judge=None) -> RunResult`；`run_long(prep, site_dir, book_json, chapter_ids: list[str] | None, llm, dic, *, slug, workers, web=False, judge=None, progress=None, stop=None, log=None) -> RunResult`（写入时经过 `_save` → `finalize`，所以补做也会按 Task 3 重算全书单词等级；`done` = 这次做完长难句的章节；book.json 不存在或没有章节时抛 `EpubError('还没有翻译过的章节：先翻译，再补做长难句')`；什么都没做时不写文件、`book=None`）。
- Produces（进度事件）：`{'stage': 'long', 'chapter', 'title', 'done', 'total', 'usage'}`（`done/total` 按章计；开头先发一次 `done=0`；Jev 停用后的事件都带 `'notice': 'Jev 不可用，已改用主模型判定'`）；所有事件的 `usage` 都是 `total_usage(llm.usage, judge.usage)`。
- Produces（测试工具）：`helpers.PRIDE_LONG`、`helpers.LONG_BODY`（三章：第 1 章第 2 段、第 3 章第 1 段的第 2 句是长难句，第 2 章没有）、`helpers.long_answer(content) -> LongOut`。

- [ ] **Step 1: 写失败的测试**

`tests/helpers.py` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**tests/helpers.py 修改 1/2**：把

```python
def web_responder(tier, content, schema, use_cache):
    """术语表、标题、正文都给出合格的回答（正文每段一个词条 universally）。"""
    from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
    from readbuddy.translate import BatchOut, NoteOut, ParaOut
    if schema is NamesOut:
```

替换为：

```python
def web_responder(tier, content, schema, use_cache):
    """术语表、标题、正文、长难句都给出合格的回答（正文每段一个词条 universally）。"""
    from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
    from readbuddy.longsent import LongOut
    from readbuddy.translate import BatchOut, NoteOut, ParaOut
    if schema is LongOut:
        return long_answer(content)
    if schema is NamesOut:
```

**tests/helpers.py 修改 2/2**：把

```python
                           for i in IDS.findall(content)])
```

替换为：

```python
                           for i in IDS.findall(content)])


# ---------- 长难句测试用：带一句真长难句的小书 + 假主模型的解析 ----------
PRIDE_LONG = ('However little known the feelings or views of such a man may be on his first entering a neighbourhood, '
              'this truth is so well fixed in the minds of the surrounding families, that he is considered as the '
              'rightful property of some one or other of their daughters.')
LONG_BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged.</p><p>' + PRIDE_LONG + '</p>'
             '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>'
             '<h2 id="ch3">CHAPTER III.</h2><p>Mr. Bennet went home. ' + PRIDE_LONG + '</p>')
LONG_SENT = re.compile(r'^\[(c\d+-p\d+-s\d+)\]\n(.+)$', re.M)


def long_answer(content: str):
    """主模型的长难句回答：每句都值得解析，整句作为一块主干。"""
    from readbuddy.longsent import ChunkOut, LayerOut, LongOut, SentOut
    return LongOut(items=[SentOut(id=i, worth=True, level=4, tags=['让步倒装'], chunks=[ChunkOut(text=t, role='main')],
                                  trunk_en='this truth is fixed', trunk_zh='这条真理扎根',
                                  layers=[LayerOut(en='However …', zh='不管', role='让步')], point='难点', how='读法')
                          for i, t in LONG_SENT.findall(content)])
```

新建 `tests/test_pipeline_long.py`：

```python
"""pipeline 的长难句：翻译时顺带做、补做（只做已翻译且没做过的章节）、合并、暂停、出错、预览、Jev 用量。"""
import json
import threading

import httpx
import pytest
from helpers import LONG_BODY, WEB_ZH, FakeLLM, make_epub, web_responder

from readbuddy.epub import EpubError
from readbuddy.glossary import NamesOut, TitlesOut
from readbuddy.jev import JevJudge, JevSettings
from readbuddy.llm import LLMError, LLMSettings
from readbuddy.longsent import LongOut
from readbuddy.model import Book
from readbuddy.pipeline import prepare, preview, run, run_long
from readbuddy.translate import BatchOut

TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]


@pytest.fixture
def setup(tmp_path, dic):
    data = tmp_path / 'data'
    data.mkdir()
    epub = make_epub(tmp_path / 'b.epub', {'text.xhtml': LONG_BODY}, TOC)
    return tmp_path, data, epub, dic


def _run(setup, ids, llm, **kw):
    tmp_path, data, epub, dic = setup
    return run(prepare(epub, data, dic), tmp_path / 'bk' / 'site', tmp_path / 'bk' / 'book.json', ids, llm, dic,
               slug='b', workers=1, merge=True, web=True, **kw)


def _long(setup, ids, llm, **kw):
    tmp_path, data, epub, dic = setup
    return run_long(prepare(epub, data, dic), tmp_path / 'bk' / 'site', tmp_path / 'bk' / 'book.json', ids, llm, dic,
                    slug='b', workers=1, web=True, **kw)


def _book(setup) -> Book:
    return Book.load(setup[0] / 'bk' / 'book.json')


def counts(book: Book) -> dict[str, int]:
    return {ch.id: sum(len(p.analyses) for p in ch.paras) for ch in book.chapters if ch.long}


def test_translate_with_long(setup):
    events = []
    llm = FakeLLM(web_responder)
    r = _run(setup, ['c1', 'c2', 'c3'], llm, long=True, progress=events.append)
    assert r.done == ['c1', 'c2', 'c3']
    b = _book(setup)
    assert counts(b) == {'c1': 1, 'c2': 0, 'c3': 1}                     # 没有长难句的章也记为做过
    a = b.chapters[2].paras[0].analyses[0]
    assert a.sent == 1 and a.level == 4 and a.chunks[0].role == 'main'
    assert sum(1 for c in llm.calls if c[2] == 'LongOut') == 2
    longs = [e for e in events if e['stage'] == 'long']
    assert [(e['done'], e['total']) for e in longs] == [(0, 3), (1, 3), (2, 3), (3, 3)] and 'cost' in longs[-1]['usage']
    assert events[-1]['stage'] == 'render'
    c1 = (setup[0] / 'bk' / 'site' / 'c1.html').read_text('utf-8')
    assert c1.count('class="ls"') == 1 and '本章长难句' in c1
    assert '本章长难句' not in (setup[0] / 'bk' / 'site' / 'c2.html').read_text('utf-8')


def test_translate_without_long(setup):
    llm = FakeLLM(web_responder)
    _run(setup, ['c1'], llm)
    assert all(c[2] != 'LongOut' for c in llm.calls)
    assert counts(_book(setup)) == {} and not _book(setup).chapters[0].long


def test_supplement_only_translated_chapters_without_long(setup):
    _run(setup, ['c1', 'c2'], FakeLLM(web_responder))
    before = _book(setup)
    llm = FakeLLM(web_responder)
    r = _long(setup, None, llm)
    assert r.done == ['c1', 'c2'] and not r.stopped
    assert {c[2] for c in llm.calls} == {'LongOut'}                     # 不重翻、不重建术语表和标题
    b = _book(setup)
    assert [c.id for c in b.chapters] == ['c1', 'c2'] and counts(b) == {'c1': 1, 'c2': 0}
    assert b.glossary == before.glossary and [c.title_zh for c in b.chapters] == [c.title_zh for c in before.chapters]
    assert b.chapters[0].paras[1].zh == WEB_ZH and b.chapters[0].paras[0].notes         # 译文、词条照搬
    again = FakeLLM(web_responder)
    r2 = _long(setup, None, again)                                       # 都做过了：什么都不做、不写
    assert r2.done == [] and r2.book is None and again.calls == []


def test_supplement_chapter_filter_and_later_translation_keeps_analyses(setup):
    _run(setup, ['c1', 'c3'], FakeLLM(web_responder))
    r = _long(setup, ['c3', 'c2'], FakeLLM(web_responder))              # c2 还没翻译：不做
    assert r.done == ['c3'] and counts(_book(setup)) == {'c3': 1}
    _run(setup, ['c2'], FakeLLM(web_responder))                         # 之后补翻别的章：已有的解析照样保留
    b = _book(setup)
    assert counts(b) == {'c3': 1} and [c.id for c in b.chapters] == ['c1', 'c2', 'c3']
    assert 'class="ls"' in (setup[0] / 'bk' / 'site' / 'c3.html').read_text('utf-8')


def test_old_book_json_without_analyses_can_be_supplemented(setup):
    _run(setup, ['c1'], FakeLLM(web_responder))
    bj = setup[0] / 'bk' / 'book.json'
    raw = json.loads(bj.read_text('utf-8'))
    for ch in raw['chapters']:
        ch.pop('long', None)
        for p in ch['paras']:
            p.pop('analyses', None)
    bj.write_text(json.dumps(raw), encoding='utf-8')
    assert _long(setup, None, FakeLLM(web_responder)).done == ['c1'] and counts(_book(setup)) == {'c1': 1}


def test_supplement_relevels_words(setup):
    _run(setup, ['c1'], FakeLLM(web_responder))
    bj = setup[0] / 'bk' / 'book.json'

    def word(b: Book):
        return next(n for p in b.chapters[0].paras for n in p.notes if n.kind == 'word')
    b = Book.load(bj)
    right = word(b).level
    word(b).level = 7                                                   # 按旧规则定的等级
    b.save(bj)
    assert _long(setup, None, FakeLLM(web_responder)).done == ['c1']
    assert word(_book(setup)).level == right == 4                       # 补做长难句时全书单词按现在的规则重算


def test_supplement_needs_book_json(setup):
    with pytest.raises(EpubError, match='还没有翻译过的章节'):
        _long(setup, None, FakeLLM(web_responder))


def test_supplement_stop_keeps_finished_chapters(setup):
    _run(setup, ['c1', 'c2', 'c3'], FakeLLM(web_responder))
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is LongOut:
            stop.set()                                                  # 第一章这一批做完就停
        return web_responder(tier, content, schema, use_cache)
    r = _long(setup, None, FakeLLM(resp), stop=stop)
    assert r.stopped and r.done == ['c1'] and counts(_book(setup)) == {'c1': 1}


def test_long_error_keeps_translation_then_raises(setup):
    def resp(tier, content, schema, use_cache):
        if schema is LongOut:
            return LLMError('429 额度用完')
        return web_responder(tier, content, schema, use_cache)
    with pytest.raises(LLMError, match='429'):
        _run(setup, ['c1'], FakeLLM(resp), long=True)
    b = _book(setup)
    assert [c.id for c in b.chapters] == ['c1'] and b.chapters[0].paras[0].zh == WEB_ZH and not b.chapters[0].long


def test_stop_during_translation_skips_long(setup):
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is BatchOut:
            stop.set()
        return web_responder(tier, content, schema, use_cache)
    llm = FakeLLM(resp)
    _run(setup, ['c1', 'c2'], llm, long=True, stop=stop)
    assert all(c[2] != 'LongOut' for c in llm.calls) and counts(_book(setup)) == {}


def test_preview_counts_long_candidates(setup):
    tmp_path, data, epub, dic = setup
    s = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5')
    pv = preview(prepare(epub, data, dic), s)
    assert [c['long'] for c in pv['chapters']] == [1, 0, 1] and pv['jev'] is False
    assert pv['chapters'][0]['long_cost'] > 0 and pv['chapters'][1]['long_cost'] == 0
    pj = preview(prepare(epub, data, dic), s, jev=True)
    assert pj['jev'] and pj['chapters'][0]['long_cost'] < pv['chapters'][0]['long_cost']


def test_jev_usage_counted_in_progress(setup):
    def handler(req):
        return httpx.Response(200, json={'answers': {'worth': {'noul': 0.2}, 'level': {'score': 1.0}},
                                         'usage': {'input_tokens': 450}})
    judge = JevJudge(JevSettings('https://jev.example.com/v1/systemone', 'k', 'jev-latest'), None,
                     transport=httpx.MockTransport(handler))
    events = []
    llm = FakeLLM(web_responder)
    _run(setup, ['c1', 'c3'], llm, long=True, judge=judge, progress=events.append)
    assert all(c[2] != 'LongOut' for c in llm.calls)                     # Jev 判为不值得：不问主模型
    assert counts(_book(setup)) == {'c1': 0, 'c3': 0}
    u = [e for e in events if e['stage'] == 'long'][-1]['usage']
    assert u['input_tokens'] == 900 and u['calls'] == 2          # Jev 的用量算进进度里的用量


def test_names_and_titles_not_rebuilt_by_supplement(setup):
    _run(setup, ['c1'], FakeLLM(web_responder))
    llm = FakeLLM(web_responder)
    _long(setup, None, llm)
    assert not any(c[2] in (NamesOut.__name__, TitlesOut.__name__) for c in llm.calls)
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_pipeline_long.py 2>&1 | tail -3`
Expected: `ImportError: cannot import name 'run_long' from 'readbuddy.pipeline'`

- [ ] **Step 3: 改 `pipeline.py`**

`src/readbuddy/pipeline.py` 共 17 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/pipeline.py 修改 1/17**：把

```python
- preview：把 prepare 的结果整理成可以存成 preview.json 的预览数据（章节清单、单章预估费用、解析信息）；
- run：翻译选中的章节，合并进已有的 book.json（按章节 id 替换），重新生成网页。
```

替换为：

```python
- preview：把 prepare 的结果整理成可以存成 preview.json 的预览数据（章节清单、单章预估费用、解析信息）；
- run：翻译选中的章节（long=True 时接着做长难句），合并进已有的 book.json（按章节 id 替换），重新生成网页；
- run_long：对已翻译、还没做过长难句的章节补做长难句解析，合并进 book.json，重新生成网页。
```

**src/readbuddy/pipeline.py 修改 2/17**：把

```python
from .cost import SPREAD, estimate
from .ecdict import Dictionary
```

替换为：

```python
from .cost import SPREAD, estimate, estimate_long, long_counts
from .ecdict import Dictionary
```

**src/readbuddy/pipeline.py 修改 3/17**：把

```python
from .glossary import build_glossary, locate_names, translate_titles
from .llm import LLMError, LLMSettings, make_llm
from .model import Book, Chapter
```

替换为：

```python
from .glossary import build_glossary, locate_names, translate_titles
from .llm import LLMError, LLMSettings, make_llm, total_usage
from .longsent import analyze_chapters
from .model import Book, Chapter
```

**src/readbuddy/pipeline.py 修改 4/17**：把

```python
    report: Report
    done: list[str] = field(default_factory=list)     # 这次翻完的章节 id（按书中顺序）
    stopped: bool = False                             # 是不是被 stop 停下的
```

替换为：

```python
    report: Report
    done: list[str] = field(default_factory=list)     # 这次翻完（run_long：做完长难句）的章节 id（按书中顺序）
    stopped: bool = False                             # 是不是被 stop 停下的
```

**src/readbuddy/pipeline.py 修改 5/17**：把

```python
def preview(prep: Prepared, settings: LLMSettings) -> dict:
    """可以存成 preview.json 的预览数据。单章费用 cost 只含正文（重模型）；light_cost 是术语表和章节标题
    （轻量模型，只在第一次翻译时花）。网页按所选章节的 cost 之和加 light_cost，再按 ±spread 显示区间。"""
    book = prep.book
    chapters = []
    for n, ch in enumerate(book.chapters, 1):
        one = estimate(book.model_copy(update={'chapters': [ch]}), settings)
```

替换为：

```python
def preview(prep: Prepared, settings: LLMSettings, jev: bool = False) -> dict:
    """可以存成 preview.json 的预览数据。单章费用 cost 只含正文（重模型）；light_cost 是术语表和章节标题
    （轻量模型，只在第一次翻译时花）。网页按所选章节的 cost 之和加 light_cost，再按 ±spread 显示区间。
    长难句单独算：每章 long 是候选句数、long_cost 是预估费用（jev=True 时判定按 Jev 价格算）。"""
    book = prep.book
    chapters = []
    for n, (ch, cands) in enumerate(zip(book.chapters, long_counts(book)), 1):
        one = estimate(book.model_copy(update={'chapters': [ch]}), settings)
```

**src/readbuddy/pipeline.py 修改 6/17**：把

```python
                         'paras': one['paragraphs'], 'chars': one['chars'], 'batches': one['batches'],
                         'cost': one['cost_exact']})
    names, titles = len(prep.cands), title_count(book)
```

替换为：

```python
                         'paras': one['paragraphs'], 'chars': one['chars'], 'batches': one['batches'],
                         'cost': one['cost_exact'], 'long': cands,
                         'long_cost': estimate_long([cands], settings, jev)['cost_exact']})
    names, titles = len(prep.cands), title_count(book)
```

**src/readbuddy/pipeline.py 修改 7/17**：把

```python
            'model': settings.model_heavy, 'model_light': settings.model_light,
            'has_phrase_list': prep.has_phrase_list}
```

替换为：

```python
            'model': settings.model_heavy, 'model_light': settings.model_light,
            'has_phrase_list': prep.has_phrase_list, 'jev': jev}
```

**src/readbuddy/pipeline.py 修改 8/17**：把

```python
def _graft(book: Book, stored: Book) -> dict[str, tuple[str, str]]:
    """把已有 book.json 里各章的译文、词条接到新分析的书上（按段落 id，原文相同才接），
    返回 {章 id: (中文章名, 中文副标题)}。断句、词形、词性、候选短语都用新分析的结果。"""
    old_chapters = {ch.id: ch for ch in stored.chapters}
```

替换为：

```python
def _graft(book: Book, stored: Book) -> dict[str, tuple[str, str]]:
    """把已有 book.json 里各章的译文、词条、长难句解析接到新分析的书上（按段落 id，原文相同才接），
    返回 {章 id: (中文章名, 中文副标题)}。断句、词形、词性、候选短语、长难句候选都用新分析的结果。"""
    old_chapters = {ch.id: ch for ch in stored.chapters}
```

**src/readbuddy/pipeline.py 修改 9/17**：把

```python
        titles[ch.id] = (old.title_zh, old.subtitle_zh)
        old_paras = {p.id: p for p in old.paras}
```

替换为：

```python
        titles[ch.id] = (old.title_zh, old.subtitle_zh)
        ch.long = old.long
        old_paras = {p.id: p for p in old.paras}
```

**src/readbuddy/pipeline.py 修改 10/17**：把

```python
            if q is not None and q.kind == p.kind == 'text' and q.en == p.en:
                p.zh, p.notes, p.status = q.zh, q.notes, q.status
    return titles
```

替换为：

```python
            if q is not None and q.kind == p.kind == 'text' and q.en == p.en:
                p.zh, p.notes, p.status, p.analyses = q.zh, q.notes, q.status, q.analyses
    return titles
```

**src/readbuddy/pipeline.py 修改 11/17**：把

```python
def run(prep: Prepared, site_dir, book_json, chapter_ids: list[str], llm, dic: Dictionary, *, slug: str,
        workers: int, merge: bool = True, web: bool = False, progress: Callable[[dict], None] | None = None,
        stop: threading.Event | None = None, log: Callable[[str], None] | None = None) -> RunResult:
    """翻译 chapter_ids 里的章节，写 book.json 和阅读页。
```

替换为：

```python
def _save(site: Book, prep: Prepared, dic: Dictionary, site_dir, book_json: Path, slug: str, web: bool) -> None:
    """统一短语级别、建小词典、生成阅读页、写 book.json（先写临时文件再替换）。"""
    unify_phrase_levels(site, prep.phrases)     # 各章并行翻完后，按全书顺序统一短语级别
    finalize(site, dic)
    site.slug = slug
    write_site(site, prep.images, site_dir, slug, web=web)
    book_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = book_json.with_name(book_json.name + '.tmp')
    site.save(tmp)
    os.replace(tmp, book_json)


def _long_step(chapters: list[Chapter], llm, judge, workers: int, stop, emit, usage, say) -> None:
    """对 chapters 做长难句，发 'long' 进度事件（done/total 按章计）。Jev 停用的提示只发一次，之后的事件都带着它。"""
    lock = threading.Lock()
    state = {'done': 0, 'notice': ''}

    def event(ch: Chapter | None) -> dict:
        e = {'stage': 'long', 'chapter': ch.id if ch else '', 'title': ch.title if ch else '',
             'done': state['done'], 'total': len(chapters), 'usage': usage()}
        if state['notice']:
            e['notice'] = state['notice']
        return e

    def on_chapter(ch: Chapter) -> None:
        with lock:
            state['done'] += 1
            emit(event(ch))

    def on_notice(msg: str) -> None:
        with lock:
            state['notice'] = msg
            say(msg)
            emit(event(None))

    say('解析长难句…')
    emit(event(None))
    analyze_chapters(chapters, llm, judge=judge, workers=workers, stop=stop, progress=on_chapter, notice=on_notice)


def run(prep: Prepared, site_dir, book_json, chapter_ids: list[str], llm, dic: Dictionary, *, slug: str,
        workers: int, merge: bool = True, web: bool = False, progress: Callable[[dict], None] | None = None,
        stop: threading.Event | None = None, log: Callable[[str], None] | None = None,
        long: bool = False, judge=None) -> RunResult:
    """翻译 chapter_ids 里的章节，写 book.json 和阅读页。
```

**src/readbuddy/pipeline.py 修改 12/17**：把

```python
    stop 置位后当前这一批翻完就停下：翻完的章节写入，没翻完的不写（原来有旧版本的保留旧版本）。
    progress(event)：event['stage'] 是 'glossary'（术语表和标题）、'translate'（每批翻完一次，带 chapter、batch、
    batches、done、total、usage）或 'render'。"""
    t0 = time.time()
```

替换为：

```python
    stop 置位后当前这一批翻完就停下：翻完的章节写入，没翻完的不写（原来有旧版本的保留旧版本）。
    long=True：翻完的章节接着做长难句（judge 是 JevJudge 或 None）；做完的章节 ch.long=True。暂停或出错时
    还没做长难句的章节照样写入（以后可以补做）。
    progress(event)：event['stage'] 是 'glossary'（术语表和标题）、'translate'（每批翻完一次，带 chapter、batch、
    batches、done、total、usage）、'long'（每做完一章长难句一次，带 chapter、title、done、total、usage，
    Jev 停用后还带 notice）或 'render'。usage 含 Jev 的用量。"""
    t0 = time.time()
```

**src/readbuddy/pipeline.py 修改 13/17**：把

```python
    emit = progress or (lambda e: None)
    book_json = Path(book_json)
```

替换为：

```python
    emit = progress or (lambda e: None)

    def usage() -> dict:
        return total_usage(llm.usage, judge.usage if judge is not None else None).to_dict()

    book_json = Path(book_json)
```

**src/readbuddy/pipeline.py 修改 14/17**：把

```python
    say('统一专名译名、翻译章节标题…')
    emit({'stage': 'glossary', 'usage': llm.usage.to_dict()})
    book.glossary = dict(stored.glossary) if stored is not None else build_glossary(book, prep.cands, llm)
```

替换为：

```python
    say('统一专名译名、翻译章节标题…')
    emit({'stage': 'glossary', 'usage': usage()})
    book.glossary = dict(stored.glossary) if stored is not None else build_glossary(book, prep.cands, llm)
```

**src/readbuddy/pipeline.py 修改 15/17**：把

```python
            emit({'stage': 'translate', 'chapter': ch.id, 'title': ch.title, 'batch': i, 'batches': n,
                  'done': count[0], 'total': total, 'usage': llm.usage.to_dict()})   # 锁内发，done 才按序送达
```

替换为：

```python
            emit({'stage': 'translate', 'chapter': ch.id, 'title': ch.title, 'batch': i, 'batches': n,
                  'done': count[0], 'total': total, 'usage': usage()})   # 锁内发，done 才按序送达
```

**src/readbuddy/pipeline.py 修改 16/17**：把

```python
    done = [ch.id for ch in chosen if _complete(ch)]
    book.chapters = [backup.get(ch.id, ch) if ch.id in ids and ch.id not in done else ch for ch in book.chapters]
```

替换为：

```python
    done = [ch.id for ch in chosen if _complete(ch)]
    if long and error is None and done and not (stop is not None and stop.is_set()):
        try:
            _long_step([ch for ch in chosen if ch.id in done], llm, judge, workers, stop, emit, usage, say)
        except LLMError as e:                   # 长难句出错：翻好的章节照样写入，再把错误抛出去
            error = e
    book.chapters = [backup.get(ch.id, ch) if ch.id in ids and ch.id not in done else ch for ch in book.chapters]
```

**src/readbuddy/pipeline.py 修改 17/17**：把

```python
    if site.chapters:
        emit({'stage': 'render', 'usage': llm.usage.to_dict()})
        unify_phrase_levels(site, prep.phrases)     # 各章并行翻完后，按全书顺序统一短语级别
        finalize(site, dic)
        site.slug = slug
        write_site(site, prep.images, site_dir, slug, web=web)
        book_json.parent.mkdir(parents=True, exist_ok=True)
        tmp = book_json.with_name(book_json.name + '.tmp')
        site.save(tmp)
        os.replace(tmp, book_json)
        result.book = site
```

替换为：

```python
    if site.chapters:
        emit({'stage': 'render', 'usage': usage()})
        _save(site, prep, dic, site_dir, book_json, slug, web)
        result.book = site
    if error is not None:
        raise error
    result.seconds = round(time.time() - t0)
    return result


def run_long(prep: Prepared, site_dir, book_json, chapter_ids: list[str] | None, llm, dic: Dictionary, *, slug: str,
             workers: int, web: bool = False, judge=None, progress: Callable[[dict], None] | None = None,
             stop: threading.Event | None = None, log: Callable[[str], None] | None = None) -> RunResult:
    """补做长难句：只处理已有 book.json 里已翻译、还没做过长难句（ch.long=False）的章节；chapter_ids 不是 None 时
    再和它取交集。译文、词条、术语表、标题都照搬 book.json（不调用轻量模型、不重翻）。

    Prepared 只能用一次（同 run）。stop 置位后当前这一批做完就停：做完的章节写入，没做完的保持没做过。
    progress 事件：'long'（同 run）和 'render'。RunResult.done 是这次做完的章节；report 是空的。"""
    t0 = time.time()
    say = log or (lambda s: None)
    emit = progress or (lambda e: None)
    book_json = Path(book_json)
    stored = _load_stored(book_json)
    if stored is None or not stored.chapters:
        raise EpubError('还没有翻译过的章节：先翻译，再补做长难句')
    book = prep.book
    titles = _graft(book, stored)
    book.glossary = dict(stored.glossary)
    for ch in book.chapters:
        if ch.id in titles:
            ch.title_zh, ch.subtitle_zh = titles[ch.id]
    locate_names(book)
    want = None if chapter_ids is None else set(chapter_ids)
    todo = [ch for ch in book.chapters if ch.id in titles and not ch.long and (want is None or ch.id in want)]

    def usage() -> dict:
        return total_usage(llm.usage, judge.usage if judge is not None else None).to_dict()

    error: LLMError | None = None
    if todo and not (stop is not None and stop.is_set()):
        try:
            _long_step(todo, llm, judge, workers, stop, emit, usage, say)
        except LLMError as e:                   # 出错：先写下已做完的章节，再把错误抛出去
            error = e
    done = [ch.id for ch in todo if ch.long]
    result = RunResult(report=Report(), done=done,
                       stopped=stop is not None and stop.is_set() and len(done) < len(todo))
    if done:
        site = book.model_copy(update={'chapters': [ch for ch in book.chapters if ch.id in titles]})
        emit({'stage': 'render', 'usage': usage()})
        _save(site, prep, dic, site_dir, book_json, slug, web)
        result.book = site
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_pipeline_long.py tests/test_pipeline.py 2>&1 | tail -1`
Expected: `29 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `469 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/pipeline.py tests/helpers.py tests/test_pipeline_long.py
git commit -m "feat: pipeline 翻译时顺带做长难句、补做长难句（run_long），预览含长难句候选和费用

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 10: 命令行：translate 顺带做（--no-long）、long 子命令、ping 同时测 Jev；README

**Files:**
- Modify: `src/readbuddy/cli.py`
- Modify: `README.md`
- Test: `tests/test_cli_long.py`（新）；已有的 `tests/test_cli.py` 不改，必须全过

**Interfaces:**
- Consumes: `pipeline.run(..., long, judge)`、`pipeline.run_long`（Task 9）；`cost.estimate_long`、`cost.long_counts`（Task 8）；`jev.JevSettings.from_env`、`make_judge`、`jev_ping`（Task 5）；`llm.total_usage`。
- Produces: `cli.print_long_estimate(e: dict) -> None`（一行：`长难句：候选 N 句；<模型> 判定和讲解，约 $a~$b`，配置了 Jev 时是 `Jev 判定（约 N tokens）+ <模型> 讲解`）；`cli.long_total(book: Book | None) -> int`；`cli.cmd_long(a, data) -> int`；子命令 `long epub [-o OUT] [--chapters …] [--yes] [--dry-run]`；`translate --no-long`；`report.json` 多一个键 `long`（标出的句数）。

- [ ] **Step 1: 写失败的测试**

新建 `tests/test_cli_long.py`：

```python
"""命令行的长难句：translate 默认顺带做、--no-long、long 子命令补做、--dry-run 单独一行预估、ping 同时测 Jev。"""
import json

import pytest
from helpers import LONG_BODY, FakeLLM, make_epub, web_responder

import readbuddy.cli as cli
from readbuddy.model import Book

TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]
NO_LLM = (lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))


@pytest.fixture
def env(tmp_path, monkeypatch, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    monkeypatch.setenv('READBUDDY_DATA', str(data))
    llm = FakeLLM(web_responder)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    epub = make_epub(tmp_path / 'Long Book.epub', {'text.xhtml': LONG_BODY}, TOC)
    return tmp_path, epub, llm


def longs(out) -> dict[str, int]:
    return {ch.id: sum(len(p.analyses) for p in ch.paras) for ch in Book.load(out / 'book.json').chapters if ch.long}


def test_translate_does_long_by_default(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1-2']) == 0
    assert longs(out) == {'c1': 1, 'c2': 0}
    assert json.loads((out / 'report.json').read_text('utf-8'))['long'] == 1
    err = capsys.readouterr().err
    assert '长难句：候选 1 句' in err and '长难句：标出 1 句' in err
    assert 'class="ls"' in (out / 'c1.html').read_text('utf-8')


def test_no_long_option(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long']) == 0
    assert longs(out) == {} and all(c[2] != 'LongOut' for c in llm.calls)
    assert '长难句' not in capsys.readouterr().err


def test_dry_run_shows_long_estimate_line(env, monkeypatch, capsys):
    tmp_path, epub, _ = env
    monkeypatch.setattr(cli, 'make_llm', NO_LLM)
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    err = capsys.readouterr().err
    assert '预估：' in err and '长难句：候选 2 句；claude-sonnet-5-5 判定和讲解，约 $' in err


def test_dry_run_with_jev_configured(env, monkeypatch, capsys):
    tmp_path, epub, _ = env
    monkeypatch.setattr(cli, 'make_llm', NO_LLM)
    monkeypatch.setenv('READBUDDY_JEV_BASE_URL', 'https://jev.example.com/v1/systemone')
    monkeypatch.setenv('READBUDDY_JEV_API_KEY', 'SECRET-JEV')
    monkeypatch.setenv('READBUDDY_JEV_MODEL', 'jev-latest')
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    err = capsys.readouterr().err
    assert '长难句：候选 2 句；Jev 判定（约 1,160 tokens）+ claude-sonnet-5-5 讲解' in err and 'SECRET-JEV' not in err


def test_long_command_supplements_then_nothing_left(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long', '--chapters', '1,3']) == 0
    llm.calls.clear()
    assert cli.main(['long', str(epub), '-o', str(out), '--yes']) == 0
    assert longs(out) == {'c1': 1, 'c3': 1} and {c[2] for c in llm.calls} == {'LongOut'}
    err = capsys.readouterr().err
    assert '补做长难句：2 章' in err and '全书共标出长难句 2 句' in err
    assert cli.main(['long', str(epub), '-o', str(out), '--yes']) == 0
    assert '没有要补做的章节' in capsys.readouterr().err


def test_long_command_chapters_and_dry_run(env, monkeypatch, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long'])
    monkeypatch.setattr(cli, 'make_llm', NO_LLM)
    assert cli.main(['long', str(epub), '-o', str(out), '--chapters', '3', '--dry-run']) == 0
    assert '补做长难句：1 章' in capsys.readouterr().err and longs(out) == {}


def test_long_command_needs_book_json(env, capsys):
    tmp_path, epub, _ = env
    assert cli.main(['long', str(epub), '-o', str(tmp_path / 'nothing'), '--yes']) == 1
    assert '先用 translate 翻译' in capsys.readouterr().err


def test_long_command_default_out_dir(env, monkeypatch, capsys):
    tmp_path, epub, _ = env
    monkeypatch.chdir(tmp_path)
    assert cli.main(['translate', str(epub), '--yes', '--no-long', '--chapters', '1']) == 0
    assert cli.main(['long', str(epub), '--yes']) == 0
    assert longs(tmp_path / 'out' / 'long-book') == {'c1': 1}


def test_ping_also_tests_jev(env, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'ping', lambda settings, make: (True, '连接正常：m @ h'))
    assert cli.main(['ping']) == 0 and 'Jev' not in capsys.readouterr().err       # 没配置 Jev：只测主模型
    monkeypatch.setenv('READBUDDY_JEV_BASE_URL', 'https://jev.example.com/v1/systemone')
    monkeypatch.setenv('READBUDDY_JEV_API_KEY', 'k')
    monkeypatch.setenv('READBUDDY_JEV_MODEL', 'jev-latest')
    monkeypatch.setattr(cli, 'jev_ping', lambda s: (False, 'Jev 连接失败：Jev 接口出错（403）'))
    assert cli.main(['ping']) == 1 and 'Jev 连接失败' in capsys.readouterr().err
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_cli_long.py 2>&1 | tail -3`
Expected: 9 个用例都失败（`unrecognized arguments: --no-long`、`invalid choice: 'long'`、找不到「长难句：候选」等）。

- [ ] **Step 3: 改 `cli.py`**

`src/readbuddy/cli.py` 共 10 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/cli.py 修改 1/10**：把

```python
from .cost import estimate
from .ecdict import Dictionary, fetch, fetch_cefrj
from .epub import EpubError
from .llm import LLMError, LLMSettings, make_llm
from .model import Book
from .phrases import fetch_list
from .pipeline import ping, prepare, run, title_count
from .render import render_book
```

替换为：

```python
from .cost import estimate, estimate_long, long_counts
from .ecdict import Dictionary, fetch, fetch_cefrj
from .epub import EpubError
from .jev import JevSettings, jev_ping, make_judge
from .llm import LLMError, LLMSettings, make_llm, total_usage
from .model import Book
from .phrases import fetch_list
from .pipeline import ping, prepare, run, run_long, title_count
from .render import render_book
```

**src/readbuddy/cli.py 修改 2/10**：把

```python
def cmd_translate(a, data: Path) -> int:
```

替换为：

```python
def print_long_estimate(e: dict) -> None:
    if e['cost_usd'] is None:
        cost = '（这个模型没有价目，无法估算费用）'
    else:
        cost = f'约 ${e["cost_low"]:.2f}~${e["cost_high"]:.2f}'
    how = f'Jev 判定（约 {e["jev_tokens"]:,} tokens）+ {e["model"]} 讲解' if e['jev'] else f'{e["model"]} 判定和讲解'
    print(f'长难句：候选 {e["cands"]} 句；{how}，{cost}', file=sys.stderr)


def long_total(book: Book | None) -> int:
    """book.json 里已标出的长难句句数。"""
    return 0 if book is None else sum(len(p.analyses) for ch in book.chapters for p in ch.paras)


def cmd_translate(a, data: Path) -> int:
```

**src/readbuddy/cli.py 修改 3/10**：把

```python
    settings = LLMSettings.from_env()
    print_estimate(estimate(book.model_copy(update={'chapters': chosen}), settings, names=len(prep.cands),
                            titles=title_count(book)))
    if a.dry_run:
```

替换为：

```python
    settings = LLMSettings.from_env()
    jev = JevSettings.from_env()
    sub = book.model_copy(update={'chapters': chosen})
    print_estimate(estimate(sub, settings, names=len(prep.cands), titles=title_count(book)))
    if not a.no_long:
        print_long_estimate(estimate_long(long_counts(sub), settings, jev.enabled))
    if a.dry_run:
```

**src/readbuddy/cli.py 修改 4/10**：把

```python
    llm = make_llm(settings, data / 'llm-cache')
    slug = book_slug(a.epub, book.title)
```

替换为：

```python
    llm = make_llm(settings, data / 'llm-cache')
    judge = make_judge(jev, data / 'llm-cache') if not a.no_long else None
    slug = book_slug(a.epub, book.title)
```

**src/readbuddy/cli.py 修改 5/10**：把

```python
    res = run(prep, out, out / 'book.json', chosen_ids, llm, dic, slug=slug, workers=settings.max_workers,
              merge=False, log=lambda s: print(s, file=sys.stderr))
    report = res.report
    u = llm.usage
    summary = {'seconds': res.seconds, 'usage': u.to_dict(), 'pending': report.pending,
               'suspect': report.suspect, 'blocked': report.blocked}
    (out / 'report.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
```

替换为：

```python
    res = run(prep, out, out / 'book.json', chosen_ids, llm, dic, slug=slug, workers=settings.max_workers,
              merge=False, log=lambda s: print(s, file=sys.stderr), long=not a.no_long, judge=judge)
    report = res.report
    u = total_usage(llm.usage, judge.usage if judge is not None else None)
    summary = {'seconds': res.seconds, 'usage': u.to_dict(), 'pending': report.pending,
               'suspect': report.suspect, 'blocked': report.blocked, 'long': long_total(res.book)}
    (out / 'report.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
```

**src/readbuddy/cli.py 修改 6/10**：把

```python
          f'输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；约 ${u.cost:.2f}', file=sys.stderr)
    if report.pending:
```

替换为：

```python
          f'输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；约 ${u.cost:.2f}', file=sys.stderr)
    if not a.no_long:
        print(f'长难句：标出 {summary["long"]} 句', file=sys.stderr)
    if report.pending:
```

**src/readbuddy/cli.py 修改 7/10**：把

```python
        print(f'译文长度可疑 {len(report.suspect)} 段：{", ".join(report.suspect[:20])}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
```

替换为：

```python
        print(f'译文长度可疑 {len(report.suspect)} 段：{", ".join(report.suspect[:20])}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_long(a, data: Path) -> int:
    dic = Dictionary(data / 'ecdict.db')
    try:
        return _long(a, data, dic)
    finally:
        dic.close()


def _long(a, data: Path, dic: Dictionary) -> int:
    """补做长难句：读 -o 目录（默认 out/<书名>）里的 book.json，只处理已翻译、还没做过长难句的章节。"""
    prep = prepare(a.epub, data, dic)
    book = prep.book
    out = Path(a.out) if a.out else Path('out') / book_slug(a.epub, book.title)
    path = out / 'book.json'
    if not path.exists():
        raise EpubError(f'没有 {path}：先用 translate 翻译，再补做长难句')
    try:
        stored = Book.load(path)
    except (ValueError, OSError) as e:
        raise EpubError(f'{path} 无法读取：{" ".join(str(e).split())[:200]}') from None
    ids = None
    if a.chapters:
        ids = {book.chapters[i].id for i in parse_chapters(a.chapters, len(book.chapters))}
    done = {ch.id for ch in stored.chapters if ch.long}
    have = {ch.id for ch in stored.chapters}
    todo = [ch for ch in book.chapters if ch.id in have and ch.id not in done and (ids is None or ch.id in ids)]
    if not todo:
        print('没有要补做的章节：选中的章节都做过长难句，或者还没翻译', file=sys.stderr)
        return 0
    settings, jev = LLMSettings.from_env(), JevSettings.from_env()
    print(f'《{book.title}》补做长难句：{len(todo)} 章', file=sys.stderr)
    print_long_estimate(estimate_long(long_counts(book.model_copy(update={'chapters': todo})), settings, jev.enabled))
    if a.dry_run:
        return 0
    if not a.yes:
        try:
            answer = input('开始补做？[y/N] ')
        except EOFError:
            print('非交互环境，请加 --yes 直接开始', file=sys.stderr)
            return 1
        if answer.strip().lower() not in ('y', 'yes'):
            print('已取消', file=sys.stderr)
            return 0
    llm = make_llm(settings, data / 'llm-cache')
    judge = make_judge(jev, data / 'llm-cache')
    res = run_long(prep, out, path, [ch.id for ch in todo], llm, dic, slug=stored.slug or out.name,
                   workers=settings.max_workers, judge=judge, log=lambda s: print(s, file=sys.stderr))
    u = total_usage(llm.usage, judge.usage if judge is not None else None)
    print(f'完成：{len(res.done)} 章，全书共标出长难句 {long_total(res.book or stored)} 句；用时 {res.seconds} 秒；'
          f'调用 {u.calls} 次（缓存命中 {u.cached}）；输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；'
          f'约 ${u.cost:.2f}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
```

**src/readbuddy/cli.py 修改 8/10**：把

```python
    print(msg, file=sys.stderr)
    return 0 if ok else 1
```

替换为：

```python
    print(msg, file=sys.stderr)
    jev = JevSettings.from_env()
    if jev.enabled:
        jok, jmsg = jev_ping(jev)
        print(jmsg, file=sys.stderr)
        ok = ok and jok
    return 0 if ok else 1
```

**src/readbuddy/cli.py 修改 9/10**：把

```python
    t.add_argument('--dry-run', action='store_true', help='只解析和估算费用，不调用大模型')
    r = sub.add_parser('render', help='用已有的 book.json 重新生成网页（不调用大模型）')
```

替换为：

```python
    t.add_argument('--dry-run', action='store_true', help='只解析和估算费用，不调用大模型')
    t.add_argument('--no-long', action='store_true', help='不做长难句解析（默认翻译时顺带做）')
    lg = sub.add_parser('long', help='对已翻译的章节补做长难句解析（不重新翻译）')
    lg.add_argument('epub')
    lg.add_argument('-o', '--out', help='已有的输出目录（默认 out/<书名>，里面要有 book.json）')
    lg.add_argument('--chapters', help='只补做部分章节，如 1-3 或 2,5')
    lg.add_argument('--yes', action='store_true', help='不询问，直接开始')
    lg.add_argument('--dry-run', action='store_true', help='只估算费用，不调用大模型')
    r = sub.add_parser('render', help='用已有的 book.json 重新生成网页（不调用大模型）')
```

**src/readbuddy/cli.py 修改 10/10**：把

```python
            return cmd_serve(a, data)
        return cmd_translate(a, data)
```

替换为：

```python
            return cmd_serve(a, data)
        if a.cmd == 'long':
            return cmd_long(a, data)
        return cmd_translate(a, data)
```

- [ ] **Step 4: 更新 README**

`README.md` 里

```markdown
  - `READBUDDY_LLM_EFFORT_LIGHT` / `_EFFORT_HEAVY`、`READBUDDY_LLM_MAX_WORKERS`（并行章节数，默认 4）
```

后面加一行：

```markdown
  - `READBUDDY_JEV_BASE_URL`、`READBUDDY_JEV_API_KEY`、`READBUDDY_JEV_MODEL`（可选，三项都填才启用）：长难句先由 Jev 逐句判定值不值得解析、定难度，只把值得的句子交给翻译模型讲解，省钱。`BASE_URL` 填完整的接口地址（如 `https://host/v1/systemone`）。不配置时由翻译模型一次完成判定和讲解
```

把

```markdown
./dev python -m readbuddy render out/pride/book.json                  # 只改了样式时重新生成网页，不花钱
```

替换为：

```markdown
./dev python -m readbuddy render out/pride/book.json                  # 只改了样式时重新生成网页，不花钱
./dev python -m readbuddy long books/pride.epub                       # 已经翻好的章节补做长难句解析（不重新翻译）
```

把

```markdown
- 结果在 `out/<书名>/`：打开 `index.html` 开始读；`report.json` 里有用量、待翻译和可疑段落。
```

替换为：

```markdown
- 结果在 `out/<书名>/`：打开 `index.html` 开始读；`report.json` 里有用量、待翻译和可疑段落。
- 翻译时默认顺带做长难句解析（加 `--no-long` 关掉）：程序先免费挑出候选句，再由 AI 判定、讲解，宁缺毋滥，没有难句的章一句都不标。费用在预估里单独一行。阅读页里点句末的「析」展开解析，章末有「本章长难句」。
- 以前翻好的书用 `long` 补做：只处理已翻译、还没做过长难句的章节（`-o` 指向原来的输出目录，`--chapters` 可以只做几章），结果合并进 book.json 并重新生成网页。
```

- [ ] **Step 5: 跑测试，确认通过**

Run: `./dev pytest -q tests/test_cli_long.py tests/test_cli.py 2>&1 | tail -1`
Expected: `41 passed`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `478 passed`

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/cli.py README.md tests/test_cli_long.py
git commit -m "feat: 命令行长难句（translate 默认顺带做、--no-long、long 补做、ping 测 Jev）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: 网页：kind=long 任务、勾选项、补做按钮、章节表「长难句 N」、设置页的 Jev

**Files:**
- Modify: `src/readbuddy/web/jobs.py`、`src/readbuddy/web/app.py`、`src/readbuddy/web/pages.py`
- Modify: `src/readbuddy/web/assets/web.js`、`src/readbuddy/web/assets/web.css`
- Modify: `README.md`（网页界面一节加一条）
- Test: `tests/test_web_long.py`（新）；已有的 `tests/test_web_*.py` 不改，必须全过

**Interfaces:**
- Consumes: `pipeline.preview(prep, settings, jev)`、`run(..., long, judge)`、`run_long`（Task 9）；`jev.JevSettings`、`make_judge`、`jev_ping`（Task 5）；`llm.total_usage`。
- Produces（jobs）：`Job.long: bool = False`；`JobQueue(store, data_dir, *, llm_factory, settings_factory, jev_factory=JevSettings.from_env, start=True)`；`submit_translate(bid, chapters, long=True) -> bool`（meta 记 `with_long`）；`submit_long(bid, chapters) -> bool`（meta `status='queued'、kind='long'、chapters`）；`pause` 对 `kind in ('translate', 'long')` 的当前任务都设停止标志；`resume` 按 `kind` 重新入队（`translate` 带上 `with_long`，缺省 True）；模块函数 `done_map(book) -> dict[str, int]`、`long_map(book) -> dict[str, int]`（做过长难句的章 → 标出的句数）；任务结束、出错（`_record_done`）时 meta 写 `long`；累计用量含 Jev。
- Produces（app）：`create_app(data_dir, *, start_worker=True, llm_factory=make_llm, settings_factory=LLMSettings.from_env, jev_factory=JevSettings.from_env, jev_transport=None)`；`TranslateIn.long: bool = True`；`POST /api/books/{id}/long` → 202 + status（还在分析 409、忙 409、没有可补做的章节 409「没有要补做的章节：已翻译的章节都做过长难句解析」）；`GET /api/books/{id}` 的每章多 `long_done`（int 或 None）；`GET /api/settings` 多 `jev: {enabled, model, host}`；`POST /api/settings/test` 配置了 Jev 时一起测。
- Produces（pages）：`chapter_state(c)` 做过长难句时追加 `<span class="st ls">长难句 N</span>`；`long_fix(d, pv, spread) -> str`；`book_page(d)` 读 `d.get('long_todo')`；设置页「长难句判定」一行。
- Produces（web.js）：开始翻译发 `{chapters, long}`；`#longBtn` 发 `POST …/long`；进度 `stage === 'long'` 显示「解析长难句 · 已完成 n / N 章」、单位「章」；`progress.notice` 显示在 `#pMsg`。

- [ ] **Step 1: 写失败的测试**

新建 `tests/test_web_long.py`：

```python
"""网页的长难句：翻译时勾选「同时解析长难句」、补做长难句（kind=long，可暂停和继续）、章节表状态、设置页的 Jev。"""
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import LONG_BODY, FakeLLM, make_epub, web_responder

from readbuddy.jev import JevSettings
from readbuddy.llm import LLMError, LLMSettings
from readbuddy.longsent import LongOut
from readbuddy.model import Book
from readbuddy.web.app import create_app

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}
TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]
JEV = JevSettings('https://jev.example.com/v1/systemone', 'SECRET-JEV-KEY', 'jev-latest')


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith(('ANTHROPIC_', 'READBUDDY_')):
            monkeypatch.delenv(k)


def client(tmp_path, dic_path, jev=JevSettings(), transport=None):
    data = tmp_path / 'data'
    data.mkdir(exist_ok=True)
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    state = {'responder': web_responder}
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(state['responder']),
                     settings_factory=lambda: SETTINGS, jev_factory=lambda: jev, jev_transport=transport)
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    c.state, c.jobs, c.data = state, app.state.jobs, data
    epub = make_epub(tmp_path / 'Long.epub', {'text.xhtml': LONG_BODY}, TOC, title='Long Book')
    r = c.post('/api/books', files={'file': ('Long.epub', epub.read_bytes(), 'application/epub+zip')})
    c.bid = r.json()['id']
    c.jobs.run_pending()
    return c


@pytest.fixture
def web(tmp_path, dic_path):
    return client(tmp_path, dic_path)


def meta(web):
    return web.get(f'/api/books/{web.bid}').json()['meta']


def test_preview_and_detail_page_show_long(web):
    d = web.get(f'/api/books/{web.bid}').json()
    assert [(c['long'], c['long_done']) for c in d['chapters']] == [(1, None), (0, None), (1, None)]
    html = web.get(f'/book/{web.bid}').text
    assert '<input type="checkbox" checked id="withLong">同时解析长难句' in html and 'id="longSum"' in html
    assert html.index('id="withLong"') < html.index('id="start"')               # 勾选项在「开始翻译」上方
    assert 'data-lc="1" data-lcost="0.' in html and 'id="longBtn"' not in html     # 还没翻译：没有补做按钮


def test_translate_with_long_by_default(web):
    assert web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c2']}).status_code == 202
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'done' and m['long'] == {'c1': 1, 'c2': 0} and m['with_long'] is True
    html = web.get(f'/book/{web.bid}').text
    assert '<span class="st ok">已译</span><span class="st ls">长难句 1</span>' in html
    assert '<span class="st ls">长难句 0</span>' in html
    assert 'class="ls"' in web.get(f'/book/{web.bid}/read/c1.html').text


def test_translate_without_long_then_supplement(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()
    assert meta(web).get('long', {}) == {}
    html = web.get(f'/book/{web.bid}').text
    assert re.search(r'<button type="button" class="btn" id="longBtn">补做长难句解析（2 章，约 \$[\d.]+～\$[\d.]+）</button>', html)
    assert '候选 2 句' in html and '<span class="st ls">' not in html            # 还没做过：章节表不显示「长难句 N」
    r = web.post(f'/api/books/{web.bid}/long')
    assert r.status_code == 202 and r.json()['status'] == 'queued' and r.json()['kind'] == 'long'
    assert meta(web)['chapters'] == ['c1', 'c3']
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'done' and m['kind'] == 'long' and m['long'] == {'c1': 1, 'c3': 1} and m['chapters'] == []
    assert m['progress']['stage'] == 'render'
    assert web.post(f'/api/books/{web.bid}/long').status_code == 409                # 都做过了
    html = web.get(f'/book/{web.bid}').text
    assert 'id="longBtn" disabled>补做长难句解析</button>' in html and '已翻译的章节都做过长难句解析' in html
    b = Book.load(web.data / 'books' / web.bid / 'book.json')
    assert [c.id for c in b.chapters] == ['c1', 'c3'] and all(c.long for c in b.chapters)


def test_long_job_validation(web):
    assert web.post(f'/api/books/{web.bid}/long').status_code == 409              # 还没有翻译过的章节
    assert web.post('/api/books/nope/long').status_code == 404
    assert TestClient(web.app, base_url='http://127.0.0.1:8781').post(f'/api/books/{web.bid}/long').status_code == 403


def test_long_job_pause_and_resume(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()

    def pausing(tier, content, schema, use_cache):
        if schema is LongOut:
            assert web.post(f'/api/books/{web.bid}/pause').json()['stopping'] is True
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = pausing
    web.post(f'/api/books/{web.bid}/long')
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'paused' and m['kind'] == 'long' and m['chapters'] == ['c3'] and m['long'] == {'c1': 1}
    web.state['responder'] = web_responder
    assert web.post(f'/api/books/{web.bid}/resume').status_code == 202
    assert web.jobs._queue[0].kind == 'long'
    web.jobs.run_pending()
    assert meta(web)['long'] == {'c1': 1, 'c3': 1} and meta(web)['status'] == 'done'


def test_paused_translate_resumes_with_long_flag(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1'], 'long': False})
    web.post(f'/api/books/{web.bid}/pause')                                       # 还在排队：直接暂停
    assert meta(web)['status'] == 'paused'
    web.post(f'/api/books/{web.bid}/resume')
    job = web.jobs._queue[0]
    assert job.kind == 'translate' and job.long is False


def test_llm_error_in_long_job_records_progress(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()
    seen = []

    def fail_second(tier, content, schema, use_cache):
        if schema is LongOut:
            seen.append(1)
            if len(seen) == 2:
                return LLMError('429 额度用完')
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = fail_second
    web.post(f'/api/books/{web.bid}/long')
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'error' and '429' in m['message'] and m['long'] == {'c1': 1}
    web.state['responder'] = web_responder
    web.post(f'/api/books/{web.bid}/resume')
    web.jobs.run_pending()
    assert meta(web)['long'] == {'c1': 1, 'c3': 1}


def test_settings_show_jev_without_key(tmp_path, dic_path):
    def handler(req):
        return httpx.Response(200, json={'answers': {'worth': {'noul': 0.6}, 'level': {'score': 3.0}},
                                         'usage': {'input_tokens': 420}})
    web = client(tmp_path, dic_path, jev=JEV, transport=httpx.MockTransport(handler))
    s = web.get('/api/settings').json()
    assert s['jev'] == {'enabled': True, 'model': 'jev-latest', 'host': 'jev.example.com'}
    html = web.get('/settings').text
    assert '长难句判定' in html and 'jev-latest' in html and 'jev.example.com' in html
    assert 'SECRET-JEV-KEY' not in html and '/v1/systemone' not in html
    from readbuddy.pipeline import _Pong
    web.state['responder'] = lambda *a: _Pong(ok=True)
    r = web.post('/api/settings/test').json()
    assert r['ok'] and r['message'].startswith('连接正常') and '；Jev 连接正常：jev-latest @ jev.example.com' in r['message']
    assert 'SECRET-JEV-KEY' not in json.dumps(r)
    pv = web.get(f'/api/books/{web.bid}').json()['preview']
    assert pv['jev'] is True


def test_settings_without_jev(web):
    assert web.get('/api/settings').json()['jev'] == {'enabled': False, 'model': '', 'host': ''}
    assert '没有配置 Jev，由翻译模型判定' in web.get('/settings').text
    from readbuddy.pipeline import _Pong
    web.state['responder'] = lambda *a: _Pong(ok=True)
    assert 'Jev' not in web.post('/api/settings/test').json()['message']


def test_web_js_handles_long():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('web', 'assets', 'web.js').read_text('utf-8')
    assert "`${base}/long`" in js and "long: withLong ? withLong.checked : true" in js
    assert "p.stage === 'long'" in js and 'p.notice' in js and "'章' : '批'" in js and 'innerHTML' not in js
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./dev pytest -q tests/test_web_long.py 2>&1 | tail -3`
Expected: 夹具里 `create_app()` 报 `TypeError: … unexpected keyword argument 'jev_factory'`，10 个用例都失败。

- [ ] **Step 3: 改 `web/jobs.py`**

`src/readbuddy/web/jobs.py` 共 18 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/jobs.py 修改 1/18**：把

```python
"""后台任务队列：一个工作线程 + 先进先出队列，同一时间只做一件事（分析一本书、翻译一本书或重建词库）。
```

替换为：

```python
"""后台任务队列：一个工作线程 + 先进先出队列，同一时间只做一件事（分析、翻译、补做长难句或重建词库）。
```

**src/readbuddy/web/jobs.py 修改 2/18**：把

```python
- error：出错（message 是中文原因）；interrupted：服务重启时任务还没跑完。
kind 是最近一次任务的种类（analyze / translate），「继续」按它重新入队。
```

替换为：

```python
- error：出错（message 是中文原因）；interrupted：服务重启时任务还没跑完。
kind 是最近一次任务的种类（analyze / translate / long），「继续」按它重新入队。
meta.json 的 long 是做过长难句的章节：章 id → 标出的句数；with_long 是最近一次翻译任务要不要顺带做长难句。
```

**src/readbuddy/web/jobs.py 修改 3/18**：把

```python
from ..epub import EpubError
from ..llm import LLMError, LLMSettings, make_llm
from ..phrases import fetch_list
from ..pipeline import prepare, preview, run
from ..model import Book
```

替换为：

```python
from ..epub import EpubError
from ..jev import JevSettings, make_judge
from ..llm import LLMError, LLMSettings, make_llm, total_usage
from ..phrases import fetch_list
from ..pipeline import prepare, preview, run, run_long
from ..model import Book
```

**src/readbuddy/web/jobs.py 修改 4/18**：把

```python
NO_DICT = '还没有词库：请在「设置」里点「重建词库」'
```

替换为：

```python
NO_DICT = '还没有词库：请在「设置」里点「重建词库」'


def done_map(book: Book) -> dict[str, int]:
    """已翻译的章节：章 id → 待补段落数。"""
    return {ch.id: sum(1 for p in ch.paras if p.status == 'pending') for ch in book.chapters}


def long_map(book: Book) -> dict[str, int]:
    """做过长难句的章节：章 id → 标出的句数。"""
    return {ch.id: sum(len(p.analyses) for p in ch.paras) for ch in book.chapters if ch.long}
```

**src/readbuddy/web/jobs.py 修改 5/18**：把

```python
    book_id: str                    # 重建词库时为 DICT_JOB
    kind: str                       # analyze / translate / rebuild-dict
    chapters: list[str] = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)
```

替换为：

```python
    book_id: str                    # 重建词库时为 DICT_JOB
    kind: str                       # analyze / translate / long / rebuild-dict
    chapters: list[str] = field(default_factory=list)
    long: bool = False              # translate：翻完顺带做长难句
    stop: threading.Event = field(default_factory=threading.Event)
```

**src/readbuddy/web/jobs.py 修改 6/18**：把

```python
    def __init__(self, store: Store, data_dir, *, llm_factory: Callable = make_llm,
                 settings_factory: Callable[[], LLMSettings] = LLMSettings.from_env, start: bool = True):
        self.store, self.data = store, Path(data_dir)
        self.llm_factory, self.settings_factory = llm_factory, settings_factory
        self._cv = threading.Condition()
```

替换为：

```python
    def __init__(self, store: Store, data_dir, *, llm_factory: Callable = make_llm,
                 settings_factory: Callable[[], LLMSettings] = LLMSettings.from_env,
                 jev_factory: Callable[[], JevSettings] = JevSettings.from_env, start: bool = True):
        self.store, self.data = store, Path(data_dir)
        self.llm_factory, self.settings_factory, self.jev_factory = llm_factory, settings_factory, jev_factory
        self._cv = threading.Condition()
```

**src/readbuddy/web/jobs.py 修改 7/18**：把

```python
    def submit_translate(self, bid: str, chapters: list[str]) -> bool:
        """翻译入队；返回值同 submit_analyze。"""
        with self._cv:
```

替换为：

```python
    def submit_translate(self, bid: str, chapters: list[str], long: bool = True) -> bool:
        """翻译入队（long：翻完顺带做长难句）；返回值同 submit_analyze。"""
        with self._cv:
```

**src/readbuddy/web/jobs.py 修改 8/18**：把

```python
                return False
            self.store.update(bid, status='queued', kind='translate', chapters=list(chapters), message='', progress={})
            return self._push(Job(bid, 'translate', list(chapters)))
```

替换为：

```python
                return False
            self.store.update(bid, status='queued', kind='translate', chapters=list(chapters), with_long=long,
                              message='', progress={})
            return self._push(Job(bid, 'translate', list(chapters), long=long))

    def submit_long(self, bid: str, chapters: list[str]) -> bool:
        """补做长难句入队（chapters：已翻译、还没做过长难句的章节）；返回值同 submit_analyze。"""
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self.store.update(bid, status='queued', kind='long', chapters=list(chapters), message='', progress={})
            return self._push(Job(bid, 'long', list(chapters)))
```

**src/readbuddy/web/jobs.py 修改 9/18**：把

```python
                    return 'paused'
            if self._current is not None and self._current.book_id == bid and self._current.kind == 'translate':
                self._current.stop.set()
```

替换为：

```python
                    return 'paused'
            if self._current is not None and self._current.book_id == bid and self._current.kind in ('translate', 'long'):
                self._current.stop.set()
```

**src/readbuddy/web/jobs.py 修改 10/18**：把

```python
    def resume(self, bid: str) -> bool:
        """暂停、中断、出错的书重新入队：翻译任务用还没翻完的已选章节，分析任务重新分析。"""
        # 出错后继续会把所有已选章节重跑一遍（翻译有缓存，已翻的很快过）
```

替换为：

```python
    def resume(self, bid: str) -> bool:
        """暂停、中断、出错的书重新入队：翻译、补做长难句用还没做完的已选章节，分析任务重新分析。"""
        # 出错后继续会把所有已选章节重跑一遍（翻译有缓存，已翻的很快过）
```

**src/readbuddy/web/jobs.py 修改 11/18**：把

```python
            if meta.get('kind') == 'translate' and meta.get('chapters'):
                return self.submit_translate(bid, meta['chapters'])
            return self.submit_analyze(bid)
```

替换为：

```python
            if meta.get('kind') == 'translate' and meta.get('chapters'):
                return self.submit_translate(bid, meta['chapters'], meta.get('with_long', True))
            if meta.get('kind') == 'long' and meta.get('chapters'):
                return self.submit_long(bid, meta['chapters'])
            return self.submit_analyze(bid)
```

**src/readbuddy/web/jobs.py 修改 12/18**：把

```python
                self._analyze(job)
            else:
```

替换为：

```python
                self._analyze(job)
            elif job.kind == 'long':
                self._long(job)
            else:
```

**src/readbuddy/web/jobs.py 修改 13/18**：把

```python
    def _record_done(self, bid: str) -> None:
        """出错前已写进 book.json 的章节记进 meta 的 done（网页上显示为已翻）。"""
        try:
            book = Book.load(self.store.path(bid, 'book.json'))
            self.store.update(bid, done={ch.id: sum(1 for p in ch.paras if p.status == 'pending')
                                         for ch in book.chapters})
        except (KeyError, ValueError, OSError):
```

替换为：

```python
    def _record_done(self, bid: str) -> None:
        """出错前已写进 book.json 的章节记进 meta 的 done（网页上显示为已翻）和 long（做过长难句的章节）。"""
        try:
            book = Book.load(self.store.path(bid, 'book.json'))
            self.store.update(bid, done=done_map(book), long=long_map(book))
        except (KeyError, ValueError, OSError):
```

**src/readbuddy/web/jobs.py 修改 14/18**：把

```python
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)
            pv = preview(prep, self.settings_factory())
        finally:
```

替换为：

```python
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)
            pv = preview(prep, self.settings_factory(), self.jev_factory().enabled)
        finally:
```

**src/readbuddy/web/jobs.py 修改 15/18**：把

```python
            llm = self.llm_factory(settings, self.data / 'llm-cache')               # 每个任务一个新的客户端
            self.store.update(bid, status='running')
```

替换为：

```python
            llm = self.llm_factory(settings, self.data / 'llm-cache')               # 每个任务一个新的客户端
            judge = make_judge(self.jev_factory(), self.data / 'llm-cache') if job.long else None
            self.store.update(bid, status='running')
```

**src/readbuddy/web/jobs.py 修改 16/18**：把

```python
                          slug=bid, workers=settings.max_workers, merge=True, web=True, progress=on_progress,
                          stop=job.stop)
            except LLMError:
```

替换为：

```python
                          slug=bid, workers=settings.max_workers, merge=True, web=True, progress=on_progress,
                          stop=job.stop, long=job.long, judge=judge)
            except LLMError:
```

**src/readbuddy/web/jobs.py 修改 17/18**：把

```python
            finally:
                try:
                    self.store.add_usage(bid, llm.usage.to_dict())
                except (KeyError, FileNotFoundError):
                    pass                # 书在任务进行中被删了；别盖住原来的错误
        finally:
```

替换为：

```python
            finally:
                self._add_usage(bid, llm, judge)
        finally:
```

**src/readbuddy/web/jobs.py 修改 18/18**：把

```python
        meta = self.store.read_meta(bid)
        done = meta.get('done', {})                 # 什么都没写（第一批还没翻完就暂停了）：保持原样
        if res.book is not None:
            done = {ch.id: sum(1 for p in ch.paras if p.status == 'pending') for ch in res.book.chapters}
        left = [c for c in job.chapters if c not in res.done]
        last = dict(meta.get('progress') or {})
        last['usage'] = llm.usage.to_dict()
        if res.stopped and left:
            self.store.update(bid, status='paused', chapters=left, done=done, progress=last, message='')
        else:
            pending = sum(done.get(c, 0) for c in job.chapters)
            self.store.update(bid, status='done', chapters=[], done=done, progress=last,
                              message=f'有 {pending} 段没翻成功，重新勾选这些章节再翻一次会补上' if pending else '')
```

替换为：

```python
        meta = self.store.read_meta(bid)
        done, long = meta.get('done', {}), meta.get('long', {})     # 什么都没写（第一批还没翻完就暂停了）：保持原样
        if res.book is not None:
            done, long = done_map(res.book), long_map(res.book)
        left = [c for c in job.chapters if c not in res.done]
        last = dict(meta.get('progress') or {})
        last['usage'] = total_usage(llm.usage, judge.usage if judge is not None else None).to_dict()
        if res.stopped and left:
            self.store.update(bid, status='paused', chapters=left, done=done, long=long, progress=last, message='')
        else:
            pending = sum(done.get(c, 0) for c in job.chapters)
            self.store.update(bid, status='done', chapters=[], done=done, long=long, progress=last,
                              message=f'有 {pending} 段没翻成功，重新勾选这些章节再翻一次会补上' if pending else '')

    def _add_usage(self, bid: str, llm, judge) -> None:
        try:
            self.store.add_usage(bid, total_usage(llm.usage, judge.usage if judge is not None else None).to_dict())
        except (KeyError, FileNotFoundError):
            pass                        # 书在任务进行中被删了；别盖住原来的错误

    def _long(self, job: Job) -> None:
        bid = job.book_id
        self.store.update(bid, status='preparing', kind='long', message='', progress={'stage': 'prepare'})
        settings = self.settings_factory()
        dic = self._open_dict()
        try:
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)
            if job.stop.is_set():
                self.store.update(bid, status='paused', chapters=job.chapters, progress={})
                return
            llm = self.llm_factory(settings, self.data / 'llm-cache')
            judge = make_judge(self.jev_factory(), self.data / 'llm-cache')
            self.store.update(bid, status='running')

            def on_progress(event: dict) -> None:
                self.store.update(bid, progress=event)

            try:
                res = run_long(prep, self.store.site_dir(bid), self.store.path(bid, 'book.json'), job.chapters, llm,
                               dic, slug=bid, workers=settings.max_workers, web=True, judge=judge,
                               progress=on_progress, stop=job.stop)
            except LLMError:
                self._record_done(bid)
                raise
            finally:
                self._add_usage(bid, llm, judge)
        finally:
            dic.close()
        meta = self.store.read_meta(bid)
        long = long_map(res.book) if res.book is not None else meta.get('long', {})
        left = [c for c in job.chapters if c not in res.done]
        last = dict(meta.get('progress') or {})
        last['usage'] = total_usage(llm.usage, judge.usage if judge is not None else None).to_dict()
        if res.stopped and left:
            self.store.update(bid, status='paused', chapters=left, long=long, progress=last, message='')
        else:
            self.store.update(bid, status='done', chapters=[], long=long, progress=last, message='')
```

- [ ] **Step 4: 改 `web/app.py`**

`src/readbuddy/web/app.py` 共 10 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/app.py 修改 1/10**：把

```python
from ..extract import extract
from ..llm import LLMError, LLMSettings, make_llm
```

替换为：

```python
from ..extract import extract
from ..jev import JevSettings, jev_ping
from ..llm import LLMError, LLMSettings, make_llm
```

**src/readbuddy/web/app.py 修改 2/10**：把

```python
    chapters: list[str]
```

替换为：

```python
    chapters: list[str]
    long: bool = True               # 翻完顺带做长难句（详情页的「同时解析长难句」）
```

**src/readbuddy/web/app.py 修改 3/10**：把

```python
def create_app(data_dir, *, start_worker: bool = True, llm_factory=make_llm,
               settings_factory=LLMSettings.from_env) -> FastAPI:
    """start_worker=False：不起后台线程（测试里用 app.state.jobs.run_pending() 同步执行任务）。"""
    data = Path(data_dir)
```

替换为：

```python
def create_app(data_dir, *, start_worker: bool = True, llm_factory=make_llm,
               settings_factory=LLMSettings.from_env, jev_factory=JevSettings.from_env, jev_transport=None) -> FastAPI:
    """start_worker=False：不起后台线程（测试里用 app.state.jobs.run_pending() 同步执行任务）。
    jev_transport：测试连接时 Jev 用的 httpx 传输层（测试里换成假的）。"""
    data = Path(data_dir)
```

**src/readbuddy/web/app.py 修改 4/10**：把

```python
    store.mark_interrupted()                     # 上次没跑完的任务改成 interrupted，等用户点「继续」
    jobs = JobQueue(store, data, llm_factory=llm_factory, settings_factory=settings_factory, start=False)
```

替换为：

```python
    store.mark_interrupted()                     # 上次没跑完的任务改成 interrupted，等用户点「继续」
    jobs = JobQueue(store, data, llm_factory=llm_factory, settings_factory=settings_factory, jev_factory=jev_factory,
                    start=False)
```

**src/readbuddy/web/app.py 修改 5/10**：把

```python
    def chapter_rows(meta: dict, pv: dict | None) -> list[dict]:
        done = meta.get('done', {})
        return [{**c, 'state': 'done' if c['id'] in done else 'new', 'pending': done.get(c['id'], 0)}
                for c in (pv or {}).get('chapters', [])]
```

替换为：

```python
    def chapter_rows(meta: dict, pv: dict | None) -> list[dict]:
        """preview 的章节加 state（done/new）、pending（待补段落数）、long_done（标出的长难句句数，没做过为 None）。"""
        done, long = meta.get('done', {}), meta.get('long', {})
        return [{**c, 'state': 'done' if c['id'] in done else 'new', 'pending': done.get(c['id'], 0),
                 'long_done': long.get(c['id'])}
                for c in (pv or {}).get('chapters', [])]

    def long_todo(meta: dict, pv: dict | None) -> list[str]:
        """可以补做长难句的章节（按书中顺序）：已翻译、还没做过长难句。"""
        done, long = meta.get('done', {}), meta.get('long', {})
        return [c['id'] for c in (pv or {}).get('chapters', []) if c['id'] in done and c['id'] not in long]
```

**src/readbuddy/web/app.py 修改 6/10**：把

```python
            raise HTTPException(400, '请至少选一章（章节编号要在本书的章节清单里）')
        if not jobs.submit_translate(bid, chosen):
            raise HTTPException(409, '这本书已经在排队或翻译中')
```

替换为：

```python
            raise HTTPException(400, '请至少选一章（章节编号要在本书的章节清单里）')
        if not jobs.submit_translate(bid, chosen, body.long):
            raise HTTPException(409, '这本书已经在排队或翻译中')
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/long', status_code=202)
    def long_job(bid: str):
        meta = meta_or_404(bid)
        pv = or_404(store.read_preview, bid)
        if pv is None or meta['status'] == 'preparing':
            raise HTTPException(409, '这本书还在分析，请稍等')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书已经在翻译或排队了')
        todo = long_todo(meta, pv)
        if not todo:
            raise HTTPException(409, '没有要补做的章节：已翻译的章节都做过长难句解析')
        if not jobs.submit_long(bid, todo):
            raise HTTPException(409, '这本书已经在排队或翻译中')
```

**src/readbuddy/web/app.py 修改 7/10**：把

```python
            return pages.book_page({'meta': meta, 'preview': pv, 'chapters': chapter_rows(meta, pv),
                                    'status': status_of(bid, meta)})
        except (HTTPException, KeyError):
```

替换为：

```python
            return pages.book_page({'meta': meta, 'preview': pv, 'chapters': chapter_rows(meta, pv),
                                    'status': status_of(bid, meta), 'long_todo': long_todo(meta, pv)})
        except (HTTPException, KeyError):
```

**src/readbuddy/web/app.py 修改 8/10**：把

```python
               'rebuild': dict(jobs.dict_status)}
        try:
```

替换为：

```python
               'rebuild': dict(jobs.dict_status)}
        j = jev_factory()
        out['jev'] = {'enabled': j.enabled, 'model': j.model, 'host': j.host}    # 只露模型名和主机名
        try:
```

**src/readbuddy/web/app.py 修改 9/10**：把

```python
    def test_connection():
        try:
```

替换为：

```python
    def test_connection():
        j = jev_factory()
        jev = jev_ping(j, jev_transport) if j.enabled else None       # 配置了 Jev 时一起测
        try:
```

**src/readbuddy/web/app.py 修改 10/10**：把

```python
        except LLMError as e:
            return {'ok': False, 'message': str(e)}
        try:
            ok, message = ping(s, llm_factory, host_only=True)
        except LLMError as e:
            ok, message = False, str(e)
        host = urlparse(s.effective_base_url).hostname or ''
        return {'ok': ok, 'message': message.replace(s.effective_base_url, host)}   # 地址只露主机名（同设置页）
```

替换为：

```python
        except LLMError as e:
            ok, message = False, str(e)
        else:
            try:
                ok, message = ping(s, llm_factory, host_only=True)
            except LLMError as e:
                ok, message = False, str(e)
            host = urlparse(s.effective_base_url).hostname or ''
            message = message.replace(s.effective_base_url, host)       # 地址只露主机名（同设置页）
        if jev is not None:
            ok, message = ok and jev[0], f'{message}；{jev[1]}'
        return {'ok': ok, 'message': message}
```

- [ ] **Step 5: 改 `web/pages.py`**

`src/readbuddy/web/pages.py` 共 4 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/pages.py 修改 1/4**：把

```python
        return '<span class="st new">未译</span>'
    if c['pending']:
        return f'<span class="st warn">已译 · 有 {c["pending"]} 段待补</span>'
    return '<span class="st ok">已译</span>'
```

替换为：

```python
        return '<span class="st new">未译</span>'
    ls = '' if c.get('long_done') is None else f'<span class="st ls">长难句 {c["long_done"]}</span>'
    if c['pending']:
        return f'<span class="st warn">已译 · 有 {c["pending"]} 段待补</span>{ls}'
    return f'<span class="st ok">已译</span>{ls}'


def long_fix(d: dict, pv: dict, spread: float) -> str:
    """「补做长难句解析」：有已翻译的章节才出现；都做过了就灰掉。费用按要补做的章节的 long_cost 相加。"""
    if not d['meta'].get('done'):
        return ''
    todo = set(d.get('long_todo') or [])
    if not todo:
        return ('<div class="longfix"><button type="button" class="btn" id="longBtn" disabled>补做长难句解析</button>'
                '<p class="hint">已翻译的章节都做过长难句解析。</p></div>')
    costs = [c.get('long_cost') for c in pv['chapters'] if c['id'] in todo]
    cands = sum(c.get('long') or 0 for c in pv['chapters'] if c['id'] in todo)
    rng = cost_range(sum(costs), spread) if costs and all(x is not None for x in costs) else ''
    label = f'补做长难句解析（{len(todo)} 章，约 {rng}）' if rng else f'补做长难句解析（{len(todo)} 章）'
    return (f'<div class="longfix"><button type="button" class="btn" id="longBtn">{label}</button>'
            f'<p class="hint">只处理已翻译、还没做过长难句的章节（候选 {cands} 句），不会重新翻译。</p></div>')
```

**src/readbuddy/web/pages.py 修改 2/4**：把

```python
        cost = '' if c['cost'] is None else f'{c["cost"]:.6f}'
        cls = ' class="is-done"' if c['state'] != 'new' else (' class="is-empty"' if empty else '')
        rows.append(f'<tr data-id="{esc(c["id"])}" data-cost="{cost}"{cls}>'
                    f'<td class="sel"><label class="hit"><input type="checkbox" id="ck-{esc(c["id"])}"{checked}></label></td>'
                    f'<td class="num">{c["n"]}</td>'
```

替换为：

```python
        cost = '' if c['cost'] is None else f'{c["cost"]:.6f}'
        lcost = '' if c.get('long_cost') is None else f'{c["long_cost"]:.6f}'
        cls = ' class="is-done"' if c['state'] != 'new' else (' class="is-empty"' if empty else '')
        rows.append(f'<tr data-id="{esc(c["id"])}" data-cost="{cost}"{cls}>'
                    f'<td class="sel"><label class="hit"><input type="checkbox" id="ck-{esc(c["id"])}" data-lc="{c.get("long") or 0}" '
                    f'data-lcost="{lcost}"{checked}></label></td>'
                    f'<td class="num">{c["n"]}</td>'
```

**src/readbuddy/web/pages.py 修改 3/4**：把

```python
             f'<tbody id="rows">{"".join(rows)}</tbody></table></div>'
             '<div class="sum"><p id="selSum" aria-live="polite"></p>'
             '<button type="button" class="btn primary" id="start">开始翻译</button></div>'
             + ('<p class="hint">第一次翻译会先统一全书的专名译名、翻译章节标题（已算进上面的费用）。</p>' if first else '')
```

替换为：

```python
             f'<tbody id="rows">{"".join(rows)}</tbody></table></div>'
             '<div class="sum"><p class="opt"><label><input type="checkbox" checked id="withLong">同时解析长难句</label>'
             '<span class="hint" id="longSum" aria-live="polite"></span></p><p id="selSum" aria-live="polite"></p>'
             '<button type="button" class="btn primary" id="start">开始翻译</button></div>'
             + long_fix(d, pv, spread)
             + ('<p class="hint">第一次翻译会先统一全书的专名译名、翻译章节标题（已算进上面的费用）。</p>' if first else '')
```

**src/readbuddy/web/pages.py 修改 4/4**：把

```python
    d = s['dict']
    if 'error' in s:
        model = f'<p class="msg err">{esc(s["error"])}</p>'
    else:
        model = ('<dl class="kv">'
                 f'<dt>翻译模型</dt><dd><code translate="no">{esc(s["model_heavy"])}</code></dd>'
                 f'<dt>轻量模型</dt><dd><code translate="no">{esc(s["model_light"])}</code>（专名译名、章节标题）</dd>'
                 f'<dt>接口</dt><dd>{esc(s["provider"])} · <code translate="no">{esc(s["host"])}</code></dd>'
                 f'<dt>凭据</dt><dd>{"已配置" if s["has_credentials"] else "<b>没有配置</b>"}</dd></dl>')
    if not d['ecdict']:
```

替换为：

```python
    d = s['dict']
    j = s.get('jev') or {}
    if j.get('enabled'):
        jev = (f'<dt>长难句判定</dt><dd>Jev · <code translate="no">{esc(j["model"])}</code> @ '
               f'<code translate="no">{esc(j["host"])}</code></dd>')
    else:
        jev = '<dt>长难句判定</dt><dd>没有配置 Jev，由翻译模型判定</dd>'
    if 'error' in s:
        model = f'<p class="msg err">{esc(s["error"])}</p><dl class="kv">{jev}</dl>'
    else:
        model = ('<dl class="kv">'
                 f'<dt>翻译模型</dt><dd><code translate="no">{esc(s["model_heavy"])}</code>（正文翻译、长难句讲解）</dd>'
                 f'<dt>轻量模型</dt><dd><code translate="no">{esc(s["model_light"])}</code>（专名译名、章节标题）</dd>'
                 f'<dt>接口</dt><dd>{esc(s["provider"])} · <code translate="no">{esc(s["host"])}</code></dd>'
                 f'<dt>凭据</dt><dd>{"已配置" if s["has_credentials"] else "<b>没有配置</b>"}</dd>{jev}</dl>')
    if not d['ecdict']:
```

- [ ] **Step 6: 改 `web/assets/web.js` 和 `web.css`**

`src/readbuddy/web/assets/web.js` 共 8 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/assets/web.js 修改 1/8**：把

```javascript
// 书搭子网页界面：上传、章节勾选和费用汇总、开始翻译、进度轮询、暂停和继续、删除、设置页。
// 初始数据：window.RB_WEB（页面由 Python 生成，见 web/pages.py）。页面文字一律用 textContent 写入，不拼 HTML。
```

替换为：

```javascript
// 书搭子网页界面：上传、章节勾选和费用汇总、开始翻译、补做长难句、进度轮询、暂停和继续、删除、设置页。
// 初始数据：window.RB_WEB（页面由 Python 生成，见 web/pages.py）。页面文字一律用 textContent 写入，不拼 HTML。
```

**src/readbuddy/web/assets/web.js 修改 2/8**：把

```javascript
    const start = $('#start');
    function chosen() { return rows.filter(r => r.querySelector('input').checked); }
    function updateSum() {
```

替换为：

```javascript
    const start = $('#start');
    const withLong = $('#withLong');
    function chosen() { return rows.filter(r => r.querySelector('input').checked); }
    // 长难句单独一行：所选章节的候选句数和预估费用（勾了「同时解析长难句」才算进总数）
    function longPart(sel) {
      const longSum = $('#longSum');
      if (!withLong || !withLong.checked || !sel.length) { if (longSum) longSum.textContent = ''; return {cost: 0, priced: true}; }
      const n = sel.reduce((a, r) => a + (+r.querySelector('input').dataset.lc || 0), 0);
      const costs = sel.map(r => r.querySelector('input').dataset.lcost);
      const priced = costs.every(c => c !== '' && c !== undefined);
      const cost = costs.reduce((a, c) => a + (c ? +c : 0), 0);
      if (longSum) longSum.textContent = priced ? `长难句候选 ${n} 句，预估约 ${range(cost)}` : `长难句候选 ${n} 句`;
      return {cost, priced};
    }
    function updateSum() {
```

**src/readbuddy/web/assets/web.js 修改 3/8**：把

```javascript
      const costs = sel.map(r => r.dataset.cost);
      const priced = costs.every(c => c !== '');
      const sum = costs.reduce((a, c) => a + (c === '' ? 0 : +c), 0) + (sel.length ? (+W.light || 0) : 0);
      const sumEl = $('#selSum');
```

替换为：

```javascript
      const costs = sel.map(r => r.dataset.cost);
      const lp = longPart(sel);
      const priced = costs.every(c => c !== '') && lp.priced;
      const sum = costs.reduce((a, c) => a + (c === '' ? 0 : +c), 0) + (sel.length ? (+W.light || 0) : 0) + lp.cost;
      const sumEl = $('#selSum');
```

**src/readbuddy/web/assets/web.js 修改 4/8**：把

```javascript
    rows.forEach(r => r.querySelector('input').addEventListener('change', updateSum));
    $('#selAll')?.addEventListener('click', () => { rows.forEach(r => { r.querySelector('input').checked = true; }); updateSum(); });
```

替换为：

```javascript
    rows.forEach(r => r.querySelector('input').addEventListener('change', updateSum));
    withLong?.addEventListener('change', updateSum);
    $('#selAll')?.addEventListener('click', () => { rows.forEach(r => { r.querySelector('input').checked = true; }); updateSum(); });
```

**src/readbuddy/web/assets/web.js 修改 5/8**：把

```javascript
      try {
        render(await api('POST', `${base}/translate`, {chapters: ids}));
        schedule();
        // 按钮在页面底部的汇总条里，进度面板在章节表上方：滚过去让人看到任务已经开始
        const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
        if (panel && !panel.hidden) panel.scrollIntoView({behavior: still ? 'auto' : 'smooth', block: 'start'});
      } catch (e) { toast(e.message); updateSum(); }
    });
```

替换为：

```javascript
      try {
        render(await api('POST', `${base}/translate`, {chapters: ids, long: withLong ? withLong.checked : true}));
        schedule();
        showPanel();
      } catch (e) { toast(e.message); updateSum(); }
    });
    // 补做长难句：只处理已翻译、还没做过长难句的章节（服务端挑）
    const longBtn = $('#longBtn');
    longBtn?.addEventListener('click', async () => {
      longBtn.disabled = true;
      try { render(await api('POST', `${base}/long`)); schedule(); showPanel(); }
      catch (e) { toast(e.message); longBtn.disabled = false; }
    });
    // 按钮在页面下方，进度面板在章节表上方：滚过去让人看到任务已经开始
    function showPanel() {
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (panel && !panel.hidden) panel.scrollIntoView({behavior: still ? 'auto' : 'smooth', block: 'start'});
    }
```

**src/readbuddy/web/assets/web.js 修改 6/8**：把

```javascript
      else if (p.stage === 'render') text = st.status === 'running' ? '生成阅读页…' : label(st.status);
      else if (p.stage === 'translate') {
```

替换为：

```javascript
      else if (p.stage === 'render') text = st.status === 'running' ? '生成阅读页…' : label(st.status);
      else if (p.stage === 'long') {
        text = `解析长难句 · 已完成 ${p.done} / ${p.total} 章`;
        if (!active) text = `${label(st.status)} · 停在${text}`;
      }
      else if (p.stage === 'translate') {
```

**src/readbuddy/web/assets/web.js 修改 7/8**：把

```javascript
      const u = p.usage || {};
      $('#pMeta').textContent = p.total
        ? `${p.done} / ${p.total} 批 · 本次已用 ${fmtInt(u.input_tokens)} + ${fmtInt(u.output_tokens)} tokens · ${money(u.cost)}`
        : '';
      $('#pMsg').textContent = st.status === 'error' || st.status === 'interrupted' ? (st.message || '') : '';
      pauseBtn.hidden = !active || st.stopping;
```

替换为：

```javascript
      const u = p.usage || {};
      const unit = p.stage === 'long' ? '章' : '批';
      $('#pMeta').textContent = p.total
        ? `${p.done} / ${p.total} ${unit} · 本次已用 ${fmtInt(u.input_tokens)} + ${fmtInt(u.output_tokens)} tokens · ${money(u.cost)}`
        : '';
      $('#pMsg').textContent = st.status === 'error' || st.status === 'interrupted' ? (st.message || '')
        : (typeof p.notice === 'string' ? p.notice : '');
      pauseBtn.hidden = !active || st.stopping;
```

**src/readbuddy/web/assets/web.js 修改 8/8**：把

```javascript
      if (start) start.disabled = !chosen().length || active;
    }
```

替换为：

```javascript
      if (start) start.disabled = !chosen().length || active;
      if (longBtn && active) longBtn.disabled = true;
    }
```

`src/readbuddy/web/assets/web.css` 共 2 处修改（逐字替换，旧文本在原文件里都只出现一次）：

**src/readbuddy/web/assets/web.css 修改 1/2**：把

```css
.st.warn { color: var(--warn); }
/* 汇总条贴在视口底部：章节多（几十行）时不用滚到表尾就能看到所选费用、点「开始翻译」 */
```

替换为：

```css
.st.warn { color: var(--warn); }
.st.ls { color: var(--muted); margin-left: .7em; }
/* 汇总条贴在视口底部：章节多（几十行）时不用滚到表尾就能看到所选费用、点「开始翻译」 */
```

**src/readbuddy/web/assets/web.css 修改 2/2**：把

```css
.sum p { margin: 0; font-variant-numeric: tabular-nums; }
.parse { margin-top: 2.2rem; color: var(--zh); font-size: 14px; }
```

替换为：

```css
.sum p { margin: 0; font-variant-numeric: tabular-nums; }
.sum .opt { flex: 1 1 100%; display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem 1rem; }
.opt label { display: inline-flex; align-items: center; gap: .45em; cursor: pointer; }
.opt input { width: 1.05rem; height: 1.05rem; margin: 0; accent-color: var(--accent); cursor: pointer; }
.longfix { display: flex; flex-wrap: wrap; align-items: baseline; gap: .4rem 1rem; margin: .4rem 0 .6rem; }
.longfix .hint { margin: 0; }
.parse { margin-top: 2.2rem; color: var(--zh); font-size: 14px; }
```

- [ ] **Step 7: README 网页界面一节加一条**

`README.md` 里把

```markdown
- 同一时间只翻一本书，其余排队。「暂停」会等当前这一批翻完再停，已翻完的章节马上能读；服务重启时没跑完的任务显示「已中断」，点「继续」接着翻（已翻过的批次走缓存，不重复花钱）。
```

替换为：

```markdown
- 同一时间只翻一本书，其余排队。「暂停」会等当前这一批翻完再停，已翻完的章节马上能读；服务重启时没跑完的任务显示「已中断」，点「继续」接着翻（已翻过的批次走缓存，不重复花钱）。
- 「开始翻译」上方的「同时解析长难句」默认勾上，长难句的候选数和预估费用单独一行。已经翻好的章节可以点「补做长难句解析」（只处理还没做过长难句的章节，同样可以暂停和继续）；章节表里做过的章节显示「长难句 N」。配置了 Jev 时，设置页显示它的主机名和模型名，「测试连接」一起测。
```

- [ ] **Step 8: 跑测试和 JS 语法检查**

Run: `./dev pytest -q tests/test_web_long.py tests/test_web_api.py tests/test_web_jobs.py tests/test_web_pages.py tests/test_web_store.py 2>&1 | tail -1`
Expected: `96 passed`

Run: `node --check src/readbuddy/web/assets/web.js && echo ok`
Expected: `ok`

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `488 passed`

- [ ] **Step 9: 提交**

```bash
git add src/readbuddy/web README.md tests/test_web_long.py
git commit -m "feat: 网页长难句（同时解析勾选项、补做长难句任务、章节表状态、设置页 Jev）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: 实测与校准（主控手动做，不派给子代理）

在 `code-review` 改完之后、合并之前做。这一步真的调用大模型和 Jev、会花钱，由主控按步骤操作、看结果、决定要不要改系数。**花费上限 $2**：

- 《傲慢与偏见》正文第 1、2 章（EPUB 里是 `c2`、`c3`，第 1 项 `c1` 是序言）：翻译约 $0.18~$0.33（单词等级和首字母都改了，候选难词那一行变了，**不会命中旧缓存**）；长难句候选 10 + 12 = 22 句，无 Jev 预估约 $0.08~$0.14，有 Jev 约 $0.06~$0.12。
- 战时日记：补做 58 个已译章节，候选 223 句，有 Jev 预估约 $0.65~$1.21；翻译部分不动（补做不重翻），重算单词等级不花钱。
- **不要对《傲慢与偏见》整本做长难句**（全书候选约 2170 句）。Step 8 之前先算一下已花的钱，超过 $0.8 就停下汇报。

**Files:** 不改代码（Step 10 的校准如果要改，单独提交）；截图和输出放 `out/long-check/`（`out/` 不进仓库）。

- [ ] **Step 1: 前置检查**

```bash
git status --short && ./dev pytest -q 2>&1 | tail -1
docker compose -f compose.dev.yml build 2>&1 | tail -1          # 开发镜像要有 wordfreq（Task 2 建过就很快）
./dev python -m readbuddy fetch-dict 2>&1 | tail -3             # 已下载的 ECDICT、短语表不重下，只新下 CEFR-J（约 230 KB）
ls books/pride.epub books/war-diary.epub data/ecdict.db data/cefrj.csv data/books/you-don-t-know-what-war-is/book.json
./dev python -m readbuddy ping
mkdir -p out/long-check
```
Expected：工作区干净、`488 passed`；`fetch-dict` 最后几行有「CEFR-J 词表：7020 词 → data/cefrj.csv」；文件都在；`ping` 打印两行：「连接正常：…」和「Jev 连接正常：jev-latest @ <主机>，…（示例句综合分 0.6x~0.7x、等级 4 或 5）」，输出里**没有**令牌。Jev 那行失败就停下汇报。

- [ ] **Step 2: 单词定级核对（不花钱，不写文件）**

用战时日记现有的 book.json，在内存里按新规则重算一遍，和存着的旧等级比：

```bash
./dev python - <<'EOF' | tee out/long-check/levels.txt
from readbuddy.ecdict import Dictionary
from readbuddy.enrich import relevel
from readbuddy.model import Book
from readbuddy.pipeline import _graft, prepare
B = 'data/books/you-don-t-know-what-war-is'
dic = Dictionary('data/ecdict.db')
assert dic.cefrj, '没有 data/cefrj.csv：先跑 fetch-dict'
stored = Book.load(f'{B}/book.json')


def words(book):
    return {(p.id, n.start): (n.lemma, n.level) for ch in book.chapters for p in ch.paras for n in p.notes
            if n.kind == 'word' and not n.rare}


before = words(stored)
book = prepare(f'{B}/source.epub', 'data', dic).book
_graft(book, stored)
relevel(book, dic)                       # 只在内存里重算，不写文件
after = words(book)
shown = {w for w, lv in before.values() if lv >= 3}
kept = {before[k][0] for k in before if before[k][1] >= 3 and after.get(k, ('', 9))[1] >= 3}
dropped = shown - kept
new = {after[k][0] for k in after if after[k][1] >= 3 and before.get(k, ('', 9))[1] < 3}
print('六级及以上的单词词头', len(shown), '掉到六级以下', len(dropped),
      '其中 CEFR-J 档在六级以下', sum(dic.cefrj.get(w, 9) < 3 for w in dropped), '新冒出来', len(new))
for w in ('excited', 'cute', 'comes', 'rang', 'getting', 'shelling', 'longing'):
    print(w, sorted({(before[k][1], after.get(k)) for k in before if before[k][0] == w}))
EOF
```
Expected（副本里用同一份数据算过）：
```
六级及以上的单词词头 436 掉到六级以下 106 其中 CEFR-J 档在六级以下 72 新冒出来 0
excited [(3, ('excited', 0))]
cute [(5, ('cute', 0))]
comes [(7, ('come', 0))]
rang [(7, ('ring', 0))]
getting [(7, ('get', 0))]
shelling [(6, ('shelling', 5))]
longing [(3, ('longing', 3))]
```
即：默认「六级及以上」时 excited、cute、comes 不再显示（ADR 的 72 个是 CEFR-J 带来的，其余 34 个来自 wordfreq 和变形还原），没有新冒出来的词。数字差几个可以接受（CEFR-J 词表或 wordfreq 版本不同）；差得多、或「新冒出来」不是 0，停下汇报。

- [ ] **Step 3: 《傲慢与偏见》第 1~2 章，先翻译（不做长难句），复制两份**

```bash
./dev python -m readbuddy translate books/pride.epub --chapters 2-3 --no-long -o out/long-check/pride-nojev --dry-run 2>&1 | grep 预估
./dev python -m readbuddy translate books/pride.epub --chapters 2-3 --no-long -o out/long-check/pride-nojev --yes 2>&1 | tail -2
cp -r out/long-check/pride-nojev out/long-check/pride-jev
./dev env READBUDDY_JEV_BASE_URL= python -m readbuddy long books/pride.epub -o out/long-check/pride-nojev --dry-run
./dev python -m readbuddy long books/pride.epub -o out/long-check/pride-jev --dry-run
./dev python -c "from readbuddy.model import Book; p = Book.load('out/long-check/pride-nojev/book.json').chapters[1].paras[1]; print(p.id, p.en[:30])"
```
Expected：翻译预估约 $0.18~$0.33（超过 $0.4 先停下汇报）；两次 dry-run 都是「补做长难句：2 章」，分别打印「长难句：候选 22 句；claude-… 判定和讲解，约 $0.08~$0.14」和「长难句：候选 22 句；Jev 判定（约 12,760 tokens）+ claude-… 讲解，约 $0.06~$0.12」，记下两个预估区间；最后一行是 `c3-p2 MR. BENNET was among the earli`（首字母修好了）。

- [ ] **Step 4: 无 Jev、有 Jev 各补做一次**

```bash
./dev env READBUDDY_JEV_BASE_URL= python -m readbuddy long books/pride.epub -o out/long-check/pride-nojev --yes 2>&1 | tee out/long-check/pride-nojev.log
./dev python -m readbuddy long books/pride.epub -o out/long-check/pride-jev --yes 2>&1 | tee out/long-check/pride-jev.log
```
Expected：两次都以「完成：2 章，全书共标出长难句 N 句；…；约 $…」结束，花费都在 Step 3 的预估区间附近；有 Jev 的那次日志里**没有**「Jev 不可用」。

- [ ] **Step 5: 对比选中的句子、等级**

```bash
./dev python - <<'EOF' | tee out/long-check/pride-compare.txt
from readbuddy.ecdict import LEVEL_NAMES
from readbuddy.model import Book
for name in ('pride-nojev', 'pride-jev'):
    b = Book.load(f'out/long-check/{name}/book.json')
    print(f'== {name}')
    for ch in b.chapters:
        for p in ch.paras:
            for a in p.analyses:
                s, e = p.sents[a.sent]
                roles = '、'.join(x.role for x in a.layers)
                print(f'  {p.id}-s{a.sent} {LEVEL_NAMES[a.level]} {a.tags} [{roles}] | {p.en[s:e][:80]}')
EOF
```
Expected（规格 §8 的验收）：两份结果里都有 `c2-p3-s0`（第一章第二段 *However little known …*）；**没有**对话短句 *“My dear Mr. Bennet,” said his lady to him one day …*；按校准（第 I、II 章判官分别过 5、6 句），有 Jev 的这份大约每章 3~6 句，等级大多是考研；每句的 `[…]` 里是 2~4 个字的作用（让步、时间、主干……），没有破折号、括号。逐句看一遍是不是真难，把两份的差别（哪些句子只有一边选了、等级差几级）记下来。

- [ ] **Step 6: 边界句清单（给用户看，不改阈值）**

列出综合分在阈值附近（0.40~0.53）的候选句，标明标没标出（Jev 结果都在 `data/llm-cache/` 里，不再花钱）：

```bash
./dev python - <<'EOF' | tee out/long-check/borderline.txt
from pathlib import Path
from readbuddy.ecdict import Dictionary
from readbuddy.jev import JEV_PASS, JevJudge, JevSettings, combined_score
from readbuddy.llm import cache_read
from readbuddy.longsent import chapter_items
from readbuddy.model import Book
from readbuddy.pipeline import prepare
dic = Dictionary('data/ecdict.db')
book = prepare('books/pride.epub', 'data', dic).book
shown = {(p.id, a.sent) for ch in Book.load('out/long-check/pride-jev/book.json').chapters
         for p in ch.paras for a in p.analyses}
judge = JevJudge(JevSettings.from_env(), None)          # 只用它算缓存键，不发请求
rows = []
for ch in book.chapters[1:3]:
    for it in chapter_items(ch):
        v = cache_read(Path('data/llm-cache'), judge._key(it.text))
        if v:
            rows.append((combined_score(v['worth'], v['score']), it.id, (it.p.id, it.c.sent) in shown,
                         v['worth'], v['score'], it.text))
print(f'阈值 {JEV_PASS}；有 Jev 结果的候选 {len(rows)} 句')
for c, sid, ok, w, s, text in sorted(rows, reverse=True):
    if 0.40 <= c < 0.53:
        print(f'{c:.3f} {"标出" if ok else "没标"} {sid} worth {w:.2f} score {s:.2f} | {text[:110]}')
EOF
```
Expected：「有 Jev 结果的候选 22 句」；列出的句子里，≥ 0.46 的是「标出」（主模型讲解时说「否」的除外，记下来），< 0.46 的是「没标」。阈值 0.46 是按《傲慢与偏见》I~IX 章 682 句校准定的，**不按这两章改**；把清单原样放进汇报，由用户看哪些该讲、哪些多余。

- [ ] **Step 7: 翻译时顺带做（默认路径）走一遍，应全部命中缓存**

```bash
./dev env READBUDDY_JEV_BASE_URL= python -m readbuddy translate books/pride.epub --chapters 2-3 -o out/long-check/pride-default --yes 2>&1 | tail -4
```
Expected：预估多一行「长难句：候选 22 句…」；结尾「长难句：标出 N 句」，N 和 `pride-nojev` 一样；花费 $0.00 或接近 $0（翻译和长难句都走缓存）。

- [ ] **Step 8: 阅读页截图（纸色、夜间、窄屏，file:// 打开）**

```bash
agent-browser open "file://$PWD/out/long-check/pride-jev/c2.html"
agent-browser set viewport 1280 1000
agent-browser click ".ls"
agent-browser screenshot out/long-check/1-panel.png
agent-browser click 'button[data-v="night"]'
agent-browser screenshot out/long-check/2-night.png
agent-browser click 'button[data-v="paper"]'
agent-browser set viewport 375 812
agent-browser screenshot --full out/long-check/3-mobile.png
agent-browser set viewport 1280 1000
agent-browser select "#level" "6"
agent-browser eval "document.querySelectorAll('.ls:not(.off)').length + ' visible / ' + document.querySelectorAll('.ls').length"
agent-browser select "#level" "2"
agent-browser eval "document.querySelectorAll('.ls[aria-expanded=\"true\"]').forEach(b => b.click()); document.querySelector('.lsjump').click(); document.querySelector('.ls[aria-expanded=\"true\"]') ? 'opened' : 'closed'"
agent-browser close
```
Expected：`1-panel.png` 和 `mockup/long-sentence.html` 的观感一致（句末砖红色「析」、句子轻微着色、面板横跨两栏、分块着色和图例、主干、逐层意思、难点、怎么读懂）；逐层意思每层第一行英文、第二行是「作用」小标签（和边注「熟词僻义」同样式）加中文，没有破折号和竖线；夜间配色是亮色、看得清；窄屏面板全宽；难度调到「GRE 及以上」时低于 GRE 的按钮被隐藏（visible 数变少，展开着的面板自动收起）；先收起所有面板再点章末「本章长难句」的第一条，对应的面板会展开（`opened`）。用 Read 逐张看截图。

- [ ] **Step 9: 战时日记在网页上补做长难句**

先把 Step 1~7 的实际花费加起来（各次日志最后一行的「约 $」），超过 $0.8 就停下汇报，不做这一步。

常驻服务 `readbuddy-web-1` 还是旧代码，而且和开发容器共用 `./data`。先确认它没有任务在跑，再停下它，用开发容器起新代码的服务：

```bash
curl -s http://127.0.0.1:8781/api/books | python3 -c "import json,sys; print([(b['id'], b['status']) for b in json.load(sys.stdin)])"
docker compose stop web
docker compose -f compose.dev.yml run -d --rm --name rb-long -p 127.0.0.1:8781:8781 dev python -m readbuddy serve --host 0.0.0.0
until curl -sf http://127.0.0.1:8781/api/health; do sleep 1; done
B=you-don-t-know-what-war-is
curl -s http://127.0.0.1:8781/api/books/$B | python3 -c "import json,sys; m=json.load(sys.stdin)['meta']; print(m['status'], len(m['done']), m.get('long'), m['usage'])" | tee out/long-check/war-before.txt
cp data/books/$B/book.json out/long-check/war-book-before.json
```
Expected：第一条命令里没有 `queued`/`preparing`/`running` 的书（有就等它做完或先汇报）；`war-before.txt` 是 `done 58 None {…}`。

这本书的 preview.json 是旧版生成的，没有每章的 `long`、`long_cost`（补做按钮会只显示章数、不显示费用）。用下面的脚本重新生成一次（不调用大模型、不花钱，约 20 秒；服务每次请求都现读 preview.json）：

```bash
./dev python - <<'EOF'
from readbuddy.ecdict import Dictionary
from readbuddy.jev import JevSettings
from readbuddy.llm import LLMSettings
from readbuddy.pipeline import prepare, preview
from readbuddy.web.store import Store
store, bid = Store('data'), 'you-don-t-know-what-war-is'
dic = Dictionary('data/ecdict.db')
pv = preview(prepare(store.path(bid, 'source.epub'), 'data', dic), LLMSettings.from_env(), JevSettings.from_env().enabled)
dic.close()
store.write_preview(bid, pv)
print(sum(c['long'] for c in pv['chapters']), 'candidates', round(sum(c['long_cost'] or 0 for c in pv['chapters']), 3), 'est', pv['jev'])
EOF
```
Expected：`223 candidates`（± 几句）、预估约 $0.9 量级、`True`（有 Jev）。

然后在浏览器里操作：

```bash
agent-browser open http://127.0.0.1:8781/book/you-don-t-know-what-war-is
agent-browser get text "#longBtn"
agent-browser screenshot --full out/long-check/4-detail.png
agent-browser click "#longBtn"
until curl -s http://127.0.0.1:8781/api/books/$B/status | grep -q '"stage":"long"'; do sleep 2; done
agent-browser screenshot out/long-check/5-progress.png
until curl -s http://127.0.0.1:8781/api/books/$B/status | grep -q '"status":"done"'; do sleep 5; done
agent-browser reload
agent-browser screenshot --full out/long-check/6-done.png
curl -s http://127.0.0.1:8781/api/books/$B | python3 -c "import json,sys; m=json.load(sys.stdin)['meta']; l=m.get('long',{}); print(len(l), 'chapters', sum(l.values()), 'sentences', m['usage'])" | tee out/long-check/war-after.txt
```
Expected：按钮文字「补做长难句解析（58 章，约 $…～$…）」；进度面板「解析长难句 · 已完成 n / 58 章」、`n / 58 章 · 本次已用 … tokens · $…`，没有「Jev 不可用」（有的话记下来）；完成后章节表里已译章节都显示「长难句 N」，按钮变灰「已翻译的章节都做过长难句解析」。`war-after.txt` 和 `war-before.txt` 的 `usage.cost` 之差就是这次的实际花费。

补做时重新生成了阅读页，单词等级也跟着重算了，核对一下（和 Step 2 的预期一致），再挑一个标出长难句的章节看阅读页，然后收尾：

```bash
./dev python - <<'EOF'
from readbuddy.model import Book
old = Book.load('out/long-check/war-book-before.json')
new = Book.load('data/books/you-don-t-know-what-war-is/book.json')


def shown(b):
    return {n.lemma for ch in b.chapters for p in ch.paras for n in p.notes if n.kind == 'word' and not n.rare and n.level >= 3}


print('六级及以上的单词词头', len(shown(old)), '→', len(shown(new)))
print('还显示的', sorted(shown(new) & {'excited', 'cute', 'comes', 'come', 'rang', 'ring', 'getting', 'get'}))
print('译文没变', all(p.zh == q.zh for a, b in zip(old.chapters, new.chapters) for p, q in zip(a.paras, b.paras)))
for ch in new.chapters:
    for p in ch.paras:
        for a in p.analyses:
            s, e = p.sents[a.sent]
            print(ch.id, a.level, a.tags, '|', p.en[s:e][:90])
EOF
agent-browser open http://127.0.0.1:8781/book/you-don-t-know-what-war-is/read/<上面第一个章节 id>.html
agent-browser click ".ls"
agent-browser screenshot out/long-check/7-war-panel.png
agent-browser close
docker stop rb-long
docker compose up -d --build web          # 常驻服务换成新代码（新镜像带 wordfreq；合并到 main 之后再做也可以）
```
Expected：「六级及以上的单词词头 436 → 328」左右（掉了约 106 个，几个变形并回原形，没有新增）；「还显示的 []」；「译文没变 True」；全书标出的长难句逐句看是不是真难，没有对话、平铺列举句、只靠一个固定说法卡住的句子。

- [ ] **Step 10: 核对花费并校准系数**

把实测数据填进下面的脚本（`pride-nojev`、`pride-jev` 的用量看 Step 4 日志最后一行的「输入 / 输出 tokens」和「约 $」，战时日记看 Step 9 前后的 usage 差），算出实际的每句 token 数和通过比例：

```bash
./dev python - <<'EOF'
# 填实测值：候选数、标出句数、主模型输入/输出 tokens（不含 Jev）、Jev 输入 tokens、实际花费、预估中间值
runs = {
    'pride-nojev': dict(cands=22, passed=0, llm_in=0, llm_out=0, jev_in=0, cost=0.0, est=0.0, batches=2),
    'pride-jev':   dict(cands=22, passed=0, llm_in=0, llm_out=0, jev_in=0, cost=0.0, est=0.0, batches=2),
}
from readbuddy import cost
for k, r in runs.items():
    if not r['passed']:
        continue
    rate = r['passed'] / r['cands']
    if k.endswith('nojev'):
        out_yes = (r['llm_out'] - (r['cands'] - r['passed']) * cost.LONG_OUT_NO) / r['passed']
        per_in = (r['llm_in'] - r['batches'] * cost.LONG_SYSTEM) / r['cands']
    else:
        out_yes = r['llm_out'] / r['passed']
        per_in = (r['llm_in'] - r['batches'] * cost.LONG_SYSTEM) / r['passed']
        print(f'{k}: Jev 每句输入 {r["jev_in"] / r["cands"]:.0f}（现 {cost.JEV_IN}）')
    print(f'{k}: 通过比例 {rate:.2f}（现 {cost.PASS_RATE}），每句讲解输出 {out_yes:.0f}（现 {cost.LONG_OUT_YES}），'
          f'每句输入 {per_in:.0f}（现 {cost.LONG_IN}），实际/预估 {r["cost"] / r["est"]:.2f}' if r['est'] else k)
EOF
```

判断：
- 实际花费落在预估的 ±30% 区间里：系数不改，在汇报里写明实测值。
- 落在区间外：按上面算出的值改 `src/readbuddy/cost.py` 的 `PASS_RATE`、`LONG_OUT_YES`、`LONG_IN`、`JEV_IN`（取两本书的平均，保留两位有效数字），文件头注释补一句「长难句系数来自 2026-12 实测：《傲慢与偏见》第 1~2 章、战时日记全书」，跑 `./dev pytest -q tests/test_cost.py tests/test_cli_long.py`（`test_estimate_long_*` 和 `test_dry_run_with_jev_configured` 里的期望值按新系数重算），单独提交 `fix: 按实测校准长难句费用系数`。
- **阈值 `JEV_PASS` 不在这里改**：它是按 682 句校准定的。只有出现成批的明显误报或漏报（例如有 Jev 的那份把对话、平铺列举句标出来好几句）才在汇报里提出来，由用户决定。

- [ ] **Step 11: 汇报**

汇报给用户：单词定级核对的数字（Step 2、Step 9）；两本书标出的句数和例句、有无 Jev 的差别、边界句清单（`out/long-check/borderline.txt`）；每次的预估和实际花费、Jev 是否稳定（有没有回退到主模型）；截图路径（`out/long-check/*.png`）和观感；是否改了系数及理由。**不要发 Telegram**（由主控决定）。

---

## 自查

- **规格覆盖**：§1 目标与原则（宁缺毋滥、不设上限）→ Task 6（`SYSTEM_JUDGE` 写明宁缺毋滥、平铺不解析、对话一般不解析、只靠固定说法卡住的不算、不凑数；不设每章上限，`MAX_LONG_BATCH` 只是每批几句）+ Task 9（没有难句的章也记 `long=True`）；§2 流程 ③′ → Task 9（`run(long=True)` 在翻译后、整理前做）；§3 程序初筛 → Task 4（6 个指标、11 种标签含 Only + 状语的否定倒装、5 条候选条件含「≥25 词且 ≥1 个从句」，平铺长列举句、对话句不成为候选）；§4 两种判定由 `.env` 决定 → Task 5 `JevSettings.enabled`、Task 6 两套提示词；§4.1 Jev 接口、请求头、UA、一个请求两个问题（W0、L2 逐字照抄）、综合分和 0.46 阈值常量、没有灰区、等级换算不加偏移、主模型讲解时可以说否、4 并发、共用 `llm-cache/` 且缓存键含整套问题、单句失败回退、连续失败 5 次整体回退并提示一次、设置页只显示主机名和模型名、测试连接同时测 Jev、约 580 token/句 → Task 5、6、8、11；§4.2 分批（每章一批、最多 8 句）、附段落译文和程序指标、输出字段（`layers` 含 `role`）、chunks 校验、level 截断、role 归一、缓存键只由本批内容决定 → Task 6；§5 数据 → Task 4（`Layer.role`；另加 `Chapter.long`，见取舍 10）；§6 网页显示（按钮可键盘操作、`data-lv` 参与难度筛选、服务端生成并转义的面板、横跨两栏、展开时句子着色、四种配色和夜间亮色、逐层意思的作用小标签且为空不显示、不用分隔符、窄屏全宽、章末「本章长难句」且没有时不出现）→ Task 7；§7 入口（`translate` 默认做、`--no-long`、`long BOOK.epub [-o] [--chapters]`；网页勾选项默认勾上、补做按钮 `kind=long` 只处理已译未做的章节且可暂停继续、章节表「长难句 N」；预估单独一行、Jev 价格、30% 通过比例）→ Task 8、10、11；§8 测试（每种标签正反例、平铺句不成为候选、chunks 校验、补做只处理该处理的章节、渲染的按钮/转义/`data-lv`/章末小节和没有时不出现、Jev 的请求格式和请求头/阈值和等级/单句回退/连续失败回退/没配置时不调用）→ Task 4~11 的测试；实测（傲慢与偏见第 1~2 章有无 Jev 各一次、战时日记网页补做、核对花费）→ Task 12；§9 顺带修复：花体首字母 → Task 1；单词定级（CEFR-J 只按原词查、考试标签只借真正变形的原形、wordfreq 分档常量、不用 frq/bnc 和 Octanove、新增 wordfreq 依赖、CEFR-J 随词库下载、README 出处、熟词僻义和短语不动）→ Task 2；AI 补充的注释词先还原原形 → Task 2（`make_note`）+ Task 3（旧数据）；自动重新定级 → Task 3（`finalize` 开头的 `relevel`，翻译、补翻、补做都经过）；§10 不做的事：没有用 CEFR-J 语法表、CEFR-SP，不改写译文，没有读者自标。
- **术语**：代码注释、提示词、界面文案和本计划都按 `GLOSSARY.md`：候选句（程序初筛出、交给 AI 的）、长难句（判定值得且分块能拼回原句的）、解析（面板内容）、补做（只补长难句、不重翻）、等级（单词、短语、长难句共用的档位）。
- **占位符**：所有代码步骤都是完整文件或逐字替换块（替换块由脚本从跑通的副本里生成，旧文本在套用时的文件中唯一），命令都有预期输出。Task 12 是实测，结果要看真实输出，给出了判断标准、预期数字和校准公式。
- **命名一致**：`CAP / _cap_letter / _drop_cap` 在 extract；`CEFRJ_URL / CEFRJ_FILE / CEFR_LEVELS / ZIPF_BANDS / INFLECTIONS / VERB_POS / zipf_level / load_cefrj / fetch_cefrj`、`Dictionary.cefrj / inflection_base / lemma / exam_level / level(key, upos)` 在 ecdict；`relevel` 在 enrich；`LongCand / Chunk / Layer(role) / Analysis`、`Para.analyses / lscand`、`Chapter.long` 在 model；`features / is_candidate / candidates`、`ONLY_ADVERBIALS / MID_WORDS` 在 sentences；`JevSettings / JevJudge / Verdict(combined) / combined_score / jev_level / make_judge / jev_ping / JEV_PASS / QUESTIONS / WORTH_Q / LEVEL_Q / CRITERIA` 在 jev；`cache_read / cache_write / total_usage` 在 llm；`LongOut / SentOut / ChunkOut / LayerOut(role) / Item / LongAnalyzer / analyze_chapters / build_long_prompt / chunks_match / make_analysis / MAX_LONG_BATCH / SYSTEM_JUDGE / SYSTEM_EXPLAIN / _NOT_HARD` 在 longsent；`estimate_long / long_counts / JEV_IN` 在 cost；`run(long, judge) / run_long / _save / _long_step` 在 pipeline；`print_long_estimate / long_total / cmd_long` 在 cli；`done_map / long_map / submit_long / Job.long` 在 web.jobs；meta 字段 `long`（章 → 句数）、`with_long` 在 jobs、app、pages 里含义一致；设置接口 `dict.cefrj` 在 app 和 pages 一致；preview 每章 `long / long_cost`、章节行 `long_done`、复选框 `data-lc / data-lcost` 在 pipeline、app、pages、web.js 里一致；进度事件 `stage='long'`、`done/total`（按章）、`notice` 在 pipeline 和 web.js 一致。
- **测试数**：382 → 383（Task 1）→ 391（Task 2）→ 394（Task 3）→ 418（Task 4）→ 434（Task 5）→ 448（Task 6）→ 453（Task 7）→ 456（Task 8）→ 469（Task 9）→ 478（Task 10）→ 488（Task 11）。每个任务的中间状态都在干净副本里按本文件套用后单独跑过。
