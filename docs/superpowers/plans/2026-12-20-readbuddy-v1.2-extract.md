# 书搭子（readbuddy）v1.2 正文解析增强 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 解析（`extract`）按通用规则处理三类常见错误：章名写成普通段落（顺带识别副标题）、没有 epub:type 的脚注编号混进正文、版权页/出版社广告被当成正文；`--dry-run` 报告跳过的文档和脚注数量；网页显示副标题、脚注上标弹窗和注释段首的 ↩。短章不合并（设计 §2.4）。

**Architecture:** 全部规则放在 `extract.py`。① 切章之前按文档判断要不要整个跳过（`doc_skip_reason`：标记 / 名称 / 内容特征），结果记在 `Book.skipped_docs`（不进 book.json）。② 切章时，章里第一个文字块规范化后等于目录标签就去掉；紧跟章名的强调短行作为 `Chapter.subtitle`。③ 抽文字时用私用区占位符 `\ue000` 代替脚注编号（`_Refs.check` 判断哪些 `<a>` 算脚注），`_finish` 去掉占位符、算出编号在最终 `en` 里的偏移，并把注释段首的「编号 + 回链」单独拿出来；全书切完后把锚点解析成段落 id，写进 `Para.refs` / `Para.backref`。`glossary.translate_titles` 顺带翻副标题；`render.py` 把被引用注释的原文和译文嵌进引用所在章的 `RB_CH.fns`，`reader.js` 点上标弹窗。

**Tech Stack:** 同第一版：Python 3.13、pydantic 2、lxml、spaCy 3.8 + `en_core_web_sm` 3.8.0、SQLite（ECDICT）、anthropic SDK 1.x、pytest；前端原生 HTML/CSS/JS。

**Spec:** `docs/superpowers/specs/2026-12-20-readbuddy-extract-robustness-design.md`（本计划的依据）；第一版设计 `docs/superpowers/specs/2026-12-20-readbuddy-design.md`、v1.1 设计 `docs/superpowers/specs/2026-12-20-readbuddy-phrases-design.md`。

## Global Constraints

- 宿主机没有 pip，**所有 Python 命令都在开发容器里跑**：`./dev <命令>`（例：`./dev pytest -q`、`./dev python -m readbuddy ...`）。开发容器只挂载项目目录，`/tmp` 等宿主机路径在容器里看不到。
- `anthropic>=1.17,<2`：2.x 会发 `anthropic-version 2026-10-21`，sub2api 只认 `2023-06-01`。不要升级。
- 凭据只从环境变量读（`.env` 由 `./dev` 自动加载）；`.env`、`data/`、`out/`、`books/` 不进仓库。
- 稳定 id：章 `c{n}`，段 `c{n}-p{m}`，句 `c{n}-p{m}-s{k}`，词条 `c{n}-p{m}-n{i}`；本计划新增脚注上标 `c{n}-p{m}-f{j}`（`j` 是它在 `Para.refs` 里的序号）。
- 网页：只用系统字体；中英文之间**不加竖线或分隔符**；配色沿用第一版；视口 ≤900px 隐藏边注；必须能用 `file://` 直接打开（不用 fetch）。
- 网页里所有来自 EPUB 或大模型的文字都要转义：HTML 里用 `esc()`，内联 `<script>` 的 JSON 一律用 `_js_json()`；`reader.js` 里拼 HTML 一律 `esc()`，按键取数据一律先 `has(obj, key)`（`hasOwnProperty`）再取。
- 中文界面文案、注释用中文；代码标识符用英文。
- 已有机制必须保留：翻译缓存键是 `build_prompt(batch, [], glossary, dic)`（不含上文）；`ask(..., meta=meta)` 的 `meta['cached']` 用于「缓存里的整批回复不合格就直接拆」；词条按 `start` 排序、不和专名重叠、不跨句；`locate()` 容忍引号和空白差异，返回 `(起, 止)`。
- **`Para.en` 里不能有脚注编号。** 断句（`sents`）、词形（`lem`）、词条（`notes`）、专名（`names`）、候选短语（`phrases`）的偏移都按去掉编号后的 `en` 算，所以 `NoteRef.start` 也必须是最终 `en` 里的偏移；`WORD_RE`、短语匹配、翻译提示词都看不到编号。翻译缓存键只在 `en` 变了的段落（带脚注的段落）变化，这是预期的。
- `book.json` 向后兼容：新字段 `Chapter.subtitle`、`Chapter.subtitle_zh`、`Para.refs`、`Para.backref` 都有默认值，v1、v1.1 生成的文件照常读取；`Book.skipped_docs` 和 `Para.phrases` 一样 `exclude=True`，不写进 book.json。
- 测试规模：单元测试一律用 `tests/helpers.py` 的 `make_epub` 造的小 EPUB（不读真书）；真实翻译只跑《You Don't Know What War Is》的 4 章（`--chapters 6,11,19,60`，约 $0.33），**不要跑整本书**。
- 每个任务结束都要提交，提交信息末尾加：`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## 文件结构

```
src/readbuddy/
├── model.py        # 改：NoteRef；Para.refs、Para.backref；Chapter.subtitle、subtitle_zh；Book.skipped_docs（不序列化）
├── extract.py      # 改：doc_skip_reason（文档级跳过）；章名段落、副标题；_Refs / _finish（脚注引用与回链）
├── glossary.py     # 改：translate_titles 顺带翻副标题（id 为 c{n}-sub）
├── render.py       # 改：chap_head（副标题）；ref_html、render_en(p, targets)；para_index；RB_CH.fns；↩ 回链
├── cli.py          # 改：dry-run 列出跳过的文档、脚注数量、副标题
└── assets/
    ├── reader.js   # 改：点 .fn 上标弹注释（原文 + 译文 + 跳到注释），键盘可达
    └── reader.css  # 改：副标题、脚注上标、↩、弹窗里的注释
tests/
└── test_extract.py, test_cli.py, test_glossary.py, test_render.py, test_model.py   # 追加用例
```

## 规格里没说死、本计划的取舍

实现前已在仓库副本里按本计划写完代码、跑通全部测试（184 → 214 个），并对两本真书 dry-run 核对过。以下取舍都基于这次核对：

1. **文档级「标记」**：看 `<body>`，以及 body 只有一个子元素且它是 `<section>` 时的这个 section（「最外层 section」）。类型表 = v1 的 `SKIP_TYPES` 加 `seriespage`。
2. **「名称」规范化**：转小写、只留字母和数字（`also by`→`alsoby`，`02_eCopyright`→`02ecopyright`），关键词按包含判断；`ad`/`ads`/`bm` 先去掉首尾数字再要求整段相等（`66_BM`→`bm` 命中，`bmw_road`、`c03_ad`→`c03ad` 不命中）。文件名（去扩展名）和指向该文档的所有目录标签都查。
3. **「内容特征」**：可见文字按空白切词计数；网址看 `www.` / `http:` / `https:`；`Publishing`、`Press` 区分大小写、整词，`Books Ltd/Plc` 允许中间多个空格。
4. **跳过原因**带细节，便于排查：`标记（copyright-page）`、`名称（bm）`、`内容特征（ISBN、©×2、出版社）`。
5. **章名段落**：只比较章里第一个文字块（前面的图片不影响）；规范化和第 2 条相同。**去掉章名后章里没有正文的（BEFORE、HUNGARY 这类分部页）照样保留成只有章名的一页**（§2.4「照原书一章一页」）；同理，只有 h 标签章名的分部页现在也保留（以前会被丢掉）。
6. **副标题**在规格三条之外再加四条（都是用真书核出来的误判）：结尾是冒号、分号也不算（Notes 章的「General note on Yeva’s diary:」）；字母全大写的不算（每天之前的新闻标题页 `LEADERS IN FINAL PUSH…`）；必须**紧跟**章名、中间不隔图片（IRELAND 地图页的图例「Key」）；后面必须还有文字段落（献词页只有一句「For Granny」，不能把正文吃光）。只在认出了章名（h 标签被剥掉、或章名段落被去掉）时才找副标题。按规格，Day 13 的「…• Farewell!」以叹号结尾，仍留在正文里；《傲慢与偏见》第 1 章（扉页部分）的「by Jane Austen, with a Preface by George Saintsbury」会成为副标题，这算合理。
7. **副标题翻译**和章名同一次调用，行格式 `c{n}-sub ｜ 副标题`；只有书里有副标题时才在系统提示词后面追加一句说明，没有副标题的书提示词不变、标题翻译缓存照常命中。
8. **脚注编号判断**：链接文字去掉所有空白后 1~3 个字符，全是数字或 `*†‡§`；外部链接（带 `http:`、`mailto:` 这类协议）不算；必须有 `#片段` 且目标文档在书里。「在 `<sup>` 里」= 祖先或子孙里有 `sup`（Calibre 常见 `<a><sup>1</sup></a>`）。「目标那一行有链接指回」= 目标锚点所在的文字块（最近的 p/li/div… 祖先）里有一个链接，指向这个引用「自己的 id」（链接本身、里面元素、外层直到所在文字块的 id）。
9. **`epub:type="noteref"` 的引用**（v1 只是删掉）现在也记成 `NoteRef`；它的注释通常在 `aside epub:type="footnote"` 里被整个跳过，所以 `target` 为空，网页上只显示灰色上标。
10. **注释开头的「编号 + 回链」** = 段首（去掉空白后的第一个字符位置）的脚注链接，且它的目标那一行链回来；去掉它和后面紧跟的一个 `.`/`)`/`:`/`]` 及空白。`backref` = 回链目标所在段落的 id。
11. **去编号时的空格**：编号前是空格、后面是空格/标点/段尾时，去掉这个空格（`Okhtyrka ¹ was` → `Okhtyrka was`，`bomb ¹` → `bomb`）。
12. **`target` 解析**在全书切章之后做：锚点 → 块序号 → 段落 id。锚点落在被跳过的内容、图片块、被去掉的章名/副标题块上，`target` 都为空。
13. **注释内容怎么到网页**（`RB_CH` 是每章一份）：渲染时把被引用注释段落的 `en`、`zh`、跳转地址嵌进**引用所在章**的 `RB_CH.fns`，键 `c{n}-p{m}-f{j}`。注释所在章没生成（`--chapters` 没选到 Notes）时，上标显示为灰色、不弹窗。注释段首的 ↩ 只在引用所在章也生成时显示，形如「↩ 22」（编号从引用方的 `refs` 反查）。
14. **弹窗**：标题「注释 22」，先英文原文、后中文译文；注释还没翻译时显示「（注释还没翻译）」；中文设为「隐藏」时弹窗里也不显示中文；底部「跳到注释」链接（同章用 `#id`，跨章用 `c60.html#c60-p3`）。
15. **上标放在哪**：按 `start` 插在正文里；落在词条/专名范围内的，放到该标记后面；断句没覆盖到的位置，放在段末。
16. **实测章节**：`--chapters 6,11,19,60` = My Birthday（注 1–3，章名段落）、Day 2（注 4–9，副标题）、Day 6（注 19–24，副标题，聊天气泡里的脚注）、Notes（注释本身 + ↩）。

---

### Task 1: 跳过版权页、广告等书末杂项文档 + dry-run 列出跳过的文档

**Files:**
- Modify: `src/readbuddy/model.py`（`Book.skipped_docs`）
- Modify: `src/readbuddy/extract.py`（`_types`、`doc_skip_reason` 及辅助函数，`extract()` 里调用）
- Modify: `src/readbuddy/cli.py`（dry-run 打印跳过的文档）
- Test: `tests/test_extract.py`、`tests/test_cli.py`

**Interfaces:**
- Produces: `Book.skipped_docs: list[tuple[str, str]]`（(文件名, 原因)，`exclude=True`）。
- Produces: `readbuddy.extract._types(el) -> set[str]`（epub:type ∪ role 去 `doc-`）；常量 `DOC_SKIP_TYPES`、`NAME_KEYWORDS`、`NAME_EXACT`、`MAX_BOILERPLATE_WORDS = 400`；`_compact(name: str) -> str`；`_name_hit(name: str) -> str`；`_content_signals(text: str) -> list[str]`；`_visible_text(body) -> str`；`doc_skip_reason(path: str, body, labels: list[str]) -> str`（不跳过返回 `''`）。
- dry-run 输出行：`  跳过 {文件名}：{原因}`。

- [ ] **Step 0: 先存一份改动前的 dry-run 结果（Task 5 要对比）**

```bash
mkdir -p out
./dev python -m readbuddy translate books/war-diary.epub --dry-run 2>&1 | grep -v '^ Container' > out/v12-war-before.txt
./dev python -m readbuddy translate books/pride.epub --dry-run 2>&1 | grep -v '^ Container' > out/v12-pride-before.txt
grep -c '^  [0-9]' out/v12-war-before.txt out/v12-pride-before.txt
```
Expected: 两个文件第一行都是「《书名》共 62 章…」（docker compose 的 `Container … Creating` 进度行已滤掉，否则 Task 5 的 diff 会多出无关行）；章节行数分别是 62、62（war-diary 最后一章是 `62. eCopyright　BLOOMSBURY CHILDREN’S BOOKS`）。

- [ ] **Step 1: 写失败的测试**

`tests/test_extract.py` 文件末尾追加：
```python


def _chapters(p):
    book, _ = extract(Epub.load(p))
    return book, [(c.title, [x.en for x in c.paras]) for c in book.chapters]


def test_skip_doc_by_mark(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>',
            'legal.xhtml': '<section epub:type="copyright-page"><p>Some legal words here.</p></section>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Legal', 'legal.xhtml')]))
    assert chs == [('One', ['Body one.'])]
    assert book.skipped_docs == [('legal.xhtml', '标记（copyright-page）')]


def test_skip_doc_by_file_name_and_toc_label(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>',
            '02_eCopyright.xhtml': '<p>Bloomsbury Children’s Books.</p>',
            'extra.xhtml': '<p>More from this author.</p>',
            '66_BM.xhtml': '<p>If you’d like to help, Bloomsbury invites readers to support the work.</p>'}
    toc = [('One', 'c1.xhtml'), ('eCopyright', '02_eCopyright.xhtml'), ('Also by Jane Doe', 'extra.xhtml')]
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, toc))
    assert chs == [('One', ['Body one.'])]                       # 广告不再混进前一章
    assert book.skipped_docs == [('02_eCopyright.xhtml', '名称（copyright）'), ('extra.xhtml', '名称（alsoby）'),
                                 ('66_BM.xhtml', '名称（bm）')]


def test_short_names_only_match_whole(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>', 'bmw_road.xhtml': '<p>Road trip.</p>', 'c03_ad.xhtml': '<p>Advent.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Road', 'bmw_road.xhtml'),
                                                                ('Advent', 'c03_ad.xhtml')]))
    assert [t for t, _ in chs] == ['One', 'Road', 'Advent'] and book.skipped_docs == []


def test_skip_doc_by_content_signals(tmp_path):
    imprint = ('<p>First published 2022 by Example Publishing Plc</p><p>Text © 2022 A. Author</p>'
               '<p>Cover © 2022 B. Artist</p><p>ISBN: 978-1-0000-0000-0</p>')
    docs = {'c1.xhtml': '<p>Body one.</p>', 'x9.xhtml': imprint}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Info', 'x9.xhtml')]))
    assert chs == [('One', ['Body one.'])]
    assert book.skipped_docs == [('x9.xhtml', '内容特征（ISBN、©×2、出版社）')]


def test_content_signals_need_two_and_short_doc(tmp_path):
    thanks = ('<p>Thanks to everyone at Example Press for their help.</p>'
              '<p>And to my family, always.</p>')
    long_doc = '<p>' + 'word ' * 420 + 'ISBN 1 © ©</p>'
    docs = {'ack.xhtml': thanks, 'long.xhtml': long_doc}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Acknowledgments', 'ack.xhtml'),
                                                                ('Long', 'long.xhtml')]))
    assert [t for t, _ in chs] == ['Acknowledgments', 'Long'] and book.skipped_docs == []
```

`tests/test_cli.py` 文件末尾追加：
```python


def test_dry_run_reports_skipped_docs(env, capsys):
    tmp_path, _ = env
    epub = make_epub(tmp_path / 'x.epub', {'text.xhtml': BODY, '66_BM.xhtml': '<p>Buy our other books.</p>'},
                     [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '  跳过 66_BM.xhtml：名称（bm）' in capsys.readouterr().err
```

- [ ] **Step 2: 运行确认失败**

Run: `./dev pytest -q tests/test_extract.py tests/test_cli.py`
Expected: 6 个新用例 FAIL（`Book` 没有 `skipped_docs` 属性 / 版权页、广告仍然成章或混进前一章），其余原有用例 PASS。

- [ ] **Step 3: 模型加字段**

`src/readbuddy/model.py`，`Book` 里 `dictionary` 那一行后面加一行：
```python
    dictionary: dict[str, tuple[str, str]] = {}   # 本书小词典：词头 → (音标, 短释义)
    skipped_docs: list[tuple[str, str]] = Field(default_factory=list, exclude=True)   # extract 跳过的文档：(文件名, 原因)
```

- [ ] **Step 4: extract 实现文档级跳过**

`src/readbuddy/extract.py`：

(a) 模块文档字符串里，把
```python
- 每章开头的标题块不进正文（用作章名的后备）；没有目录时退回「一个文档一章」。
"""
```
换成
```python
- 每章开头的标题块不进正文（用作章名的后备）；没有目录时退回「一个文档一章」；
- 版权页、出版社广告这类书末杂项在切章之前按文档整个跳过（标记 / 名称 / 内容特征，见 doc_skip_reason）。
"""
```

(b) 把 `_skipped` 换成下面两个函数（抽出 `_types`，后面几个任务都要用）：
```python
def _types(el) -> set[str]:
    """epub:type 和 role（去掉 doc- 前缀）合在一起。"""
    return set((el.get(EPUB_TYPE) or '').split()) | {r.removeprefix('doc-') for r in (el.get('role') or '').split()}


def _skipped(el) -> bool:
    if not isinstance(el.tag, str):
        return False
    if _ln(el) in SKIP_TAGS:
        return True
    if _types(el) & SKIP_TYPES:
        return True
    return el.get('id') in SKIP_IDS or 'pg-boilerplate' in (el.get('class') or '')
```

(c) 在 `def _image_src(el) -> str | None:` 前面插入：
```python
DOC_SKIP_TYPES = SKIP_TYPES | {'seriespage'}
NAME_KEYWORDS = ('copyright', 'imprint', 'colophon', 'alsoby', 'aboutthepublisher', 'otherbooks', 'newsletter')
NAME_EXACT = {'ad', 'ads', 'bm'}
MAX_BOILERPLATE_WORDS = 400


def _compact(name: str) -> str:
    """名称规范化：转小写，只留字母和数字（also by → alsoby）。"""
    return re.sub(r'[\W_]+', '', name.lower())


def _name_hit(name: str) -> str:
    """名称里含杂项关键词时返回该关键词。ad/ads/bm 只在去掉首尾序号后整段相等时才算（66_BM → bm）。"""
    c = _compact(name)
    hit = next((k for k in NAME_KEYWORDS if k in c), '')
    if not hit and c.strip('0123456789') in NAME_EXACT:
        hit = c.strip('0123456789')
    return hit


def _content_signals(text: str) -> list[str]:
    sig = []
    if re.search(r'all rights reserved', text, re.I):
        sig.append('All rights reserved')
    if re.search(r'\bISBN\b', text):
        sig.append('ISBN')
    if text.count('©') >= 2:
        sig.append(f'©×{text.count("©")}')
    if re.search(r'www\.|https?:', text, re.I):
        sig.append('网址')
    if re.search(r'\b(Publishing|Press)\b|\bBooks\s+(Ltd|Plc)\b', text):
        sig.append('出版社')
    return sig


def _visible_text(body) -> str:
    """文档里看得见的文字（不含 script/style 等），空白规范化。"""
    out: list[str] = []
    for e in body.iter():
        if isinstance(e.tag, str) and _ln(e) not in SKIP_TAGS:
            out.append(e.text or '')
        out.append(e.tail or '')
    return ' '.join(' '.join(out).split())


def doc_skip_reason(path: str, body, labels: list[str]) -> str:
    """整个文档是版权页、广告、出版社信息这类杂项时返回原因（「标记（…）」「名称（…）」「内容特征（…）」），否则返回空串。
    labels：目录里指向这个文档的标签。"""
    tops = [body]
    kids = [c for c in body if isinstance(c.tag, str)]
    if len(kids) == 1 and _ln(kids[0]) == 'section':          # 最外层 section
        tops.append(kids[0])
    marks = set().union(*(_types(t) for t in tops)) & DOC_SKIP_TYPES
    if marks:
        return f'标记（{"、".join(sorted(marks))}）'
    stem = posixpath.splitext(posixpath.basename(path))[0]
    for name in [stem] + labels:
        hit = _name_hit(name)
        if hit:
            return f'名称（{hit}）'
    text = _visible_text(body)
    sig = _content_signals(text)
    if len(text.split()) <= MAX_BOILERPLATE_WORDS and len(sig) >= 2:
        return f'内容特征（{"、".join(sig)}）'
    return ''
```

(d) `extract()` 开头，把
```python
    doc_start: dict[str, int] = {}
    empty_docs: set[str] = set()
    for item in ep.spine():
        if not item.linear or item.media_type not in XHTML_TYPES or 'nav' in item.properties:
            continue
        root = ep.tree(item.path)
        body = next((e for e in root.iter() if _ln(e) == 'body'), None)
        if body is None:
            continue
        doc_start[item.path] = len(blocks)
```
换成
```python
    doc_start: dict[str, int] = {}
    empty_docs: set[str] = set()
    toc = ep.toc()
    labels: dict[str, list[str]] = {}
    for label, path, _ in toc:
        labels.setdefault(path, []).append(label)
    skipped_docs: list[tuple[str, str]] = []
    for item in ep.spine():
        if not item.linear or item.media_type not in XHTML_TYPES or 'nav' in item.properties:
            continue
        root = ep.tree(item.path)
        body = next((e for e in root.iter() if _ln(e) == 'body'), None)
        if body is None:
            continue
        reason = doc_skip_reason(item.path, body, labels.get(item.path, []))
        if reason:
            skipped_docs.append((posixpath.basename(item.path), reason))
            continue
        doc_start[item.path] = len(blocks)
```
（跳过的文档不进 `doc_start`、不登记锚点，指向它的目录项会走已有的 `idx is None → continue` 分支被忽略。）

(e) 把 `    for label, path, frag in ep.toc():` 换成 `    for label, path, frag in toc:`。

(f) 把 `    book = Book(title=ep.title or '未命名', author=ep.author)` 换成
```python
    book = Book(title=ep.title or '未命名', author=ep.author, skipped_docs=skipped_docs)
```

- [ ] **Step 5: cli 的 dry-run 打印跳过的文档**

`src/readbuddy/cli.py` `_translate()` 里，把
```python
    if a.dry_run:
        for n, ch in enumerate(book.chapters, 1):
```
换成
```python
    if a.dry_run:
        for name, reason in book.skipped_docs:
            print(f'  跳过 {name}：{reason}', file=sys.stderr)
        for n, ch in enumerate(book.chapters, 1):
```

- [ ] **Step 6: 运行确认通过**

Run: `./dev pytest -q`
Expected: `190 passed`。

- [ ] **Step 7: 真书 dry-run 看一眼**

Run: `./dev python -m readbuddy translate books/war-diary.epub --dry-run 2>&1 | grep -E '跳过|共|Acknowledgments|eCopyright'`
Expected: `共 61 章`；`  跳过 66_BM.xhtml：名称（bm）`、`  跳过 02_eCopyright.xhtml：名称（copyright）`；章节清单里没有 eCopyright，最后一章是 `61. Acknowledgments`。

- [ ] **Step 8: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/extract.py src/readbuddy/cli.py tests/test_extract.py tests/test_cli.py
git commit -m "feat: 按文档跳过版权页、出版社广告等书末杂项；dry-run 列出跳过的文档

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 章名写成普通段落时去掉、识别副标题（模型、翻译、网页、dry-run）

**Files:**
- Modify: `src/readbuddy/model.py`（`Chapter.subtitle`、`subtitle_zh`）
- Modify: `src/readbuddy/extract.py`（`_all_styled`、`_is_subtitle`、块的 `styled`、切章逻辑）
- Modify: `src/readbuddy/glossary.py`（`SUBTITLE_HINT`、`translate_titles`）
- Modify: `src/readbuddy/render.py`（`chap_head`）
- Modify: `src/readbuddy/assets/reader.css`（副标题样式）
- Modify: `src/readbuddy/cli.py`（dry-run 显示副标题）
- Test: `tests/test_extract.py`、`tests/test_glossary.py`、`tests/test_render.py`、`tests/test_model.py`、`tests/test_cli.py`

**Interfaces:**
- Consumes: `_compact`（Task 1）。
- Produces: `Chapter.subtitle: str = ''`、`Chapter.subtitle_zh: str = ''`。
- Produces: `readbuddy.extract`：`STYLE_TAGS = {'em','i','strong','b'}`、`MAX_SUBTITLE_WORDS = 25`、`_all_styled(el) -> bool`、`_is_subtitle(b: dict) -> bool`；文字块 dict 增加键 `'styled': bool`（只有叶子块有，混排容器里拼出来的块没有，视为 False）。
- Produces: `readbuddy.glossary.SUBTITLE_HINT: str`；`translate_titles(book, llm)` 签名不变，副标题行 id 为 `f'{ch.id}-sub'`。
- Produces: `readbuddy.render.chap_head(ch: Chapter) -> str`（`<div class="chap-head">…</div>`，副标题 `<p class="subtitle" lang="en">`、中文副标题 `<div class="zh-subtitle">`）。
- dry-run 章节行：`  {n}. {title}（副标题：{subtitle[:40]}）　{第一段[:50]}`（没有副标题时没有括号部分）。

- [ ] **Step 1: 写失败的测试**

`tests/test_extract.py` 文件末尾追加：
```python


def test_title_paragraph_removed_and_subtitle(tmp_path):
    day6 = ('<p class="C271"><span id="page_79"/>Day 6</p>'
            '<p class="C278"><em>A Beautiful Dream • A Terrible Bit of News • Our Flat is Gone</em></p>'
            '<p>I had a wonderful dream last night.</p>')
    bday = '<p><em><span id="page_21"/>My Birthday • My Life</em></p><p>I wake up early.</p>'
    docs = {'22_Day_6.xhtml': day6, '09_b.xhtml': bday}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Day 6', '22_Day_6.xhtml'),
                                                                ('My Birthday • My Life', '09_b.xhtml')]))
    assert chs == [('Day 6', ['I had a wonderful dream last night.']), ('My Birthday • My Life', ['I wake up early.'])]
    assert book.chapters[0].subtitle == 'A Beautiful Dream • A Terrible Bit of News • Our Flat is Gone'
    assert book.chapters[1].subtitle == ''


def test_title_paragraph_different_from_toc_kept(tmp_path):
    docs = {'c1.xhtml': '<p>Day Six</p><p><em>A dream</em></p><p>Body.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Day 6', 'c1.xhtml')]))
    assert chs == [('Day 6', ['Day Six', 'A dream', 'Body.'])]          # 章名没认出来 → 也不找副标题
    assert book.chapters[0].subtitle == ''


def test_subtitle_conditions(tmp_path):
    cases = {
        'long': '<p><em>' + 'word ' * 26 + '</em></p>',                 # 超过 25 个词
        'plain': '<p>A Beautiful Dream</p>',                              # 不在强调标签里
        'mixed': '<p><em>A Beautiful</em> Dream</p>',                     # 只有一部分在强调标签里
        'period': '<p><em>It was a dream.</em></p>',                      # 句号结尾
        'ellipsis': '<p><em>It was a dream…</em></p>',                    # 省略号结尾
        'colon': '<p><em>General note on the diary:</em></p>',            # 冒号结尾（引出下文）
        'caps': '<p><strong><small>COUNTDOWN TO WAR</small></strong></p>',  # 全大写（新闻标题）
    }
    docs = {f'{k}.xhtml': f'<p>{k}</p>{v}<p>Body.</p>' for k, v in cases.items()}
    docs['ok.xhtml'] = '<h2>ok</h2><p><b>Horror • <i>War</i></b></p><p>Body.</p>'      # h 标签章名后也认副标题
    docs['last.xhtml'] = '<p>last</p><p><em>For Granny</em></p>'                       # 后面没有正文：不当副标题
    book, _ = extract(Epub.load(make_epub(tmp_path / 'b.epub', docs, [(k[:-6], k) for k in docs])))
    subs = {c.title: c.subtitle for c in book.chapters}
    assert subs == {**{k: '' for k in cases}, 'ok': 'Horror • War', 'last': ''}
    assert [x.en for x in book.chapters[-1].paras] == ['For Granny']


def test_title_only_section_page_kept(tmp_path):
    docs = {'07_BEFORE.xhtml': '<p><span>BEFORE</span></p>', 'c1.xhtml': '<p>Day 1</p><p>Body.</p>'}
    _, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('BEFORE', '07_BEFORE.xhtml'), ('Day 1', 'c1.xhtml')]))
    assert chs == [('BEFORE', []), ('Day 1', ['Body.'])]                  # 分部页保持一章一页，只是没有正文段落


def test_subtitle_must_follow_title_directly(tmp_path):
    body = ('<p>IRELAND</p><div><p><img src="img/map.png"/></p><p><strong>Key</strong></p>'
            '<p><img src="img/car.png"/> <strong>Car</strong></p></div><p>Body.</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('IRELAND', 'c1.xhtml')],
                  images={'img/map.png': b'PNG', 'img/car.png': b'PNG2'})
    book, _ = extract(Epub.load(p))
    ch = book.chapters[0]
    assert ch.subtitle == '' and [x.en for x in ch.paras if x.kind == 'text'] == ['Key', 'Car', 'Body.']
```

`tests/test_glossary.py` 文件末尾追加：
```python


def test_translate_titles_with_subtitles():
    book = Book(title='P', chapters=[Chapter(id='c1', title='Day 6', subtitle='A Beautiful Dream • Our Flat is Gone'),
                                     Chapter(id='c2', title='Day 7')])
    seen = []

    def resp(tier, content, schema, use_cache):
        seen.append(content)
        return TitlesOut(items=[TitleOut(id='c1', zh='第六天'), TitleOut(id='c1-sub', zh='美梦 • 我们的家没了'),
                                TitleOut(id='c2', zh='第七天')])
    llm = FakeLLM(resp)
    translate_titles(book, llm)
    assert 'c1 ｜ Day 6\nc1-sub ｜ A Beautiful Dream • Our Flat is Gone\nc2 ｜ Day 7' in seen[0]
    assert [(c.title_zh, c.subtitle_zh) for c in book.chapters] == [('第六天', '美梦 • 我们的家没了'), ('第七天', '')]


def test_translate_titles_prompt_unchanged_without_subtitles():
    from readbuddy.glossary import SYSTEM_TITLES
    systems = []

    class Spy(FakeLLM):
        def ask(self, tier, system, content, schema, **kw):
            systems.append(system)
            return super().ask(tier, system, content, schema, **kw)
    book = Book(title='P', chapters=[Chapter(id='c1', title='Chapter I')])
    translate_titles(book, Spy(lambda *a: TitlesOut(items=[TitleOut(id='c1', zh='第一章')])))
    assert systems == [SYSTEM_TITLES]                                   # 没有副标题的书，标题翻译的缓存照常命中
```

`tests/test_render.py` 文件末尾追加：
```python


def test_chapter_subtitle_rendered(tmp_path):
    book = sample_book()
    book.chapters[0].subtitle = 'A Dream • <News>'
    book.chapters[0].subtitle_zh = '美梦 • 消息'
    render_book(book, tmp_path, 'pride')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert ('<div class="chap-head"><h1 lang="en">Chapter I</h1><p class="subtitle" lang="en">A Dream • &lt;News&gt;</p>'
            '<div class="zh-title">第一章</div><div class="zh-subtitle">美梦 • 消息</div></div>') in c1
    c2 = (tmp_path / 'c2.html').read_text('utf-8')
    assert 'class="subtitle"' not in c2 and 'zh-subtitle' not in c2
```

`tests/test_model.py` 文件末尾追加：
```python


def test_old_book_json_without_new_fields_loads(tmp_path):
    p = tmp_path / 'book.json'
    p.write_text('{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "Hi."}]}]}',
                 encoding='utf-8')
    b = Book.load(p)
    assert b.chapters[0].subtitle == '' and b.chapters[0].subtitle_zh == ''
```

`tests/test_cli.py` 文件末尾追加：
```python


def test_dry_run_shows_subtitle(env, capsys):
    tmp_path, _ = env
    body = '<p>Day 6</p><p><em>A Beautiful Dream • Our Flat is Gone</em></p><p>I had a wonderful dream.</p>'
    epub = make_epub(tmp_path / 'x.epub', {'d6.xhtml': body}, [('Day 6', 'd6.xhtml')])
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '  1. Day 6（副标题：A Beautiful Dream • Our Flat is Gone）　I had a wonderful dream.' in capsys.readouterr().err
```

- [ ] **Step 2: 运行确认失败**

Run: `./dev pytest -q tests/test_extract.py tests/test_glossary.py tests/test_render.py tests/test_model.py tests/test_cli.py`
Expected: 9 个新用例 FAIL（`Chapter` 没有 `subtitle` 字段 / 章名段落仍在正文里）；`test_translate_titles_prompt_unchanged_without_subtitles` 现在就 PASS（它守护「没有副标题时提示词不变」，改完后也必须 PASS），其余原有用例 PASS。

- [ ] **Step 3: 模型加字段**

`src/readbuddy/model.py`，`Chapter` 改为：
```python
class Chapter(BaseModel):
    id: str                        # c{n}
    title: str
    title_zh: str = ''
    subtitle: str = ''             # 章名下面的副标题（照常翻译，不算正文段落）
    subtitle_zh: str = ''
    paras: list[Para] = []
```

- [ ] **Step 4: extract 实现章名段落和副标题**

`src/readbuddy/extract.py`：

(a) 模块文档字符串里，在「每章开头的标题块…」那一行后面加一行：
```python
- 章名写成普通段落（和目录标签相同）的也不进正文，紧跟的强调短行作为副标题；
```

(b) 在 `def _is_leaf(el) -> bool:` 前面插入：
```python
STYLE_TAGS = {'em', 'i', 'strong', 'b'}
MAX_SUBTITLE_WORDS = 25


def _all_styled(el) -> bool:
    """块里所有文字都在 em/i/strong/b 里。"""
    def styled(e) -> bool:
        while e is not None and e is not el:
            if _ln(e) in STYLE_TAGS:
                return True
            e = e.getparent()
        return False

    if (el.text or '').strip():
        return False
    for d in el.iterdescendants():
        if isinstance(d.tag, str) and (d.text or '').strip() and not styled(d):
            return False
        if (d.tail or '').strip() and not styled(d.getparent()):
            return False
    return True


def _is_subtitle(b: dict) -> bool:
    """副标题：不超过 25 个词、全在强调标签里、不是全大写、结尾不是句号/问号/叹号/省略号/冒号/分号。"""
    t = b['text']
    letters = [c for c in t if c.isalpha()]
    end = t.rstrip(' "\'’”)]')
    return (b.get('styled', False) and len(t.split()) <= MAX_SUBTITLE_WORDS and bool(letters)
            and not all(c.isupper() for c in letters) and not end.endswith(('.', '?', '!', '…', ':', ';')))
```

(c) `_walk()` 的叶子分支里，把
```python
            blocks.append({'kind': 'heading' if tag in HEADINGS else 'text', 'text': text})
```
换成
```python
            blocks.append({'kind': 'heading' if tag in HEADINGS else 'text', 'text': text, 'styled': _all_styled(el)})
```

(d) `extract()` 的切章循环里，把
```python
        title = starts[s]
        lead = 0                                            # 章首的图片/标题串：标题不进正文，图片保留
        while lead < len(chunk) and chunk[lead]['kind'] != 'text':
            lead += 1
        heads = [b for b in chunk[:lead] if b['kind'] == 'heading']
        if heads:
            title = title or heads[0]['text']
        chunk = [b for b in chunk[:lead] if b['kind'] != 'heading'] + chunk[lead:]
        if not any(b['kind'] != 'image' for b in chunk):
            continue
        n = len(book.chapters) + 1
        ch = Chapter(id=f'c{n}', title=title or f'Part {n}')
```
换成
```python
        title = starts[s]
        had_text = any(b['kind'] != 'image' for b in chunk)     # 只剩章名的分部页（BEFORE）也保留，一章一页
        lead = 0                                            # 章首的图片/标题串：标题不进正文，图片保留
        while lead < len(chunk) and chunk[lead]['kind'] != 'text':
            lead += 1
        heads = [b for b in chunk[:lead] if b['kind'] == 'heading']
        if heads:
            title = title or heads[0]['text']
        kept = [b for b in chunk[:lead] if b['kind'] != 'heading']
        sub_at = len(kept) if heads and chunk[lead - 1]['kind'] == 'heading' else None   # 紧跟章名的位置
        chunk = kept + chunk[lead:]
        first = next((k for k, b in enumerate(chunk) if b['kind'] == 'text'), None)
        if first is not None and _compact(title) and _compact(chunk[first]['text']) == _compact(title):
            chunk = chunk[:first] + chunk[first + 1:]           # 章名写成了普通段落
            sub_at = first
        subtitle = ''
        if (sub_at is not None and sub_at < len(chunk) and chunk[sub_at]['kind'] == 'text'
                and _is_subtitle(chunk[sub_at]) and any(b['kind'] == 'text' for b in chunk[sub_at + 1:])):
            subtitle = chunk[sub_at]['text']                    # 副标题必须紧跟章名（中间不隔图片），后面还要有正文
            chunk = chunk[:sub_at] + chunk[sub_at + 1:]
        if not had_text:
            continue
        n = len(book.chapters) + 1
        ch = Chapter(id=f'c{n}', title=title or f'Part {n}', subtitle=subtitle)
```

- [ ] **Step 5: 标题翻译顺带翻副标题**

`src/readbuddy/glossary.py`：

(a) `SYSTEM_TITLES = """…"""` 定义的下一行加：
```python
SUBTITLE_HINT = '\nid 以 -sub 结尾的是这一章的副标题，按意思译成简洁的中文，原文里的分隔符号（如 •）照样保留。'
```

(b) `translate_titles` 整个换成：
```python
def translate_titles(book: Book, llm) -> None:
    if not book.chapters:
        return
    lines = []
    for ch in book.chapters:
        lines.append(f'{ch.id} ｜ {ch.title}')
        if ch.subtitle:
            lines.append(f'{ch.id}-sub ｜ {ch.subtitle}')
    content = f'书名：{book.title}\n\n' + '\n'.join(lines)
    # 没有副标题的书提示词不变，标题翻译的缓存照常命中
    system = SYSTEM_TITLES + (SUBTITLE_HINT if any(ch.subtitle for ch in book.chapters) else '')
    try:
        out = llm.ask('light', system, content, TitlesOut, max_tokens=8000)
    except ContentBlocked:
        out = None
    if out is None:
        return
    by_id = {t.id: t.zh.strip() for t in out.items if t.zh.strip()}
    for ch in book.chapters:
        ch.title_zh = by_id.get(ch.id, ch.title_zh)
        if ch.subtitle:
            ch.subtitle_zh = by_id.get(f'{ch.id}-sub', ch.subtitle_zh)
```

- [ ] **Step 6: 网页显示副标题**

`src/readbuddy/render.py`：

(a) 在 `def _head(title: str, slug: str) -> str:` 前面插入：
```python
def chap_head(ch) -> str:
    """章首：英文章名、英文副标题、中文章名、中文副标题。"""
    h = f'<div class="chap-head"><h1 lang="en">{esc(ch.title)}</h1>'
    if ch.subtitle:
        h += f'<p class="subtitle" lang="en">{esc(ch.subtitle)}</p>'
    h += f'<div class="zh-title">{esc(ch.title_zh)}</div>'
    if ch.subtitle_zh:
        h += f'<div class="zh-subtitle">{esc(ch.subtitle_zh)}</div>'
    return h + '</div>'
```

(b) `chapter_html()` 的返回表达式里，把
```python
            '</header>\n<main>\n'
            f'<div class="chap-head"><h1 lang="en">{esc(ch.title)}</h1>'
            f'<div class="zh-title">{esc(ch.title_zh)}</div></div>\n'
            + '\n'.join(rows) + '\n'
```
换成
```python
            '</header>\n<main>\n'
            + chap_head(ch) + '\n'
            + '\n'.join(rows) + '\n'
```

`src/readbuddy/assets/reader.css`，在 `.chap-head .zh-title { … }` 那一行后面加：
```css
/* 副标题：英文斜体小一号，中文跟在中文章名下面 */
.chap-head .subtitle { font-family: var(--font-en); font-style: italic; color: var(--muted); font-size: 1.05rem; margin: 0 0 .6rem; text-wrap: balance; }
.chap-head .zh-subtitle { color: var(--muted); font-size: .9rem; margin-top: .2rem; }
```

- [ ] **Step 7: dry-run 显示副标题**

`src/readbuddy/cli.py`，把
```python
            print(f'  {n}. {ch.title}　{para1[:50]}', file=sys.stderr)
```
换成
```python
            sub = f'（副标题：{ch.subtitle[:40]}）' if ch.subtitle else ''
            print(f'  {n}. {ch.title}{sub}　{para1[:50]}', file=sys.stderr)
```

- [ ] **Step 8: 运行确认通过**

Run: `./dev pytest -q`
Expected: `200 passed`。

- [ ] **Step 9: 真书 dry-run 看一眼**

Run: `./dev python -m readbuddy translate books/war-diary.epub --dry-run 2>&1 | grep -E '^  (1|4|5|6|19|39|60)\. '`
Expected（逐行）：
```
  1. Dedication　For Granny
  4. BEFORE　
  5. 14 February 2022　LEADERS IN FINAL PUSH TO AVERT UKRAINE INVASION
  6. My Birthday • My Life　I wake up early on the morning of 14 February. Tod
  19. Day 6（副标题：A Beautiful Dream • A Terrible Bit of Ne）　I had a wonderful dream last night. I dreamed of m
  39. IRELAND　Key
  60. Notes　General note on Yeva’s diary:
```

- [ ] **Step 10: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/extract.py src/readbuddy/glossary.py src/readbuddy/render.py \
        src/readbuddy/assets/reader.css src/readbuddy/cli.py \
        tests/test_extract.py tests/test_glossary.py tests/test_render.py tests/test_model.py tests/test_cli.py
git commit -m "feat: 章名写成普通段落时不进正文，识别并翻译副标题

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: 识别脚注引用和注释回链（Para.refs / Para.backref）+ dry-run 计数

**Files:**
- Modify: `src/readbuddy/model.py`（`NoteRef`、`Para.refs`、`Para.backref`）
- Modify: `src/readbuddy/extract.py`（`_block_of`、`_own_ids`、`_Refs`、`_finish`、`_text`、`_walk`、`extract()`）
- Modify: `src/readbuddy/cli.py`（dry-run 打印脚注数量）
- Test: `tests/test_extract.py`、`tests/test_cli.py`、`tests/test_model.py`

**Interfaces:**
- Consumes: `_types`（Task 1）。
- Produces: `readbuddy.model.NoteRef(start: int, label: str, target: str = '')`；`Para.refs: list[NoteRef] = []`（按 start 升序）；`Para.backref: str = ''`。
- Produces: `readbuddy.extract`：常量 `LABEL_RE`、`SCHEME`、`SENT = '\ue000'`、`BACK_PUNCT`；`_block_of(el)`；`_own_ids(a) -> set[str]`；类 `_Refs(ep: Epub, docs: set[str])`，方法 `find(path, frag)`、`points_back(a, path, tpath, tfrag) -> bool`、`check(el, path) -> dict | None`（返回 `{'label': str, 'target': (路径, 片段), 'mutual': bool}`）；`_finish(raw: str, found: list[dict]) -> tuple[str, list[tuple[int, dict]], dict | None]`；`_text(el, refs=None, path='', found=None) -> str`；`_walk(el, path, ep, blocks, anchors, skipped_anchors, refs: _Refs)`。文字块 dict 增加键 `'refs'`（`[(start, info)]`）、`'back'`（`info | None`）、`'i'`（块序号）。
- dry-run 输出行：`  脚注引用 {N} 处（其中 {K} 处找不到注释）、注释 {M} 条`（N 和 M 都是 0 时不打印）。

- [ ] **Step 1: 写失败的测试**

`tests/test_extract.py` 文件末尾追加（DIARY/NOTES 仿真书的写法：`<sup><a href><span id>22</span></a></sup>`、注释开头 `<a href=回链><span id>1</span></a>. 正文`，聊天气泡里编号前有空格）：
```python


DIARY = ('<p>Day 1</p>'
         '<p>Kharkiv<sup><a href="notes.xhtml#id_103"><span id="id_102">1</span></a></sup> has loads of places.</p>'
         '<p>Okhtyrka <sup><a href="notes.xhtml#id_68"><span id="id_67">2</span></a></sup> was hit by a bomb '
         '<sup><a href="notes.xhtml#id_66"><span id="id_65">3</span></a></sup></p>'
         '<p>See page <a href="notes.xhtml#id_66">12</a> and <a href="http://example.com/#x">4</a>.</p>')
NOTES = ('<p>Notes</p>'
         '<p class="C355"><a href="d1.xhtml#id_102"><span id="id_103">1</span></a>. Kharkiv is the second-largest city.</p>'
         '<p class="C355"><a href="d1.xhtml#id_67"><span id="id_68">2</span></a>. Okhtyrka is a Hero City.</p>'
         '<p class="C355"><a href="d1.xhtml#id_65"><span id="page_232"/><span id="id_66">3</span></a>. A vacuum bomb.</p>')


def _diary_book(tmp_path, diary=DIARY, notes=NOTES):
    p = make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'notes.xhtml': notes},
                  [('Day 1', 'd1.xhtml'), ('Notes', 'notes.xhtml')])
    return extract(Epub.load(p))[0]


def test_footnote_refs_removed_from_text_with_offsets(tmp_path):
    book = _diary_book(tmp_path)
    p1, p2, p3 = book.chapters[0].paras
    assert p1.en == 'Kharkiv has loads of places.'
    assert [(r.start, r.label, r.target) for r in p1.refs] == [(7, '1', 'c2-p1')]
    assert p2.en == 'Okhtyrka was hit by a bomb'                     # 编号前的空格一起去掉，不留双空格
    assert [(r.start, r.label, r.target) for r in p2.refs] == [(8, '2', 'c2-p2'), (len(p2.en), '3', 'c2-p3')]
    assert p3.en == 'See page 12 and 4.' and p3.refs == []           # 不在 sup 里、目标也不链回来：普通数字链接
    assert '1' not in p1.en and all(r.start <= len(p.en) for p in (p1, p2) for r in p.refs)


def test_notes_strip_leading_number_and_backlink(tmp_path):
    notes = _diary_book(tmp_path).chapters[1]
    assert notes.title == 'Notes'
    assert [(x.en, x.backref, x.refs) for x in notes.paras] == [
        ('Kharkiv is the second-largest city.', 'c1-p1', []),
        ('Okhtyrka is a Hero City.', 'c1-p2', []),
        ('A vacuum bomb.', 'c1-p2', [])]


def test_backlinked_ref_without_sup_counts(tmp_path):
    diary = '<p>Day 1</p><p>Sumy<a id="r4" href="notes.xhtml#n4">4</a> is near.</p>'
    notes = '<p>Notes</p><p id="n4"><a href="d1.xhtml#r4">4</a> Sumy is a city.</p>'
    book = _diary_book(tmp_path, diary, notes)
    p = book.chapters[0].paras[0]
    assert (p.en, [(r.start, r.label, r.target) for r in p.refs]) == ('Sumy is near.', [(4, '4', 'c2-p1')])
    assert [(x.en, x.backref) for x in book.chapters[1].paras] == [('Sumy is a city.', 'c1-p1')]


def test_sup_link_rules(tmp_path):
    diary = ('<p>Day 1</p><p>A<sup><a href="notes.xhtml#n1">*</a></sup> b<sup><a href="notes.xhtml#n1">1234</a></sup>'
             ' c<sup><a href="notes.xhtml#n1">ab</a></sup> d<sup><a href="notes.xhtml">5</a></sup>.</p>')
    book = _diary_book(tmp_path, diary, '<p>Notes</p><p id="n1">A note.</p>')
    p = book.chapters[0].paras[0]
    # * 算；超过 3 个字符、不是数字和符号、没有锚点的都不算
    assert p.en == 'A b1234 cab d5.' and [(r.label, r.target) for r in p.refs] == [('*', 'c2-p1')]


def test_ref_target_missing_keeps_label_out(tmp_path):
    diary = '<p>Day 1</p><p>Text<sup><a href="notes.xhtml#gone">7</a></sup> here.</p>'
    book = _diary_book(tmp_path, diary, '<p>Notes</p><p>Nothing.</p>')
    p = book.chapters[0].paras[0]
    assert p.en == 'Text here.' and [(r.start, r.label, r.target) for r in p.refs] == [(4, '7', '')]


def test_ref_into_skipped_document_has_no_target(tmp_path):
    diary = '<p>Day 1</p><p>Text<sup><a href="copyright.xhtml#c1">1</a></sup> here.</p>'
    p = make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'copyright.xhtml': '<p id="c1">All rights reserved.</p>'},
                  [('Day 1', 'd1.xhtml')])
    para = extract(Epub.load(p))[0].chapters[0].paras[0]
    assert para.en == 'Text here.' and [(r.label, r.target) for r in para.refs] == [('1', '')]


def test_noteref_typed_recorded_and_mixed_container(tmp_path):
    body = ('<h1>One</h1><p>Text <a epub:type="noteref" href="#n1">1</a> here.</p>'
            '<aside epub:type="footnote" id="n1"><p>Note.</p></aside>'
            '<div>Mixed<sup><a href="#m1">2</a></sup> words<p id="m1">Target para.</p></div>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')])
    paras = extract(Epub.load(p))[0].chapters[0].paras
    assert [(x.en, [(r.start, r.label, r.target) for r in x.refs]) for x in paras] == [
        ('Text here.', [(4, '1', '')]),                     # 脚注本身被跳过 → 找不到目标
        ('Mixed words', [(5, '2', 'c1-p3')]),
        ('Target para.', [])]
```

`tests/test_cli.py` 文件末尾追加：
```python


def test_dry_run_counts_footnotes(env, capsys):
    tmp_path, _ = env
    d1 = ('<p>Day 1</p><p>Kharkiv<sup><a id="r1" href="n.xhtml#n1">1</a></sup> is big'
          '<sup><a href="n.xhtml#gone">2</a></sup>.</p>')
    notes = '<p>Notes</p><p id="n1"><a href="d1.xhtml#r1">1</a>. A city.</p>'
    epub = make_epub(tmp_path / 'x.epub', {'d1.xhtml': d1, 'n.xhtml': notes}, [('Day 1', 'd1.xhtml'), ('Notes', 'n.xhtml')])
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '  脚注引用 2 处（其中 1 处找不到注释）、注释 1 条' in capsys.readouterr().err
```

`tests/test_model.py` 文件末尾追加：
```python


def test_refs_and_backref_default_and_roundtrip(tmp_path):
    from readbuddy.model import NoteRef
    old = Para.model_validate({'id': 'c1-p1', 'en': 'Hi.'})
    assert old.refs == [] and old.backref == ''
    p = Para(id='c1-p1', en='Kharkiv has loads.', refs=[NoteRef(start=7, label='1', target='c9-p3')], backref='c2-p4')
    b = Book(title='T', chapters=[Chapter(id='c1', title='I', subtitle='A • B', paras=[p])])
    b.save(tmp_path / 'b.json')
    again = Book.load(tmp_path / 'b.json')
    assert again.chapters[0].paras[0].refs == p.refs and again.chapters[0].paras[0].backref == 'c2-p4'
    assert again.chapters[0].subtitle == 'A • B'
    assert 'skipped_docs' not in (tmp_path / 'b.json').read_text('utf-8')     # 只在 dry-run 用，不写进 book.json
```

- [ ] **Step 2: 运行确认失败**

Run: `./dev pytest -q tests/test_extract.py tests/test_cli.py tests/test_model.py`
Expected: 9 个新用例 FAIL（`NoteRef` 导入失败 / 编号还在 en 里，如 `'Kharkiv1 has loads of places.'`），其余 PASS（原有的 `test_images_noterefs_footnotes_nested` 仍然 PASS）。

- [ ] **Step 3: 模型加 NoteRef、refs、backref**

`src/readbuddy/model.py`：

(a) 在 `class Para(BaseModel):` 前面插入：
```python
class NoteRef(BaseModel):
    """脚注引用。脚注编号不在 en 里；start 是编号在 en 里的位置（紧跟的那个字符之后，即编号原来所在处）。"""
    start: int
    label: str                     # 脚注编号（22、*）
    target: str = ''               # 注释所在段落的 id；找不到时留空（网页只显示上标，点了没反应）


```

(b) `Para` 里 `status` 那一行后面加两行：
```python
    status: Literal['new', 'ok', 'pending', 'suspect'] = 'new'
    refs: list[NoteRef] = []       # 段落里的脚注引用，按 start 排序
    backref: str = ''              # 注释段落：引用它的正文段落 id（网页在段首显示 ↩）
```

- [ ] **Step 4: extract 识别脚注**

`src/readbuddy/extract.py`：

(a) 模块文档字符串里，把
```python
- 版权页、出版社广告这类书末杂项在切章之前按文档整个跳过（标记 / 名称 / 内容特征，见 doc_skip_reason）。
"""
```
换成
```python
- 版权页、出版社广告这类书末杂项在切章之前按文档整个跳过（标记 / 名称 / 内容特征，见 doc_skip_reason）；
- 脚注编号不进正文：位置记在 Para.refs，指向注释所在段落；注释开头的「编号 + 回链」也去掉，记在 Para.backref。
"""
```

(b) 导入：`import re` 后面加 `from urllib.parse import unquote`；`from .model import Book, Chapter, Para` 换成 `from .model import Book, Chapter, NoteRef, Para`。

(c) `HAS_LETTER = re.compile(r'[A-Za-z]')` 后面加：
```python
LABEL_RE = re.compile(r'[0-9*†‡§]{1,3}')           # 脚注编号：1~3 个数字或 * † ‡ §
SCHEME = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*:')    # 外部链接（http:、mailto:）
SENT = '\ue000'                              # 抽文字时脚注编号的占位符（私用区字符）
BACK_PUNCT = re.compile(r'[.):\]]?\s*')             # 注释开头回链后面的「.」「)」等
```

(d) 在 `def _is_leaf(el) -> bool:` 前面（Task 2 加的 `_is_subtitle` 后面）插入：
```python
def _block_of(el):
    """el 所在的文字块（自己或最近的 p、li、div 等祖先）；都不是就返回 el 自己。"""
    for x in [el, *el.iterancestors()]:
        if _ln(x) in TEXT_BLOCKS:
            return x
    return el


def _own_ids(a) -> set[str]:
    """一个链接「自己的」id：它和里面元素的 id，加上外层直到所在文字块（含）的 id。"""
    ids = {d.get('id') for d in a.iter() if isinstance(d.tag, str) and d.get('id')}
    for x in a.iterancestors():
        if x.get('id'):
            ids.add(x.get('id'))
        if _ln(x) in TEXT_BLOCKS:
            break
    return ids


class _Refs:
    """判断一个元素是不是脚注引用（见设计 §2.2）。docs：书里所有 XHTML 文档的路径。"""

    def __init__(self, ep: Epub, docs: set[str]):
        self.ep = ep
        self.docs = docs
        self._ids: dict[str, dict] = {}

    def find(self, path: str, frag: str):
        if not frag or path not in self.docs:
            return None
        if path not in self._ids:
            self._ids[path] = {e.get('id'): e for e in self.ep.tree(path).iter()
                               if isinstance(e.tag, str) and e.get('id')}
        return self._ids[path].get(frag)

    def points_back(self, a, path: str, tpath: str, tfrag: str) -> bool:
        """目标锚点所在的那一行里，有没有链接指回 a。"""
        t = self.find(tpath, tfrag)
        if t is None:
            return False
        own = _own_ids(a)
        for x in _block_of(t).iter():
            h = x.get('href') if _ln(x) == 'a' and x is not a else None
            if (h and '#' in h and not SCHEME.match(h) and self.ep.resolve(tpath, h) == path
                    and unquote(h.split('#', 1)[1]) in own):
                return True
        return False

    def check(self, el, path: str) -> dict | None:
        """el 是脚注引用时返回 {'label', 'target': (路径, 片段), 'mutual': 目标那一行是否链回来}，否则 None。"""
        typed = 'noteref' in _types(el)
        if _ln(el) != 'a':
            if not typed:                                   # <sup epub:type="noteref"><a>1</a></sup>
                return None
            el = next((d for d in el.iterdescendants() if _ln(d) == 'a'), None)
            if el is None:
                return None
        href = el.get('href')
        if not href or SCHEME.match(href):
            return None
        par = el.getparent()
        typed = typed or 'noteref' in _types(el) or (par is not None and 'noteref' in _types(par))
        label = ''.join(''.join(el.itertext()).split())
        if not label or (not typed and not LABEL_RE.fullmatch(label)):
            return None
        tpath = self.ep.resolve(path, href)
        tfrag = unquote(href.split('#', 1)[1]) if '#' in href else ''
        if not typed and (not tfrag or tpath not in self.docs):
            return None
        mutual = self.points_back(el, path, tpath, tfrag)
        in_sup = any(_ln(x) == 'sup' for x in el.iterancestors()) or any(_ln(x) == 'sup' for x in el.iterdescendants())
        if typed or in_sup or mutual:
            return {'label': label, 'target': (tpath, tfrag), 'mutual': mutual}
        return None


def _finish(raw: str, found: list[dict]) -> tuple[str, list[tuple[int, dict]], dict | None]:
    """去掉占位符得到正文，算出每个脚注引用在正文里的位置（偏移按最终的 en 算）。
    段首的脚注链接如果目标那一行链回来，就是注释开头的「编号 + 回链」：连同后面的「.」一起去掉，单独返回。"""
    s = re.sub(r'\s+', ' ', raw)
    pieces = s.split(SENT)
    if len(pieces) != len(found) + 1:                   # 原文里本来就有这个私用区字符：这段不记脚注
        return re.sub(r'\s+', ' ', s.replace(SENT, '')).strip(), [], None
    text, marks = pieces[0], []
    for r, nxt in zip(found, pieces[1:]):
        if text.endswith(' ') and (not nxt or nxt[0] in ' .,;:!?)]’”'):
            text = text[:-1]                            # 「Okhtyrka ¹ was」→「Okhtyrka was」
        marks.append((len(text), r))
        text += nxt
    lead = len(text) - len(text.lstrip())
    text = text.strip()
    marks = [(min(max(p - lead, 0), len(text)), r) for p, r in marks]
    back = None
    if marks and marks[0][0] == 0 and marks[0][1]['mutual']:
        back = marks.pop(0)[1]
        cut = BACK_PUNCT.match(text).end()
        text = text[cut:]
        marks = [(max(p - cut, 0), r) for p, r in marks]
    return text, marks, back
```

(e) `_text` 的开头，把
```python
def _text(el) -> str:
    out: list[str] = []

    def rec(e, top: bool = False) -> None:
        if top or not _skipped(e):
```
换成
```python
def _text(el, refs: _Refs | None = None, path: str = '', found: list | None = None) -> str:
    """块的文字（空白规范化）。给了 refs 和 found 时，脚注引用换成占位符 SENT，引用信息按顺序追加到 found。"""
    out: list[str] = []

    def rec(e, top: bool = False) -> None:
        r = refs.check(e, path) if found is not None and isinstance(e.tag, str) else None
        if r is not None:
            found.append(r)
            out.append(SENT)
        elif top or not _skipped(e):
```
（`rec` 其余部分不动：`if not top and e.tail: out.append(e.tail)` 照样把引用后面的文字接上。）

(f) `_walk` 整个换成：
```python
def _walk(el, path: str, ep: Epub, blocks: list[dict], anchors: dict, skipped_anchors: set, refs: _Refs) -> None:
    if not isinstance(el.tag, str):
        return
    if _skipped(el):
        for d in el.iter():
            if isinstance(d.tag, str) and d.get('id'):
                skipped_anchors.add((path, d.get('id')))
        return
    if el.get('id'):
        anchors.setdefault((path, el.get('id')), len(blocks))
    tag = _ln(el)
    if tag in ('img', 'image'):
        src = _image_src(el)
        if src:
            blocks.append({'kind': 'image', 'path': ep.resolve(path, src)})
        return
    if _is_leaf(el):
        for d in el.iterdescendants():
            if not isinstance(d.tag, str):
                continue
            if d.get('id'):
                anchors.setdefault((path, d.get('id')), len(blocks))
            if _ln(d) in ('img', 'image') and _image_src(d):
                blocks.append({'kind': 'image', 'path': ep.resolve(path, _image_src(d))})
        found: list[dict] = []
        text, marks, back = _finish(_text(el, refs, path, found), found)
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'heading' if tag in HEADINGS else 'text', 'text': text, 'styled': _all_styled(el),
                           'refs': marks, 'back': back})
        return
    buf = [el.text or '']
    found = []

    def flush() -> None:
        text, marks, back = _finish(''.join(buf), found)
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'text', 'text': text, 'refs': marks, 'back': back})
        buf.clear()
        found.clear()

    for c in el:
        if not isinstance(c.tag, str):
            buf.append(c.tail or '')
            continue
        if (_ln(c) in CONTAINERS or _ln(c) in ('img', 'image') or (_skipped(c) and refs.check(c, path) is None)
                or any(_ln(d) in CONTAINERS or _ln(d) in ('img', 'image') for d in c.iterdescendants())):
            flush()
            _walk(c, path, ep, blocks, anchors, skipped_anchors, refs)
            buf.append(c.tail or '')
        else:
            for d in c.iter():
                if isinstance(d.tag, str) and d.get('id'):
                    anchors.setdefault((path, d.get('id')), len(blocks))
            buf.append(_text(c, refs, path, found) + (c.tail or ''))
    flush()
```
（和原来相比只有四处：多了 `refs` 参数；叶子分支用 `_finish`；混排容器里带 noteref 标记的子元素不再拆段；`flush` 用 `_finish`。）

(g) `extract()` 里，把
```python
    skipped_docs: list[tuple[str, str]] = []
    for item in ep.spine():
```
换成
```python
    skipped_docs: list[tuple[str, str]] = []
    refs = _Refs(ep, {i.path for i in ep.spine() if i.media_type in XHTML_TYPES})
    for item in ep.spine():
```
把 `        _walk(body, item.path, ep, blocks, anchors, skipped_anchors)` 换成
```python
        _walk(body, item.path, ep, blocks, anchors, skipped_anchors, refs)
```

(h) 把
```python
    book = Book(title=ep.title or '未命名', author=ep.author, skipped_docs=skipped_docs)
```
换成
```python
    for i, b in enumerate(blocks):
        b['i'] = i
    book = Book(title=ep.title or '未命名', author=ep.author, skipped_docs=skipped_docs)
    para_of: dict[int, str] = {}             # 块序号 → 段落 id（只记文字段）
    linked: list[tuple[Para, dict]] = []     # 带脚注引用或回链的段落，全书切完后再解析目标
```

(i) 把
```python
                ch.paras.append(Para(id=pid, en=b['text']))
```
换成
```python
                ch.paras.append(Para(id=pid, en=b['text']))
                para_of[b['i']] = pid
                if b.get('refs') or b.get('back'):
                    linked.append((ch.paras[-1], b))
```

(j) 函数末尾，把
```python
        book.chapters.append(ch)
    return book, images
```
换成
```python
        book.chapters.append(ch)

    def target_pid(t: tuple[str, str]) -> str:
        idx = anchors.get(t) if t not in skipped_anchors else None
        return para_of.get(idx, '') if idx is not None else ''

    for para, b in linked:
        para.refs = [NoteRef(start=s, label=r['label'], target=target_pid(r['target'])) for s, r in b.get('refs', [])]
        if b.get('back'):
            para.backref = target_pid(b['back']['target'])
    return book, images
```

- [ ] **Step 5: dry-run 打印脚注数量**

`src/readbuddy/cli.py`，在 Task 1 加的
```python
        for name, reason in book.skipped_docs:
            print(f'  跳过 {name}：{reason}', file=sys.stderr)
```
后面加：
```python
        refs = [r for ch in book.chapters for p in ch.paras for r in p.refs]
        notes = sum(1 for ch in book.chapters for p in ch.paras if p.backref)
        if refs or notes:
            dead = sum(1 for r in refs if not r.target)
            print(f'  脚注引用 {len(refs)} 处（其中 {dead} 处找不到注释）、注释 {notes} 条', file=sys.stderr)
```

- [ ] **Step 6: 运行确认通过**

Run: `./dev pytest -q`
Expected: `209 passed`。

- [ ] **Step 7: 真书核对偏移（不花钱）**

```bash
cat > out/v12-refs.py <<'EOF'
"""核对 war-diary 的脚注：编号不在 en 里、start 落在正确位置、注释有回链。"""
import sys

from readbuddy.epub import Epub
from readbuddy.extract import extract

book, _ = extract(Epub.load(sys.argv[1]))
ids = {p.id: p for ch in book.chapters for p in ch.paras}
refs = [(p, r) for ch in book.chapters for p in ch.paras for r in p.refs]
print('引用', len(refs), '找不到', sum(1 for _, r in refs if not r.target),
      '注释', sum(1 for p in ids.values() if p.backref))
for p, r in refs[:4] + [x for x in refs if 'Okhtyrka' in x[0].en]:
    t = ids.get(r.target)
    print(f'{p.id} …{p.en[max(0, r.start - 25):r.start]}[{r.label}]{p.en[r.start:r.start + 12]}… → {r.target}：'
          f'{t.en[:40] if t else None}（回链 {t.backref if t else None}）')
EOF
./dev python out/v12-refs.py books/war-diary.epub
./dev python out/v12-refs.py books/pride.epub
```
Expected: war-diary 第一行 `引用 53 找不到 0 注释 53`，接着 6 行，其中有
```
c6-p12 …Kharkiv[1] has loads o… → c60-p3：Kharkiv, or Khakov, where Yeva is from, （回链 c6-p12）
c11-p9 …hat is happening in Sumy.[4] It looks li… → c60-p7：Sumy is a city in north-eastern Ukraine,（回链 c11-p9）
c19-p14 …Okhtyrka[19] was hit by … → c60-p26：Okhtyrka is a ‘Hero City’ in the Sumy re（回链 c19-p14）
c19-p14 … was hit by a vacuum bomb[20]… → c60-p27：Also known as a thermobaric bomb, a vacu（回链 c19-p14）
```
（`Okhtyrka` 后面没有双空格，说明编号前的空格已去掉。）pride 只有一行 `引用 0 找不到 0 注释 0`。

- [ ] **Step 8: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/extract.py src/readbuddy/cli.py \
        tests/test_extract.py tests/test_cli.py tests/test_model.py
git commit -m "feat: 识别没有 epub:type 的脚注引用和注释回链，编号不进正文；dry-run 显示脚注数量

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: 网页显示脚注上标、注释弹窗和 ↩ 回链

**Files:**
- Modify: `src/readbuddy/render.py`（`ref_html`、`render_en`、`para_index`、`_para_href`、`chapter_html`、`render_book`）
- Modify: `src/readbuddy/assets/reader.js`（`fnHtml`、`lookup`、键盘）
- Modify: `src/readbuddy/assets/reader.css`（上标、↩、弹窗）
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `NoteRef`、`Para.refs`、`Para.backref`（Task 3）。
- Produces: `readbuddy.render.ref_html(fid: str, r: NoteRef) -> str`（有 fid：`<sup class="fn" data-f="{fid}">{label}</sup>`；空 fid：`<sup class="fn dead">{label}</sup>`）。
- Produces: `render_en(p: Para, targets: Container[str] | None = None) -> str`（`targets` 为 None 时凡有 `target` 都当作可弹窗；原有调用 `render_en(p)` 不变）。
- Produces: `para_index(book: Book) -> dict[str, tuple[Chapter, Para]]`；`_para_href(cur: Chapter, ch: Chapter, pid: str) -> str`；`chapter_html(book, i, slug, paras=None)`。
- Produces: `window.RB_CH.fns: {[fid]: {label, en, zh, href}}`；注释段首 `<a class="fnback" href="…" aria-label="回到正文">↩ {label}</a>`。
- reader.js：`.fn[data-f]` 可点、可 Tab 聚焦、回车/空格打开弹窗；取数据前 `D.fns && has(D.fns, id)`。

- [ ] **Step 1: 写失败的测试**

`tests/test_render.py` 文件末尾追加：
```python


def fn_book():
    from readbuddy.model import NoteRef
    en = 'Okhtyrka was hit by a vacuum bomb'
    p = Para(id='c1-p1', en=en, zh='奥赫特尔卡被真空弹击中', sents=[(0, len(en))], status='ok',
             names=[NameRef(text='Okhtyrka', start=0, ref='Okhtyrka')],
             notes=[Note(text='vacuum bomb', start=en.index('vacuum'), lemma='vacuum bomb', kind='phrase', level=4,
                         gloss='真空弹')],
             refs=[NoteRef(start=8, label='19', target='c2-p1'), NoteRef(start=len(en), label='20', target='c2-p2'),
                   NoteRef(start=12, label='<b>', target='')])
    n1 = Para(id='c2-p1', en='Okhtyrka is a <Hero> City.', zh='奥赫特尔卡是“英雄城市”。', sents=[(0, 26)],
              backref='c1-p1', status='ok')
    n2 = Para(id='c2-p2', en='A vacuum bomb.', sents=[(0, 14)], backref='c1-p1')
    return Book(title='T', glossary={'Okhtyrka': GlossEntry(zh='奥赫特尔卡')},
                chapters=[Chapter(id='c1', title='Day 6', paras=[p]), Chapter(id='c2', title='Notes', paras=[n1, n2])])


def test_render_en_footnote_superscripts():
    p = fn_book().chapters[0].paras[0]
    h = render_en(p)
    assert ('<span class="pn" data-p="Okhtyrka">Okhtyrka</span><sup class="fn" data-f="c1-p1-f0">19</sup>'
            ' <span class="w">was</span>') in h
    assert '<sup class="fn dead">&lt;b&gt;</sup>' in h                      # 没有目标：只显示编号，照样转义
    assert h.endswith('vacuum bomb</span><sup class="fn" data-f="c1-p1-f1">20</sup></span>')
    assert re.sub(r'<sup[^>]*>[^<]*</sup>', '', re.sub(r'<(?!/?sup)[^>]+>', '', h)) == p.en  # 去掉上标就是原文
    assert 'data-f' not in render_en(p, targets=set())                    # 注释所在章没生成：不弹窗


def test_render_en_footnote_inside_note_moves_after_it():
    from readbuddy.model import NoteRef
    en = 'tanks and APCs are here'
    p = Para(id='x', en=en, sents=[(0, len(en))], refs=[NoteRef(start=14, label='5', target='y')],
             notes=[Note(text='APCs are', start=10, lemma='x', kind='phrase', level=3, gloss='g')])
    h = render_en(p)
    assert '<span class="v" data-n="x-n0" data-lv="3">APCs are</span><sup class="fn" data-f="x-f0">5</sup>' in h


def test_render_footnote_popup_data_and_backlinks(tmp_path):
    import json
    render_book(fn_book(), tmp_path, 'war')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    m = re.search(r'<script>window\.RB_CH=(.*?);</script>', c1, re.S)
    assert '<' not in m.group(1)                                          # 注释原文里的 <Hero> 已转义
    fns = json.loads(m.group(1))['fns']
    assert fns == {'c1-p1-f0': {'label': '19', 'en': 'Okhtyrka is a <Hero> City.', 'zh': '奥赫特尔卡是“英雄城市”。',
                                'href': 'c2.html#c2-p1'},
                   'c1-p1-f1': {'label': '20', 'en': 'A vacuum bomb.', 'zh': '', 'href': 'c2.html#c2-p2'}}
    c2 = (tmp_path / 'c2.html').read_text('utf-8')
    assert '<p class="en" lang="en"><a class="fnback" href="c1.html#c1-p1" aria-label="回到正文">↩ 19</a>' in c2
    assert '<a class="fnback" href="c1.html#c1-p1" aria-label="回到正文">↩ 20</a>' in c2
    assert '"fns": {}' in c2


def test_backref_to_missing_chapter_no_link(tmp_path):
    book = fn_book()
    book.chapters = book.chapters[1:]                       # 只生成注释那一章（--chapters 没选正文章）
    render_book(book, tmp_path, 'war')
    assert 'fnback' not in (tmp_path / 'c2.html').read_text('utf-8')


def test_reader_assets_handle_footnotes():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    css = resources.files('readbuddy').joinpath('assets', 'reader.css').read_text('utf-8')
    assert "closest('.fn[data-f]')" in js and 'has(D.fns, fn.dataset.f)' in js and '跳到注释' in js
    assert 'esc(f.en)' in js and 'esc(f.zh)' in js and 'esc(f.href)' in js
    assert 'sup.fn {' in css and 'sup.fn.dead' in css and '.fnback' in css
```

- [ ] **Step 2: 运行确认失败**

Run: `./dev pytest -q tests/test_render.py`
Expected: 4 个新用例 FAIL（没有 `<sup class="fn"`、`RB_CH` 里没有 `fns`、`render_en` 不接受 `targets`）；`test_backref_to_missing_chapter_no_link` 现在就 PASS（它守护「引用方没生成就不出 ↩」，改完后也必须 PASS），其余 PASS。

- [ ] **Step 3: render.py**

(a) 导入改为：
```python
import html
import json
from collections.abc import Container
from importlib import resources
from pathlib import Path

from .ecdict import LEVEL_NAMES
from .model import WORD_RE, Book, Chapter, Note, NoteRef, Para, Part
```

(b) 把 `render_en` 的开头（到 `if s < cur or e > se: continue` 为止）
```python
def render_en(p: Para) -> str:
    en, lem = p.en, dict(p.lem)
    marks = ([(n.start, n.start + len(n.text), 'n', i, n) for i, n in enumerate(p.notes)]
             + [(r.start, r.start + len(r.text), 'p', 0, r) for r in p.names])
    marks.sort(key=lambda m: m[0])
    out, pos = [], 0
    for k, (ss, se) in enumerate(p.sents or [(0, len(en))]):
        ss = max(ss, pos)
        se = max(se, ss)
        out.append(esc(en[pos:ss]))
        out.append(f'<span class="s" id="{p.id}-s{k}">')
        cur = ss
        for s, e, kind, i, obj in marks:
            if s < cur or e > se:
                continue
```
换成
```python
def ref_html(fid: str, r: NoteRef) -> str:
    """正文里的脚注上标。fid 为空：找不到注释（或注释所在章没生成），只显示编号、点了没反应。"""
    if fid:
        return f'<sup class="fn" data-f="{fid}">{esc(r.label)}</sup>'
    return f'<sup class="fn dead">{esc(r.label)}</sup>'


def render_en(p: Para, targets: Container[str] | None = None) -> str:
    """targets：网页里有的段落 id（脚注弹窗要从那里取注释）；None 表示不检查。"""
    en, lem = p.en, dict(p.lem)
    marks = ([(n.start, n.start + len(n.text), 'n', i, n) for i, n in enumerate(p.notes)]
             + [(r.start, r.start + len(r.text), 'p', 0, r) for r in p.names]
             + [(r.start, r.start, 'r', i, r) for i, r in enumerate(p.refs)])
    marks.sort(key=lambda m: (m[0], m[1]))         # 同一位置的脚注（零宽）排在从这里开始的词条前面
    out, pos, done = [], 0, set()

    def fn(i: int, r: NoteRef) -> str:
        done.add(i)
        live = r.target and (targets is None or r.target in targets)
        return ref_html(f'{p.id}-f{i}' if live else '', r)

    for k, (ss, se) in enumerate(p.sents or [(0, len(en))]):
        ss = max(ss, pos)
        se = max(se, ss)
        out.append(esc(en[pos:ss]))
        out.append(f'<span class="s" id="{p.id}-s{k}">')
        cur = ss
        for s, e, kind, i, obj in marks:
            if kind == 'r':                            # 脚注：落在词条/专名里面的，放到它后面
                if i not in done and s <= se:
                    out.append(_words(en, cur, max(s, cur), lem, after_mark=cur != ss))
                    out.append(fn(i, obj))
                    cur = max(s, cur)
                continue
            if s < cur or e > se:
                continue
```
并把 `render_en` 末尾
```python
        out.append('</span>')
        pos = max(pos, se)
    out.append(esc(en[pos:]))
    return ''.join(out)
```
换成
```python
        out.append('</span>')
        pos = max(pos, se)
    out.append(esc(en[pos:]))
    out += [fn(i, r) for i, r in enumerate(p.refs) if i not in done]     # 断句没覆盖到的位置：放在段末
    return ''.join(out)
```

(c) 把 `chapter_html` 的开头
```python
def chapter_html(book: Book, i: int, slug: str) -> str:
    ch = book.chapters[i]
    rows: list[str] = []
    notes_data: dict[str, dict] = {}
```
换成
```python
def para_index(book: Book) -> dict[str, tuple[Chapter, Para]]:
    """全书文字段落 id → (所在章, 段落)：脚注弹窗取注释内容、注释段首 ↩ 链回正文都靠它。"""
    return {p.id: (ch, p) for ch in book.chapters for p in ch.paras if p.kind == 'text'}


def _para_href(cur: Chapter, ch: Chapter, pid: str) -> str:
    return f'#{pid}' if ch.id == cur.id else f'{ch.id}.html#{pid}'


def chapter_html(book: Book, i: int, slug: str, paras: dict[str, tuple[Chapter, Para]] | None = None) -> str:
    ch = book.chapters[i]
    paras = para_index(book) if paras is None else paras
    rows: list[str] = []
    notes_data: dict[str, dict] = {}
    fns_data: dict[str, dict] = {}
```

(d) `chapter_html` 的段落循环里，把
```python
        for r in p.names:
            g = book.glossary.get(r.ref)
            if g:
                names_data[r.ref] = [g.zh, g.note]
        zh = (f'<p class="zh" lang="zh-CN">{esc(p.zh)}</p>' if p.zh
              else '<p class="zh pending" lang="zh-CN">（待翻译）</p>')
        rows.append(f'<div class="row" id="{p.id}"><div class="pair"><p class="en" lang="en">{render_en(p)}</p>{zh}</div>'
```
换成
```python
        for r in p.names:
            g = book.glossary.get(r.ref)
            if g:
                names_data[r.ref] = [g.zh, g.note]
        for j, r in enumerate(p.refs):                # 弹窗里的注释：从目标段落取（可能在别的章）
            if r.target in paras:
                tch, tp = paras[r.target]
                fns_data[f'{p.id}-f{j}'] = {'label': r.label, 'en': tp.en, 'zh': tp.zh,
                                            'href': _para_href(ch, tch, tp.id)}
        back = ''
        if p.backref in paras:                        # 注释段首的 ↩：链回引用它的正文段落
            bch, bp = paras[p.backref]
            label = next((r.label for r in bp.refs if r.target == p.id), '')
            back = (f'<a class="fnback" href="{esc(_para_href(ch, bch, bp.id))}" aria-label="回到正文">↩'
                    f'{" " + esc(label) if label else ""}</a>')
        zh = (f'<p class="zh" lang="zh-CN">{esc(p.zh)}</p>' if p.zh
              else '<p class="zh pending" lang="zh-CN">（待翻译）</p>')
        rows.append(f'<div class="row" id="{p.id}"><div class="pair"><p class="en" lang="en">{back}{render_en(p, paras)}</p>{zh}</div>'
```
（下一行 `f'<aside class="notes">…'` 不动。）

(e) 把
```python
    data = _js_json({'book': slug, 'chapter': ch.id, 'notes': notes_data, 'names': names_data})
```
换成
```python
    data = _js_json({'book': slug, 'chapter': ch.id, 'notes': notes_data, 'names': names_data, 'fns': fns_data})
```

(f) `render_book` 里，把
```python
    for i, ch in enumerate(book.chapters):
        (out / f'{ch.id}.html').write_text(chapter_html(book, i, slug), encoding='utf-8')
```
换成
```python
    paras = para_index(book)
    for i, ch in enumerate(book.chapters):
        (out / f'{ch.id}.html').write_text(chapter_html(book, i, slug, paras), encoding='utf-8')
```

- [ ] **Step 4: reader.js**

(a) 第二行注释换成：
```js
// 数据：window.RB_CH（本章词条、专名、脚注，书名页没有）、window.RB_DICT（本书小词典）。
```

(b) 在 `function wordHtml(w) {` 前面插入：
```js
  // 脚注弹窗：注释的英文原文和中文译文（从注释段落取），加「跳到注释」
  function fnHtml(f) {
    return `<div class="hw">注释 ${esc(f.label)}</div><div class="fn-en" lang="en">${esc(f.en)}</div>`
      + (f.zh ? `<div class="fn-zh">${esc(f.zh)}</div>` : '<div class="src">（注释还没翻译）</div>')
      + `<div class="src"><a class="fnjump" href="${esc(f.href)}">跳到注释</a></div>`;
  }
```

(c) `lookup()` 里，把
```js
    const v = t.closest('.v'), p = t.closest('.pn'), w = t.closest('.w');
```
换成
```js
    const v = t.closest('.v'), p = t.closest('.pn'), w = t.closest('.w'), fn = t.closest('.fn[data-f]');
    if (fn) { const f = D.fns && has(D.fns, fn.dataset.f) ? D.fns[fn.dataset.f] : null; if (f) showPop(fn, fnHtml(f)); return true; }
```

(d) 键盘：把
```js
  if (D) $$('.v, .pn').forEach(el => { el.tabIndex = 0; el.setAttribute('role', 'button'); });
```
换成
```js
  if (D) $$('.v, .pn, .fn[data-f]').forEach(el => { el.tabIndex = 0; el.setAttribute('role', 'button'); });
```
把
```js
    else if (t.matches('.v[tabindex], .pn[tabindex]')) { e.preventDefault(); lookup(t); }
```
换成
```js
    else if (t.matches('.v[tabindex], .pn[tabindex], .fn[tabindex]')) { e.preventDefault(); lookup(t); }
```
（「跳到注释」和 ↩ 都是普通链接：点击时 `lookup` 返回 false，弹窗里的点击不会关弹窗，浏览器照常跳转；跳转后的滚动会关掉弹窗。）

- [ ] **Step 5: reader.css**

在 `.w:hover, .pn:hover, .v:hover, .v.hot { background: var(--tint); }` 后面加：
```css
/* 脚注：正文里的上标编号（点开看注释）；找不到注释的只显示编号；注释段首的 ↩ 链回正文 */
sup.fn { font-family: var(--font-en); font-size: .68em; line-height: 0; padding: 0 .12em; color: var(--accent); cursor: pointer; border-radius: 2px; }
sup.fn:hover { background: var(--tint); }
sup.fn.dead { color: var(--muted); cursor: default; background: none; }
.fnback { color: var(--accent); text-decoration: none; font-size: .85em; margin-right: .45em; white-space: nowrap; }
.fnback:hover { text-decoration: underline; }
```
在 `.pop .part b { … }` 后面加：
```css
.pop .fn-en { font-family: var(--font-en); margin-top: .25rem; }
.pop .fn-zh { color: var(--zh); margin-top: .25rem; }
.pop .src a { color: var(--accent); }
[data-zh="off"] .pop .fn-zh { display: none; }
```

- [ ] **Step 6: 运行确认通过**

Run: `./dev pytest -q`
Expected: `214 passed`。

- [ ] **Step 7: 不花钱的浏览器检查**

```bash
cat > out/v12-raw.py <<'EOF'
"""不翻译，直接把解析结果生成网页（只给第一条注释填一句假译文），检查上标和弹窗。"""
from readbuddy.epub import Epub
from readbuddy.extract import extract
from readbuddy.render import render_book

book, _ = extract(Epub.load('books/war-diary.epub'))
notes = next(c for c in book.chapters if c.title == 'Notes')
next(p for p in notes.paras if p.backref).zh = '哈尔科夫是乌克兰第二大城市。'
render_book(book, 'out/war-raw', 'war')
EOF
./dev python out/v12-raw.py
agent-browser open "file://$PWD/out/war-raw/c6.html"
agent-browser eval "document.querySelectorAll('sup.fn[data-f]').length"
agent-browser click "sup.fn[data-f]"
agent-browser eval "document.querySelector('#pop').innerText"
agent-browser click "a.fnjump" && agent-browser eval "location.hash"
agent-browser click "#c60-p3 a.fnback" && agent-browser eval "location.href"
agent-browser close
```
Expected: 上标数 `3`；弹窗文字以 `注释 1` 开头，接着英文 `Kharkiv, or Khakov, …`、中文 `哈尔科夫是乌克兰第二大城市。`、`跳到注释`；跳转后 `#c60-p3`；点 ↩ 后地址以 `c6.html#c6-p12` 结尾。（`agent-browser` 在宿主机上，不走 `./dev`。）

- [ ] **Step 8: 提交**

```bash
git add src/readbuddy/render.py src/readbuddy/assets/reader.js src/readbuddy/assets/reader.css tests/test_render.py
git commit -m "feat: 网页显示脚注上标，点开弹出注释原文和译文；注释段首 ↩ 链回正文

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: 用真书实测（war-diary 4 章真实翻译 + 两本书 dry-run 对比）

**Files:**
- 不改代码（发现问题回到对应任务修，补测试再提交）
- 产物：`out/war-v12/`、`out/v12-*.txt`、`out/war-v12/shots/*.png`（都在 `out/`，不进仓库）

**Interfaces:**
- Consumes: 完整命令行（Task 1–4）；Task 1 Step 0 存的 `out/v12-war-before.txt`、`out/v12-pride-before.txt`。

- [ ] **Step 1: 前置检查**

Run: `ls -la books/war-diary.epub books/pride.epub out/v12-war-before.txt out/v12-pride-before.txt && ./dev pytest -q 2>&1 | tail -1`
Expected: 四个文件都在；`214 passed`。

- [ ] **Step 2: 《傲慢与偏见》dry-run 对比（确认没有变坏）**

```bash
./dev python -m readbuddy translate books/pride.epub --dry-run 2>&1 | grep -v '^ Container' > out/v12-pride-after.txt
diff out/v12-pride-before.txt out/v12-pride-after.txt
```
Expected: 只有两处差别——预估行 `2242 段` 变成 `2241 段`（字符数略少），第 1 章那一行变成 `  1. PRIDE. and PREJUDICE（副标题：by Jane Austen, with a Preface by George）　Ruskin House.`；其余 61 章完全相同；没有「跳过」行，也没有「脚注引用」行。如果还有别的差别，逐条查原因再决定是否回到 Task 1/2 修。

- [ ] **Step 3: war-diary dry-run 核对章节清单**

```bash
./dev python -m readbuddy translate books/war-diary.epub --dry-run 2>&1 | grep -v '^ Container' > out/v12-war-after.txt
sed -n 3,5p out/v12-war-after.txt
grep -c '^  [0-9]' out/v12-war-after.txt
grep -E '^  (4|6|9|11|19|32|60|61)\. ' out/v12-war-after.txt
diff <(grep -o '^  [0-9]*\. [^　（]*' out/v12-war-before.txt) <(grep -o '^  [0-9]*\. [^　（]*' out/v12-war-after.txt)
```
Expected:
- 第 3–5 行：`  跳过 66_BM.xhtml：名称（bm）`、`  跳过 02_eCopyright.xhtml：名称（copyright）`、`  脚注引用 53 处（其中 0 处找不到注释）、注释 53 条`；
- 章节 61 个（原来 62 个，少的是 eCopyright）；
- `4. BEFORE　`、`32. HUNGARY　` 第一段为空（只有章名的分部页，保留）；`6. My Birthday • My Life　I wake up early…`；`9. Day 1（副标题：The Beginning • Horror • War • The Fear ）`；`11. Day 2（副标题：…）`；`19. Day 6（副标题：A Beautiful Dream • A Terrible Bit of Ne）`；`60. Notes　General note on Yeva’s diary:`；`61. Acknowledgments　February 24. The day that changed my whole life.`；
- 最后的 diff 只有一行 `<   62. eCopyright`（章名不变，编号不变）。

把下面两类已知留在正文里的情况记进汇报（按规格就是这样，不算 bug）：Day 13 的「We’re Leaving • … • Farewell!」以叹号结尾没当副标题；「11 March 2022」这类日期页里第二行的「Day 16」和它后面的斜体行仍是正文段落。

- [ ] **Step 4: 真实翻译 4 章（不跑整本）**

Run: `./dev python -m readbuddy translate books/war-diary.epub --chapters 6,11,19,60 --yes -o out/war-v12`
Expected: 开头预估约 `4 章 / 204 段 / … 约 $0.33`；结束时打印用量和 `网页：out/war-v12/index.html`，待翻译 0 段。（专名预扫和章节标题看全书，按 light 模型计费，很少。）

- [ ] **Step 5: 核对 book.json**

```bash
cat > out/v12-check.py <<'EOF'
"""核对实测结果：副标题有译文、脚注编号不在 en 里、弹窗目标都在、注释有回链。"""
import re

from readbuddy.model import Book

b = Book.load('out/war-v12/book.json')
print('章：', [(c.id, c.title, c.title_zh) for c in b.chapters])
for c in b.chapters:
    if c.subtitle:
        print(f'  {c.id} 副标题：{c.subtitle} → {c.subtitle_zh}')
ids = {p.id for c in b.chapters for p in c.paras}
refs = [(p, r) for c in b.chapters for p in c.paras for r in p.refs]
print('脚注', len(refs), '目标在本次生成里', sum(1 for _, r in refs if r.target in ids))
bad = [(p.id, r.label) for p, r in refs if re.search(r'[A-Za-z.,]' + re.escape(r.label) + r'\b', p.en)]
print('疑似编号残留：', bad)
notes = [p for c in b.chapters for p in c.paras if p.backref]
print('注释', len(notes), '回链到本次生成的章', sum(1 for p in notes if p.backref in ids))
print('待翻译', sum(1 for c in b.chapters for p in c.paras if p.status == 'pending'))
EOF
./dev python out/v12-check.py
```
Expected: 章是 `c6 c11 c19 c60`；c11、c19 有副标题且 `subtitle_zh` 非空、保留了 `•`；`脚注 15 目标在本次生成里 15`（注 1–3、4–9、19–24）；`疑似编号残留：[]`；`注释 53 回链到本次生成的章 15`；`待翻译 0`。

- [ ] **Step 6: 截图检查**

```bash
mkdir -p out/war-v12/shots
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,1400 --screenshot=out/war-v12/shots/day6.png out/war-v12/c19.html
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,1400 --screenshot=out/war-v12/shots/notes.png out/war-v12/c60.html
agent-browser open "file://$PWD/out/war-v12/c11.html"
agent-browser scrollintoview "sup.fn[data-f]"
agent-browser click "sup.fn[data-f]"
agent-browser screenshot out/war-v12/shots/popup.png
agent-browser close
```
Expected: 用 Read 工具查看三张图：
- `day6.png`：章名「Day 6」下面有斜体英文副标题，中文章名下面有中文副标题；正文没有「Day 6」段落；
- `notes.png`：注释段落开头是砖红色「↩ 1」「↩ 2」…（只有 c6、c11、c19 引用的 15 条有 ↩），段首不再有「1.」；
- `popup.png`：上标是砖红色小号数字，弹窗里是「注释 4」、英文原文、中文译文、「跳到注释」，中英文之间没有竖线。

- [ ] **Step 7: 汇报**

**不要发 Telegram**（由主控发）。汇报给主控：Step 2 的 diff 结论、Step 3 的章节清单要点（跳过的 2 个文档、53 处脚注、副标题章节数）、Step 4 的用时和费用、Step 5 的输出、三张截图的路径和观感，以及 Step 3 里列出的「按规格留在正文里」的情况。这一步不改代码，没有要提交的内容。
