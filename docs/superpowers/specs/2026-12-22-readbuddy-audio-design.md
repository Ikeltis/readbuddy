# readbuddy · 有声（听读）设计文档

日期：2026-12-22
状态：设计已确认（grill 问答 Q1–Q13 全部定稿），尚未写实施计划

## 1. 目标

把 readbuddy 已处理过的书（有 `book.json`）生成英文朗读音频，两种用法：

- **边看边听（主）**：在对照网页里点任意一句从该句开始播放，高亮当前句并自动滚动；
- **纯听（附带）**：导出每章 mp3 和整本带章节标记的 `.m4b`，放手机听。

不单独开项目：直接复用 readbuddy 的章节切分、杂项过滤和 spaCy 断句（`Para.sents`）。

## 2. 已定决策

| # | 项 | 决定 |
|---|---|---|
| Q1 | 用法 | 边看边听为主，同时导出整书音频 |
| Q2 | 输入 | 只处理 readbuddy 已处理过的书（读 `book.json`），不直接吃任意 EPUB |
| Q3 | 语言 | 只读英文；中文朗读、双语交替不做（`zh` 只有段级对齐） |
| Q4 | 引擎 | edge-tts，包一层可替换接口：`synth(text, voice) -> (audio_bytes, word_boundaries)`；以后可换 Azure 官方 / 本地模型 |
| Q5 | 粒度 | 按**段落**调 TTS，拼成**每章一个 mp3**；另存句子时间表，用 edge-tts 的词级时间戳（WordBoundary）对到 spaCy 句子偏移 |
| Q6 | 触发 | 单独一步：CLI `readbuddy audio <书>`；网页书籍页「生成音频」按钮，走现有任务队列（`web/jobs.py`） |
| Q7 | 播放器 | 点句从该句播；高亮当前**句**（不做逐词）；自动滚动跟随；播放/暂停；0.75–1.5 倍速；章末自动接下一章 |
| Q8 | 音色 | 每本书一个音色，可配；默认 `en-US-AndrewNeural`（英国小说可用 `en-GB-RyanNeural`）；不做分角色 |
| Q9 | 朗读范围 | 章标题 + 正文段落；跳过脚注、图片（`kind=image`） |
| Q10 | 手机听 | ffmpeg 合并为带章节标记的 `.m4b`，网页单独下载 |
| Q11 | 存放 | `site/audio/`：`c{n}.mp3` + `timings.json`；网页用相对路径，`file://` 也能播；站点 zip 默认**不含**音频，音频单独下载 |
| Q12 | 音质 | edge-tts 默认 24kHz / 48kbps 单声道 mp3，直接拼接不重编码 |
| Q13 | 续跑 | 按段缓存（文件名 = hash(段落文本 + 音色)）；并发 2–4；失败指数退避重试；重跑跳过已合成段 |

## 3. 数据流

```
book.json ─► 选段（标题 + text 段）─► 逐段 synth（缓存命中则跳过）
          ─► 段音频按顺序拼成 c{n}.mp3（记录每段在章内的起始秒）
          ─► 词时间戳 + 段内字符偏移 ─► 映射到 Para.sents ─► timings.json
          ─► 全部章节 ─► ffmpeg 生成 book.m4b（章节元数据）
```

`timings.json`（草案）：`{ "voice": "...", "chapters": { "c3": { "file": "c3.mp3", "sents": { "c3-p12": [[start_s, end_s], ...] } } } }`，下标与 `Para.sents` 一一对应。

## 4. 待实现时注意

- 词时间戳 → 句子：edge-tts 返回的是词文本 + 偏移时间，需在段落原文里顺序匹配回字符偏移，再按 `sents` 区间取首词起点 / 末词终点。新版 edge-tts 默认只给 SentenceBoundary，需显式开启 WordBoundary。
- 段与段之间可插入短静音，时间表要把它算进去。
- 拼接 mp3 不重编码时注意帧边界和 VBR 时长误差；若误差明显，改为拼成后用 ffmpeg 重新封装一次。
- `docker/Dockerfile` 与开发镜像需加装 `ffmpeg` 和 `edge-tts`。
- 书重新翻译但英文未变时，缓存命中，无需重合成。

## 5. 暂不做

双语朗读、逐词高亮、分角色配音、任意 EPUB 直接转有声书。
