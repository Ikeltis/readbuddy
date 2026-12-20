# 书搭子（readbuddy）

把英文 EPUB 翻译成中英对照的静态网页：一段英文配一段中文，难词和重点表达放在右侧边注，每章末尾汇总复习，任何单词都能点开查意思。生成的网页用浏览器直接打开即可（包括 `file://`）。

## 准备

所有命令都在 Docker 开发容器里跑（`./dev` 是包装脚本）：

```bash
docker compose -f compose.dev.yml build     # 第一次
./dev python -m readbuddy fetch-dict         # 下载 ECDICT 词库（约 63 MB，只需一次）
./dev python -m readbuddy ping               # 测试大模型连接
```

从 v1.3 之前的版本升级后，要重新运行一次 `./dev python -m readbuddy fetch-dict`：v1.3 的词库多了牛津 3000 和柯林斯星级两列（oxford、collins），旧词库能用，但没有名次的常见词（如 cannot）会被当成超纲。已下载的文件不会重新下载。

大模型凭据从环境变量读取，**不要写进仓库**：

- 默认用 Claude：宿主机已有的 `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`（或 `ANTHROPIC_API_KEY`）会自动传进容器；
- 也可以在仓库根目录建 `.env`（已在 .gitignore 里），可用的变量：
  - `READBUDDY_LLM_PROVIDER=anthropic|openai`（openai 表示 OpenAI 兼容接口，例如 newapi，此时 `BASE_URL` 要带 `/v1`）
  - `READBUDDY_LLM_BASE_URL`、`READBUDDY_LLM_API_KEY`、`READBUDDY_LLM_AUTH_TOKEN`
  - `READBUDDY_LLM_MODEL_LIGHT`（默认 claude-haiku-5-5）、`READBUDDY_LLM_MODEL_HEAVY`（默认 claude-sonnet-5-5）
  - `READBUDDY_LLM_EFFORT_LIGHT` / `_EFFORT_HEAVY`、`READBUDDY_LLM_MAX_WORKERS`（并行章节数，默认 4）

## 使用

```bash
./dev python -m readbuddy translate books/pride.epub --chapters 2-3   # 先试两章
./dev python -m readbuddy translate books/pride.epub                  # 整本书
./dev python -m readbuddy render out/pride/book.json                  # 只改了样式时重新生成网页，不花钱
```

- 开跑前会先估算费用，确认后才开始（加 `--yes` 跳过确认，加 `--dry-run` 只估算）。
- Gutenberg 等版本常把书名页、序言放在目录第一项，试译前先用 `--dry-run` 看看章节列表再挑章。
- 每次 AI 调用都缓存在 `data/llm-cache/`，中断后重跑同一条命令会从断点继续；翻译失败的段落标为「待翻译」，下次运行自动补上。
- 结果在 `out/<书名>/`：打开 `index.html` 开始读；`report.json` 里有用量、待翻译和可疑段落。

## 开发

```bash
./dev pytest -q
```

设计文档：`docs/superpowers/specs/2026-12-20-readbuddy-design.md`。
