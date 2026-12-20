# 书搭子（readbuddy）v2.0 网页界面 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 像「缮本」那样在网页上操作书搭子：上传 EPUB → 看章节清单和费用预估 → 勾选章节翻译 → 看进度、暂停或继续 → 直接阅读，以后再分次补翻。命令行照常可用，用法和输出不变。

**Architecture:** ① 新模块 `pipeline.py`：把 `cli._translate` 的流程拆成 `prepare`（解析 + 全书分析，不调大模型）、`preview`（可存成 preview.json 的章节清单和单章预估）、`run`（翻译选中章节，按章节 id 合并进已有 book.json，整个重建阅读页；支持 `progress` 回调和 `stop` 事件）；`translate.translate_book` / `Translator` 加 `stop`、`progress` 两个可选参数；命令行改成调用 `prepare` + `run(merge=False)`。② `web/store.py`：`data/books/<编号>/` 的目录存储（meta.json 读改写加锁、封面、编号、删除、打包 zip）。③ `web/jobs.py`：一个工作线程 + 先进先出队列（分析 / 翻译 / 重建词库），状态和进度写进 meta.json，暂停 = 设置停止标志，继续 = 用没翻完的已选章节重新入队，启动时把没跑完的标成 interrupted。④ `web/app.py`：FastAPI 的 JSON 接口、阅读页静态文件、Host 和自定义请求头两道防护。⑤ `web/pages.py` + `web/assets/web.js` + `web/assets/web.css`：Python 生成的书架、详情、设置页和一个原生 JS 文件；阅读页目录抽屉里加「← 返回书架」（只在网页模式下显示）。⑥ `docker/Dockerfile` + `compose.yml` 常驻运行，`python -m readbuddy serve` 启动。

**Tech Stack:** 同前几版：Python 3.13、pydantic 2、lxml、spaCy 3.8 + `en_core_web_sm` 3.8.0、SQLite（ECDICT）、anthropic SDK 1.x、pytest；新增 FastAPI（实测 0.168）、uvicorn、python-multipart；测试用 FastAPI `TestClient`（httpx 已是依赖）；前端原生 HTML/CSS/JS，不用框架、没有构建步骤。

**Spec:** `docs/superpowers/specs/2026-12-20-readbuddy-web-design.md`（本计划的依据）；第一版设计 `docs/superpowers/specs/2026-12-20-readbuddy-design.md`。

## Global Constraints

- 宿主机没有 pip，**所有 Python 命令都在开发容器里跑**：`./dev <命令>`（例：`./dev pytest -q`、`./dev python -m readbuddy ...`）。开发容器只挂载项目目录，`/tmp` 等宿主机路径在容器里看不到。
- `anthropic>=1.17,<2`：2.x 会发 `anthropic-version 2026-10-21`，sub2api 只认 `2023-06-01`。不要升级。
- 凭据只从环境变量读（`.env` 由 `./dev` 和 `compose.yml` 自动加载）；**网页上不显示、不填写凭据**（设置页只显示模型名和接口主机名）；`.env`、`data/`、`out/`、`books/` 不进仓库。
- 阅读页约定不变：稳定 id（章 `c{n}`，段 `c{n}-p{m}`，句、词条、脚注同前）；只用系统字体；中英文之间**不加竖线或分隔符**；配色沿用第一版；视口 ≤900px 隐藏边注；**必须能用 `file://` 直接打开**（不用 fetch）——下载的 zip 解开后照样能读，「返回书架」链接在 `file://` 下不显示。
- 网页里所有来自 EPUB 或大模型的文字都要转义：HTML 里用 `esc()`，内联 `<script>` 的 JSON 一律用 `_js_json()`（`render.py` 里已有，`web/pages.py` 直接复用）；`reader.js` 拼 HTML 一律 `esc()`、取数据先 `has()`；`web.js` 只用 `textContent` 写文字、不用 `innerHTML`，取对象的键先 `has()`。
- 网页服务专用：
  - 只在本机访问：`serve` 默认监听 `127.0.0.1:8781`；容器里监听 `0.0.0.0:8781`，但 `compose.yml` 只映射到宿主机的 `127.0.0.1:8781`。用户用 SSH 端口转发访问。不加登录。
  - 两道便宜的防线（没有登录，又会花钱，所以要有）：Host 头只认 `127.0.0.1` / `localhost` / `::1`（防 DNS 重绑定；别的名字写进 `READBUDDY_ALLOWED_HOSTS`，逗号分隔）；POST / DELETE 必须带请求头 `X-Requested-With: readbuddy`（防别的网站跨站提交）。测试的 `TestClient` 一律 `base_url='http://127.0.0.1:8781'`、`headers={'X-Requested-With': 'readbuddy'}`。
  - 书的编号只允许 `[a-z0-9-]`（`web.store.ID_RE`，最长 64），所有带编号的路径先校验，不合法一律 404；不用用户给的文件名当路径。
  - 上传只收 `.epub`，最大 200 MB（`web.app.MAX_UPLOAD`），先按 Content-Length 拦，再边读边数；无效的 EPUB 返回 400 和中文原因。
  - 删除、下载、阅读页只在 `data/books/<编号>/` 里面操作；阅读页的路径 `resolve()` 后必须还在 `site/` 里；zip 打包不跟随软链接。
  - 线程：工作线程和请求线程共用 meta.json，读改写都在 `Store._lock` 里做、写入用「临时文件 + `os.replace`」；队列状态用 `JobQueue._cv`（Condition）保护。spaCy 模型只在工作线程里加载；每个翻译任务新建一个大模型客户端（`llm_factory(settings, data/'llm-cache')`）、打开一个 `Dictionary`、结束时关掉。
  - 测试不留线程：`create_app(..., start_worker=False)` / `JobQueue(..., start=False)`，用 `run_pending()` 在当前线程同步跑完队列；要测线程的两个用例结束时 `close()` 并断言线程已停。
- 中文界面文案、注释用中文；代码标识符用英文。
- 已有机制必须保留：翻译缓存键是 `build_prompt(batch, [], glossary, dic)`；专名预扫看全书；`unify_phrase_levels` 在全部章节翻完后按全书顺序统一短语级别；`finalize` 生成小词典；图片只写入已翻章节用到的。
- 测试规模：单元测试一律用 `tests/helpers.py` 的小 EPUB、ECDICT 小样本和 `FakeLLM`，不读真书、不调真模型。真实翻译只在 Task 7 跑战时日记 Day 10、Day 11、Day 17 三章（预估合计约 $0.09~$0.17），**不要跑整本书**。
- 每个任务结束都要提交，提交信息末尾加：`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## 文件结构

```
src/readbuddy/
├── pipeline.py          # 新：Prepared、RunResult、prepare、preview、run、write_site、title_count、ping、SHELF_HREF
├── translate.py         # 改：Translator / translate_book 加 stop、progress；halted()
├── cost.py              # 改：estimate 多返回 cost_exact（不四舍五入，网页按章累加）
├── render.py            # 改：render_book / chapter_html / index_html 加 shelf 参数；shelf_link
├── cli.py               # 改：_translate 改用 prepare + run(merge=False)；cmd_ping 改用 pipeline.ping；新子命令 serve
├── assets/
│   ├── reader.js        # 改：http(s) 下显示「返回书架」
│   └── reader.css       # 改：.shelf 样式（[hidden] 时不显示）
└── web/
    ├── __init__.py      # 新
    ├── store.py         # 新：Store（编号、meta、preview、封面、删除、zip、启动时标 interrupted）、find_cover
    ├── jobs.py          # 新：Job、JobQueue（工作线程、分析/翻译/重建词库、暂停/继续、出错）
    ├── app.py           # 新：create_app（防护中间件、JSON 接口、阅读页、页面路由、静态文件）
    ├── pages.py         # 新：书架、详情、设置、404 页面的 HTML
    └── assets/
        ├── web.js       # 新：上传、勾选和费用汇总、进度轮询、暂停/继续、删除、设置页
        └── web.css      # 新
tests/
├── helpers.py           # 改：make_epub 支持封面；网页测试用的小书和 web_responder
├── test_pipeline.py     # 新
├── test_web_store.py    # 新
├── test_web_jobs.py     # 新
├── test_web_api.py      # 新
├── test_web_pages.py    # 新
└── test_translate.py, test_cost.py, test_render.py   # 追加用例
docker/Dockerfile.dev    # 改：pip 加 fastapi、uvicorn、python-multipart（Task 1 里重建开发镜像）
docker/Dockerfile        # 新：常驻运行的镜像
compose.yml              # 新：127.0.0.1:8781，挂载 ./data，restart: unless-stopped
.dockerignore            # 新
pyproject.toml           # 改：依赖加 fastapi、uvicorn、python-multipart；package-data 加 web/assets/*
README.md                # 改：加「网页界面」一节
```

## 规格里没说死、本计划的取舍

实现前已在仓库副本（`/tmp/rbchk-web`）里按本计划写完全部代码，用加了三个依赖的开发镜像逐个任务跑通测试（274 → 288 → 305 → 315 → 330 → 338），又用生产镜像起服务、上传战时日记做了分析和页面截图（没有调大模型）。以下取舍都基于这次核对：

1. **book.json 只存已翻完的章节**（规格 §3 写「所有章节都在」）。理由：命令行现有测试要求 `--chapters 2` 后 book.json 只有 `c2`，`render` 命令也直接拿 book.json 生成网页；如果把未翻章节也存进去，两边都得改过滤逻辑。全书的章节清单在 preview.json 里，网页的「已译 / 未译」看 meta.json 的 `done`（章 id → 待补段落数），不用每次读大 book.json。
2. **合并的做法**：`run` 每次都用新跑的 `prepare` 结果（全书断句、词形、词性、候选短语都在）作底，把已有 book.json 里各章的译文、词条、状态按段落 id「接」上去（原文相同才接），再对「已有章节 ∪ 这次翻完的章节」统一短语级别、重建小词典、重建整个 `site/`。这样旧章节的 `wpos`（不写进 book.json 的 `tokpos` 算出来的）不会丢。
3. **术语表与标题译名**：已有 book.json 时直接复用它的术语表（不再调用轻量模型）；标题只要这次选的章节里有还没有译名的，就把全书标题再送一次（提示词不变，多半直接命中缓存），然后用已有的译名覆盖已翻章节，保证已翻章节的标题不变。
4. **暂停的语义**：`stop` 置位后，每章在下一批之前停下（拆开重问时每段之前也检查）；「翻完」= 这一章所有文字段都不是 `new`。翻完的章节写入；没翻完的不写，原来有旧版本的保留旧版本（重翻已译章节补待翻段落时）。一章都没翻完时什么都不写。页面上点「暂停」后，排队中的任务立刻变成 `paused`；正在做的任务先显示「正在暂停：等这一批翻完」（接口的 `stopping` 字段），工作线程停下后才变成 `paused`。规格的状态表里没有「正在暂停」，这里不新增状态，只加一个布尔字段。
5. **继续**：`paused`、`interrupted`、`error` 三种状态都能点「继续」。翻译任务用 meta.json 里「还没翻完的已选章节」重新入队（中断时不知道翻到哪，就用整批已选章节，靠缓存续上）；分析任务重新分析。
6. **`run` 的签名**：规格写 `run(book_dir, chapter_ids, llm, progress, stop)`。命令行的输出目录（`-o`）和网页的 `data/books/<编号>/` 结构不同（命令行的 book.json 和网页文件在同一目录），所以改成 `run(prep, site_dir, book_json, chapter_ids, llm, dic, *, slug, workers, merge, web, progress, stop, log)`：命令行 `merge=False, web=False`，行为和以前完全一样；网页 `merge=True, web=True`（整个 `site/` 先写到 `site.new` 再换过去，阅读页带「返回书架」）。`prepare` 也多一个 `dic` 参数（短语索引要用）和 `on_parsed` 回调（命令行要在解析后、分析前挑章节、打印「共 N 章…正在分析英文」，和以前的顺序一致）。meta.json 的累计用量由 `jobs` 在任务结束时累加（`run` 不认识 meta.json，命令行另写 report.json）。
7. **命令行的两处细微变化**：`--chapters 5,2` 以前按输入顺序生成章节，现在按书中顺序（`c2`、`c5`）；`--chapters` 写错时报错要等全书解析完（解析很快，分析才慢，分析仍在报错之后）。其余输出逐字不变，现有 `test_cli.py` 一行不改全部通过。
8. **「返回书架」的链接**：规格写 `../../`，但阅读页地址是 `/book/<编号>/read/c1.html`，`../../` 会到 `/book/`；这里用 `../../../`（回到 `/`），常量 `pipeline.SHELF_HREF`。标记方式：只有网页模式生成的阅读页才有这个 `<a class="shelf" … hidden>`，`reader.js` 在 `http:`/`https:` 下才去掉 `hidden`；所以下载的 zip 用 `file://` 打开时不显示。书名页（index.html）顶部也加了同一个链接（书名页没有目录抽屉）。
9. **网页上的费用汇总**：preview.json 里每章存 `cost`（`estimate(单章)['cost_exact']`，只算正文，含该章写一次提示缓存，所以按章相加会略高于整批估算，偏保守）；第一次翻译（`done` 为空）再加 `light_cost`（术语表 + 全书标题）。区间按 `±spread`（`cost.SPREAD`=0.3）显示「$a～$b」。模型没有价目时显示「—」，按钮只写「开始翻译」。
10. **上传时的校验**：请求里同步做 `Epub.load` + `extract`（不跑 spaCy，几百毫秒），坏文件、缺 OPF、没有正文章节都直接 400；spaCy 分析作为队列里的 `analyze` 任务（状态 `preparing`），完成后状态 `ready`（规格没给「分析完还没翻译」起名，这里叫 ready，界面显示「未开始」）。
11. **编号**：书名的 slug（`cli.slugify`），书名没有英文字母时用文件名，再不行用 `book`；截到 60 字符；重名加 `-2`、`-3`。战时日记实测编号是 `you-don-t-know-what-war-is`。
12. **封面**：只认规格里的两条（`properties="cover-image"`、EPUB 2 的 `<meta name="cover">`），只收 JPEG/PNG/GIF/WebP——**不收 SVG**（和网页同源，SVG 里可以带脚本）。存成 `cover.<扩展名>`，书架用 `/api/books/<编号>/cover` 取。
13. **重建词库**：作为队列里的任务（和翻译串行，不会在翻译读词库时替换文件），状态只放在内存里（`JobQueue.dict_status`），重启后归零。
14. **接口返回**：表里没写的细节——`GET /api/books/{id}` 返回 `{meta, preview, chapters, status}`，`chapters` 是 preview 的章节加 `state`（done/new）和 `pending`；`/status` 返回 `{status, kind, message, progress, stopping, position, done, total, readable, usage}`；翻译、继续返回 202 和新的 status；暂停返回 200 和 status；删除 204；另加 `GET /api/health`（Docker 健康检查用）和 `GET /api/books/{id}/cover`。

---

### Task 1: pipeline.py（prepare / preview / run，合并、暂停、进度），命令行改用它；开发镜像加网页依赖

**Files:**
- Create: `src/readbuddy/pipeline.py`
- Modify: `src/readbuddy/translate.py`（stop、progress）、`src/readbuddy/cost.py`（cost_exact）、`src/readbuddy/render.py`（shelf）、`src/readbuddy/assets/reader.js`、`src/readbuddy/assets/reader.css`、`src/readbuddy/cli.py`
- Modify: `docker/Dockerfile.dev`
- Test: `tests/test_pipeline.py`（新）、`tests/test_translate.py`、`tests/test_cost.py`、`tests/test_render.py`（追加）；`tests/test_cli.py` **不改**，必须全过

**Interfaces:**
- Produces: `translate.Translator(llm, dic, glossary, report, stop=None, progress=None)`、`Translator.halted() -> bool`；`translate.translate_book(book, llm, dic, workers, stop=None, progress=None) -> Report`；`progress(ch: Chapter, i: int, n: int)` 每批翻完调一次（可能多线程）。
- Produces: `cost.estimate(...)` 的返回多一个键 `cost_exact: float | None`（保留 6 位小数）。
- Produces: `render.render_book(book, out_dir, slug, shelf='')`、`render.shelf_link(shelf) -> str`、`chapter_html(..., shelf='')`、`index_html(book, slug, shelf='')`。
- Produces: `pipeline.SHELF_HREF = '../../../'`、`pipeline.PREVIEW_VERSION = 1`；`Prepared(book, images, cands, phrases, has_phrase_list)`；`RunResult(report, done, stopped, book, seconds)`；`prepare(epub_path, data_dir, dic, on_parsed=None) -> Prepared`；`title_count(book) -> int`；`preview(prep, settings) -> dict`（键：version、title、author、chapters[{n,id,title,subtitle,paras,chars,batches,cost}]、skipped、refs、dead_refs、notes、names、titles、light_cost、estimate、spread、model、model_light、has_phrase_list）；`write_site(book, images, site_dir, slug, web=False) -> Path`；`run(prep, site_dir, book_json, chapter_ids, llm, dic, *, slug, workers, merge=True, web=False, progress=None, stop=None, log=None) -> RunResult`；progress 事件 `{'stage': 'glossary'|'translate'|'render', 'usage': {...}}`，translate 事件另有 `chapter、title、batch、batches、done、total`；`ping(settings, make=make_llm) -> tuple[bool, str]`；`_Pong`（测试用）。

- [ ] **Step 1: 开发镜像加网页依赖并重建**

`docker/Dockerfile.dev` 里把

```dockerfile
RUN pip install --no-cache-dir "lxml>=5" "pydantic>=2.7" "anthropic>=1.17,<2" "httpx>=0.27" "spacy>=3.8,<3.9" "pytest>=8" \
```

替换为：

```dockerfile
RUN pip install --no-cache-dir "lxml>=5" "pydantic>=2.7" "anthropic>=1.17,<2" "httpx>=0.27" "spacy>=3.8,<3.9" "pytest>=8" "fastapi>=0.115" "uvicorn>=0.30" "python-multipart>=0.0.9" \
```

Run: `docker compose -f compose.dev.yml build && ./dev python -c "import fastapi, uvicorn, multipart; print(fastapi.__version__)" && ./dev pytest -q 2>&1 | tail -1`
Expected: 打印 FastAPI 版本（实测 0.168.3）；`274 passed`。

- [ ] **Step 2: 写失败的测试**

新建 `tests/test_pipeline.py`：

```python
"""pipeline：prepare / preview / run（分次翻译合并、术语表复用、暂停只写完成的章节）。"""
import re
import threading

import pytest
from helpers import IDS, FakeLLM, make_epub

from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
from readbuddy.llm import LLMSettings
from readbuddy.model import Book
from readbuddy.pipeline import SHELF_HREF, prepare, preview, run
from readbuddy.translate import BatchOut, NoteOut, ParaOut

ZH = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'
BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged, that Mr. Bennet went to London '
        'with a good fortune.</p><p><img src="img/a.png"/></p><p>She was putting down roots.</p>'
        '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>'
        '<h2 id="ch3">CHAPTER III.</h2><p>Mr. Bennet went home at last.</p>')
TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]


def responder(tier, content, schema, use_cache):
    if schema is NamesOut:
        return NamesOut(items=[NameOut(term=t, is_name=True, zh=f'名{len(t)}', note='')
                               for t in re.findall(r'^(.+?) ｜ \d+ ｜', content, re.M)])
    if schema is TitlesOut:
        return TitlesOut(items=[TitleOut(id=i, zh=f'第{i[1:]}章') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
    return BatchOut(paras=[ParaOut(id=i, zh=ZH, notes=[NoteOut(text='universally', lemma='universally', kind='word',
                                                               gloss='普遍地')])
                           for i in IDS.findall(content)])


@pytest.fixture
def setup(tmp_path, dic):
    data = tmp_path / 'data'
    data.mkdir()
    epub = make_epub(tmp_path / 'b.epub', {'text.xhtml': BODY}, TOC, images={'img/a.png': b'PNG'})
    return tmp_path, data, epub, dic


def _run(setup, ids, llm, **kw):
    tmp_path, data, epub, dic = setup
    prep = prepare(epub, data, dic)
    kw.setdefault('merge', True)
    kw.setdefault('web', True)
    return run(prep, tmp_path / 'bk' / 'site', tmp_path / 'bk' / 'book.json', ids, llm, dic, slug='b', workers=1, **kw)


def test_prepare_and_preview(setup):
    tmp_path, data, epub, dic = setup
    seen = []
    prep = prepare(epub, data, dic, on_parsed=lambda book, has_list: seen.append((len(book.chapters), has_list)))
    assert seen == [(3, False)] and not prep.has_phrase_list
    assert prep.book.chapters[0].paras[0].sents and 'London' in prep.cands
    pv = preview(prep, LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'))
    assert [(c['n'], c['id'], c['title'], c['paras']) for c in pv['chapters']] == [
        (1, 'c1', 'Chapter I', 2), (2, 'c2', 'Chapter II', 1), (3, 'c3', 'Chapter III', 1)]
    assert all(c['cost'] > 0 for c in pv['chapters']) and pv['light_cost'] > 0
    assert pv['estimate']['chapters'] == 3 and pv['spread'] == 0.3 and pv['names'] == len(prep.cands)
    assert pv['skipped'] == [] and pv['refs'] == 0 and pv['notes'] == 0


def test_two_runs_merge_and_reuse_glossary(setup):
    tmp_path, data, epub, dic = setup
    llm1 = FakeLLM(responder)
    r1 = _run(setup, ['c2'], llm1)
    assert r1.done == ['c2'] and not r1.stopped
    b1 = Book.load(tmp_path / 'bk' / 'book.json')
    assert [c.id for c in b1.chapters] == ['c2'] and b1.slug == 'b' and 'London' in b1.glossary
    site = tmp_path / 'bk' / 'site'
    assert (site / 'c2.html').exists() and not (site / 'c1.html').exists()
    assert not (site / 'images' / 'a.png').exists()                     # 图片只写已翻章节用到的

    def resp2(tier, content, schema, use_cache):
        if schema is NamesOut:
            raise AssertionError('补翻不该重建术语表')
        if schema is TitlesOut:                                         # 标题重翻也不能改掉已翻章节的译名
            return TitlesOut(items=[TitleOut(id=i, zh='新译名') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
        return responder(tier, content, schema, use_cache)
    llm2 = FakeLLM(resp2)
    r2 = _run(setup, ['c1'], llm2)
    assert r2.done == ['c1']
    b2 = Book.load(tmp_path / 'bk' / 'book.json')
    assert [c.id for c in b2.chapters] == ['c1', 'c2']                  # 按书中顺序合并
    assert b2.glossary == b1.glossary
    assert [c.title_zh for c in b2.chapters] == ['新译名', '第2章']       # 已翻章节保留原来的标题译名
    assert b2.chapters[1].paras[0].zh == ZH and b2.chapters[1].paras[0].names   # 旧章节的译文和专名都在
    assert {'universally', 'the'} <= set(b2.dictionary)                 # 小词典按全书已翻章节重新生成
    assert (site / 'c1.html').exists() and (site / 'c2.html').exists() and (site / 'images' / 'a.png').read_bytes() == b'PNG'
    idx = (site / 'index.html').read_text('utf-8')
    assert 'href="c1.html"' in idx and 'href="c2.html"' in idx and 'href="c3.html"' not in idx
    assert f'class="shelf" href="{SHELF_HREF}" hidden' in (site / 'c1.html').read_text('utf-8')


def test_stop_writes_only_finished_chapters(setup):
    tmp_path, data, epub, dic = setup
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is BatchOut:
            stop.set()                                                  # 第一批翻译中途按了「暂停」
        return responder(tier, content, schema, use_cache)
    events = []
    r = _run(setup, ['c1', 'c2', 'c3'], FakeLLM(resp), stop=stop, progress=events.append)
    assert r.stopped and r.done == ['c1']                               # 当前这一批翻完才停（workers=1：c1 只有一批）
    assert [c.id for c in Book.load(tmp_path / 'bk' / 'book.json').chapters] == ['c1']
    tr = [e for e in events if e['stage'] == 'translate']
    assert [(e['chapter'], e['batch'], e['batches'], e['done'], e['total']) for e in tr] == [('c1', 1, 1, 1, 3)]
    assert events[0]['stage'] == 'glossary' and events[-1]['stage'] == 'render' and 'cost' in tr[0]['usage']


def test_stop_before_anything_finished_writes_nothing(setup):
    tmp_path, *_ = setup
    stop = threading.Event()
    stop.set()
    r = _run(setup, ['c1'], FakeLLM(responder), stop=stop)
    assert r.stopped and r.done == [] and r.book is None
    assert not (tmp_path / 'bk' / 'book.json').exists() and not (tmp_path / 'bk' / 'site').exists()


def test_stopped_retranslation_keeps_old_version(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder))
    stop = threading.Event()
    stop.set()
    r = _run(setup, ['c1'], FakeLLM(responder), stop=stop)
    assert r.done == []
    b = Book.load(tmp_path / 'bk' / 'book.json')
    assert [c.id for c in b.chapters] == ['c1'] and b.chapters[0].paras[0].zh == ZH


def test_web_site_is_rebuilt_from_scratch(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder))
    stale = tmp_path / 'bk' / 'site' / 'stale.html'
    stale.write_text('x')
    _run(setup, ['c2'], FakeLLM(responder))
    assert not stale.exists() and (tmp_path / 'bk' / 'site' / 'c1.html').exists()
    assert not (tmp_path / 'bk' / 'site.new').exists() and not (tmp_path / 'bk' / 'site.old').exists()


def test_no_merge_writes_only_this_run(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder), merge=False, web=False)
    _run(setup, ['c2'], FakeLLM(responder), merge=False, web=False)
    assert [c.id for c in Book.load(tmp_path / 'bk' / 'book.json').chapters] == ['c2']
    assert 'class="shelf"' not in (tmp_path / 'bk' / 'site' / 'c2.html').read_text('utf-8')


def test_unknown_chapters_rejected(setup):
    from readbuddy.epub import EpubError
    with pytest.raises(EpubError, match='没有找到要翻译的正文章节'):
        _run(setup, ['c9'], FakeLLM(responder))


def test_corrupt_book_json_is_reported(setup):
    tmp_path, *_ = setup
    (tmp_path / 'bk').mkdir()
    (tmp_path / 'bk' / 'book.json').write_text('{not json')
    with pytest.raises(RuntimeError, match='book.json 无法读取'):
        _run(setup, ['c1'], FakeLLM(responder))


def test_ping():
    from readbuddy.pipeline import _Pong, ping
    ok, msg = ping(LLMSettings(model_light='m1'), lambda s, cache: FakeLLM(lambda *a: _Pong(ok=True)))
    assert ok and msg.startswith('连接正常：m1 @ ')
    ok, msg = ping(LLMSettings(), lambda s, cache: FakeLLM(lambda *a: None))
    assert not ok and '没有给出有效回答' in msg
```

`tests/test_translate.py` 末尾追加：

```python
def test_translate_book_stop_and_progress(dic):
    import threading
    book = Book(title='T', chapters=[Chapter(id=f'c{n}', title='x', paras=[para(f'c{n}-p1', EN1)]) for n in (1, 2)])
    stop = threading.Event()
    seen = []

    def resp(t, c, s, u):
        stop.set()                                     # 第一批翻译过程中按了暂停
        return batch_out(IDS.findall(c))
    translate_book(book, FakeLLM(resp), dic, workers=1, stop=stop, progress=lambda ch, i, n: seen.append((ch.id, i, n)))
    assert [p.status for ch in book.chapters for p in ch.paras] == ['ok', 'new']   # 当前这一批翻完才停
    assert seen == [('c1', 1, 1)]


def test_translator_stop_skips_split_retries(dic):
    import threading
    stop = threading.Event()
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])

    def resp(t, c, s, u):
        stop.set()
        return None                                    # 整批不合格 → 本来要拆开逐段重问
    Translator(FakeLLM(resp), dic, {}, Report(), stop=stop).translate_chapter(ch)
    assert [p.status for p in ch.paras] == ['new', 'new']
```

`tests/test_cost.py` 末尾追加：

```python
def test_estimate_exact_cost_for_summing():
    e = estimate(_book(), LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'))
    assert e['cost_exact'] == round(e['cost_exact'], 6) and abs(e['cost_exact'] - e['cost_usd']) < 0.005
    assert estimate(_book(), LLMSettings(provider='openai', model_heavy='x'))['cost_exact'] is None
```

`tests/test_render.py` 末尾追加：

```python
def test_shelf_link_only_in_web_mode(tmp_path):
    render_book(sample_book(), tmp_path / 'off', 'pride')
    assert 'class="shelf"' not in (tmp_path / 'off' / 'c1.html').read_text('utf-8')
    render_book(sample_book(), tmp_path / 'web', 'pride', shelf='../../../')
    for name in ('c1.html', 'index.html'):
        assert '<a class="shelf" href="../../../" hidden>← 返回书架</a>' in (tmp_path / 'web' / name).read_text('utf-8')
    js = (tmp_path / 'web' / 'assets' / 'reader.js').read_text('utf-8')
    assert "location.protocol === 'http:'" in js
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest -q tests/test_pipeline.py tests/test_translate.py tests/test_cost.py tests/test_render.py 2>&1 | tail -3`
Expected: `test_pipeline.py` 收集时 `ModuleNotFoundError: No module named 'readbuddy.pipeline'`；另外三个文件里新加的 4 个用例失败（`unexpected keyword argument 'stop'`、`KeyError: 'cost_exact'`、`unexpected keyword argument 'shelf'`）。

- [ ] **Step 4: translate.py 加 stop 和 progress**

在 `import threading` 下面加一行：

```python
from collections.abc import Callable
```

把 `class Translator` 的开头（到 `translate_chapter` 结束）

```python
class Translator:
    def __init__(self, llm, dic: Dictionary, glossary: dict[str, GlossEntry], report: Report):
        self.llm, self.dic, self.glossary, self.report = llm, dic, glossary, report
        self._lock = threading.Lock()
        self._stop = threading.Event()             # 任何一章出错就置位，其余章节在下一批前停下

    def translate_chapter(self, ch: Chapter) -> None:
        batches = make_batches([p for p in ch.paras if p.kind == 'text'])
        context: list[Para] = []
        for i, batch in enumerate(batches, 1):
            if self._stop.is_set():
                return
            self._run(batch, context)
            context = batch[-CONTEXT_PARAS:]
            print(f'  {ch.id} {ch.title[:24]}：{i}/{len(batches)}', file=sys.stderr)
```

替换为：

```python
class Translator:
    def __init__(self, llm, dic: Dictionary, glossary: dict[str, GlossEntry], report: Report,
                 stop: threading.Event | None = None, progress: Callable[[Chapter, int, int], None] | None = None):
        """stop：外部的停止标志（网页的「暂停」），置位后当前这一批翻完就停下；
        progress(章, 第几批, 共几批)：每批翻完回调一次（可能从多个线程同时调用）。"""
        self.llm, self.dic, self.glossary, self.report = llm, dic, glossary, report
        self._lock = threading.Lock()
        self._stop = threading.Event()             # 任何一章出错就置位，其余章节在下一批前停下
        self.user_stop = stop
        self.progress = progress

    def halted(self) -> bool:
        return self._stop.is_set() or (self.user_stop is not None and self.user_stop.is_set())

    def translate_chapter(self, ch: Chapter) -> None:
        batches = make_batches([p for p in ch.paras if p.kind == 'text'])
        context: list[Para] = []
        for i, batch in enumerate(batches, 1):
            if self.halted():
                return
            self._run(batch, context)
            context = batch[-CONTEXT_PARAS:]
            print(f'  {ch.id} {ch.title[:24]}：{i}/{len(batches)}', file=sys.stderr)
            if self.progress is not None:
                self.progress(ch, i, len(batches))
```

`_run` 里拆开逐段重问的循环

```python
            for p in batch:
                if self._stop.is_set():
                    return
```

替换为：

```python
            for p in batch:
                if self.halted():
                    return
```

`translate_book` 的开头

```python
def translate_book(book, llm, dic: Dictionary, workers: int) -> Report:
    report = Report()
    t = Translator(llm, dic, book.glossary, report)
```

替换为：

```python
def translate_book(book, llm, dic: Dictionary, workers: int, stop: threading.Event | None = None,
                   progress: Callable[[Chapter, int, int], None] | None = None) -> Report:
    """翻译 book.chapters 里的所有章节（各章并行）。stop、progress 见 Translator。"""
    report = Report()
    t = Translator(llm, dic, book.glossary, report, stop=stop, progress=progress)
```

（`translate_book` 出错时仍然 `t._stop.set()`，那是内部的出错标志，不动它。）

- [ ] **Step 5: cost.py 返回 cost_exact**

`estimate` 的返回值里

```python
            'cost_usd': None if cost is None else round(cost, 2),
```

替换为：

```python
            'cost_usd': None if cost is None else round(cost, 2),
            'cost_exact': None if cost is None else round(cost, 6),      # 不四舍五入到分：网页按章累加用
```

- [ ] **Step 6: render.py、reader.js、reader.css 加「返回书架」**

`render.py`：

```python
def chapter_html(book: Book, i: int, slug: str, paras: dict[str, tuple[Chapter, Para]] | None = None) -> str:
    ch = book.chapters[i]
```

替换为：

```python
def shelf_link(shelf: str) -> str:
    """网页模式的「返回书架」链接：先隐藏，reader.js 在 http(s) 下才显示（用 file:// 打开下载的 zip 时不显示）。"""
    return f'<a class="shelf" href="{esc(shelf)}" hidden>← 返回书架</a>' if shelf else ''


def chapter_html(book: Book, i: int, slug: str, paras: dict[str, tuple[Chapter, Para]] | None = None,
                 shelf: str = '') -> str:
    ch = book.chapters[i]
```

```python
            f'<nav class="toc" id="toc" aria-label="目录"><h2>目 录</h2><a href="index.html">书名页</a>{"".join(toc_links)}</nav>\n'
```

替换为：

```python
            f'<nav class="toc" id="toc" aria-label="目录">{shelf_link(shelf)}<h2>目 录</h2><a href="index.html">书名页</a>'
            f'{"".join(toc_links)}</nav>\n'
```

```python
def index_html(book: Book, slug: str) -> str:
```

替换为：

```python
def index_html(book: Book, slug: str, shelf: str = '') -> str:
```

`index_html` 里

```python
            + '<body>\n<main class="index">\n'
```

替换为：

```python
            + f'<body>\n<main class="index">\n{shelf_link(shelf)}'
```

```python
def render_book(book: Book, out_dir, slug: str) -> Path:
    out = Path(out_dir)
```

替换为：

```python
def render_book(book: Book, out_dir, slug: str, shelf: str = '') -> Path:
    """shelf：阅读页回书架的相对链接（网页模式）；空 = 离线模式，不加这个链接。"""
    out = Path(out_dir)
```

`render_book` 末尾

```python
        (out / f'{ch.id}.html').write_text(chapter_html(book, i, slug, paras), encoding='utf-8')
    (out / 'index.html').write_text(index_html(book, slug), encoding='utf-8')
```

替换为：

```python
        (out / f'{ch.id}.html').write_text(chapter_html(book, i, slug, paras, shelf), encoding='utf-8')
    (out / 'index.html').write_text(index_html(book, slug, shelf), encoding='utf-8')
```

`assets/reader.js`：在 `  // ---- 目录抽屉 ----` 这一行**前面**插入：

```javascript
  // ---- 网页模式：「返回书架」只在通过书搭子网页服务打开时显示（file:// 打开下载的 zip 时不显示）----
  if (location.protocol === 'http:' || location.protocol === 'https:') $$('a.shelf').forEach(a => { a.hidden = false; });

```

`assets/reader.css`：

```css
.toc a.cur { color: var(--ink); background: var(--bg); }
```

替换为（`!important` 是因为 `.toc a`、`.index a.shelf` 都设了 display，会盖过 `[hidden]`）：

```css
.toc a.cur { color: var(--ink); background: var(--bg); }
/* 网页模式的「返回书架」：reader.js 在 http(s) 下才去掉 hidden */
a.shelf[hidden] { display: none !important; }
.toc a.shelf { margin: -.4rem 0 1rem; color: var(--accent); }
.index a.shelf { display: inline-block; margin-bottom: 1.5rem; color: var(--accent); text-decoration: none; font-size: 14px; }
```

- [ ] **Step 7: 新建 pipeline.py**

```python
"""翻译流程，命令行和网页共用。

- prepare：解析 EPUB、全书分析（spaCy、候选短语、专名候选），不调用大模型；
- preview：把 prepare 的结果整理成可以存成 preview.json 的预览数据（章节清单、单章预估费用、解析信息）；
- run：翻译选中的章节，合并进已有的 book.json（按章节 id 替换），重新生成网页。

book.json 只保存已经翻完的章节（和命令行一样，`render` 命令可以直接用）；全书的章节清单在 preview.json 里。
"""
from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from .cost import SPREAD, estimate
from .ecdict import Dictionary
from .enrich import finalize
from .epub import Epub, EpubError
from .extract import extract
from .glossary import build_glossary, locate_names, translate_titles
from .llm import LLMSettings, make_llm
from .model import Book, Chapter
from .nlp import Candidate, analyze
from .phrases import PhraseIndex, load_list, unify_phrase_levels
from .render import render_book
from .translate import Report, make_batches, translate_book

PREVIEW_VERSION = 1
SHELF_HREF = '../../../'        # 网页模式下阅读页回书架的相对链接：/book/<编号>/read/xxx.html → /


@dataclass
class Prepared:
    book: Book                                   # 全书（所有章节；段落都是 status='new'）
    images: dict[str, bytes]
    cands: dict[str, Candidate]                  # 专名候选（全书）
    phrases: PhraseIndex
    has_phrase_list: bool


@dataclass
class RunResult:
    report: Report
    done: list[str] = field(default_factory=list)     # 这次翻完的章节 id（按书中顺序）
    stopped: bool = False                             # 是不是被 stop 停下的
    book: Book | None = None                          # 写进 book.json 的书（只含已翻完的章节）；什么都没写时为 None
    seconds: int = 0


def prepare(epub_path, data_dir, dic: Dictionary,
            on_parsed: Callable[[Book, bool], None] | None = None) -> Prepared:
    """解析 + 全书分析（约 20 秒）。on_parsed(book, 有没有短语表)：解析完、分析前回调（命令行在这里挑章节、打印提示）。"""
    ranks = load_list(Path(data_dir) / 'phrase-list.tsv')
    phrases = PhraseIndex(ranks, dic)
    book, images = extract(Epub.load(epub_path))
    if on_parsed is not None:
        on_parsed(book, bool(ranks))
    cands = analyze(book, phrases)          # 专名预扫看全书：试译几章和整本跑出来的术语表（也就是缓存键）一致
    return Prepared(book, images, cands, phrases, bool(ranks))


def title_count(book: Book) -> int:
    """要翻的章节标题和副标题个数（术语表、标题都按全书翻）。"""
    return sum(1 + bool(ch.subtitle) for ch in book.chapters)


def preview(prep: Prepared, settings: LLMSettings) -> dict:
    """可以存成 preview.json 的预览数据。单章费用 cost 只含正文（重模型）；light_cost 是术语表和章节标题
    （轻量模型，只在第一次翻译时花）。网页按所选章节的 cost 之和加 light_cost，再按 ±spread 显示区间。"""
    book = prep.book
    chapters = []
    for n, ch in enumerate(book.chapters, 1):
        one = estimate(book.model_copy(update={'chapters': [ch]}), settings)
        chapters.append({'n': n, 'id': ch.id, 'title': ch.title, 'subtitle': ch.subtitle,
                         'paras': one['paragraphs'], 'chars': one['chars'], 'batches': one['batches'],
                         'cost': one['cost_exact']})
    names, titles = len(prep.cands), title_count(book)
    light = estimate(book.model_copy(update={'chapters': []}), settings, names=names, titles=titles)
    refs = [r for ch in book.chapters for p in ch.paras for r in p.refs]
    return {'version': PREVIEW_VERSION, 'title': book.title, 'author': book.author, 'chapters': chapters,
            'skipped': [list(x) for x in book.skipped_docs], 'refs': len(refs),
            'dead_refs': sum(1 for r in refs if not r.target),
            'notes': sum(1 for ch in book.chapters for p in ch.paras if p.backref),
            'names': names, 'titles': titles, 'light_cost': light['cost_exact'],
            'estimate': estimate(book, settings, names=names, titles=titles), 'spread': SPREAD,
            'model': settings.model_heavy, 'model_light': settings.model_light,
            'has_phrase_list': prep.has_phrase_list}


def _load_stored(path: Path) -> Book | None:
    if not path.exists():
        return None
    try:
        return Book.load(path)
    except (ValueError, OSError) as e:
        raise RuntimeError(f'已有的 {path.name} 无法读取（{" ".join(str(e).split())[:200]}），'
                           f'请先删除它再重新翻译') from None


def _graft(book: Book, stored: Book) -> dict[str, tuple[str, str]]:
    """把已有 book.json 里各章的译文、词条接到新分析的书上（按段落 id，原文相同才接），
    返回 {章 id: (中文章名, 中文副标题)}。断句、词形、词性、候选短语都用新分析的结果。"""
    old_chapters = {ch.id: ch for ch in stored.chapters}
    titles: dict[str, tuple[str, str]] = {}
    for ch in book.chapters:
        old = old_chapters.get(ch.id)
        if old is None:
            continue
        titles[ch.id] = (old.title_zh, old.subtitle_zh)
        old_paras = {p.id: p for p in old.paras}
        for p in ch.paras:
            q = old_paras.get(p.id)
            if q is not None and q.kind == p.kind == 'text' and q.en == p.en:
                p.zh, p.notes, p.status = q.zh, q.notes, q.status
    return titles


def _complete(ch: Chapter) -> bool:
    return all(p.status != 'new' for p in ch.paras if p.kind == 'text')


def write_site(book: Book, images: dict[str, bytes], site_dir, slug: str, web: bool = False) -> Path:
    """生成阅读页，图片只写已翻章节用到的。web=True：整个目录重新生成（先写到旁边的临时目录再换过去），
    阅读页带「返回书架」链接。"""
    site = Path(site_dir)
    target = site.with_name(site.name + '.new') if web else site
    if web:
        shutil.rmtree(target, ignore_errors=True)
    (target / 'images').mkdir(parents=True, exist_ok=True)
    used = {p.src for ch in book.chapters for p in ch.paras if p.kind == 'image'}
    for src, blob in images.items():
        if src in used:
            (target / src).write_bytes(blob)
    render_book(book, target, slug, shelf=SHELF_HREF if web else '')
    if web:
        old = site.with_name(site.name + '.old')
        shutil.rmtree(old, ignore_errors=True)
        if site.exists():
            site.rename(old)
        target.rename(site)
        shutil.rmtree(old, ignore_errors=True)
    return site


def run(prep: Prepared, site_dir, book_json, chapter_ids: list[str], llm, dic: Dictionary, *, slug: str,
        workers: int, merge: bool = True, web: bool = False, progress: Callable[[dict], None] | None = None,
        stop: threading.Event | None = None, log: Callable[[str], None] | None = None) -> RunResult:
    """翻译 chapter_ids 里的章节，写 book.json 和阅读页。

    merge=True：先读已有的 book.json——第一次翻译时建好的术语表、已翻章节的标题译名直接复用，已翻章节保留，
    这次翻的章节按 id 替换。merge=False（命令行）：只写这次翻的章节。
    stop 置位后当前这一批翻完就停下：翻完的章节写入，没翻完的不写（原来有旧版本的保留旧版本）。
    progress(event)：event['stage'] 是 'glossary'（术语表和标题）、'translate'（每批翻完一次，带 chapter、batch、
    batches、done、total、usage）或 'render'。"""
    t0 = time.time()
    say = log or (lambda s: None)
    emit = progress or (lambda e: None)
    book_json = Path(book_json)
    book = prep.book
    stored = _load_stored(book_json) if merge else None
    stored_titles = _graft(book, stored) if stored is not None else {}
    ids = set(chapter_ids)
    chosen = [ch for ch in book.chapters if ch.id in ids]
    if not chosen:
        raise EpubError('没有找到要翻译的正文章节')

    say('统一专名译名、翻译章节标题…')
    emit({'stage': 'glossary', 'usage': llm.usage.to_dict()})
    book.glossary = dict(stored.glossary) if stored is not None else build_glossary(book, prep.cands, llm)
    if any(ch.id not in stored_titles for ch in chosen):
        translate_titles(book, llm)             # 全书一起翻（提示词不变，补翻时多半直接命中缓存）
    for ch in book.chapters:
        if ch.id in stored_titles:
            ch.title_zh, ch.subtitle_zh = stored_titles[ch.id]
    locate_names(book)

    backup = {ch.id: ch.model_copy(deep=True) for ch in chosen if ch.id in stored_titles}
    for ch in chosen:                           # 重翻已翻过的章节（补待翻段落）：从头来，靠缓存续上
        for p in ch.paras:
            if p.kind == 'text':
                p.zh, p.notes, p.status = '', [], 'new'
    total = sum(len(make_batches([p for p in ch.paras if p.kind == 'text'])) for ch in chosen)
    lock = threading.Lock()
    count = [0]

    def on_batch(ch: Chapter, i: int, n: int) -> None:
        with lock:
            count[0] += 1
            done = count[0]
        emit({'stage': 'translate', 'chapter': ch.id, 'title': ch.title, 'batch': i, 'batches': n,
              'done': done, 'total': total, 'usage': llm.usage.to_dict()})

    say('翻译正文…')
    report = translate_book(book.model_copy(update={'chapters': chosen}), llm, dic, workers,
                            stop=stop, progress=on_batch)
    done = [ch.id for ch in chosen if _complete(ch)]
    book.chapters = [backup.get(ch.id, ch) if ch.id in ids and ch.id not in done else ch for ch in book.chapters]
    keep = set(stored_titles) | set(done)
    result = RunResult(report=report, done=done, stopped=bool(stop is not None and stop.is_set()))
    site = book.model_copy(update={'chapters': [ch for ch in book.chapters if ch.id in keep]})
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
    result.seconds = round(time.time() - t0)
    return result


class _Pong(BaseModel):
    ok: bool


def ping(settings: LLMSettings, make=make_llm) -> tuple[bool, str]:
    """测试大模型连接（轻量模型，不走缓存），返回（是否正常, 中文说明）。"""
    t0 = time.time()
    r = make(settings, None).ask('light', '按要求回答。', '请回答 ok=true。', _Pong, max_tokens=1000, use_cache=False)
    if r is None:
        return False, '模型没有给出有效回答（可能被拒答或输出格式不对）'
    ok = bool(r.ok)
    return ok, (f'{"连接正常" if ok else "有回应但结果不对"}：{settings.model_light} @ '
                f'{settings.effective_base_url}，{time.time() - t0:.1f} 秒')
```

- [ ] **Step 8: cli.py 改用 pipeline**

导入部分

```python
import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from pydantic import BaseModel

from .cost import estimate
from .ecdict import Dictionary, fetch
from .enrich import finalize
from .epub import Epub, EpubError
from .extract import extract
from .glossary import build_glossary, locate_names, translate_titles
from .llm import LLMError, LLMSettings, make_llm
from .model import Book
from .nlp import analyze
from .phrases import PhraseIndex, fetch_list, load_list, unify_phrase_levels
from .render import render_book
from .translate import translate_book
```

替换为：

```python
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from .cost import estimate
from .ecdict import Dictionary, fetch
from .epub import EpubError
from .llm import LLMError, LLMSettings, make_llm
from .model import Book
from .phrases import fetch_list
from .pipeline import ping, prepare, run, title_count
from .render import render_book
```

把 `def _translate(a, data: Path, dic: Dictionary) -> int:` 到 `def cmd_render(a) -> int:` 之前的**整个函数**替换为：

```python
def _translate(a, data: Path, dic: Dictionary) -> int:
    if dic.legacy:
        print('提示：词库是旧版（缺牛津 3000 和柯林斯星级），cannot 这类没有词频名次的词会被当成超纲；'
              '运行 python -m readbuddy fetch-dict 重建（已下载的文件不会重新下载）', file=sys.stderr)
    chosen_ids: list[str] = []

    def parsed(book: Book, has_list: bool) -> None:
        if not has_list:
            print(f'提示：没有短语表 {data / "phrase-list.tsv"}，候选短语只用 ECDICT 和句法分析、短语级别全靠 AI；'
                  f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
        chosen = book.chapters
        if a.chapters:
            chosen = [book.chapters[i] for i in parse_chapters(a.chapters, len(book.chapters))]
        if not chosen:
            raise EpubError('没有找到要翻译的正文章节')
        chosen_ids[:] = [ch.id for ch in chosen]
        print(f'《{book.title}》共 {len(book.chapters)} 章（本次翻译 {len(chosen)} 章），正在分析英文…', file=sys.stderr)

    prep = prepare(a.epub, data, dic, on_parsed=parsed)
    book = prep.book
    chosen = [ch for ch in book.chapters if ch.id in chosen_ids]
    settings = LLMSettings.from_env()
    print_estimate(estimate(book.model_copy(update={'chapters': chosen}), settings, names=len(prep.cands),
                            titles=title_count(book)))
    if a.dry_run:
        for name, reason in book.skipped_docs:
            print(f'  跳过 {name}：{reason}', file=sys.stderr)
        refs = [r for ch in book.chapters for p in ch.paras for r in p.refs]
        notes = sum(1 for ch in book.chapters for p in ch.paras if p.backref)
        if refs or notes:
            dead = sum(1 for r in refs if not r.target)
            print(f'  脚注引用 {len(refs)} 处（其中 {dead} 处找不到注释）、注释 {notes} 条', file=sys.stderr)
        for n, ch in enumerate(book.chapters, 1):
            para1 = next((p.en for p in ch.paras if p.kind == 'text'), '')
            sub = f'（副标题：{ch.subtitle[:40]}）' if ch.subtitle else ''
            print(f'  {n}. {ch.title}{sub}　{para1[:50]}', file=sys.stderr)
        return 0
    if not a.yes:
        try:
            answer = input('开始翻译？[y/N] ')
        except EOFError:
            print('非交互环境，请加 --yes 直接开始', file=sys.stderr)
            return 1
        if answer.strip().lower() not in ('y', 'yes'):
            print('已取消', file=sys.stderr)
            return 0
    llm = make_llm(settings, data / 'llm-cache')
    slug = book_slug(a.epub, book.title)
    out = Path(a.out) if a.out else Path('out') / slug
    res = run(prep, out, out / 'book.json', chosen_ids, llm, dic, slug=slug, workers=settings.max_workers,
              merge=False, log=lambda s: print(s, file=sys.stderr))
    report = res.report
    u = llm.usage
    summary = {'seconds': res.seconds, 'usage': u.to_dict(), 'pending': report.pending,
               'suspect': report.suspect, 'blocked': report.blocked}
    (out / 'report.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'完成：用时 {summary["seconds"]} 秒；调用 {u.calls} 次（缓存命中 {u.cached}）；'
          f'输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；约 ${u.cost:.2f}', file=sys.stderr)
    if report.pending:
        print(f'待翻译 {len(report.pending)} 段（其中被审核拦截 {len(report.blocked)} 段）：'
              f'{", ".join(report.pending[:20])}{" …" if len(report.pending) > 20 else ""}'
              f'。重跑同一条命令会自动补上。', file=sys.stderr)
    if report.suspect:
        print(f'译文长度可疑 {len(report.suspect)} 段：{", ".join(report.suspect[:20])}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0
```

把整个 `cmd_ping`

```python
def cmd_ping() -> int:
    class Pong(BaseModel):
        ok: bool
    settings = LLMSettings.from_env()
    t0 = time.time()
    r = make_llm(settings, None).ask('light', '按要求回答。', '请回答 ok=true。', Pong, max_tokens=1000, use_cache=False)
    if r is None:
        print('模型没有给出有效回答（可能被拒答或输出格式不对）', file=sys.stderr)
        return 1
    print(f'{"连接正常" if r and r.ok else "有回应但结果不对"}：{settings.model_light} @ '
          f'{settings.effective_base_url}，{time.time() - t0:.1f} 秒', file=sys.stderr)
    return 0 if r and r.ok else 1
```

替换为：

```python
def cmd_ping() -> int:
    ok, msg = ping(LLMSettings.from_env(), make_llm)
    print(msg, file=sys.stderr)
    return 0 if ok else 1
```

- [ ] **Step 9: 运行测试**

Run: `./dev pytest -q tests/test_pipeline.py tests/test_translate.py tests/test_cost.py tests/test_render.py tests/test_cli.py 2>&1 | tail -1 && ./dev pytest -q 2>&1 | tail -1`
Expected: 全过；全量 `288 passed`（新增 14 个：pipeline 10、translate 2、cost 1、render 1）。`git diff --stat tests/test_cli.py` 为空。

- [ ] **Step 10: 命令行回归（不花钱）**

Run: `./dev python -m readbuddy translate books/war-diary.epub --chapters 17 --dry-run 2>&1 | head -3`
Expected: 和改动前一样依次打印「《You Don't Know What War Is》共 61 章（本次翻译 1 章），正在分析英文…」和「预估：1 章 / 31 段 …」，没有 Traceback。

- [ ] **Step 11: 提交**

```bash
git add docker/Dockerfile.dev src/readbuddy/pipeline.py src/readbuddy/translate.py src/readbuddy/cost.py src/readbuddy/render.py \
  src/readbuddy/assets/reader.js src/readbuddy/assets/reader.css src/readbuddy/cli.py \
  tests/test_pipeline.py tests/test_translate.py tests/test_cost.py tests/test_render.py
git commit -m "feat: 翻译流程抽成 pipeline（prepare/preview/run，分次翻译合并、暂停、进度），命令行改用它

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 书架存储（编号、meta、封面、删除、打包）

**Files:**
- Create: `src/readbuddy/web/__init__.py`、`src/readbuddy/web/store.py`
- Modify: `tests/helpers.py`（`make_epub` 支持封面）
- Test: `tests/test_web_store.py`（新）

**Interfaces:**
- Consumes: `cli.slugify`、`epub.Epub`、`epub.NS`。
- Produces: `store.ID_RE`、`store.MAX_ID = 60`、`store.COVER_TYPES`、`store.BUSY = ('queued', 'preparing', 'running')`；`find_cover(ep) -> tuple[str, bytes] | None`（扩展名, 内容）；`new_meta(bid, title, author, filename, cover) -> dict`（键：id、title、author、filename、cover、created、status='preparing'、kind='analyze'、message、chapters、progress、done、total、usage{calls,input_tokens,output_tokens,cost}）。
- Produces: `Store(data_dir)`：`root`（= data/books）、`path(bid, name='') -> Path`（编号不合法抛 KeyError）、`exists(bid)`、`new_id(title, filename) -> str`、`create(tmp_epub, filename) -> dict`、`read_meta(bid)`（不存在抛 KeyError）、`write_meta`、`update(bid, **kw) -> dict`、`add_usage(bid, usage) -> dict`、`read_preview(bid) -> dict | None`、`write_preview(bid, pv)`、`list() -> list[dict]`（新的在前）、`mark_interrupted() -> list[str]`、`delete(bid)`、`cover(bid) -> Path | None`、`site_dir(bid) -> Path`、`zip_site(bid) -> bytes | None`。
- Produces（测试用）：`helpers.make_epub(..., cover='', cover_style='epub3')`。

- [ ] **Step 1: helpers.make_epub 支持封面**

`tests/helpers.py` 里

```python
def make_epub(path: Path, docs: dict[str, str], toc: list[tuple[str, str]], title: str = 'Test Book',
              author: str = 'Jane Doe', images: dict[str, bytes] | None = None) -> Path:
    """docs：文件名 → <body> 里的 HTML（按 spine 顺序）；toc：[(标签, href)]，href 相对 OEBPS/。"""
    images = images or {}
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine = []
    for i, name in enumerate(docs):
        manifest.append(f'<item id="d{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="d{i}"/>')
    for i, name in enumerate(images):
        manifest.append(f'<item id="i{i}" href="{name}" media-type="image/png"/>')
```

替换为：

```python
def make_epub(path: Path, docs: dict[str, str], toc: list[tuple[str, str]], title: str = 'Test Book',
              author: str = 'Jane Doe', images: dict[str, bytes] | None = None, cover: str = '',
              cover_style: str = 'epub3') -> Path:
    """docs：文件名 → <body> 里的 HTML（按 spine 顺序）；toc：[(标签, href)]，href 相对 OEBPS/。
    cover：images 里哪张是封面；cover_style='epub3' 用 properties="cover-image"，'epub2' 用 <meta name="cover">。"""
    images = images or {}
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine = []
    for i, name in enumerate(docs):
        manifest.append(f'<item id="d{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="d{i}"/>')
    cover_meta = ''
    for i, name in enumerate(images):
        mt = 'image/jpeg' if name.endswith('.jpg') else 'image/svg+xml' if name.endswith('.svg') else 'image/png'
        props = ' properties="cover-image"' if name == cover and cover_style == 'epub3' else ''
        manifest.append(f'<item id="i{i}" href="{name}" media-type="{mt}"{props}/>')
        if name == cover and cover_style == 'epub2':
            cover_meta = f'<meta name="cover" content="i{i}"/>'
```

同一个函数里

```python
           f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language></metadata>'
```

替换为：

```python
           f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language>{cover_meta}</metadata>'
```

- [ ] **Step 2: 写失败的测试**

新建 `tests/test_web_store.py`：

```python
"""网页书架存储：编号、封面、meta、删除、打包。"""
import io
import os
import zipfile

import pytest
from helpers import make_epub

from readbuddy.epub import Epub
from readbuddy.web.store import Store, find_cover

DOC = {'a.xhtml': '<h2>One</h2><p>Hello there.</p>'}


def _upload(store, tmp_path, name='x.epub', **kw):
    src = make_epub(tmp_path / f'src-{len(os.listdir(tmp_path))}.epub', DOC, [('One', 'a.xhtml')], **kw)
    tmp = store.root / '.upload-test.part'
    tmp.write_bytes(src.read_bytes())
    return store.create(tmp, name)


def test_ids_from_title_and_dedupe(tmp_path):
    s = Store(tmp_path / 'data')
    assert _upload(s, tmp_path, title='The War Diary')['id'] == 'the-war-diary'
    assert _upload(s, tmp_path, title='The War Diary')['id'] == 'the-war-diary-2'
    assert _upload(s, tmp_path, title='The War Diary')['id'] == 'the-war-diary-3'
    assert _upload(s, tmp_path, 'My File.epub', title='战时日记')['id'] == 'my-file'      # 书名没有英文：用文件名
    assert _upload(s, tmp_path, '日记.epub', title='日记')['id'] == 'book'
    long = _upload(s, tmp_path, title='A' * 100)['id']
    assert long == 'a' * 60
    assert not list(s.root.glob('*.part'))


def test_meta_fields_and_update(tmp_path):
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path, 'evil/../name.epub', title='T', author='Jane')
    assert (m['title'], m['author'], m['filename'], m['status'], m['kind']) == ('T', 'Jane', 'name.epub', 'preparing', 'analyze')
    assert s.path(m['id'], 'source.epub').is_file()
    s.update(m['id'], status='ready', total=3)
    s.add_usage(m['id'], {'calls': 2, 'input_tokens': 10, 'output_tokens': 5, 'cost': 0.25, 'cached': 9})
    s.add_usage(m['id'], {'calls': 1, 'cost': 0.5})
    m2 = s.read_meta(m['id'])
    assert m2['status'] == 'ready' and m2['total'] == 3
    assert m2['usage'] == {'calls': 3, 'input_tokens': 10, 'output_tokens': 5, 'cost': 0.75}
    assert [x['id'] for x in s.list()] == [m['id']]


@pytest.mark.parametrize('bad', ['', '../x', 'A', 'a/b', 'a_b', '-a', 'a' * 70, 'a..b', None])
def test_bad_ids_rejected(tmp_path, bad):
    s = Store(tmp_path / 'data')
    with pytest.raises(KeyError):
        s.path(bad)
    assert not s.exists(bad)


def test_read_meta_missing_book(tmp_path):
    with pytest.raises(KeyError):
        Store(tmp_path / 'data').read_meta('nope')


@pytest.mark.parametrize('style', ['epub3', 'epub2'])
def test_cover_found(tmp_path, style):
    epub = make_epub(tmp_path / 'c.epub', DOC, [], images={'img/c.jpg': b'JPG', 'img/b.png': b'PNG'},
                     cover='img/c.jpg', cover_style=style)
    assert find_cover(Epub.load(epub)) == ('jpg', b'JPG')
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path, images={'img/c.jpg': b'JPG'}, cover='img/c.jpg', cover_style=style)
    assert m['cover'] == 'cover.jpg' and s.cover(m['id']).read_bytes() == b'JPG'


def test_no_cover_and_svg_ignored(tmp_path):
    assert find_cover(Epub.load(make_epub(tmp_path / 'n.epub', DOC, [], images={'img/a.png': b'P'}))) is None
    svg = make_epub(tmp_path / 's.epub', DOC, [], images={'img/c.svg': b'<svg/>'}, cover='img/c.svg')
    assert find_cover(Epub.load(svg)) is None
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path)
    assert m['cover'] == '' and s.cover(m['id']) is None


def test_mark_interrupted(tmp_path):
    s = Store(tmp_path / 'data')
    ids = [_upload(s, tmp_path, title=f'B{i}')['id'] for i in range(5)]
    for bid, st in zip(ids, ['queued', 'preparing', 'running', 'paused', 'done']):
        s.update(bid, status=st)
    assert sorted(s.mark_interrupted()) == sorted(ids[:3])
    assert [s.read_meta(b)['status'] for b in ids] == ['interrupted'] * 3 + ['paused', 'done']


def test_zip_site_skips_symlinks_and_delete(tmp_path):
    s = Store(tmp_path / 'data')
    bid = _upload(s, tmp_path)['id']
    assert s.zip_site(bid) is None                                    # 还没有阅读页
    site = s.site_dir(bid)
    (site / 'assets').mkdir(parents=True)
    (site / 'index.html').write_text('<p>i</p>')
    (site / 'assets' / 'reader.js').write_text('//')
    secret = tmp_path / 'secret.txt'
    secret.write_text('secret')
    os.symlink(secret, site / 'leak.txt')
    os.symlink(tmp_path, site / 'leakdir')
    z = zipfile.ZipFile(io.BytesIO(s.zip_site(bid)))
    assert sorted(z.namelist()) == [f'{bid}/assets/reader.js', f'{bid}/index.html']
    s.delete(bid)
    assert not s.path(bid).exists() and secret.exists() and s.list() == []
    with pytest.raises(KeyError):
        s.delete(bid)
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest -q tests/test_web_store.py 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'readbuddy.web'`。

- [ ] **Step 4: 实现**

新建 `src/readbuddy/web/__init__.py`：

```python
"""网页界面：FastAPI 后端、后台任务队列、书架存储。"""
```

新建 `src/readbuddy/web/store.py`：

```python
"""书架存储：每本书一个目录 data/books/<编号>/。

    source.epub     原书（上传后不再改动）
    meta.json       书名、作者、封面文件名、上传时间、累计用量、各章翻译情况、最近一次任务的状态和进度
    preview.json    全书分析的结果（章节清单、单章预估费用、解析信息），pipeline.preview 生成
    book.json       已翻译的章节（pipeline.run 写）
    site/           阅读页（pipeline.run 整个重新生成）
    cover.<扩展名>   封面图（能找到才有）

编号只允许 [a-z0-9-]（由书名或文件名生成，不直接用用户给的文件名当路径），所有路径都先校验编号。
meta.json 的读改写都在锁里做，写入用「临时文件 + 替换」，后台任务线程和请求线程可以同时用。
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

from ..cli import slugify
from ..epub import NS, Epub

ID_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$')
MAX_ID = 60
COVER_TYPES = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'image/webp': 'webp'}   # 不收 SVG（可带脚本）
BUSY = ('queued', 'preparing', 'running')         # 后台任务还没结束（重启后改成 interrupted）


def find_cover(ep: Epub) -> tuple[str, bytes] | None:
    """封面：先找 OPF 里 properties 含 cover-image 的图片，再找 EPUB 2 的 <meta name="cover">；都没有返回 None。"""
    items = [i for i in ep.manifest() if i.media_type in COVER_TYPES and i.path in ep.files]
    hit = next((i for i in items if 'cover-image' in i.properties), None)
    if hit is None:
        meta = ep.opf.find("opf:metadata/opf:meta[@name='cover']", NS)
        cid = meta.get('content') if meta is not None else None
        hit = next((i for i in items if cid and i.id == cid), None)
    return (COVER_TYPES[hit.media_type], ep.files[hit.path]) if hit is not None else None


def new_meta(bid: str, title: str, author: str, filename: str, cover: str) -> dict:
    return {'id': bid, 'title': title, 'author': author, 'filename': filename, 'cover': cover,
            'created': time.time(), 'status': 'preparing', 'kind': 'analyze', 'message': '',
            'chapters': [],               # 最近一次翻译任务还没翻完的章节 id（继续时用）
            'progress': {},               # 最近一次任务的进度（pipeline.run 的 progress 事件）
            'done': {},                   # 已翻译的章节：章 id → 待补段落数
            'total': 0,                   # 全书章节数（分析完填）
            'usage': {'calls': 0, 'input_tokens': 0, 'output_tokens': 0, 'cost': 0.0}}


class Store:
    def __init__(self, data_dir):
        self.root = Path(data_dir) / 'books'
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # ---------- 路径 ----------

    def path(self, bid: str, name: str = '') -> Path:
        """书目录（或其中的文件）。编号不合法时抛 KeyError；name 只由程序给出，不接受用户输入。"""
        if not isinstance(bid, str) or not ID_RE.match(bid):
            raise KeyError(bid)
        return self.root / bid / name if name else self.root / bid

    def exists(self, bid: str) -> bool:
        try:
            return self.path(bid, 'meta.json').exists()
        except KeyError:
            return False

    def new_id(self, title: str, filename: str) -> str:
        """书名的 slug（书名全是中文等时用文件名，再不行用 book），截到 60 字符；重名加 -2、-3……
        建好空目录占住编号（调用方要在同一把锁里写 meta）。"""
        base = ''
        for name in (title, Path(filename or '').stem):
            s = slugify(name)
            if s != 'book':
                base = s
                break
        base = (base or 'book')[:MAX_ID].strip('-') or 'book'
        with self._lock:
            bid, n = base, 1
            while (self.root / bid).exists():
                n += 1
                bid = f'{base}-{n}'
            (self.root / bid).mkdir()
            return bid

    # ---------- 新书 ----------

    def create(self, tmp_epub: Path, filename: str) -> dict:
        """tmp_epub：已经存到 books/ 下的临时文件（调用方已用 Epub.load 和 extract 校验过）。
        移成 source.epub、抽出封面、写 meta.json，返回 meta。"""
        ep = Epub.load(tmp_epub)
        with self._lock:
            bid = self.new_id(ep.title, filename)
            os.replace(tmp_epub, self.path(bid, 'source.epub'))
            cover = ''
            found = find_cover(ep)
            if found:
                cover = f'cover.{found[0]}'
                self.path(bid, cover).write_bytes(found[1])
            clean = re.sub(r'[\x00-\x1f/\\]', '_', os.path.basename(filename or 'book.epub'))[:200]
            meta = new_meta(bid, ep.title or Path(clean).stem, ep.author, clean, cover)
            self.write_meta(bid, meta)
            return meta

    # ---------- meta.json / JSON 文件 ----------

    def _write_json(self, path: Path, obj) -> None:
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)

    def read_meta(self, bid: str) -> dict:
        """读 meta.json；书不存在时抛 KeyError。"""
        p = self.path(bid, 'meta.json')
        with self._lock:
            try:
                return json.loads(p.read_text(encoding='utf-8'))
            except FileNotFoundError:
                raise KeyError(bid) from None

    def write_meta(self, bid: str, meta: dict) -> None:
        with self._lock:
            self._write_json(self.path(bid, 'meta.json'), meta)

    def update(self, bid: str, **kw) -> dict:
        """在锁里读、改、写 meta.json，返回改后的 meta。"""
        with self._lock:
            meta = self.read_meta(bid)
            meta.update(kw)
            self.write_meta(bid, meta)
            return meta

    def add_usage(self, bid: str, usage: dict) -> dict:
        """把一次任务的用量累加进 meta.json。"""
        with self._lock:
            meta = self.read_meta(bid)
            u = meta.setdefault('usage', {})
            for k in ('calls', 'input_tokens', 'output_tokens', 'cost'):
                u[k] = round(u.get(k, 0) + usage.get(k, 0), 6)
            self.write_meta(bid, meta)
            return meta

    def read_preview(self, bid: str) -> dict | None:
        p = self.path(bid, 'preview.json')
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            return None

    def write_preview(self, bid: str, preview: dict) -> None:
        self._write_json(self.path(bid, 'preview.json'), preview)

    def list(self) -> list[dict]:
        """所有书的 meta，新上传的在前。读不了的目录跳过。"""
        out = []
        for d in self.root.iterdir():
            if d.is_dir() and ID_RE.match(d.name):
                try:
                    out.append(self.read_meta(d.name))
                except (KeyError, ValueError, OSError):
                    continue
        return sorted(out, key=lambda m: m.get('created', 0), reverse=True)

    def mark_interrupted(self) -> list[str]:
        """服务启动时调用：状态还是「排队 / 分析 / 翻译中」的书都改成 interrupted，返回这些编号。"""
        hit = []
        for m in self.list():
            if m.get('status') in BUSY:
                self.update(m['id'], status='interrupted', message='服务重启时任务还没完成，点「继续」接着做')
                hit.append(m['id'])
        return hit

    # ---------- 删除、封面、打包 ----------

    def delete(self, bid: str) -> None:
        with self._lock:
            d = self.path(bid)
            if d.is_symlink() or not d.is_dir():
                raise KeyError(bid)
            shutil.rmtree(d)

    def cover(self, bid: str) -> Path | None:
        name = self.read_meta(bid).get('cover', '')
        if not re.fullmatch(r'cover\.(jpg|png|gif|webp)', name or ''):
            return None
        p = self.path(bid, name)
        return p if p.is_file() and not p.is_symlink() else None

    def site_dir(self, bid: str) -> Path:
        return self.path(bid, 'site')

    def zip_site(self, bid: str) -> bytes | None:
        """site/ 打包成 zip（包里的顶层目录是编号）；不跟随软链接；还没有阅读页时返回 None。"""
        site = self.site_dir(bid)
        if not (site / 'index.html').is_file():
            return None
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for dirpath, dirnames, filenames in os.walk(site, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if not os.path.islink(os.path.join(dirpath, d)))
                for f in sorted(filenames):
                    full = os.path.join(dirpath, f)
                    if os.path.islink(full) or not os.path.isfile(full):
                        continue
                    z.write(full, f'{bid}/{os.path.relpath(full, site)}')
        return buf.getvalue()
```

- [ ] **Step 5: 运行测试**

Run: `./dev pytest -q tests/test_web_store.py 2>&1 | tail -1 && ./dev pytest -q 2>&1 | tail -1`
Expected: `17 passed`；全量 `305 passed`。

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/web/__init__.py src/readbuddy/web/store.py tests/helpers.py tests/test_web_store.py
git commit -m "feat: 网页书架存储（编号、meta、封面、删除、打包 zip）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: 任务队列（工作线程、分析 / 翻译 / 重建词库、暂停和继续、出错、中断）

**Files:**
- Create: `src/readbuddy/web/jobs.py`
- Modify: `tests/helpers.py`（网页测试用的小书和 `web_responder`）
- Test: `tests/test_web_jobs.py`（新）

**Interfaces:**
- Consumes: `pipeline.prepare / preview / run`、`Store`、`ecdict.Dictionary / fetch`、`phrases.fetch_list`、`llm.make_llm / LLMSettings / LLMError`、`epub.EpubError`。
- Produces: `jobs.RESUMABLE = ('paused', 'interrupted', 'error')`、`jobs.DICT_JOB = ''`；`Job(book_id, kind, chapters=[], stop=Event())`，kind ∈ analyze / translate / rebuild-dict。
- Produces: `JobQueue(store, data_dir, *, llm_factory=make_llm, settings_factory=LLMSettings.from_env, start=True)`：`start()`、`close(timeout=30)`、`run_pending()`、`busy(bid) -> bool`、`position(bid) -> int`、`stopping(bid) -> bool`、`submit_analyze(bid)`、`submit_translate(bid, chapters)`、`submit_rebuild_dict() -> bool`、`pause(bid) -> 'paused' | 'stopping' | 'idle'`、`resume(bid) -> bool`、`dict_status: {'state': idle|queued|running|done|error, 'message': str}`。
- meta.json 由 jobs 写的字段：status、kind、message、chapters（没翻完的已选章节）、progress（最近的 progress 事件；任务结束时 usage 是本次任务的用量）、done（章 id → 待补段落数）、total、usage（累计）。
- Produces（测试用）：`helpers.WEB_ZH`、`WEB_BODY`、`WEB_TOC`、`web_responder(tier, content, schema, use_cache)`。

- [ ] **Step 1: helpers 加网页测试用的小书**

`tests/helpers.py` 末尾追加：

```python
# ---------- 网页界面测试用：三章的小书 + 假大模型的回答 ----------
WEB_ZH = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'
WEB_BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged, that Mr. Bennet went to London '
            'with a good fortune.</p><p>She was putting down roots.</p>'
            '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>'
            '<h2 id="ch3">CHAPTER III.</h2><p>Mr. Bennet went home at last.</p>')
WEB_TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]


def web_responder(tier, content, schema, use_cache):
    """术语表、标题、正文都给出合格的回答（正文每段一个词条 universally）。"""
    from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
    from readbuddy.translate import BatchOut, NoteOut, ParaOut
    if schema is NamesOut:
        return NamesOut(items=[NameOut(term=t, is_name=True, zh='某名', note='')
                               for t in re.findall(r'^(.+?) ｜ \d+ ｜', content, re.M)])
    if schema is TitlesOut:
        return TitlesOut(items=[TitleOut(id=i, zh=f'第{i[1:]}章') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
    return BatchOut(paras=[ParaOut(id=i, zh=WEB_ZH, notes=[NoteOut(text='universally', lemma='universally',
                                                                   kind='word', gloss='普遍地')])
                           for i in IDS.findall(content)])
```

- [ ] **Step 2: 写失败的测试**

新建 `tests/test_web_jobs.py`：

```python
"""后台任务队列：分析、翻译、暂停和继续、出错、重启后中断、工作线程能停下。"""
import time

import pytest
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder

from readbuddy.llm import LLMError, LLMSettings
from readbuddy.model import Book
from readbuddy.translate import BatchOut
from readbuddy.web.jobs import JobQueue
from readbuddy.web.store import Store

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)


@pytest.fixture
def env(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    store = Store(data)
    src = make_epub(tmp_path / 'b.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title='Test Book')
    tmp = store.root / '.upload.part'
    tmp.write_bytes(src.read_bytes())
    bid = store.create(tmp, 'b.epub')['id']
    llms = []

    def factory(settings, cache_dir):
        llm = FakeLLM(env.responder)
        llm.usage.calls, llm.usage.cost = 3, 0.25                        # 假装花了钱：看累计用量
        llms.append(llm)
        return llm

    class Env:
        pass
    env = Env()
    env.data, env.store, env.bid, env.llms, env.responder = data, store, bid, llms, web_responder
    env.q = JobQueue(store, data, llm_factory=factory, settings_factory=lambda: SETTINGS, start=False)
    return env


def _analyzed(env):
    env.q.submit_analyze(env.bid)
    env.q.run_pending()
    return env.store.read_meta(env.bid)


def test_analyze_writes_preview(env):
    assert env.store.read_meta(env.bid)['status'] == 'preparing'
    meta = _analyzed(env)
    assert meta['status'] == 'ready' and meta['total'] == 3
    pv = env.store.read_preview(env.bid)
    assert [c['id'] for c in pv['chapters']] == ['c1', 'c2', 'c3'] and pv['estimate']['cost_usd'] is not None
    assert env.llms == []                                         # 分析不调用大模型


def test_translate_done_with_usage_and_progress(env):
    _analyzed(env)
    env.q.submit_translate(env.bid, ['c1', 'c3'])
    assert env.store.read_meta(env.bid)['status'] == 'queued' and env.q.position(env.bid) == 1
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'done' and meta['chapters'] == [] and meta['done'] == {'c1': 0, 'c3': 0}
    assert meta['usage'] == {'calls': 3, 'input_tokens': 0, 'output_tokens': 0, 'cost': 0.25}
    assert meta['progress']['stage'] == 'render' and 'usage' in meta['progress']
    assert [c.id for c in Book.load(env.store.path(env.bid, 'book.json')).chapters] == ['c1', 'c3']
    assert (env.store.site_dir(env.bid) / 'c3.html').exists()


def test_pause_then_resume(env):
    _analyzed(env)

    def pausing(tier, content, schema, use_cache):
        if schema is BatchOut and env.q.pause(env.bid) != 'stopping':
            raise AssertionError('正在翻译的任务应该返回 stopping')
        return web_responder(tier, content, schema, use_cache)
    env.responder = pausing
    env.q.submit_translate(env.bid, ['c1', 'c2', 'c3'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'paused' and meta['chapters'] == ['c2', 'c3'] and meta['done'] == {'c1': 0}
    env.responder = web_responder
    assert env.q.resume(env.bid)
    assert env.store.read_meta(env.bid)['status'] == 'queued'
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'done' and set(meta['done']) == {'c1', 'c2', 'c3'}
    assert not env.q.resume(env.bid)                              # 已完成的书没有可继续的


def test_pause_queued_job_cancels_it(env):
    _analyzed(env)
    env.q.submit_translate(env.bid, ['c1'])
    assert env.q.pause(env.bid) == 'paused' and not env.q.busy(env.bid)
    assert env.store.read_meta(env.bid)['status'] == 'paused'
    env.q.run_pending()
    assert env.llms == []
    assert env.q.pause(env.bid) == 'idle'


def test_llm_error_sets_error_and_can_retry(env):
    _analyzed(env)
    env.responder = lambda *a: LLMError('401 令牌无效')
    env.q.submit_translate(env.bid, ['c1'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'error' and '401 令牌无效' in meta['message'] and meta['chapters'] == ['c1']
    env.responder = web_responder
    assert env.q.resume(env.bid)
    env.q.run_pending()
    assert env.store.read_meta(env.bid)['status'] == 'done'


def test_pending_paragraphs_count_as_done(env):
    _analyzed(env)
    env.responder = lambda t, c, s, u: None if s is BatchOut else web_responder(t, c, s, u)
    env.q.submit_translate(env.bid, ['c2'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'done' and meta['done'] == {'c2': 1} and '1 段' in meta['message']


def test_broken_source_reports_error(env):
    env.store.path(env.bid, 'source.epub').write_bytes(b'not a zip')
    env.q.submit_analyze(env.bid)
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'error' and meta['message'].startswith('无法读取这本书：')


def test_resume_interrupted_analysis(env):
    env.store.mark_interrupted()
    assert env.store.read_meta(env.bid)['status'] == 'interrupted'
    assert env.q.resume(env.bid)
    env.q.run_pending()
    assert env.store.read_meta(env.bid)['status'] == 'ready'


def test_rebuild_dict(env, monkeypatch):
    import readbuddy.web.jobs as jobs
    calls = []
    monkeypatch.setattr(jobs, 'fetch', lambda d: calls.append('ecdict'))
    monkeypatch.setattr(jobs, 'fetch_list', lambda d: calls.append('phrases'))
    assert env.q.submit_rebuild_dict() and not env.q.submit_rebuild_dict()
    assert env.q.dict_status['state'] == 'queued'
    env.q.run_pending()
    assert calls == ['ecdict', 'phrases'] and env.q.dict_status['state'] == 'done'
    monkeypatch.setattr(jobs, 'fetch', lambda d: (_ for _ in ()).throw(RuntimeError('下载 ECDICT 失败')))
    env.q.submit_rebuild_dict()
    env.q.run_pending()
    assert env.q.dict_status == {'state': 'error', 'message': '下载 ECDICT 失败'}


def test_worker_thread_runs_and_stops(env):
    env.q.start()
    try:
        env.q.submit_analyze(env.bid)
        for _ in range(300):
            if env.store.read_meta(env.bid)['status'] == 'ready':
                break
            time.sleep(0.05)
        assert env.store.read_meta(env.bid)['status'] == 'ready'
    finally:
        env.q.close()
    assert env.q._thread is None
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest -q tests/test_web_jobs.py 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'readbuddy.web.jobs'`。

- [ ] **Step 4: 实现 jobs.py**

```python
"""后台任务队列：一个工作线程 + 先进先出队列，同一时间只做一件事（分析一本书、翻译一本书或重建词库）。

书的状态（meta.json 的 status）：
- preparing：分析中（上传后的分析任务，或翻译任务开头重新跑一遍 prepare）；
- queued：翻译任务在排队；running：翻译中；
- ready：分析完、还没翻译；done：这次选的章节都翻完了；paused：已暂停；
- error：出错（message 是中文原因）；interrupted：服务重启时任务还没跑完。
kind 是最近一次任务的种类（analyze / translate），「继续」按它重新入队。

进度（pipeline.run 的 progress 事件）写进 meta.json 的 progress，网页每 2 秒读一次。
测试里用 JobQueue(start=False) + run_pending() 在当前线程同步执行，不留线程。
"""
from __future__ import annotations

import threading
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..ecdict import Dictionary, fetch
from ..epub import EpubError
from ..llm import LLMError, LLMSettings, make_llm
from ..phrases import fetch_list
from ..pipeline import prepare, preview, run
from .store import Store

RESUMABLE = ('paused', 'interrupted', 'error')
DICT_JOB = ''                       # 重建词库任务的 book_id


@dataclass
class Job:
    book_id: str                    # 重建词库时为 DICT_JOB
    kind: str                       # analyze / translate / rebuild-dict
    chapters: list[str] = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)


class JobQueue:
    def __init__(self, store: Store, data_dir, *, llm_factory: Callable = make_llm,
                 settings_factory: Callable[[], LLMSettings] = LLMSettings.from_env, start: bool = True):
        self.store, self.data = store, Path(data_dir)
        self.llm_factory, self.settings_factory = llm_factory, settings_factory
        self._cv = threading.Condition()
        self._queue: deque[Job] = deque()
        self._current: Job | None = None
        self._closed = False
        self._thread: threading.Thread | None = None
        self.dict_status = {'state': 'idle', 'message': ''}      # 重建词库：idle / queued / running / done / error
        if start:
            self.start()

    # ---------- 线程 ----------

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name='readbuddy-jobs', daemon=True)
            self._thread.start()

    def close(self, timeout: float = 30) -> None:
        """停下工作线程：正在翻译的任务按「暂停」处理（当前这一批翻完就停）。"""
        with self._cv:
            self._closed = True
            if self._current is not None:
                self._current.stop.set()
            self._cv.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._queue and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                job = self._queue.popleft()
                self._current = job
            try:
                self._execute(job)
            finally:
                with self._cv:
                    self._current = None

    def run_pending(self) -> None:
        """在当前线程里把队列里的任务按顺序做完（测试用；不和工作线程同时用）。"""
        while True:
            with self._cv:
                if not self._queue:
                    return
                job = self._queue.popleft()
                self._current = job
            try:
                self._execute(job)
            finally:
                with self._cv:
                    self._current = None

    # ---------- 入队、暂停、继续 ----------

    def _push(self, job: Job) -> None:
        with self._cv:
            self._queue.append(job)
            self._cv.notify_all()

    def busy(self, bid: str) -> bool:
        """这本书有任务在排队或正在做。"""
        with self._cv:
            return (self._current is not None and self._current.book_id == bid) or any(j.book_id == bid for j in self._queue)

    def position(self, bid: str) -> int:
        """排在第几个（0 = 正在做或不在队列里）。"""
        with self._cv:
            for i, j in enumerate(self._queue, 1):
                if j.book_id == bid:
                    return i + (self._current is not None)
            return 0

    def stopping(self, bid: str) -> bool:
        with self._cv:
            return self._current is not None and self._current.book_id == bid and self._current.stop.is_set()

    def submit_analyze(self, bid: str) -> None:
        self.store.update(bid, status='preparing', kind='analyze', message='', progress={})
        self._push(Job(bid, 'analyze'))

    def submit_translate(self, bid: str, chapters: list[str]) -> None:
        self.store.update(bid, status='queued', kind='translate', chapters=list(chapters), message='', progress={})
        self._push(Job(bid, 'translate', list(chapters)))

    def submit_rebuild_dict(self) -> bool:
        """重建词库入队；已经在排队或正在做时返回 False。"""
        with self._cv:
            if self.dict_status['state'] in ('queued', 'running'):
                return False
            self.dict_status = {'state': 'queued', 'message': ''}
        self._push(Job(DICT_JOB, 'rebuild-dict'))
        return True

    def pause(self, bid: str) -> str:
        """排队中的任务直接取消（状态 paused）；正在做的任务设置停止标志，等当前这一批翻完再变成 paused。
        返回 'paused'、'stopping' 或 'idle'（没有任务）。"""
        with self._cv:
            for j in list(self._queue):
                if j.book_id == bid:
                    self._queue.remove(j)
                    self.store.update(bid, status='paused', message='')
                    return 'paused'
            if self._current is not None and self._current.book_id == bid:
                self._current.stop.set()
                return 'stopping'
        return 'idle'

    def resume(self, bid: str) -> bool:
        """暂停、中断、出错的书重新入队：翻译任务用还没翻完的已选章节，分析任务重新分析。"""
        meta = self.store.read_meta(bid)
        if self.busy(bid) or meta.get('status') not in RESUMABLE:
            return False
        if meta.get('kind') == 'translate' and meta.get('chapters'):
            self.submit_translate(bid, meta['chapters'])
        else:
            self.submit_analyze(bid)
        return True

    # ---------- 执行 ----------

    def _execute(self, job: Job) -> None:
        if job.kind == 'rebuild-dict':
            self._rebuild_dict()
            return
        try:
            if job.kind == 'analyze':
                self._analyze(job)
            else:
                self._translate(job)
        except LLMError as e:
            self._fail(job, f'大模型调用失败：{e}')
        except EpubError as e:
            self._fail(job, f'无法读取这本书：{e}')
        except FileNotFoundError as e:
            self._fail(job, str(e))
        except Exception as e:  # noqa: BLE001  后台任务的错误必须落到状态里，否则网页会一直转圈
            traceback.print_exc()
            self._fail(job, f'处理失败：{type(e).__name__}: {e}')

    def _fail(self, job: Job, message: str) -> None:
        try:
            self.store.update(job.book_id, status='error', message=message)
        except KeyError:
            pass                        # 书在任务进行中被删了

    def _analyze(self, job: Job) -> None:
        bid = job.book_id
        self.store.update(bid, status='preparing', kind='analyze', message='')
        dic = Dictionary(self.data / 'ecdict.db')
        try:
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)
            pv = preview(prep, self.settings_factory())
        finally:
            dic.close()
        self.store.write_preview(bid, pv)
        self.store.update(bid, status='ready', total=len(pv['chapters']), progress={})

    def _translate(self, job: Job) -> None:
        bid = job.book_id
        self.store.update(bid, status='preparing', kind='translate', message='', progress={'stage': 'prepare'})
        settings = self.settings_factory()
        dic = Dictionary(self.data / 'ecdict.db')
        try:
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)     # spaCy 模型在这个线程里加载
            if job.stop.is_set():
                self.store.update(bid, status='paused', chapters=job.chapters, progress={})
                return
            llm = self.llm_factory(settings, self.data / 'llm-cache')               # 每个任务一个新的客户端
            self.store.update(bid, status='running')

            def on_progress(event: dict) -> None:
                self.store.update(bid, progress=event)

            try:
                res = run(prep, self.store.site_dir(bid), self.store.path(bid, 'book.json'), job.chapters, llm, dic,
                          slug=bid, workers=settings.max_workers, merge=True, web=True, progress=on_progress,
                          stop=job.stop)
            finally:
                self.store.add_usage(bid, llm.usage.to_dict())
        finally:
            dic.close()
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

    def _rebuild_dict(self) -> None:
        with self._cv:
            self.dict_status = {'state': 'running', 'message': ''}
        try:
            fetch(self.data)
            fetch_list(self.data)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            status = {'state': 'error', 'message': str(e)}
        else:
            status = {'state': 'done', 'message': '词库已重建'}
        with self._cv:
            self.dict_status = status
```

- [ ] **Step 5: 运行测试**

Run: `./dev pytest -q tests/test_web_jobs.py 2>&1 | tail -1 && ./dev pytest -q 2>&1 | tail -1`
Expected: `10 passed`（`test_worker_thread_runs_and_stops` 要加载 spaCy，几秒）；全量 `315 passed`。

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/web/jobs.py tests/helpers.py tests/test_web_jobs.py
git commit -m "feat: 网页后台任务队列（分析、翻译、重建词库，暂停和继续，重启后标为中断）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: FastAPI 接口、阅读页静态文件、防护；serve 子命令

**Files:**
- Create: `src/readbuddy/web/app.py`
- Modify: `src/readbuddy/cli.py`（`serve` 子命令）
- Test: `tests/test_web_api.py`（新）

**Interfaces:**
- Consumes: `Store`、`JobQueue`、`pipeline.ping`、`epub.Epub / EpubError`、`extract.extract`、`ecdict.Dictionary`。
- Produces: `app.MAX_UPLOAD = 200 MB`、`CHUNK`、`CSRF_HEADER = 'x-requested-with'`、`CSRF_VALUE = 'readbuddy'`、`LOCAL_HOSTS`、`allowed_hosts()`、`TranslateIn(chapters: list[str])`；`create_app(data_dir, *, start_worker=True, llm_factory=make_llm, settings_factory=LLMSettings.from_env) -> FastAPI`（`app.state.store / jobs / data`；`app.title == '书搭子'`）。
- 接口：见「规格里没说死」第 14 条；阅读页 `GET /book/{id}/read` → 307 到 `/book/{id}/read/`，`GET /book/{id}/read/{path}` 给 `site/` 里的文件。
- 命令行：`python -m readbuddy serve [--host 127.0.0.1] [--port 8781]`；`cli.cmd_serve(a, data)` 里延迟导入 uvicorn 和 `web.app`。

- [ ] **Step 1: 写失败的测试**

新建 `tests/test_web_api.py`：

```python
"""网页接口：上传 → 分析 → 详情 → 翻译 → 进度 → 暂停 / 继续 → 阅读 → zip → 删除；校验和防护。"""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder

import readbuddy.web.app as webapp
from readbuddy.llm import LLMSettings
from readbuddy.translate import BatchOut
from readbuddy.web.app import create_app

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}


@pytest.fixture
def web(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    state = {'responder': web_responder}
    def factory(settings, cache_dir):
        llm = FakeLLM(state['responder'])
        llm.usage.calls, llm.usage.cost = 2, 0.125                       # 假装花了钱：看累计用量
        return llm
    app = create_app(data, start_worker=False, llm_factory=factory, settings_factory=lambda: SETTINGS)
    client = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    client.state, client.jobs, client.data = state, app.state.jobs, data
    epub = make_epub(tmp_path / 'War Diary.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title='A &lt;War&gt; Diary',
                     images={'img/c.jpg': b'JPG'}, cover='img/c.jpg')
    client.epub = epub.read_bytes()
    return client


def _upload(web, name='War Diary.epub', blob=None):
    return web.post('/api/books', files={'file': (name, blob if blob is not None else web.epub, 'application/epub+zip')})


def _ready(web):
    r = _upload(web)
    assert r.status_code == 201
    bid = r.json()['id']
    assert web.get(f'/api/books/{bid}/status').json()['status'] == 'preparing'
    web.jobs.run_pending()
    return bid


def test_full_flow(web):
    bid = _ready(web)
    assert bid == 'a-war-diary'
    shelf = web.get('/api/books').json()
    assert shelf == [{'id': bid, 'title': 'A <War> Diary', 'author': 'Jane Doe', 'status': 'ready',
                      'cover': f'/api/books/{bid}/cover', 'done': 0, 'total': 3, 'cost': 0.0}]
    assert web.get(f'/api/books/{bid}/cover').content == b'JPG'
    d = web.get(f'/api/books/{bid}').json()
    assert [(c['id'], c['state']) for c in d['chapters']] == [('c1', 'new'), ('c2', 'new'), ('c3', 'new')]
    assert d['preview']['light_cost'] > 0 and not d['status']['readable']
    assert web.get(f'/api/books/{bid}/download').status_code == 404

    r = web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2']})
    assert r.status_code == 202 and r.json()['status'] == 'queued'
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c3']}).status_code == 409   # 已在排队
    assert web.delete(f'/api/books/{bid}').status_code == 409                                     # 排队中不能删
    web.jobs.run_pending()
    st = web.get(f'/api/books/{bid}/status').json()
    assert st['status'] == 'done' and st['done'] == 2 and st['readable'] and st['usage']['cost'] == 0.125
    assert web.get('/api/books').json()[0]['cost'] == 0.125
    d = web.get(f'/api/books/{bid}').json()
    assert [(c['id'], c['state']) for c in d['chapters']] == [('c1', 'done'), ('c2', 'done'), ('c3', 'new')]

    page = web.get(f'/book/{bid}/read/c1.html')
    assert page.status_code == 200 and '← 返回书架' in page.text and page.headers['x-content-type-options'] == 'nosniff'
    assert web.get(f'/book/{bid}/read/').text.startswith('<!DOCTYPE html>')
    assert web.get(f'/book/{bid}/read', follow_redirects=False).headers['location'] == f'/book/{bid}/read/'
    assert web.get(f'/book/{bid}/read/assets/reader.js').status_code == 200
    z = zipfile.ZipFile(io.BytesIO(web.get(f'/api/books/{bid}/download').content))
    assert {f'{bid}/index.html', f'{bid}/c1.html', f'{bid}/c2.html', f'{bid}/assets/dict.js'} <= set(z.namelist())

    assert web.delete(f'/api/books/{bid}').status_code == 204
    assert web.get(f'/api/books/{bid}').status_code == 404 and web.get('/api/books').json() == []


def test_pause_and_resume(web):
    bid = _ready(web)

    def pausing(tier, content, schema, use_cache):
        if schema is BatchOut:
            assert web.post(f'/api/books/{bid}/pause').json()['stopping'] is True
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = pausing
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2', 'c3']})
    web.jobs.run_pending()
    st = web.get(f'/api/books/{bid}/status').json()
    assert st['status'] == 'paused' and st['done'] == 1
    assert web.post(f'/api/books/{bid}/pause').status_code == 409                # 已经停了
    web.state['responder'] = web_responder
    assert web.post(f'/api/books/{bid}/resume').status_code == 202
    web.jobs.run_pending()
    assert web.get(f'/api/books/{bid}/status').json()['done'] == 3
    assert web.post(f'/api/books/{bid}/resume').status_code == 409


def test_progress_visible_while_running(web):
    bid = _ready(web)
    seen = []

    def spy(tier, content, schema, use_cache):
        if schema is BatchOut:
            seen.append(web.get(f'/api/books/{bid}/status').json())
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = spy
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2']})
    web.jobs.run_pending()
    assert [s['status'] for s in seen] == ['running', 'running']
    assert seen[1]['progress']['stage'] == 'translate' and seen[1]['progress']['done'] == 1
    assert seen[1]['progress']['total'] == 2 and seen[1]['progress']['chapter'] == 'c1'


@pytest.mark.parametrize('bid', ['UPPER', 'a_b', 'x' * 70, '..'])
def test_bad_ids_are_404(web, bid):
    for url in (f'/api/books/{bid}', f'/api/books/{bid}/status', f'/api/books/{bid}/download'):
        assert web.get(url).status_code == 404
    assert web.delete(f'/api/books/{bid}').status_code in (404, 405)


def test_read_path_traversal(web):
    bid = _ready(web)
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']})
    web.jobs.run_pending()
    (web.data / 'secret.txt').write_text('secret')
    for p in ('..%2Fbook.json', '%2E%2E/%2E%2E/meta.json', '..%2F..%2F..%2Fsecret.txt', 'nope.html'):
        assert web.get(f'/book/{bid}/read/{p}').status_code == 404


def test_upload_rejections(web, monkeypatch):
    assert _upload(web, 'x.txt').status_code == 400
    r = _upload(web, 'x.epub', b'hello')
    assert r.status_code == 400 and r.json()['detail'].startswith('无法读取这本书：')
    monkeypatch.setattr(webapp, 'MAX_UPLOAD', 100)
    assert _upload(web).status_code == 413
    assert list((web.data / 'books').iterdir()) == []                          # 临时文件都清掉了


def test_translate_validation(web):
    bid = _ready(web)
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': []}).status_code == 400
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c9']}).status_code == 400
    assert web.post('/api/books/nope/translate', json={'chapters': ['c1']}).status_code == 404


def test_guards(web):
    bid = _ready(web)
    assert web.post(f'/api/books/{bid}/pause', headers={'X-Requested-With': ''}).status_code == 403
    other = TestClient(web.app, base_url='http://evil.example:8781')
    assert other.get('/api/books').status_code == 403
    assert TestClient(web.app, base_url='http://localhost:9000').get('/api/books').status_code == 200


def test_settings(web, monkeypatch):
    import readbuddy.web.jobs as jobs
    s = web.get('/api/settings').json()
    assert (s['model_heavy'], s['model_light'], s['host']) == ('claude-sonnet-5-5', 'claude-haiku-5-5', 'api.anthropic.com')
    assert s['dict'] == {'ecdict': True, 'legacy': False, 'phrase_list': False} and s['rebuild']['state'] == 'idle'
    from readbuddy.pipeline import _Pong
    web.state['responder'] = lambda *a: _Pong(ok=True)
    r = web.post('/api/settings/test').json()
    assert r['ok'] and r['message'].startswith('连接正常')
    monkeypatch.setattr(jobs, 'fetch', lambda d: None)
    monkeypatch.setattr(jobs, 'fetch_list', lambda d: None)
    assert web.post('/api/settings/rebuild-dict').status_code == 202
    assert web.post('/api/settings/rebuild-dict').status_code == 409
    web.jobs.run_pending()
    assert web.get('/api/settings').json()['rebuild']['state'] == 'done'


def test_startup_marks_interrupted(web, tmp_path):
    bid = _ready(web)
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']})          # 排队中，服务就重启了
    app2 = create_app(web.data, start_worker=False, llm_factory=lambda s, c: FakeLLM(web_responder),
                      settings_factory=lambda: SETTINGS)
    c2 = TestClient(app2, base_url='http://127.0.0.1:8781', headers=H)
    st = c2.get(f'/api/books/{bid}/status').json()
    assert st['status'] == 'interrupted' and '继续' in st['message']
    assert c2.post(f'/api/books/{bid}/resume').status_code == 202
    app2.state.jobs.run_pending()
    assert c2.get(f'/api/books/{bid}/status').json()['status'] == 'done'


def test_worker_thread_via_lifespan(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    app = create_app(data, llm_factory=lambda s, c: FakeLLM(web_responder), settings_factory=lambda: SETTINGS)
    with TestClient(app, base_url='http://127.0.0.1:8781', headers=H) as c:
        assert c.get('/api/health').json() == {'ok': True}
        assert app.state.jobs._thread is not None
    assert app.state.jobs._thread is None                                       # 关闭时工作线程停下


def test_serve_command(tmp_path, monkeypatch):
    import uvicorn

    import readbuddy.cli as cli
    seen = {}
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'd'))
    monkeypatch.setattr(uvicorn, 'run', lambda app, host, port, log_level: seen.update(app=app, host=host, port=port))
    assert cli.main(['serve']) == 0
    assert (seen['host'], seen['port']) == ('127.0.0.1', 8781) and seen['app'].title == '书搭子'
    assert (tmp_path / 'd' / 'books').is_dir()
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest -q tests/test_web_api.py 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'readbuddy.web.app'`。

- [ ] **Step 3: 实现 app.py**

```python
"""网页后端（FastAPI）：JSON 接口、阅读页静态文件。启动：python -m readbuddy serve（默认 127.0.0.1:8781）。

没有登录，只靠「只监听本机」保护，另外加两道便宜的防线：
- Host 头只认本机名（防 DNS 重绑定），其他名字要写进 READBUDDY_ALLOWED_HOSTS（逗号分隔）；
- 会改东西的请求（POST/DELETE）必须带 X-Requested-With: readbuddy（别的网站的页面发不出这个头，防跨站请求）。
"""
from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from ..ecdict import Dictionary
from ..epub import Epub, EpubError
from ..extract import extract
from ..llm import LLMError, LLMSettings, make_llm
from ..pipeline import ping
from .jobs import JobQueue
from .store import Store

MAX_UPLOAD = 200 * 1024 * 1024
CHUNK = 1024 * 1024
CSRF_HEADER = 'x-requested-with'
CSRF_VALUE = 'readbuddy'
LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1', '[::1]'}


class TranslateIn(BaseModel):
    chapters: list[str]


def allowed_hosts() -> set[str]:
    extra = os.environ.get('READBUDDY_ALLOWED_HOSTS', '')
    return LOCAL_HOSTS | {h.strip().lower() for h in extra.split(',') if h.strip()}


def _hostname(host: str) -> str:
    host = host.strip().lower()
    if host.startswith('['):
        return host[:host.find(']') + 1]
    return host.rsplit(':', 1)[0] if host.count(':') == 1 else host


def create_app(data_dir, *, start_worker: bool = True, llm_factory=make_llm,
               settings_factory=LLMSettings.from_env) -> FastAPI:
    """start_worker=False：不起后台线程（测试里用 app.state.jobs.run_pending() 同步执行任务）。"""
    data = Path(data_dir)
    store = Store(data)
    store.mark_interrupted()                     # 上次没跑完的任务改成 interrupted，等用户点「继续」
    jobs = JobQueue(store, data, llm_factory=llm_factory, settings_factory=settings_factory, start=False)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_worker:
            jobs.start()
        yield
        jobs.close()

    app = FastAPI(title='书搭子', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.jobs, app.state.data = store, jobs, data

    @app.middleware('http')
    async def guard(request: Request, call_next):
        if _hostname(request.headers.get('host', '')) not in allowed_hosts():
            return JSONResponse({'detail': '不认识的 Host（只允许本机访问，见 READBUDDY_ALLOWED_HOSTS）'}, status_code=403)
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return JSONResponse({'detail': '缺少请求头 X-Requested-With: readbuddy'}, status_code=403)
        resp = await call_next(request)
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('Referrer-Policy', 'no-referrer')
        return resp

    def meta_or_404(bid: str) -> dict:
        try:
            return store.read_meta(bid)
        except KeyError:
            raise HTTPException(404, '找不到这本书') from None

    def status_of(bid: str, meta: dict) -> dict:
        return {'status': meta['status'], 'kind': meta.get('kind', ''), 'message': meta.get('message', ''),
                'progress': meta.get('progress') or {}, 'stopping': jobs.stopping(bid), 'position': jobs.position(bid),
                'done': len(meta.get('done', {})), 'total': meta.get('total', 0),
                'readable': (store.site_dir(bid) / 'index.html').is_file(), 'usage': meta.get('usage', {})}

    def chapter_rows(meta: dict, pv: dict | None) -> list[dict]:
        done = meta.get('done', {})
        return [{**c, 'state': 'done' if c['id'] in done else 'new', 'pending': done.get(c['id'], 0)}
                for c in (pv or {}).get('chapters', [])]

    # ---------- 书架 ----------

    @app.get('/api/health')
    def health():
        return {'ok': True}

    @app.get('/api/books')
    def list_books():
        return [{'id': m['id'], 'title': m['title'], 'author': m['author'], 'status': m['status'],
                 'cover': f'/api/books/{m["id"]}/cover' if m.get('cover') else '', 'done': len(m.get('done', {})),
                 'total': m.get('total', 0), 'cost': m.get('usage', {}).get('cost', 0.0)} for m in store.list()]

    @app.post('/api/books', status_code=201)
    def upload(request: Request, file: UploadFile):
        if int(request.headers.get('content-length') or 0) > MAX_UPLOAD + CHUNK:
            raise HTTPException(413, f'文件超过 {MAX_UPLOAD // CHUNK} MB')
        name = file.filename or ''
        if not name.lower().endswith('.epub'):
            raise HTTPException(400, '只接受 .epub 文件')
        tmp = store.root / f'.upload-{secrets.token_hex(8)}.part'
        try:
            size = 0
            with open(tmp, 'wb') as f:
                while chunk := file.file.read(CHUNK):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, f'文件超过 {MAX_UPLOAD // CHUNK} MB')
                    f.write(chunk)
            try:
                book, _ = extract(Epub.load(tmp))
            except EpubError as e:
                raise HTTPException(400, f'无法读取这本书：{e}') from None
            if not book.chapters:
                raise HTTPException(400, '这本书里没有找到正文章节')
            meta = store.create(tmp, name)
        finally:
            tmp.unlink(missing_ok=True)
        jobs.submit_analyze(meta['id'])
        return {'id': meta['id']}

    @app.get('/api/books/{bid}')
    def book_detail(bid: str):
        meta = meta_or_404(bid)
        pv = store.read_preview(bid)
        return {'meta': meta, 'preview': pv, 'chapters': chapter_rows(meta, pv), 'status': status_of(bid, meta)}

    @app.get('/api/books/{bid}/status')
    def book_status(bid: str):
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/translate', status_code=202)
    def translate(bid: str, body: TranslateIn):
        meta = meta_or_404(bid)
        pv = store.read_preview(bid)
        if pv is None or meta['status'] == 'preparing':
            raise HTTPException(409, '这本书还在分析，请稍等')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书已经在翻译或排队了')
        wanted = set(body.chapters)
        chosen = [c['id'] for c in pv['chapters'] if c['id'] in wanted]
        if not chosen or len(chosen) != len(wanted):
            raise HTTPException(400, '请至少选一章（章节编号要在本书的章节清单里）')
        jobs.submit_translate(bid, chosen)
        return status_of(bid, store.read_meta(bid))

    @app.post('/api/books/{bid}/pause')
    def pause(bid: str):
        meta_or_404(bid)
        if jobs.pause(bid) == 'idle':
            raise HTTPException(409, '这本书没有进行中的任务')
        return status_of(bid, store.read_meta(bid))

    @app.post('/api/books/{bid}/resume', status_code=202)
    def resume(bid: str):
        meta_or_404(bid)
        if jobs.stopping(bid):
            raise HTTPException(409, '正在暂停（等这一批翻完），稍后再点「继续」')
        if not jobs.resume(bid):
            raise HTTPException(409, '这本书没有可以继续的任务')
        return status_of(bid, store.read_meta(bid))

    @app.delete('/api/books/{bid}', status_code=204)
    def delete(bid: str):
        meta_or_404(bid)
        if jobs.busy(bid):
            raise HTTPException(409, '这本书正在翻译或排队，请先暂停再删除')
        store.delete(bid)
        return Response(status_code=204)

    @app.get('/api/books/{bid}/download')
    def download(bid: str):
        meta_or_404(bid)
        blob = store.zip_site(bid)
        if blob is None:
            raise HTTPException(404, '还没有翻译好的章节')
        return Response(blob, media_type='application/zip',
                        headers={'Content-Disposition': f'attachment; filename="{bid}.zip"'})

    @app.get('/api/books/{bid}/cover')
    def cover(bid: str):
        meta_or_404(bid)
        p = store.cover(bid)
        if p is None:
            raise HTTPException(404, '没有封面')
        return FileResponse(p, headers={'Cache-Control': 'max-age=86400'})

    # ---------- 阅读页（site/ 下的静态文件）----------

    @app.get('/book/{bid}/read')
    def read_root(bid: str):
        meta_or_404(bid)
        return RedirectResponse(f'/book/{bid}/read/', status_code=307)

    @app.get('/book/{bid}/read/{path:path}')
    def read(bid: str, path: str = ''):
        meta_or_404(bid)
        site = store.site_dir(bid)
        if not site.is_dir():
            raise HTTPException(404, '还没有翻译好的章节')
        root = site.resolve()
        target = (site / (path or 'index.html')).resolve()
        if target.is_dir():
            target = target / 'index.html'
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(404, '没有这个文件')
        return FileResponse(target)

    # ---------- 设置 ----------

    @app.get('/api/settings')
    def get_settings():
        db = data / 'ecdict.db'
        legacy = False
        if db.exists():
            dic = Dictionary(db)
            legacy = dic.legacy
            dic.close()
        out = {'dict': {'ecdict': db.exists(), 'legacy': legacy, 'phrase_list': (data / 'phrase-list.tsv').exists()},
               'rebuild': dict(jobs.dict_status)}
        try:
            s = settings_factory()
        except LLMError as e:
            return {**out, 'error': str(e)}
        return {**out, 'provider': s.provider, 'model_heavy': s.model_heavy, 'model_light': s.model_light,
                'host': urlparse(s.effective_base_url).hostname or '', 'has_credentials': s.has_credentials}

    @app.post('/api/settings/test')
    def test_connection():
        try:
            ok, message = ping(settings_factory(), llm_factory)
        except LLMError as e:
            ok, message = False, str(e)
        return {'ok': ok, 'message': message}

    @app.post('/api/settings/rebuild-dict', status_code=202)
    def rebuild_dict():
        if not jobs.submit_rebuild_dict():
            raise HTTPException(409, '词库正在重建')
        return dict(jobs.dict_status)

    return app
```

- [ ] **Step 4: cli.py 加 serve 子命令**

在 `def main(argv=None) -> int:` **前面**插入：

```python
def cmd_serve(a, data: Path) -> int:
    import uvicorn                               # 只有网页服务要用，命令行其他子命令不需要装

    from .web.app import create_app
    uvicorn.run(create_app(data), host=a.host, port=a.port, log_level='info')
    return 0


```

`main` 里

```python
    sub.add_parser('ping', help='测试大模型连接')
    a = ap.parse_args(argv)
```

替换为：

```python
    sub.add_parser('ping', help='测试大模型连接')
    w = sub.add_parser('serve', help='启动网页界面（书架、上传、翻译进度、阅读）')
    w.add_argument('--host', default='127.0.0.1', help='监听地址（默认 127.0.0.1；容器里用 0.0.0.0，由端口映射限制在本机）')
    w.add_argument('--port', type=int, default=8781)
    a = ap.parse_args(argv)
```

```python
        if a.cmd == 'ping':
            return cmd_ping()
```

替换为：

```python
        if a.cmd == 'ping':
            return cmd_ping()
        if a.cmd == 'serve':
            return cmd_serve(a, data)
```

- [ ] **Step 5: 运行测试**

Run: `./dev pytest -q tests/test_web_api.py 2>&1 | tail -1 && ./dev pytest -q 2>&1 | tail -1`
Expected: `15 passed`；全量 `330 passed`。

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/web/app.py src/readbuddy/cli.py tests/test_web_api.py
git commit -m "feat: 网页 JSON 接口、阅读页静态文件和本机访问防护；新增 serve 子命令

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: 页面（书架、详情、设置）+ web.js + web.css

**Files:**
- Create: `src/readbuddy/web/pages.py`、`src/readbuddy/web/assets/web.js`、`src/readbuddy/web/assets/web.css`
- Modify: `src/readbuddy/web/app.py`（页面路由、静态文件）、`pyproject.toml`（package-data）
- Test: `tests/test_web_pages.py`（新）

**Interfaces:**
- Consumes: `render.esc`、`render._js_json`；app 里的 `list_books()`、`book_detail(bid)`、`get_settings()`（直接调用路由函数，数据和 JSON 接口一致）。
- Produces: `pages.STATUS_LABELS`（preparing 分析中、ready 未开始、queued 排队中、running 翻译中、paused 已暂停、done 已完成、error 出错、interrupted 已中断）、`pages.BUSY`、`money(x)`、`cost_range(cost, spread) -> str`、`badge(status)`、`layout(title, page, body, data)`、`cover_html(b, cls)`、`shelf_page(books)`、`chapter_state(c)`、`book_page(detail)`、`settings_page(s)`、`not_found_page()`。
- 页面：`GET /`、`GET /book/{id}`（不存在 404 页）、`GET /settings`、`GET /static/web.js|web.css`（白名单）。
- 页面给 web.js 的数据 `window.RB_WEB`：书架 `{labels, busy}`；详情 `{id, status, labels, busy, spread, light}`；设置 `{rebuild}`。`<body data-page="shelf|book|settings|missing">`。
- web.js 的约定：所有改动请求带 `X-Requested-With: readbuddy`；详情页忙时每 2 秒查 `/status`，任务从忙变成不忙时整页刷新；书架有书忙时每 3 秒查 `/api/books` 更新卡片。

- [ ] **Step 1: 写失败的测试**

新建 `tests/test_web_pages.py`：

```python
"""网页界面的页面：书架、详情（章节表、费用、进度面板）、设置；转义；静态文件。"""
import json
import re

import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder

from readbuddy.llm import LLMSettings
from readbuddy.web.app import create_app
from readbuddy.web.pages import cost_range

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}
EVIL = '&lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;'          # OPF 里转义过，解析出来是 </script><img …>


@pytest.fixture
def web(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(web_responder),
                     settings_factory=lambda: SETTINGS)
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    c.jobs = app.state.jobs
    toc = [(WEB_TOC[0][0] + ' &lt;b&gt;bold&lt;/b&gt;', WEB_TOC[0][1])] + WEB_TOC[1:]    # 章名来自目录
    epub = make_epub(tmp_path / 'x.epub', {'text.xhtml': WEB_BODY}, toc, title=f'Evil {EVIL}', author=EVIL)
    r = c.post('/api/books', files={'file': ('x.epub', epub.read_bytes(), 'application/epub+zip')})
    c.bid = r.json()['id']
    return c


def _init_data(html):
    m = re.search(r'<script>window\.RB_WEB=(.*?);</script>', html, re.S)
    assert m and '<' not in m.group(1)
    return json.loads(m.group(1))


def test_shelf_page_escapes_and_links(web):
    html = web.get('/').text
    assert '<img src=x' not in html and '</script><img' not in html
    assert 'Evil &lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;' in html
    assert f'href="/book/{web.bid}"' in html and 'class="cover titlecard"' in html      # 没有封面：书名卡片
    assert '分析中' in html and 'id="drop"' in html and 'accept=".epub,application/epub+zip"' in html
    assert html.count('</script>') == 2                                         # 初始数据 + web.js
    assert _init_data(html)['labels']['running'] == '翻译中'


def test_empty_shelf(tmp_path, dic_path):
    app = create_app(tmp_path / 'd', start_worker=False, settings_factory=lambda: SETTINGS)
    html = TestClient(app, base_url='http://127.0.0.1:8781').get('/').text
    assert '书架还是空的' in html


def test_book_page_while_analyzing_then_ready(web):
    html = web.get(f'/book/{web.bid}').text
    assert '正在分析' in html and 'id="rows"' not in html
    web.jobs.run_pending()
    html = web.get(f'/book/{web.bid}').text
    assert '<b>bold</b>' not in html and '&lt;b&gt;bold&lt;/b&gt;' in html and '</script><img' not in html
    assert len(re.findall(r'<tr data-id="c\d" data-cost="\d+\.\d{6}">', html)) == 3
    assert html.count(' checked>') == 3                                         # 默认勾选所有未译章节
    assert html.count('未译') == 3 and 'aria-disabled="true"' in html          # 还不能阅读、下载
    data = _init_data(html)
    assert data['id'] == web.bid and data['light'] > 0 and data['spread'] == 0.3 and data['status']['status'] == 'ready'
    assert '第一次翻译会先统一全书的专名译名' in html and '<summary>解析信息</summary>' in html


def test_book_page_after_translation(web):
    web.jobs.run_pending()
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1']})
    web.jobs.run_pending()
    html = web.get(f'/book/{web.bid}').text
    assert f'href="/book/{web.bid}/read/"' in html and f'href="/api/books/{web.bid}/download" download' in html
    assert html.count(' checked>') == 2 and html.count('<span class="st ok">已译</span>') == 1
    assert _init_data(html)['light'] == 0                                       # 术语表已经建好，补翻不再算
    assert '第一次翻译会先统一' not in html


def test_book_page_404(web):
    assert web.get('/book/nope').status_code == 404
    assert '找不到这本书' in web.get('/book/BAD_ID').text


def test_settings_page(web):
    html = web.get('/settings').text
    assert 'claude-sonnet-5-5' in html and 'api.anthropic.com' in html and '测试连接' in html and '重建词库' in html
    assert _init_data(html)['rebuild'] == {'state': 'idle', 'message': ''}


def test_static_files(web):
    js = web.get('/static/web.js')
    assert js.status_code == 200 and js.headers['content-type'].startswith('text/javascript')
    assert "'X-Requested-With': 'readbuddy'" in js.text and 'innerHTML' not in js.text
    assert web.get('/static/web.css').headers['content-type'].startswith('text/css')
    assert web.get('/static/app.py').status_code == 404 and web.get('/static/..%2Fapp.py').status_code == 404


def test_cost_range():
    assert cost_range(0.1, 0.3) == '$0.07～$0.13' and cost_range(None, 0.3) == ''
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest -q tests/test_web_pages.py 2>&1 | tail -3`
Expected: 收集时 `ImportError: cannot import name 'cost_range'`（`readbuddy.web.pages` 不存在）。

- [ ] **Step 3: 新建 pages.py**

```python
"""网页界面的 HTML（书架、书的详情、设置），由 Python 生成；交互在 assets/web.js。

所有来自 EPUB 的文字（书名、作者、章名、文件名）都用 esc() 转义；给 web.js 的初始数据用 _js_json() 内联。
"""
from __future__ import annotations

from ..render import _js_json, esc

STATUS_LABELS = {'preparing': '分析中', 'ready': '未开始', 'queued': '排队中', 'running': '翻译中', 'paused': '已暂停',
                 'done': '已完成', 'error': '出错', 'interrupted': '已中断'}
BUSY = ('preparing', 'queued', 'running')


def money(x) -> str:
    return '—' if x is None else f'${x:.2f}'


def cost_range(cost, spread: float) -> str:
    """单个中间值 → 「$a～$b」；没有价目时返回空串。"""
    if cost is None:
        return ''
    return f'${cost * (1 - spread):.2f}～${cost * (1 + spread):.2f}'


def badge(status: str) -> str:
    return f'<span class="badge s-{esc(status)}">{esc(STATUS_LABELS.get(status, status))}</span>'


def layout(title: str, page: str, body: str, data: dict | None = None) -> str:
    init = f'<script>window.RB_WEB={_js_json(data or {})};</script>\n'
    return ('<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<meta name="color-scheme" content="light">\n'
            f'<title>{esc(title)}</title>\n<link rel="stylesheet" href="/static/web.css">\n</head>\n'
            f'<body data-page="{esc(page)}">\n'
            '<a class="skip" href="#main">跳到正文</a>\n'
            '<header class="top"><a class="brand" href="/">书搭子</a><span class="tagline">英文书 · 中英对照</span>'
            '<nav aria-label="主导航"><a href="/"' + (' aria-current="page"' if page == 'shelf' else '') + '>书架</a>'
            '<a href="/settings"' + (' aria-current="page"' if page == 'settings' else '') + '>设置</a></nav></header>\n'
            f'<main id="main">\n{body}\n</main>\n'
            '<p class="toast" id="toast" role="status" aria-live="polite"></p>\n'
            f'{init}<script src="/static/web.js" defer></script>\n</body>\n</html>\n')


def cover_html(b: dict, cls: str = 'cover') -> str:
    if b.get('cover'):
        return f'<div class="{cls}"><img src="{esc(b["cover"])}" alt="" loading="lazy" width="160" height="240"></div>'
    return (f'<div class="{cls} titlecard" aria-hidden="true"><span lang="en">{esc(b["title"])}</span>'
            f'<small lang="en">{esc(b.get("author", ""))}</small></div>')


def shelf_page(books: list[dict]) -> str:
    cards = ''.join(
        f'<li class="card" data-id="{esc(b["id"])}"><a href="/book/{esc(b["id"])}">{cover_html(b)}'
        f'<div class="info"><h2 lang="en">{esc(b["title"])}</h2><p class="author" lang="en">{esc(b["author"])}</p>'
        f'<p class="stat"><span class="js-done">已译 {b["done"]} / {b["total"]} 章</span> · '
        f'<span class="js-cost">{money(b["cost"])}</span></p>'
        f'<p class="js-badge">{badge(b["status"])}</p></div></a></li>'
        for b in books)
    shelf = (f'<ul class="books" id="books">{cards}</ul>' if books
             else '<p class="empty">书架还是空的。上传一本英文 EPUB，就能开始翻译。</p>')
    body = ('<section class="drop" id="drop" aria-labelledby="dropTitle">'
            '<h1 id="dropTitle" class="drop-title">上传英文书</h1>'
            '<p>把 EPUB 文件拖到这里，或者 <button type="button" class="btn primary" id="pick">选择文件…</button></p>'
            '<input type="file" id="file" accept=".epub,application/epub+zip" hidden>'
            '<p class="hint">只接受 .epub，最大 200 MB。上传后自动分析章节和费用，不会马上花钱。</p>'
            '<p class="msg" id="uploadMsg" role="status" aria-live="polite"></p></section>\n'
            f'<section aria-label="书架">{shelf}</section>')
    return layout('书搭子 · 书架', 'shelf', body, {'labels': STATUS_LABELS, 'busy': list(BUSY)})


def chapter_state(c: dict) -> str:
    if c['state'] == 'new':
        return '<span class="st new">未译</span>'
    if c['pending']:
        return f'<span class="st warn">已译 · 有 {c["pending"]} 段待补</span>'
    return '<span class="st ok">已译</span>'


def book_page(d: dict) -> str:
    meta, pv, st = d['meta'], d['preview'], d['status']
    bid = meta['id']
    spread = (pv or {}).get('spread', 0.3)
    readable = st['readable']
    read_btn = (f'<a class="btn primary" href="/book/{esc(bid)}/read/">阅读</a>' if readable
                else '<a class="btn primary" aria-disabled="true" title="至少翻译一章后才能阅读">阅读</a>')
    zip_btn = (f'<a class="btn" href="/api/books/{esc(bid)}/download" download>下载阅读页 zip</a>' if readable
               else '<a class="btn" aria-disabled="true" title="至少翻译一章后才能下载">下载阅读页 zip</a>')
    usage = meta.get('usage', {})
    cover = {**meta, 'cover': f'/api/books/{bid}/cover' if meta.get('cover') else ''}
    head = (f'<section class="head">{cover_html(cover, "cover big")}'
            f'<div class="meta"><h1 lang="en">{esc(meta["title"])}</h1><p class="author" lang="en">{esc(meta["author"])}</p>'
            f'<p class="facts"><span id="statusBadge">{badge(meta["status"])}</span>'
            f' 已译 <b id="doneCount">{st["done"]}</b> / {st["total"]} 章 · 累计花费 {money(usage.get("cost", 0.0))}'
            f'（调用 {usage.get("calls", 0)} 次）</p>'
            f'<div class="actions">{read_btn}{zip_btn}'
            '<button type="button" class="btn danger" id="del">删除…</button></div></div></section>')
    progress = ('<section class="panel" id="progress" hidden aria-labelledby="pTitle">'
                '<h2 id="pTitle" class="sr">翻译进度</h2>'
                '<p class="ptext" id="pText"></p>'
                '<div class="pbar" role="progressbar" aria-labelledby="pTitle" aria-valuemin="0" aria-valuemax="100" '
                'aria-valuenow="0" id="pBar"><span></span></div>'
                '<p class="pmeta" id="pMeta"></p>'
                '<p class="pmsg" id="pMsg" role="status" aria-live="polite"></p>'
                '<div class="actions"><button type="button" class="btn" id="pauseBtn" hidden>暂停</button>'
                '<button type="button" class="btn primary" id="resumeBtn" hidden>继续</button></div></section>')
    if pv is None:
        body = head + progress + ('<section class="analyzing" id="analyzing"><p>正在分析……（解析全书、断句、找专名，'
                                  '一般 20 秒左右）。页面会自动刷新。</p></section>')
        return layout(f'{meta["title"]} · 书搭子', 'book', body, {'id': bid, 'status': st, 'labels': STATUS_LABELS,
                                                                 'busy': list(BUSY), 'spread': spread, 'light': 0})
    rows = []
    for c in d['chapters']:
        sub = f'<small lang="en">{esc(c["subtitle"])}</small>' if c['subtitle'] else ''
        checked = ' checked' if c['state'] == 'new' else ''
        cost = '' if c['cost'] is None else f'{c["cost"]:.6f}'
        rows.append(f'<tr data-id="{esc(c["id"])}" data-cost="{cost}">'
                    f'<td class="sel"><input type="checkbox" id="ck-{esc(c["id"])}"{checked}></td>'
                    f'<td class="num">{c["n"]}</td>'
                    f'<td class="name"><label for="ck-{esc(c["id"])}" lang="en">{esc(c["title"])}</label>{sub}</td>'
                    f'<td class="num">{c["paras"]}</td>'
                    f'<td class="num">{esc(cost_range(c["cost"], spread)) or "—"}</td>'
                    f'<td>{chapter_state(c)}</td></tr>')
    first = not meta.get('done')
    light = (pv.get('light_cost') or 0) if first else 0
    table = ('<section class="chapters" aria-labelledby="chTitle"><div class="tablehead">'
             '<h2 id="chTitle">章节</h2><div class="tools">'
             '<button type="button" class="btn small" id="selAll">全选</button>'
             '<button type="button" class="btn small" id="selNone">全不选</button></div></div>'
             '<div class="tablewrap"><table><thead><tr><th scope="col"><span class="sr">选择</span></th>'
             '<th scope="col" class="num">#</th><th scope="col">章名</th><th scope="col" class="num">段落</th>'
             '<th scope="col" class="num">预估费用</th><th scope="col">状态</th></tr></thead>'
             f'<tbody id="rows">{"".join(rows)}</tbody></table></div>'
             '<div class="sum"><p id="selSum" aria-live="polite"></p>'
             '<button type="button" class="btn primary" id="start">开始翻译</button></div>'
             + ('<p class="hint">第一次翻译会先统一全书的专名译名、翻译章节标题（已算进上面的费用）。</p>' if first else '')
             + f'<p class="hint">费用是粗估（±{round(spread * 100)}%），模型 {esc(pv.get("model", ""))}；走中转时以中转计费为准。</p>'
             '</section>')
    skipped = ''.join(f'<li><code>{esc(name)}</code>：{esc(reason)}</li>' for name, reason in pv.get('skipped', []))
    parse = ('<details class="parse"><summary>解析信息</summary>'
             f'<p>全书 {len(pv["chapters"])} 章；专名候选 {pv.get("names", 0)} 个；'
             f'脚注引用 {pv.get("refs", 0)} 处（其中 {pv.get("dead_refs", 0)} 处找不到注释）、注释 {pv.get("notes", 0)} 条。</p>'
             + (f'<p>跳过的文档：</p><ul>{skipped}</ul>' if skipped else '<p>没有跳过任何文档。</p>')
             + ('' if pv.get('has_phrase_list') else '<p>没有短语表：候选短语只用 ECDICT 和句法分析。可在「设置」里重建词库。</p>')
             + '</details>')
    data = {'id': bid, 'status': st, 'labels': STATUS_LABELS, 'busy': list(BUSY), 'spread': spread, 'light': light}
    return layout(f'{meta["title"]} · 书搭子', 'book', head + progress + table + parse, data)


def settings_page(s: dict) -> str:
    d = s['dict']
    if 'error' in s:
        model = f'<p class="msg err">{esc(s["error"])}</p>'
    else:
        model = ('<dl class="kv">'
                 f'<dt>翻译模型</dt><dd><code>{esc(s["model_heavy"])}</code></dd>'
                 f'<dt>轻量模型</dt><dd><code>{esc(s["model_light"])}</code>（专名译名、章节标题）</dd>'
                 f'<dt>接口</dt><dd>{esc(s["provider"])} · <code>{esc(s["host"])}</code></dd>'
                 f'<dt>凭据</dt><dd>{"已配置" if s["has_credentials"] else "<b>没有配置</b>"}</dd></dl>')
    if not d['ecdict']:
        dict_state = '<b>没有词库</b>，翻译前必须先建'
    elif d['legacy']:
        dict_state = '旧版（缺牛津 3000 和柯林斯星级），建议重建'
    else:
        dict_state = '正常'
    body = ('<h1>设置</h1>'
            '<section class="panel"><h2>大模型</h2>' + model +
            '<p class="hint">模型和凭据从环境变量和 <code>.env</code> 读取，网页上不能修改；改了要重启服务。</p>'
            '<div class="actions"><button type="button" class="btn" id="testBtn">测试连接</button></div>'
            '<p class="msg" id="testMsg" role="status" aria-live="polite"></p></section>'
            '<section class="panel"><h2>词库</h2><dl class="kv">'
            f'<dt>ECDICT</dt><dd>{dict_state}</dd>'
            f'<dt>短语表</dt><dd>{"有" if d["phrase_list"] else "没有"}</dd></dl>'
            '<p class="hint">重建会下载 ECDICT（约 63 MB）和 PHRASE List（已下载的不会重新下载），排在翻译任务后面做。</p>'
            '<div class="actions"><button type="button" class="btn" id="dictBtn">重建词库</button></div>'
            '<p class="msg" id="dictMsg" role="status" aria-live="polite"></p></section>')
    return layout('设置 · 书搭子', 'settings', body, {'rebuild': s['rebuild']})


def not_found_page() -> str:
    return layout('找不到 · 书搭子', 'missing', '<h1>找不到这本书</h1><p><a href="/">回到书架</a></p>')
```

- [ ] **Step 4: 新建 web.js**

`src/readbuddy/web/assets/web.js`：

```javascript
// 书搭子网页界面：上传、章节勾选和费用汇总、开始翻译、进度轮询、暂停和继续、删除、设置页。
// 初始数据：window.RB_WEB（页面由 Python 生成，见 web/pages.py）。页面文字一律用 textContent 写入，不拼 HTML。
(() => {
  'use strict';
  const W = window.RB_WEB || {};
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const has = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);
  const page = document.body.dataset.page;
  const HDR = {'X-Requested-With': 'readbuddy'};

  function toast(text) {
    const t = $('#toast');
    if (!t) return;
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove('show'), 4000);
  }
  // 发请求：返回 JSON（204 时返回 null）；出错时抛出带中文原因的 Error
  async function api(method, url, body) {
    const opt = {method, headers: {...HDR}};
    if (body instanceof FormData) opt.body = body;
    else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    if (r.status === 204) return null;
    let data = null;
    try { data = await r.json(); } catch { /* 不是 JSON */ }
    if (!r.ok) throw new Error((data && typeof data.detail === 'string') ? data.detail : `请求失败（${r.status}）`);
    return data;
  }
  const label = s => (has(W.labels, s) ? W.labels[s] : s);
  const isBusy = s => (W.busy || []).includes(s);
  const money = x => (typeof x === 'number' ? `$${x.toFixed(2)}` : '—');
  const fmtInt = n => (typeof n === 'number' ? n.toLocaleString('zh-CN') : '0');
  function setBadge(el, status) {
    if (!el) return;
    el.textContent = '';
    const b = document.createElement('span');
    b.className = `badge s-${status}`;
    b.textContent = label(status);
    el.append(b);
  }

  // ---------- 书架 ----------
  function initShelf() {
    const drop = $('#drop'), input = $('#file'), msg = $('#uploadMsg');
    async function upload(file) {
      if (!file) return;
      if (!/\.epub$/i.test(file.name)) { msg.textContent = '只接受 .epub 文件'; return; }
      if (file.size > 200 * 1024 * 1024) { msg.textContent = '文件超过 200 MB'; return; }
      const fd = new FormData();
      fd.append('file', file);
      msg.textContent = `正在上传《${file.name}》…`;
      drop.classList.add('busy');
      try {
        const r = await api('POST', '/api/books', fd);
        location.href = `/book/${encodeURIComponent(r.id)}`;
      } catch (e) {
        msg.textContent = `上传失败：${e.message}`;
        drop.classList.remove('busy');
      }
    }
    $('#pick').addEventListener('click', () => input.click());
    input.addEventListener('change', () => upload(input.files[0]));
    ['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', e => upload(e.dataTransfer.files[0]));

    // 有书在分析或翻译时，每 3 秒刷新卡片上的状态和进度
    let timer = 0;
    async function poll() {
      let books;
      try { books = await api('GET', '/api/books'); } catch { books = null; }
      if (books) {
        for (const b of books) {
          const card = $$('.card').find(c => c.dataset.id === b.id);
          if (!card) continue;
          setBadge(card.querySelector('.js-badge'), b.status);
          card.querySelector('.js-done').textContent = `已译 ${b.done} / ${b.total} 章`;
          card.querySelector('.js-cost').textContent = money(b.cost);
        }
        if (!books.some(b => isBusy(b.status))) return;
      }
      timer = setTimeout(poll, 3000);
    }
    if ($$('.card .badge').some(b => isBusy(b.className.replace(/.*s-/, '')))) timer = setTimeout(poll, 3000);
  }

  // ---------- 书的详情 ----------
  function initBook() {
    const id = W.id;
    const base = `/api/books/${encodeURIComponent(id)}`;
    const spread = typeof W.spread === 'number' ? W.spread : 0.3;
    let status = W.status || {};
    const range = c => `$${(c * (1 - spread)).toFixed(2)}～$${(c * (1 + spread)).toFixed(2)}`;

    // 勾选与费用汇总
    const rows = $$('#rows tr');
    const start = $('#start');
    function chosen() { return rows.filter(r => r.querySelector('input').checked); }
    function updateSum() {
      if (!start) return;
      const sel = chosen();
      const costs = sel.map(r => r.dataset.cost);
      const priced = costs.every(c => c !== '');
      const sum = costs.reduce((a, c) => a + (c === '' ? 0 : +c), 0) + (sel.length ? (+W.light || 0) : 0);
      const sumEl = $('#selSum');
      if (!sel.length) {
        sumEl.textContent = '还没有选章节';
        start.textContent = '开始翻译';
      } else if (priced) {
        sumEl.textContent = `已选 ${sel.length} 章，预估约 ${range(sum)}`;
        start.textContent = `开始翻译（约 ${range(sum)}）`;
      } else {
        sumEl.textContent = `已选 ${sel.length} 章（这个模型没有价目，无法估算费用）`;
        start.textContent = '开始翻译';
      }
      start.disabled = !sel.length || isBusy(status.status);
    }
    rows.forEach(r => r.querySelector('input').addEventListener('change', updateSum));
    $('#selAll')?.addEventListener('click', () => { rows.forEach(r => { r.querySelector('input').checked = true; }); updateSum(); });
    $('#selNone')?.addEventListener('click', () => { rows.forEach(r => { r.querySelector('input').checked = false; }); updateSum(); });
    start?.addEventListener('click', async () => {
      const ids = chosen().map(r => r.dataset.id);
      if (!ids.length) return;
      start.disabled = true;
      try { render(await api('POST', `${base}/translate`, {chapters: ids})); schedule(); }
      catch (e) { toast(e.message); updateSum(); }
    });

    // 删除（二次确认）
    $('#del')?.addEventListener('click', async () => {
      if (isBusy(status.status)) { toast('这本书正在翻译或排队，请先暂停再删除'); return; }
      if (!confirm('删除这本书？原书、译文和阅读页都会删掉，不能恢复。')) return;
      try { await api('DELETE', base); location.href = '/'; } catch (e) { toast(e.message); }
    });

    // 进度面板
    const panel = $('#progress'), pauseBtn = $('#pauseBtn'), resumeBtn = $('#resumeBtn');
    function render(st) {
      status = st;
      setBadge($('#statusBadge'), st.status);
      const done = $('#doneCount');
      if (done) done.textContent = String(st.done);
      const p = st.progress || {};
      const active = isBusy(st.status);
      const resumable = ['paused', 'interrupted', 'error'].includes(st.status);
      if (!panel) return;
      panel.hidden = !(active || resumable) || (st.kind === 'analyze' && st.status === 'preparing');
      let text = '';
      if (st.status === 'queued') text = st.position > 1 ? `排队中（前面还有 ${st.position - 1} 个任务）` : '排队中…';
      else if (st.status === 'preparing') text = '正在重新分析全书（约 20 秒）…';
      else if (p.stage === 'glossary') text = '统一专名译名、翻译章节标题…';
      else if (p.stage === 'render') text = st.status === 'running' ? '生成阅读页…' : label(st.status);
      else if (p.stage === 'translate') {
        const n = (p.chapter || '').replace(/^c/, '');
        text = `第 ${n} 章 · 第 ${p.batch} / ${p.batches} 批`;
        if (!active) text = `${label(st.status)} · 停在${text}`;
      } else text = label(st.status);
      if (st.stopping) text += '（正在暂停：等这一批翻完）';
      $('#pText').textContent = text;
      const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
      const bar = $('#pBar');
      bar.setAttribute('aria-valuenow', String(pct));
      bar.firstElementChild.style.width = `${pct}%`;
      const u = p.usage || {};
      $('#pMeta').textContent = p.total
        ? `${p.done} / ${p.total} 批 · 本次已用 ${fmtInt(u.input_tokens)} + ${fmtInt(u.output_tokens)} tokens · ${money(u.cost)}`
        : '';
      $('#pMsg').textContent = st.status === 'error' || st.status === 'interrupted' ? (st.message || '') : '';
      pauseBtn.hidden = !active || st.stopping;
      resumeBtn.hidden = !resumable;
      if (start) start.disabled = !chosen().length || active;
    }
    pauseBtn?.addEventListener('click', async () => {
      pauseBtn.disabled = true;
      try { render(await api('POST', `${base}/pause`)); } catch (e) { toast(e.message); }
      pauseBtn.disabled = false;
    });
    resumeBtn?.addEventListener('click', async () => {
      resumeBtn.disabled = true;
      try { render(await api('POST', `${base}/resume`)); schedule(); } catch (e) { toast(e.message); }
      resumeBtn.disabled = false;
    });

    // 每 2 秒查一次状态；任务结束（从忙变成不忙）时刷新整页，章节表和按钮跟着更新
    let timer = 0;
    function schedule() { clearTimeout(timer); timer = setTimeout(poll, 2000); }
    async function poll() {
      let st;
      try { st = await api('GET', `${base}/status`); } catch { schedule(); return; }
      const was = isBusy(status.status) || status.stopping;
      render(st);
      if (isBusy(st.status) || st.stopping) schedule();
      else if (was) location.reload();
    }
    render(status);
    updateSum();
    if (isBusy(status.status) || status.stopping) schedule();
  }

  // ---------- 设置 ----------
  function initSettings() {
    const testBtn = $('#testBtn'), testMsg = $('#testMsg');
    testBtn.addEventListener('click', async () => {
      testBtn.disabled = true;
      testMsg.textContent = '正在测试…';
      try { const r = await api('POST', '/api/settings/test'); testMsg.textContent = r.message; testMsg.className = `msg ${r.ok ? 'ok' : 'err'}`; }
      catch (e) { testMsg.textContent = e.message; testMsg.className = 'msg err'; }
      testBtn.disabled = false;
    });
    const dictBtn = $('#dictBtn'), dictMsg = $('#dictMsg');
    const STATES = {idle: '', queued: '已排队，等前面的任务做完…', running: '正在下载和建库…', done: '词库已重建', error: '重建失败：'};
    function showDict(r) {
      dictMsg.textContent = (has(STATES, r.state) ? STATES[r.state] : '') + (r.state === 'error' ? r.message : '');
      dictBtn.disabled = r.state === 'queued' || r.state === 'running';
      if (dictBtn.disabled) setTimeout(async () => {
        try { showDict((await api('GET', '/api/settings')).rebuild); } catch { /* 下次再试 */ }
      }, 3000);
    }
    dictBtn.addEventListener('click', async () => {
      try { showDict(await api('POST', '/api/settings/rebuild-dict')); } catch (e) { toast(e.message); }
    });
    showDict(W.rebuild || {state: 'idle'});
  }

  if (page === 'shelf') initShelf();
  else if (page === 'book') initBook();
  else if (page === 'settings') initSettings();
})();
```

- [ ] **Step 5: 新建 web.css**

`src/readbuddy/web/assets/web.css`：

```css
/* 书搭子网页界面。配色和字体沿用阅读页（米白底、砖红强调色、只用系统字体）。 */
:root {
  --font-en: Charter, "Bitstream Charter", "Iowan Old Style", "Sitka Text", Cambria, Georgia, "Noto Serif", serif;
  --font-zh: "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", sans-serif;
  --bg: #F7F3EA; --panel: #EFE9DC; --card: #FBF8F1; --ink: #23201B; --zh: #47423A; --muted: #6F685C;
  --rule: #E2DACB; --accent: #A23B2A; --accent-ink: #FFFFFF; --tint: rgba(162,59,42,.10);
  --ok: #3F6B3A; --warn: #8A5A12; --err: #A23B2A;
  color-scheme: light;
}
* { box-sizing: border-box; }
html { background: var(--bg); color: var(--ink); font: 16px/1.6 var(--font-zh); -webkit-font-smoothing: antialiased; }
body { margin: 0; }
a { color: var(--accent); }
button, input { font: inherit; color: inherit; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 3px; }
code { font-size: .9em; background: var(--panel); padding: .05em .35em; border-radius: 4px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.skip { position: absolute; left: -999px; top: .5rem; background: var(--ink); color: var(--bg); padding: .4rem .8rem; border-radius: 4px; z-index: 50; }
.skip:focus { left: .5rem; }

/* ---------- 顶栏 ---------- */
.top { display: flex; align-items: baseline; gap: 1rem; padding: .9rem clamp(1rem, 4vw, 2.5rem);
  border-bottom: 1px solid var(--rule); }
.brand { font-size: 1.25rem; font-weight: 700; letter-spacing: .08em; color: var(--ink); text-decoration: none; }
.tagline { color: var(--muted); font-size: 13px; }
.top nav { margin-left: auto; display: flex; gap: 1.2rem; font-size: 14px; }
.top nav a { color: var(--muted); text-decoration: none; padding: .2rem 0; border-bottom: 2px solid transparent; }
.top nav a:hover { color: var(--ink); }
.top nav a[aria-current="page"] { color: var(--ink); border-bottom-color: var(--accent); }
main { max-width: 68rem; margin: 0 auto; padding: 2rem clamp(1rem, 4vw, 2.5rem) 5rem; }
h1 { font-weight: 600; text-wrap: balance; }

/* ---------- 按钮 ---------- */
.btn { display: inline-flex; align-items: center; gap: .3em; padding: .45rem 1rem; border: 1px solid var(--rule);
  border-radius: 6px; background: var(--card); color: var(--ink); text-decoration: none; cursor: pointer;
  font-size: 14px; line-height: 1.4; touch-action: manipulation; }
.btn:hover { border-color: var(--muted); }
.btn.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
.btn.primary:hover { filter: brightness(1.08); }
.btn.danger { color: var(--err); }
.btn.small { padding: .2rem .7rem; font-size: 13px; }
.btn:disabled, .btn[aria-disabled="true"] { opacity: .45; cursor: not-allowed; pointer-events: none; }
.actions { display: flex; flex-wrap: wrap; gap: .6rem; margin-top: 1rem; }

/* ---------- 状态标签 ---------- */
.badge { display: inline-block; padding: .05rem .55rem; border-radius: 999px; font-size: 12px; border: 1px solid var(--rule);
  color: var(--muted); background: var(--card); white-space: nowrap; }
.badge.s-running, .badge.s-preparing, .badge.s-queued { color: var(--accent); border-color: currentColor; background: var(--tint); }
.badge.s-done { color: var(--ok); border-color: currentColor; }
.badge.s-error, .badge.s-interrupted, .badge.s-paused { color: var(--warn); border-color: currentColor; }

/* ---------- 书架 ---------- */
.drop { border: 1.5px dashed var(--rule); border-radius: 10px; padding: 1.6rem 1.8rem; background: var(--card);
  transition: border-color .15s, background-color .15s; margin-bottom: 2.5rem; }
.drop.over { border-color: var(--accent); background: var(--tint); }
.drop.busy { opacity: .7; }
.drop-title { font-size: 1.1rem; margin: 0 0 .4rem; }
.drop p { margin: .3rem 0; }
.hint { color: var(--muted); font-size: 13px; }
.msg { min-height: 1.4em; font-size: 14px; margin: .6rem 0 0; }
.msg.ok { color: var(--ok); }
.msg.err { color: var(--err); }
.empty { color: var(--muted); text-align: center; padding: 3rem 0; }
.books { list-style: none; padding: 0; margin: 0; display: grid; gap: 1.6rem 1.4rem;
  grid-template-columns: repeat(auto-fill, minmax(10.5rem, 1fr)); }
.card a { display: block; color: inherit; text-decoration: none; border-radius: 8px; }
.card a:hover .cover { transform: translateY(-2px); box-shadow: 0 6px 18px rgba(35,32,27,.14); }
.cover { aspect-ratio: 2 / 3; border-radius: 6px; overflow: hidden; background: var(--panel);
  box-shadow: 0 2px 8px rgba(35,32,27,.10); transition: transform .15s, box-shadow .15s; }
.cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
.titlecard { display: flex; flex-direction: column; justify-content: center; gap: .6rem; padding: 1rem;
  background: linear-gradient(160deg, #EADFCB, #DCCDB2); border: 1px solid var(--rule); }
.titlecard span { font-family: var(--font-en); font-size: 1.1rem; line-height: 1.3; overflow-wrap: anywhere; }
.titlecard small { font-family: var(--font-en); color: var(--muted); font-size: .8rem; }
.info h2 { font-family: var(--font-en); font-size: 1rem; font-weight: 600; line-height: 1.35; margin: .7rem 0 .1rem;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.info .author { font-family: var(--font-en); color: var(--muted); font-size: 13px; margin: 0; }
.info .stat { font-size: 13px; color: var(--zh); margin: .3rem 0 .3rem; font-variant-numeric: tabular-nums; }
.info p { margin: 0; }

/* ---------- 书的详情 ---------- */
.head { display: grid; grid-template-columns: 9rem 1fr; gap: 1.8rem; align-items: start; margin-bottom: 2rem; }
.head h1 { font-family: var(--font-en); font-weight: 400; font-size: clamp(1.6rem, 3vw, 2.2rem); line-height: 1.2; margin: .2rem 0; }
.head .author { font-family: var(--font-en); color: var(--muted); margin: 0 0 .6rem; }
.facts { color: var(--zh); font-size: 14px; margin: 0; font-variant-numeric: tabular-nums; }
.panel { background: var(--card); border: 1px solid var(--rule); border-radius: 10px; padding: 1.1rem 1.4rem; margin-bottom: 1.8rem; }
.panel h2 { font-size: 1.05rem; margin: 0 0 .6rem; }
.ptext { margin: 0 0 .6rem; font-weight: 600; }
.pbar { height: 8px; border-radius: 999px; background: var(--panel); overflow: hidden; }
.pbar span { display: block; height: 100%; width: 0; background: var(--accent); transition: width .4s; }
.pmeta { color: var(--muted); font-size: 13px; margin: .5rem 0 0; font-variant-numeric: tabular-nums; }
.pmsg { color: var(--warn); font-size: 14px; margin: .4rem 0 0; }
.pmsg:empty { display: none; }
.analyzing { color: var(--muted); padding: 2rem 0; }
.tablehead { display: flex; align-items: baseline; justify-content: space-between; gap: 1rem; }
.tablehead h2 { font-size: 1.1rem; margin: 0 0 .6rem; }
.tools { display: flex; gap: .5rem; }
.tablewrap { overflow-x: auto; border: 1px solid var(--rule); border-radius: 8px; background: var(--card); }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { padding: .55rem .8rem; text-align: left; border-bottom: 1px solid var(--rule); vertical-align: top; }
thead th { font-weight: 600; color: var(--muted); font-size: 13px; background: var(--panel); position: sticky; top: 0; }
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--tint); }
td.sel { width: 2.5rem; }
td.sel input { width: 1.05rem; height: 1.05rem; accent-color: var(--accent); }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td.name label { font-family: var(--font-en); cursor: pointer; }
td.name small { display: block; color: var(--muted); font-family: var(--font-en); font-style: italic; font-size: 12.5px; }
.st { font-size: 13px; white-space: nowrap; }
.st.new { color: var(--muted); }
.st.ok { color: var(--ok); }
.st.warn { color: var(--warn); }
.sum { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .8rem; margin: 1rem 0 .4rem; }
.sum p { margin: 0; font-variant-numeric: tabular-nums; }
.parse { margin-top: 2.2rem; color: var(--zh); font-size: 14px; }
.parse summary { cursor: pointer; color: var(--muted); }
.parse ul { padding-left: 1.2rem; }

/* ---------- 设置 ---------- */
.kv { display: grid; grid-template-columns: 6rem 1fr; gap: .4rem 1rem; margin: 0 0 .8rem; font-size: 14px; }
.kv dt { color: var(--muted); }
.kv dd { margin: 0; }

/* ---------- 提示条 ---------- */
.toast { position: fixed; left: 50%; bottom: 1.5rem; transform: translate(-50%, 1rem); background: var(--ink); color: var(--bg);
  padding: .6rem 1.1rem; border-radius: 8px; font-size: 14px; opacity: 0; pointer-events: none; transition: opacity .2s, transform .2s; margin: 0; }
.toast.show { opacity: 1; transform: translate(-50%, 0); }

@media (max-width: 640px) {
  .head { grid-template-columns: 6rem 1fr; gap: 1rem; }
  .tagline { display: none; }
  th, td { padding: .5rem .5rem; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; }
}
```

- [ ] **Step 6: app.py 加页面路由和静态文件**

```python
from contextlib import asynccontextmanager
from pathlib import Path
```

替换为：

```python
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
```

```python
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
```

替换为：

```python
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
```

```python
from .jobs import JobQueue
from .store import Store
```

替换为：

```python
from . import pages
from .jobs import JobQueue
from .store import Store
```

```python
LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1', '[::1]'}
```

替换为：

```python
LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1', '[::1]'}
STATIC = {'web.js': 'text/javascript; charset=utf-8', 'web.css': 'text/css; charset=utf-8'}
```

```python
    # ---------- 设置 ----------

    @app.get('/api/settings')
```

替换为：

```python
    # ---------- 页面 ----------

    @app.get('/', response_class=HTMLResponse)
    def shelf_page():
        return pages.shelf_page(list_books())

    @app.get('/book/{bid}', response_class=HTMLResponse)
    def book_page(bid: str):
        try:
            return pages.book_page(book_detail(bid))
        except HTTPException:
            return HTMLResponse(pages.not_found_page(), status_code=404)

    @app.get('/settings', response_class=HTMLResponse)
    def settings_page():
        return pages.settings_page(get_settings())

    @app.get('/static/{name}')
    def static(name: str):
        if name not in STATIC:
            raise HTTPException(404, '没有这个文件')
        text = resources.files('readbuddy').joinpath('web', 'assets', name).read_text(encoding='utf-8')
        return Response(text, media_type=STATIC[name], headers={'Cache-Control': 'no-cache'})

    # ---------- 设置 ----------

    @app.get('/api/settings')
```

`pyproject.toml` 里

```toml
readbuddy = ["assets/*"]
```

替换为：

```toml
readbuddy = ["assets/*", "web/assets/*"]
```

- [ ] **Step 7: 运行测试**

Run: `./dev pytest -q tests/test_web_pages.py 2>&1 | tail -1 && ./dev pytest -q 2>&1 | tail -1`
Expected: `8 passed`；全量 `338 passed`。

- [ ] **Step 8: 本机看一眼（不花钱）**

```bash
mkdir -p out/web-shots
docker compose -f compose.dev.yml run -d --rm --name rb-web -p 127.0.0.1:8781:8781 dev python -m readbuddy serve --host 0.0.0.0
until curl -sf http://127.0.0.1:8781/api/health; do sleep 1; done
agent-browser open http://127.0.0.1:8781/
agent-browser screenshot out/web-shots/t5-shelf.png
agent-browser close
docker stop rb-web
```
Expected：用 Read 看截图：顶栏「书搭子」、上传区、空书架提示，米白底、砖红按钮，没有乱码；`docker logs` 里没有 500。

- [ ] **Step 9: 提交**

```bash
git add src/readbuddy/web/pages.py src/readbuddy/web/assets/web.js src/readbuddy/web/assets/web.css src/readbuddy/web/app.py \
  pyproject.toml tests/test_web_pages.py
git commit -m "feat: 网页界面的书架、详情、设置页（勾选章节、费用汇总、进度、暂停和继续）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 打包与部署（依赖、生产镜像、compose.yml、README）

**Files:**
- Modify: `pyproject.toml`、`README.md`
- Create: `docker/Dockerfile`、`compose.yml`、`.dockerignore`

- [ ] **Step 1: pyproject 加依赖**

```toml
    "spacy>=3.8,<3.9",
]
```

替换为：

```toml
    "spacy>=3.8,<3.9",
    "fastapi>=0.115",          # 网页界面（python -m readbuddy serve）
    "uvicorn>=0.30",
    "python-multipart>=0.0.9", # 上传文件
]
```

- [ ] **Step 2: 生产镜像**

新建 `docker/Dockerfile`：

```dockerfile
# 常驻运行的网页服务镜像（compose.yml 用）：和开发镜像同样的 Python + spaCy 小模型，不装 chromium、pytest
FROM python:3.13-slim-trixie
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
 && pip install --no-cache-dir https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
 && useradd -u 1000 -m app && mkdir -p /data && chown app /data
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8 READBUDDY_DATA=/data
USER app
VOLUME /data
EXPOSE 8781
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8781/api/health')"
CMD ["python", "-m", "readbuddy", "serve", "--host", "0.0.0.0", "--port", "8781"]
```

新建 `.dockerignore`（`data/` 有 80 MB 的词库和缓存，`books/` 有原书，都不能进构建上下文）：

```
.git
.env
data/
out/
books/
mockup/
**/__pycache__
.pytest_cache
*.egg-info
```

新建 `compose.yml`：

```yaml
# 书搭子网页界面（常驻）。启动：docker compose up -d --build，然后用 SSH 端口转发访问 http://127.0.0.1:8781
# 只映射到宿主机的 127.0.0.1；大模型凭据放在 .env（不进仓库），词库、缓存、书都在 ./data
name: readbuddy
services:
  web:
    build:
      context: .
      dockerfile: docker/Dockerfile
    image: readbuddy
    restart: unless-stopped
    ports:
      - "127.0.0.1:8781:8781"
    env_file:
      - path: .env
        required: false
    volumes:
      - ./data:/data
```

- [ ] **Step 3: README 加「网页界面」一节**

在 `## 开发` 这一行**前面**插入：

```markdown
## 网页界面

在网页上上传 EPUB、看章节清单和费用预估、勾选章节翻译、看进度、暂停或继续、直接阅读，以后再分次补翻。命令行照常可用。

```bash
docker compose up -d --build        # 常驻运行（restart: unless-stopped），dockge 里也可以直接用这个 compose.yml
```

- 只监听宿主机的 `127.0.0.1:8781`，没有登录。在自己电脑上用 SSH 端口转发访问：`ssh -L 8781:127.0.0.1:8781 <服务器>`，然后打开 http://127.0.0.1:8781 。
- 如果转发后用的不是 `127.0.0.1` / `localhost` 这个名字，要把它写进 `.env` 的 `READBUDDY_ALLOWED_HOSTS`（逗号分隔），否则会被拒绝。
- 大模型凭据和模型名照样从 `.env` 读（和命令行同一份），网页上只显示、不修改；改了要 `docker compose restart`。
- 数据都在 `./data`：词库和翻译缓存与命令行共用；每本书在 `data/books/<编号>/`（原书、预览、book.json、阅读页 `site/`）。第一次使用前先在「设置」里点「重建词库」，或运行 `./dev python -m readbuddy fetch-dict`。
- 同一时间只翻一本书，其余排队。「暂停」会等当前这一批翻完再停，已翻完的章节马上能读；服务重启时没跑完的任务显示「已中断」，点「继续」接着翻（已翻过的批次走缓存，不重复花钱）。
- 「下载阅读页 zip」得到的网页解开后用浏览器直接打开（`file://`）就能读。
- 开发时也可以直接在开发容器里起服务：`docker compose -f compose.dev.yml run --rm -p 127.0.0.1:8781:8781 dev python -m readbuddy serve --host 0.0.0.0`。
```

- [ ] **Step 4: 构建并试跑生产镜像**

```bash
docker compose build
docker compose up -d
until [ "$(docker inspect -f '{{.State.Health.Status}}' readbuddy-web-1)" != starting ]; do sleep 2; done
docker inspect -f '{{.State.Health.Status}}' readbuddy-web-1
curl -s http://127.0.0.1:8781/api/health
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8781/static/web.js
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8781/api/books/x/pause
docker compose down
```
Expected：`healthy`；`{"ok":true}`；`200`（web.js 打进了包）；`403`（没带 `X-Requested-With`）。`ss -ltn | grep 8781` 在运行时只显示 `127.0.0.1:8781`。

- [ ] **Step 5: 全量测试**

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `338 passed`。

- [ ] **Step 6: 提交**

```bash
git add pyproject.toml README.md docker/Dockerfile compose.yml .dockerignore
git commit -m "build: 网页界面的生产镜像和 compose.yml（只映射 127.0.0.1:8781），README 加使用说明

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: 浏览器实测（开发容器起服务，上传战时日记，翻 3 小章，暂停和继续）

**花费上限 $0.3**：只翻 Day 10（`c27`，9 段）、Day 11（`c29`，6 段）、Day 17（`c42`，5 段）。按 preview 实测的单章预估：0.039 + 0.035 + 0.045，加第一次的术语表和标题 0.011，中间值约 $0.13（区间约 $0.09~$0.17）。**不要点「全选」后开始翻译**（全书约 $3~$5.5）。

**Files:** 不改代码；截图放 `out/web-shots/`（`out/` 不进仓库）。

- [ ] **Step 1: 前置检查**

Run: `git status --short && ls data/ecdict.db data/phrase-list.tsv books/war-diary.epub && ./dev python -m readbuddy ping`
Expected：工作区干净；三个文件都在；「连接正常：…」。没有凭据就停下汇报。

- [ ] **Step 2: 起服务（开发容器，端口只映射到本机）**

```bash
mkdir -p out/web-shots
docker compose -f compose.dev.yml run -d --rm --name rb-web -p 127.0.0.1:8781:8781 dev python -m readbuddy serve --host 0.0.0.0
until curl -sf http://127.0.0.1:8781/api/health; do sleep 1; done
```

- [ ] **Step 3: 上传与分析**

```bash
agent-browser open http://127.0.0.1:8781/
agent-browser upload "#file" "$PWD/books/war-diary.epub"
agent-browser wait "#analyzing"
agent-browser screenshot out/web-shots/1-analyzing.png
until curl -s http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is/status | grep -q '"status":"ready"'; do sleep 2; done
agent-browser reload
agent-browser screenshot --full out/web-shots/2-detail.png
```
Expected：跳到详情页，先显示「正在分析……」，约 20~40 秒后自动刷新出 61 章的章节表，默认全选，底部「已选 61 章，预估约 $2.96～$5.49」一类；封面显示。（如果 `agent-browser upload` 不可用，用 `curl -s -X POST -H 'X-Requested-With: readbuddy' -F 'file=@books/war-diary.epub' http://127.0.0.1:8781/api/books` 上传，再打开详情页。）

- [ ] **Step 4: 选两章开始翻译，翻译中途暂停，再继续**

```bash
agent-browser click "#selNone"
agent-browser check "#ck-c27"
agent-browser check "#ck-c29"
agent-browser get text "#selSum"
agent-browser screenshot out/web-shots/3-selected.png
agent-browser click "#start"
until curl -s http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is/status | grep -q '"stage":"translate"'; do sleep 1; done
agent-browser screenshot out/web-shots/4-progress.png
agent-browser click "#pauseBtn"
until curl -s http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is/status | grep -q '"status":"paused"'; do sleep 2; done
agent-browser reload
agent-browser screenshot out/web-shots/5-paused.png
curl -s http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is | python3 -c "import json,sys; m=json.load(sys.stdin)['meta']; print(m['status'], m['chapters'], m['done'], m['usage'])"
agent-browser click "#resumeBtn"
until curl -s http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is/status | grep -q '"status":"done"'; do sleep 3; done
agent-browser reload
agent-browser screenshot --full out/web-shots/6-done.png
```
Expected：
- `#selSum` 是「已选 2 章，预估约 $0.06～$0.11」左右（含第一次的轻量模型费用）；按钮文字同样带区间；
- `4-progress.png`：进度面板「第 27 章 · 第 1 / 2 批」或「第 29 章 …」、进度条、「已用 … tokens · $…」、「暂停」按钮；
- 暂停后：状态「已暂停」，按钮变成「继续」；打印的 `chapters` 是还没翻完的章节（两章各 2 批、并行翻，常见情况是两章都没翻完 → `['c27', 'c29']`、`done` 为 `{}`，「阅读」仍是灰的）；
- 继续后：两章都是「已译」，「阅读」「下载阅读页 zip」可点；累计花费 ≤ $0.15。

- [ ] **Step 5: 补翻一章（验证合并和术语表复用）**

```bash
agent-browser click "#selNone"
agent-browser check "#ck-c42"
agent-browser get text "#selSum"
agent-browser click "#start"
until curl -s http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is/status | grep -q '"status":"done"'; do sleep 3; done
./dev python - <<'EOF'
from readbuddy.model import Book
b = Book.load('data/books/you-don-t-know-what-war-is/book.json')
print([c.id for c in b.chapters], len(b.glossary), [c.title_zh for c in b.chapters])
print(sum(p.status == 'pending' for c in b.chapters for p in c.paras), 'pending')
EOF
ls data/books/you-don-t-know-what-war-is/site
```
Expected：`#selSum` 不再含轻量模型费用（「已选 1 章，预估约 $0.03～$0.06」左右）；book.json 里 `['c27', 'c29', 'c42']`、术语表条数和第一次一样；`site/` 里有 `index.html c27.html c29.html c42.html assets images`，没有 `site.new`、`site.old`。

- [ ] **Step 6: 阅读页和 zip**

```bash
agent-browser open http://127.0.0.1:8781/book/you-don-t-know-what-war-is/read/c27.html
agent-browser click "#tocBtn"
agent-browser screenshot out/web-shots/7-read-toc.png
agent-browser click "a.shelf"
agent-browser get url
curl -s -o out/web-shots/war.zip http://127.0.0.1:8781/api/books/you-don-t-know-what-war-is/download
cd out/web-shots && rm -rf war-zip && mkdir war-zip && cd war-zip && unzip -q ../war.zip && cd ../../..
agent-browser open "file://$PWD/out/web-shots/war-zip/you-don-t-know-what-war-is/c27.html"
agent-browser click "#tocBtn"
agent-browser screenshot out/web-shots/8-zip-file.png
agent-browser close
```
Expected：`7-read-toc.png` 目录抽屉顶部有砖红色「← 返回书架」，目录只列 3 章；点了以后 URL 是 `http://127.0.0.1:8781/`；`8-zip-file.png`（file://）目录抽屉里**没有**「返回书架」，正文、译文、边注正常。

- [ ] **Step 7: 收尾**

```bash
docker stop rb-web
```
用 Read 逐张查看 `out/web-shots/*.png`。**不要发 Telegram**（由主控发）。汇报给主控：每一步的输出、暂停时的 `chapters`/`done`、三次任务后的累计花费、截图路径和观感（书架卡片、详情页章节表、进度面板、已暂停状态、阅读页的「返回书架」、file:// 下不显示）。这一步不改代码，没有要提交的内容；发现的问题记下来，交给 Task 8 一起改。

---

### Task 8: 界面审查（frontend-design、web-design-guidelines 两个 skill）和打磨

**Files:**
- Modify（按审查结果）：`src/readbuddy/web/assets/web.css`、`src/readbuddy/web/assets/web.js`、`src/readbuddy/web/pages.py`；对应的 `tests/test_web_pages.py` 断言

- [ ] **Step 1: 调用两个 skill 审查**

先用 Skill 工具调用 `frontend-design`，给它 Task 7 的截图（`out/web-shots/2-detail.png`、`4-progress.png`、`6-done.png`、书架截图）和 `web/pages.py`、`web/assets/web.css`，请它按「沿用阅读页的米白底、砖红强调色、系统字体，安静的读书工具」这个方向提意见（层次、留白、卡片、表格、进度面板、空状态、移动端）。再调用 `web-design-guidelines` 审查同样三个文件（无障碍：标签、焦点、对比度、`aria-live`、按钮和链接语义、键盘可达；表单；动效偏好）。

- [ ] **Step 2: 列清单，只改值得改的**

把两份意见合成一个清单，逐条标「改 / 不改（理由）」。约束：不引入框架、字体文件、构建步骤；不改接口和 `window.RB_WEB` 的结构；文字仍只用 `textContent` 写入；所有改动保持 `test_web_pages.py` 通过（断言里的文案改了就同步改测试，并在提交说明里写清楚）。

- [ ] **Step 3: 修改并验证**

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `338 passed`（审查若新增测试，按实际数目）。

按 Task 7 Step 2 的方法重新起服务（书已经在 `data/books/` 里，不需要再翻译、不花钱），截图对比书架、详情（含已译 / 未译混合的章节表）、设置页，以及 375px 宽的手机视图：

```bash
agent-browser set viewport 375 812
agent-browser open http://127.0.0.1:8781/book/you-don-t-know-what-war-is
agent-browser screenshot --full out/web-shots/9-mobile.png
agent-browser set viewport 1280 900
agent-browser open http://127.0.0.1:8781/settings
agent-browser screenshot out/web-shots/10-settings.png
agent-browser close
docker stop rb-web
```

- [ ] **Step 4: 提交**

```bash
git add src/readbuddy/web tests/test_web_pages.py
git commit -m "style: 按 frontend-design 和 web-design-guidelines 审查打磨网页界面

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

汇报：两份审查的要点、改了什么、没改什么及理由、前后截图路径。

---

## 自查

- **规格覆盖**：§1 目标 → 全部任务；§2 决策：只监听 127.0.0.1:8781（Task 4 `serve` 默认、Task 6 compose 端口映射）、FastAPI + Python 生成 HTML + 一个原生 JS（Task 4、5）、compose.yml `restart: unless-stopped` 挂 `./data`（Task 6）、凭据只从环境读（设置页只显示，Task 5）、视觉沿用阅读页并用两个 skill 审查（Task 5、8）；§3 数据目录 → Task 2（编号、封面两条规则），book.json 的取舍见「取舍」第 1 条；§4 pipeline → Task 1（prepare 不调大模型、preview.json、run 合并 / 术语表和标题复用 / 小词典按已译章节重建 / site 只含已译章节 / 图片只写用到的 / progress / stop；命令行改用它），累计用量在 Task 3 写 meta；§5 任务队列 → Task 3（单线程 FIFO、七种状态 + ready、进度写 meta、暂停 / 继续、启动时 interrupted、上传后分析入队、LLMError → error、pending 照常完成并显示「N 段待补」），上传无效 400 在 Task 4；§6 页面 → Task 5（书架卡片 / 上传拖放 / 设置入口；详情头部按钮、二次确认删除、分析中自动刷新、章节表默认勾未译、全选全不选、实时汇总区间、开始翻译按钮带区间、进度面板、可折叠解析信息；阅读页静态文件和「返回书架」在 Task 1 + 4；设置页模型、主机名、测试连接、词库状态、重建词库）；§7 接口表 → Task 4 全部实现，另加 health 和 cover；200 MB、编号校验 → Task 4、2；§8 安全 → 127.0.0.1、转义（`test_web_pages` 用 `</script><img …>` 书名和 `<b>` 章名验证）、只在书目录里操作、zip 不跟随软链接（`test_web_store`）、阅读页路径穿越（`test_web_api`），另加 Host 和请求头防护；§9 测试 → pipeline（Task 1：两次合并、术语表不变、暂停只写完成的章节）、接口全流程和 404 / 400（Task 4）、命令行回归（`test_cli.py` 不改全过）、浏览器实测（Task 7）；§10 不做的事都没做。
- **占位符**：所有代码步骤都是完整文件或逐字的替换块；命令都有预期输出。Task 8 的具体改动取决于审查结果，只能给出流程和约束。
- **命名一致**：`prepare / preview / run / write_site / title_count / ping / SHELF_HREF` 在 `pipeline`；`Store / find_cover / ID_RE / BUSY` 在 `web.store`；`Job / JobQueue / RESUMABLE / DICT_JOB` 在 `web.jobs`；`create_app / MAX_UPLOAD / allowed_hosts / TranslateIn` 在 `web.app`；`STATUS_LABELS / cost_range / shelf_page / book_page / settings_page / not_found_page` 在 `web.pages`；meta 字段 `status / kind / message / chapters / progress / done / total / usage` 在 store、jobs、app、pages、web.js 里含义一致；`pages.BUSY`（页面上算「忙」）和 `store.BUSY`（重启时标中断）是同一组状态。
- **测试数**：274 → 288（Task 1）→ 305（Task 2）→ 315（Task 3）→ 330（Task 4）→ 338（Task 5）→ 338（Task 6、7 不加测试）。每个任务的中间状态都在副本里单独跑过一遍。
