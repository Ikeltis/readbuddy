# Kokoro TTS 跑在单独的 sidecar 容器里，自己写服务，不用 Kokoro-FastAPI

Kokoro 朗读引擎（见 [设计文档](../design/2026-12-25-kokoro.md)）不装进 ReadBuddy 的主镜像，而是单独一个 Python 3.12 容器，里面是一个直接调用 `kokoro` 包的小 HTTP 服务。ReadBuddy 通过 `READBUDDY_KOKORO_URL` 调用它。

原因有三个：

- `kokoro` 0.9.4 要求 Python 低于 3.13，而主镜像用的是 `python:3.13-slim`；
- PyTorch 加上模型有一 GB 多，不用 Kokoro 的人不该背上这部分体积；
- 合成会占满 CPU。放在单独的容器里，可以用 compose 的 `cpus` 给它设硬上限，网页不受影响。

## 实测（2026-12-25）

测试机器是 4 核 ARM（aarch64）、23GB 内存、没有 GPU。测试文本是一段约 20 秒的音频（《You Don't Know What War Is》第 7 章，5 点 10 分被爆炸惊醒那段）。

**直接调用 kokoro**（kokoro 0.9.4、PyTorch 2.16 CPU 版，音色 `af_heart`，每种线程数跑两次取较快的一次）：

| 线程数 | 合成耗时 | 比实时快 |
|---|---|---|
| 1 | 19.5s | 1.03 倍 |
| 2 | 14.4s | 1.39 倍 |
| 3 | 12.7s | 1.58 倍 |
| 4 | 12.0s | 1.67 倍 |

从 2 线程加到 4 线程只快了约 20%，所以默认用 2 线程。6 个音色（af_heart、af_bella、af_nicole、bf_emma、am_michael、bm_george）的速度都差不多。af_nicole 读得慢，同一段读了 30.8 秒，其他音色在 20 秒左右。

**Kokoro-FastAPI**（`ghcr.io/remsky/kokoro-fastapi-cpu:latest`，有 arm64 镜像；内含 PyTorch 2.8）：

- 同一段用 `/dev/captioned_speech` 接口合成，**22 秒**；限制 2 核和不限核都一样，比直接调用慢将近一倍；
- 镜像 4.47GB；运行时内存约 1.25GB；
- 逐词时间里的词**是改写过的**：`5:10 a.m.` 变成 `five`、`ten`、`a-m.`，对不回原文，会让这些句子的高亮出错。直接调用 kokoro 时，token 保留原文（`5:10`、`a.m.`、`Granny’s`、`2022`）；
- 输出的 mp3 是 128kbps，和 edge 的 48kbps 不一样，要转码才能拼接；
- 音色列表里混着非官方音色（`_inno` 结尾、`v0` 开头）。

## Considered Options

- **放进主镜像**：基础镜像要降到 Python 3.12，镜像从 1.3GB 涨到约 2.5GB；合成和网页在同一个进程里，只能靠限制线程数和降低优先级来控制 CPU。
- **Kokoro-FastAPI**：现成的服务，省得自己写，但有上面实测到的几个问题：慢、镜像大、逐词时间对不上原文。
- **kokoro-onnx**：不依赖 PyTorch，体积小，但不直接给逐词时间，要按句子切开合成来补，高亮会更粗。

## Consequences

- 要多维护一个小服务（`docker/kokoro/`）和它的 Dockerfile。装依赖时，`misaki[en]` 经 spaCy 会拉进 `spacy-curated-transformers`，这个包和新版 PyTorch 不兼容（没有 `torch.jit.script`），import 时会直接报错。Kokoro 用不到它，Dockerfile 里装完要卸掉。
- 模型和音色在构建镜像时下载，升级模型要重新构建镜像。缓存键里带模型版本。
- Kokoro 的音色每个都有官方等级，大多是 C、D：只有 `af_heart` 是 A、`af_bella` 是 A-，`af_nicole` 和 `bf_emma` 是 B-。
- 官方说明，短输入（少于 10–20 个 token）效果会变弱，而 ReadBuddy 原本是一段一合成的。所以 sidecar 一次接收一批段落：连起来合成，再切回每一段。实测和凑批规则见设计文档第 5 节。
