# 文档

术语表见仓库根目录的 [`GLOSSARY.md`](../GLOSSARY.md)。[`images/`](images/) 是根目录 README 用的截图（《傲慢与偏见》第一章）。

## design/ · 设计文档

每个版本或功能一份，记录目标、取舍和界面约定。都已实现，代码与文档不一致时以代码为准。

| 文档 | 内容 |
|---|---|
| [2026-12-20-v1.md](design/2026-12-20-v1.md) | 第一版：EPUB → 中英对照静态网页、难词边注、点词查义、章末复习 |
| [2026-12-20-v1.1-phrases.md](design/2026-12-20-v1.1-phrases.md) | 短语：程序找候选（PHRASE List + ECDICT + 句法），AI 只做语境释义 |
| [2026-12-20-v1.2-extract.md](design/2026-12-20-v1.2-extract.md) | 正文解析增强：章名识别、脚注、跳过版权页和广告 |
| [2026-12-20-v1.3-lookup.md](design/2026-12-20-v1.3-lookup.md) | 查词与熟词僻义 |
| [2026-12-20-v2.0-web.md](design/2026-12-20-v2.0-web.md) | 网页界面：上传、预览费用、选章翻译、进度 |
| [2026-12-21-v2.1-long-sentences.md](design/2026-12-21-v2.1-long-sentences.md) | 长难句解析 |
| [2026-12-22-audio.md](design/2026-12-22-audio.md) | 有声：朗读音频和听读模式 |
| [2026-12-24-publish.md](design/2026-12-24-publish.md) | 发布到 Cloudflare Pages |
| [2026-12-25-kokoro.md](design/2026-12-25-kokoro.md) | Kokoro 本地朗读引擎 |

[`design/mockups/`](design/mockups/) 是设计阶段认可的样例页（静态 HTML，直接用浏览器打开）。

## adr/ · 决策记录

| 文档 | 决策 |
|---|---|
| [0001](adr/0001-cefrj-first-word-levels.md) | 单词等级：考试标签为主，CEFR-J 和 wordfreq 往低处纠偏 |
| [0002](adr/0002-pages-direct-upload-api.md) | 发布到 Cloudflare Pages：直接调上传接口，不用 wrangler |
| [0003](adr/0003-kokoro-sidecar.md) | Kokoro TTS 跑在单独的 sidecar 容器里，不用 Kokoro-FastAPI |

## research/ · 实验和调研

代码里一些常量和阈值的依据。

| 文档 | 内容 |
|---|---|
| [2026-12-20-cost-calibration.md](research/2026-12-20-cost-calibration.md) | 费用预估系数（`cost.py`）的实测校准 |
| [2026-12-21-long-sentence-judging.md](research/2026-12-21-long-sentence-judging.md) | 长难句判定方式对比实验（`jev.py` 的问法），问法原文在同名 `-prompts.py` |
| [2026-12-21-pride-external-long-sentences.md](research/2026-12-21-pride-external-long-sentences.md) | 《傲慢与偏见》长难句的外部参考，对齐数据在 `-picks.json` |
| [2026-12-21-pride-calibration.md](research/2026-12-21-pride-calibration.md) | 用外部参考校准判定阈值（0.46 的由来） |
