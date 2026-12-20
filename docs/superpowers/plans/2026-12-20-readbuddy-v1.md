# 书搭子（readbuddy）第一版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 命令行 `python -m readbuddy translate book.epub` 把英文 EPUB 翻译成带难词边注、点词查义、章末复习的中英对照静态网页。

**Architecture:** 五步流水线：① EPUB 解析（按目录锚点切章）+ spaCy 断句/词形还原/专名候选 → ② 轻量模型统一专名译名与章节标题 → ③ 主模型分批翻译（程序用 ECDICT 先列候选难词，AI 给语境释义并补充短语/熟词僻义/重点表达）→ ④ 词条定位定级、生成本书小词典 → ⑤ 渲染静态 HTML + 原生 JS。①~④ 存为 `book.json`，⑤ 可单独重跑。所有 AI 调用按内容哈希缓存，重跑即断点续跑。

**Tech Stack:** Python 3.13、lxml、pydantic 2、anthropic SDK 1.x（锁 `<2`）、httpx、spaCy 3.8 + `en_core_web_sm` 3.8.0、SQLite（ECDICT）、pytest；Docker 开发容器；前端为原生 HTML/CSS/JS。

**Spec:** `docs/superpowers/specs/2026-12-20-readbuddy-design.md`；已认可样例页 `mockup/sample.html`。

## Global Constraints

- 宿主机没有 pip，**所有 Python 命令都在开发容器里跑**：`./dev <命令>`（例：`./dev pytest -q`、`./dev python -m readbuddy ...`）。
- `anthropic>=1.17,<2`：2.x 会发 `anthropic-version 2026-10-21`，sub2api 只认 `2023-06-01`。
- 凭据只从环境变量读：`READBUDDY_LLM_*` 优先，其次 Anthropic SDK 标准的 `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_API_KEY`。不写进代码和仓库；`.env`、`data/`、`out/`、`books/` 不进仓库。
- 默认模型：light=`claude-haiku-5-5`（effort `low`），heavy=`claude-sonnet-5-5`（effort `medium`），可用环境变量覆盖。
- 难度等级：0 基础 / 1 高考 / 2 四级 / 3 六级 / 4 考研 / 5 雅思/托福 / 6 GRE / 7 超纲；四级(2)以上才能成为边注词条；网页默认「六级及以上」(3)。
- 稳定 id：章 `c{n}`，段 `c{n}-p{m}`，句 `c{n}-p{m}-s{k}`，词条 `c{n}-p{m}-n{i}`。
- 网页：只用系统字体；中英文之间**不加竖线或分隔符**；配色 纸 `#F7F3EA`/`#23201B`/`#47423A`/强调 `#A23B2A`，白 `#FFFFFF`，夜 `#1A1917`/`#E4DFD4`/强调 `#E2836B`；视口 ≤900px 时隐藏边注；必须能用 `file://` 直接打开（不用 fetch）。
- 中文界面文案、注释用中文；代码标识符用英文。
- 每个任务结束都要提交，提交信息末尾加：`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## 文件结构

```
readbuddy/
├── dev                         # 在开发容器里跑命令的包装脚本
├── compose.dev.yml
├── docker/Dockerfile.dev
├── pyproject.toml
├── README.md
├── .gitignore
├── src/readbuddy/
│   ├── __init__.py
│   ├── __main__.py             # python -m readbuddy
│   ├── model.py                # book.json 的数据模型 + WORD_RE
│   ├── epub.py                 # EPUB 只读访问（裁剪自缮本 book.py）
│   ├── extract.py              # ① EPUB → Book：切章、取段落和插图
│   ├── nlp.py                  # ① spaCy：断句、词形还原、专名候选
│   ├── ecdict.py               # ECDICT 下载/建库/查等级/短释义/原形
│   ├── llm/
│   │   ├── __init__.py
│   │   ├── settings.py         # 环境变量配置
│   │   └── client.py           # Anthropic / OpenAI 兼容客户端、缓存、计费
│   ├── glossary.py             # ② 专名译名、章节标题、正文中定位专名
│   ├── translate.py            # ③ 分批翻译、校验、拆分重试、词条定位
│   ├── enrich.py               # ④ 词头解析、本书小词典
│   ├── render.py               # ⑤ 生成网页
│   ├── cost.py                 # 费用预估
│   ├── cli.py                  # 命令行
│   └── assets/
│       ├── reader.css
│       └── reader.js
└── tests/
    ├── helpers.py              # make_epub、FakeLLM、ECDICT 小样本、IDS 正则
    ├── conftest.py             # dic 夹具
    └── test_*.py
```

---

### Task 1: 项目骨架、开发容器、数据模型

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `dev`, `compose.dev.yml`, `docker/Dockerfile.dev`
- Create: `src/readbuddy/__init__.py`, `src/readbuddy/model.py`
- Create: `tests/helpers.py`（本任务只放占位，后续任务补充）, `tests/conftest.py`, `tests/test_model.py`

**Interfaces:**
- Produces: `readbuddy.model` 中的 `WORD_RE`, `Note`, `NameRef`, `Para`, `Chapter`, `GlossEntry`, `Book`（`Book.save(path)` / `Book.load(path)`）。字段见下方代码，后续所有任务都用这些名字。

- [ ] **Step 1: 写打包与容器文件**

`pyproject.toml`:
```toml
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "readbuddy"
version = "0.1.0"
description = "书搭子：把英文 EPUB 翻译成中英对照、带难词边注的静态网页"
license = "MIT"
requires-python = ">=3.12"
dependencies = [
    "lxml>=5",
    "pydantic>=2.7",
    "anthropic>=1.17,<2",   # 2.x 默认发 anthropic-version 2026-10-21，sub2api 只认 2023-06-01
    "httpx>=0.27",
    "spacy>=3.8,<3.9",
]

[project.optional-dependencies]
dev = ["pytest>=8"]

[project.scripts]
readbuddy = "readbuddy.cli:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
readbuddy = ["assets/*"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

`.gitignore`:
```
__pycache__/
*.egg-info/
.pytest_cache/
.env
data/
out/
books/
```

`docker/Dockerfile.dev`:
```dockerfile
# 开发/运行环境：Python + spaCy 英文小模型 + chromium（截图检查网页）
FROM python:3.13-slim-trixie
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "lxml>=5" "pydantic>=2.7" "anthropic>=1.17,<2" "httpx>=0.27" "spacy>=3.8,<3.9" "pytest>=8" \
 && pip install --no-cache-dir https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
WORKDIR /app
ENV PYTHONPATH=/app/src \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    READBUDDY_DATA=/app/data \
    HOME=/tmp
```

`compose.dev.yml`:
```yaml
# 用法：./dev <命令>，例如 ./dev pytest -q
name: readbuddy-dev
services:
  dev:
    build:
      context: .
      dockerfile: docker/Dockerfile.dev
    image: readbuddy-dev
    user: "1000:1000"
    volumes:
      - .:/app
    working_dir: /app
    environment:
      - ANTHROPIC_BASE_URL
      - ANTHROPIC_AUTH_TOKEN
      - ANTHROPIC_API_KEY
    env_file:
      - path: .env
        required: false
```

`dev`（记得 `chmod +x dev`）:
```bash
#!/usr/bin/env bash
# 在开发容器里跑命令：./dev pytest -q ；./dev python -m readbuddy translate books/x.epub
exec docker compose -f "$(dirname "$0")/compose.dev.yml" run --rm dev "$@"
```

- [ ] **Step 2: 构建镜像并确认依赖可用**

Run: `cd /home/ops/projects/readbuddy && chmod +x dev && docker compose -f compose.dev.yml build && ./dev python -c "import spacy, lxml, anthropic, pydantic; spacy.load('en_core_web_sm'); print('ok', anthropic.__version__)"`
Expected: 最后一行 `ok 1.x.x`（版本号以 1 开头）

- [ ] **Step 3: 写失败的测试**

`tests/helpers.py`（先放空壳，后续任务追加内容）:
```python
"""测试用的工具：构造 EPUB、假的大模型、ECDICT 小样本。"""
```

`tests/conftest.py`:
```python
"""公共夹具（后续任务追加）。"""
```

`tests/test_model.py`:
```python
from readbuddy.model import WORD_RE, Book, Chapter, GlossEntry, NameRef, Note, Para


def test_roundtrip(tmp_path):
    b = Book(
        title='T', author='A',
        glossary={'Mr. Bennet': GlossEntry(zh='班纳特先生', note='父亲')},
        chapters=[Chapter(id='c1', title='I', paras=[
            Para(id='c1-p1', en='Hello there.', zh='你好。', sents=[(0, 12)], lem=[(0, 'hello')],
                 names=[NameRef(text='Hello', start=0, ref='Hello')],
                 notes=[Note(text='Hello', start=0, lemma='hello', kind='word', level=2, gloss='你好')],
                 status='ok'),
            Para(id='c1-p2', kind='image', src='images/a.png'),
        ])],
        dictionary={'hello': ('/həˈləʊ/', 'int. 你好')},
    )
    b.save(tmp_path / 'book.json')
    assert Book.load(tmp_path / 'book.json') == b


def test_defaults():
    p = Para(id='c1-p1', en='x')
    assert p.kind == 'text' and p.status == 'new' and p.notes == [] and p.sents == []


def test_word_re():
    words = [m.group() for m in WORD_RE.finditer("Don't stop—it's Mr. Bennet's post-90s.")]
    assert words == ["Don't", 'stop', "it's", 'Mr', "Bennet's", 'post', 's']
```

- [ ] **Step 4: 运行，确认失败**

Run: `./dev pytest tests/test_model.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy'`

- [ ] **Step 5: 实现**

`src/readbuddy/__init__.py`:
```python
"""书搭子：把英文 EPUB 翻译成中英对照、带难词边注的静态网页。"""
__version__ = '0.1.0'
```

`src/readbuddy/model.py`:
```python
"""book.json 的数据模型。①~④ 步的全部结果都在这里，⑤ 只读它生成网页。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

# 英文单词：字母开头，可带撇号（don't、Bennet's）。连字符、数字处断开。
WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


class Note(BaseModel):
    """一条难词/短语词条。start 是在段落 en 里的字符偏移，由程序定位（不信 AI 给的位置）。"""
    text: str                      # 原文里的样子（putting down roots）
    start: int
    lemma: str                     # 词头：单词用词典原形，短语用 AI 给的原形（put down roots）
    kind: Literal['word', 'phrase']
    level: int                     # 2~7，见 ecdict.LEVEL_NAMES
    gloss: str                     # 语境释义
    pos: str = ''
    key: bool = False              # 重点表达（必有 usage 和例句）
    rare: bool = False             # 熟词僻义
    usage: str = ''
    example_en: str = ''
    example_zh: str = ''


class NameRef(BaseModel):
    text: str
    start: int
    ref: str                       # Book.glossary 的键


class Para(BaseModel):
    id: str                        # c{n}-p{m}
    kind: Literal['text', 'image'] = 'text'
    en: str = ''
    zh: str = ''
    src: str = ''                  # kind=image：输出目录里的相对路径（images/xxx.png）
    notes: list[Note] = []
    names: list[NameRef] = []
    sents: list[tuple[int, int]] = []   # 句子起止偏移（spaCy 断句），留给第二版长难句解析
    lem: list[tuple[int, str]] = []     # [单词起始偏移, 词典词头]，只记和原文小写不同的
    status: Literal['new', 'ok', 'pending', 'suspect'] = 'new'


class Chapter(BaseModel):
    id: str                        # c{n}
    title: str
    title_zh: str = ''
    paras: list[Para] = []


class GlossEntry(BaseModel):
    zh: str
    note: str = ''


class Book(BaseModel):
    title: str
    author: str = ''
    glossary: dict[str, GlossEntry] = {}
    chapters: list[Chapter] = []
    dictionary: dict[str, tuple[str, str]] = {}   # 本书小词典：词头 → (音标, 短释义)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=1), encoding='utf-8')

    @classmethod
    def load(cls, path: str | Path) -> 'Book':
        return cls.model_validate_json(Path(path).read_text(encoding='utf-8'))
```

- [ ] **Step 6: 运行，确认通过**

Run: `./dev pytest tests/test_model.py -q`
Expected: `3 passed`

- [ ] **Step 7: 提交**

```bash
git add pyproject.toml .gitignore dev compose.dev.yml docker/ src/ tests/
git commit -m "feat: 项目骨架、开发容器与 book.json 数据模型

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: EPUB 只读访问

**Files:**
- Create: `src/readbuddy/epub.py`
- Modify: `tests/helpers.py`（加 `make_epub`）
- Test: `tests/test_epub.py`

**Interfaces:**
- Produces: `readbuddy.epub`：`NS`、`XHTML_TYPES`、`EpubError`、`ManifestItem(id, path, media_type, properties, linear)`、`Epub.load(path) -> Epub`、`Epub.files: dict[str, bytes]`、`Epub.title`、`Epub.author`、`Epub.spine() -> list[ManifestItem]`、`Epub.tree(path) -> etree._Element`（根元素）、`Epub.toc() -> list[tuple[label, path, fragment]]`、`Epub.resolve(base_path, href) -> str`。
- Produces（测试工具）: `helpers.make_epub(path, docs, toc, title='Test Book', author='Jane Doe', images=None) -> Path`。

- [ ] **Step 1: 在 helpers 里加 make_epub**

`tests/helpers.py` 改为:
```python
"""测试用的工具：构造 EPUB、假的大模型、ECDICT 小样本。"""
import zipfile
from pathlib import Path

XHTML = ('<?xml version="1.0" encoding="utf-8"?>\n'
         '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
         '<head><title>t</title></head><body>{body}</body></html>')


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
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>'
           f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language></metadata>'
           f'<manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>')
    lis = ''.join(f'<li><a href="{h}">{lab}</a></li>' for lab, h in toc)
    nav = XHTML.format(body=f'<nav epub:type="toc"><ol>{lis}</ol></nav>')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
        z.writestr('META-INF/container.xml',
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        z.writestr('OEBPS/content.opf', opf)
        z.writestr('OEBPS/nav.xhtml', nav)
        for name, body in docs.items():
            z.writestr(f'OEBPS/{name}', XHTML.format(body=body))
        for name, data in images.items():
            z.writestr(f'OEBPS/{name}', data)
    return path
```

- [ ] **Step 2: 写失败的测试**

`tests/test_epub.py`:
```python
import pytest
from helpers import make_epub

from readbuddy.epub import Epub, EpubError


def test_load_basic(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': '<p>Hi</p>'}, [('One', 'c1.xhtml')],
                  title='Pride', author='Austen')
    ep = Epub.load(p)
    assert ep.title == 'Pride' and ep.author == 'Austen'
    assert [i.path for i in ep.spine()] == ['OEBPS/c1.xhtml']
    assert ep.toc() == [('One', 'OEBPS/c1.xhtml', '')]


def test_toc_fragment(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'text/c1.xhtml': '<p id="x">Hi</p>'}, [('Two', 'text/c1.xhtml#ch%202')])
    assert Epub.load(p).toc() == [('Two', 'OEBPS/text/c1.xhtml', 'ch 2')]


def test_html_entities_survive(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': '<p>a&nbsp;b &mdash; c &amp; d</p>'}, [])
    root = Epub.load(p).tree('OEBPS/c1.xhtml')
    text = ''.join(root.itertext())
    assert 'a\xa0b — c & d' in text


def test_resolve():
    assert Epub.resolve('OEBPS/text/c1.xhtml', '../img/a%20b.png#x') == 'OEBPS/img/a b.png'


def test_not_zip(tmp_path):
    bad = tmp_path / 'bad.epub'
    bad.write_bytes(b'nope')
    with pytest.raises(EpubError):
        Epub.load(bad)
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest tests/test_epub.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.epub'`

- [ ] **Step 4: 实现**

`src/readbuddy/epub.py`:
```python
"""EPUB 只读访问（裁剪自缮本 epub_typesetter/book.py：只保留读取、manifest/spine、目录）。

包内文件统一用「zip 内路径」寻址（如 OEBPS/Text/c01.xhtml）。
"""
from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from html.entities import name2codepoint
from urllib.parse import unquote

from lxml import etree

NS = {
    'container': 'urn:oasis:names:tc:opendocument:xmlns:container',
    'opf': 'http://www.idpf.org/2007/opf',
    'dc': 'http://purl.org/dc/elements/1.1/',
    'xhtml': 'http://www.w3.org/1999/xhtml',
    'epub': 'http://www.idpf.org/2007/ops',
    'ncx': 'http://www.daisy.org/z3986/2005/ncx/',
}
XHTML_TYPES = {'application/xhtml+xml'}
_ENTITY = re.compile(rb'&([A-Za-z][A-Za-z0-9]*);')
_XML_ENTITIES = {'amp', 'lt', 'gt', 'quot', 'apos'}


class EpubError(Exception):
    """无法当作 EPUB 读取（不是 zip、缺 OPF、有 DRM 等）。"""


@dataclass
class ManifestItem:
    id: str
    path: str
    media_type: str
    properties: set[str] = field(default_factory=set)
    linear: bool = True


def _fix_entities(data: bytes) -> bytes:
    """把 &nbsp; 这类 HTML 实体换成数字引用，XML 解析器才认识。"""
    def rep(m: re.Match) -> bytes:
        name = m.group(1).decode()
        if name in _XML_ENTITIES:
            return m.group(0)
        cp = name2codepoint.get(name)
        return f'&#{cp};'.encode() if cp else m.group(0)
    return _ENTITY.sub(rep, data)


def parse_xml(data: bytes) -> etree._Element:
    data = _fix_entities(data)
    try:
        return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
        if root is None:
            raise EpubError('有文件无法解析为 XML') from None
        return root


class Epub:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self._trees: dict[str, etree._Element] = {}
        self.opf_path = self._find_opf()
        self.opf = self.tree(self.opf_path)

    @classmethod
    def load(cls, path) -> 'Epub':
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, FileNotFoundError, IsADirectoryError) as e:
            raise EpubError(f'不是有效的 EPUB：{e}') from e
        files: dict[str, bytes] = {}
        for info in z.infolist():
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise EpubError(f'条目已加密（可能有 DRM）：{info.filename}')
            files[info.filename] = z.read(info)
        return cls(files)

    def _find_opf(self) -> str:
        raw = self.files.get('META-INF/container.xml')
        if raw is not None:
            for rf in parse_xml(raw).iter(f'{{{NS["container"]}}}rootfile'):
                p = unquote(rf.get('full-path', ''))
                if p in self.files:
                    return p
        opfs = [p for p in self.files if p.lower().endswith('.opf')]
        if len(opfs) == 1:
            return opfs[0]
        raise EpubError('找不到 OPF 文件')

    @staticmethod
    def resolve(base_path: str, href: str) -> str:
        """把相对 base_path 的 href 解析为 zip 内路径（去掉 #片段、解码 %xx）。"""
        href = unquote(href.split('#', 1)[0])
        if not href:
            return base_path
        return posixpath.normpath(posixpath.join(posixpath.dirname(base_path), href))

    def tree(self, path: str) -> etree._Element:
        if path not in self._trees:
            if path not in self.files:
                raise KeyError(path)
            self._trees[path] = parse_xml(self.files[path])
        return self._trees[path]

    def _meta(self, tag: str) -> str:
        el = self.opf.find(f'opf:metadata/dc:{tag}', NS)
        return ' '.join(''.join(el.itertext()).split()) if el is not None else ''

    @property
    def title(self) -> str:
        return self._meta('title')

    @property
    def author(self) -> str:
        return self._meta('creator')

    def manifest(self) -> list[ManifestItem]:
        return [ManifestItem(id=el.get('id', ''), path=self.resolve(self.opf_path, el.get('href', '')),
                             media_type=el.get('media-type', ''),
                             properties=set((el.get('properties') or '').split()))
                for el in self.opf.iterfind('opf:manifest/opf:item', NS)]

    def spine(self) -> list[ManifestItem]:
        by_id = {i.id: i for i in self.manifest()}
        out = []
        for ref in self.opf.iterfind('opf:spine/opf:itemref', NS):
            it = by_id.get(ref.get('idref', ''))
            if it is not None:
                it.linear = ref.get('linear', 'yes') != 'no'
                out.append(it)
        return out

    def _target(self, base: str, href: str) -> tuple[str, str]:
        frag = unquote(href.split('#', 1)[1]) if '#' in href else ''
        return self.resolve(base, href), frag

    def toc(self) -> list[tuple[str, str, str]]:
        """目录，按文档顺序展平：[(标签, zip 内路径, 片段 id)]。优先 EPUB3 nav，没有再用 NCX。"""
        out: list[tuple[str, str, str]] = []
        nav = next((i for i in self.manifest() if 'nav' in i.properties and i.path in self.files), None)
        if nav is not None:
            for n in self.tree(nav.path).iter(f'{{{NS["xhtml"]}}}nav'):
                if 'toc' in (n.get(f'{{{NS["epub"]}}}type') or '').split():
                    for a in n.iter(f'{{{NS["xhtml"]}}}a'):
                        if a.get('href'):
                            out.append((' '.join(''.join(a.itertext()).split()), *self._target(nav.path, a.get('href'))))
                    break
        if out:
            return out
        ncx = next((i for i in self.manifest() if i.media_type == 'application/x-dtbncx+xml' and i.path in self.files), None)
        if ncx is not None:
            for np in self.tree(ncx.path).iter(f'{{{NS["ncx"]}}}navPoint'):
                label = np.find('ncx:navLabel/ncx:text', NS)
                content = np.find('ncx:content', NS)
                if content is not None and content.get('src'):
                    text = ' '.join(''.join(label.itertext()).split()) if label is not None else ''
                    out.append((text, *self._target(ncx.path, content.get('src'))))
        return out
```

- [ ] **Step 5: 运行，确认通过**

Run: `./dev pytest tests/test_epub.py -q`
Expected: `5 passed`

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/epub.py tests/helpers.py tests/test_epub.py
git commit -m "feat: EPUB 只读访问（manifest/spine/目录/实体容错）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: 解析正文（切章、段落、插图）

**Files:**
- Create: `src/readbuddy/extract.py`
- Test: `tests/test_extract.py`

**Interfaces:**
- Consumes: `Epub`、`NS`、`XHTML_TYPES`（Task 2）；`Book`、`Chapter`、`Para`（Task 1）。
- Produces: `extract(ep: Epub) -> tuple[Book, dict[str, bytes]]`。第二个返回值是「输出目录相对路径（`images/xxx.png`）→ 图片字节」。章节 id `c1..`，段 id `c{n}-p{m}`，从 1 开始连续编号（图片段也占号）。

- [ ] **Step 1: 写失败的测试**

`tests/test_extract.py`:
```python
from helpers import make_epub

from readbuddy.epub import Epub
from readbuddy.extract import extract


def test_split_by_toc_anchors_and_skip_boilerplate(tmp_path):
    body = ('<section id="pg-header"><p>Project Gutenberg license blah.</p></section>'
            '<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged.</p><p>However little known.</p>'
            '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>')
    p = make_epub(tmp_path / 'b.epub', {'text.xhtml': body},
                  [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    book, images = extract(Epub.load(p))
    assert [c.title for c in book.chapters] == ['Chapter I', 'Chapter II']
    assert [c.id for c in book.chapters] == ['c1', 'c2']
    assert [x.en for x in book.chapters[0].paras] == ['It is a truth universally acknowledged.', 'However little known.']
    assert book.chapters[1].paras[0].id == 'c2-p1'
    assert images == {}


def test_front_matter_dropped_doc_level_toc(tmp_path):
    docs = {'title.xhtml': '<h1>Pride</h1><p>by Jane Austen</p>',
            'c1.xhtml': '<h1>Chapter 1</h1><p>Para one.</p>',
            'c2.xhtml': '<h1>Chapter 2</h1><p>Para two.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Chapter 1', 'c1.xhtml'), ('Chapter 2', 'c2.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [(c.title, [x.en for x in c.paras]) for c in book.chapters] == [
        ('Chapter 1', ['Para one.']), ('Chapter 2', ['Para two.'])]


def test_images_noterefs_footnotes_nested(tmp_path):
    body = ('<h1>One</h1><p><img src="img/a.png" alt=""/></p>'
            '<p>Text <a epub:type="noteref" href="#n1">1</a> here.</p>'
            '<aside epub:type="footnote" id="n1"><p>Note.</p></aside>'
            '<div><p>Nested <i>para</i>.</p></div><p>* * *</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')], images={'img/a.png': b'PNG'})
    book, images = extract(Epub.load(p))
    paras = book.chapters[0].paras
    assert [(x.id, x.kind) for x in paras] == [('c1-p1', 'image'), ('c1-p2', 'text'), ('c1-p3', 'text')]
    assert paras[0].src == 'images/a.png' and images == {'images/a.png': b'PNG'}
    assert paras[1].en == 'Text here.' and paras[2].en == 'Nested para.'


def test_no_toc_falls_back_to_documents(tmp_path):
    docs = {'a.xhtml': '<h2>The Start</h2><p>Alpha.</p>', 'b.xhtml': '<p>Beta.</p>'}
    book, _ = extract(Epub.load(make_epub(tmp_path / 'b.epub', docs, [])))
    assert [c.title for c in book.chapters] == ['The Start', 'Part 2']
    assert book.title == 'Test Book' and book.author == 'Jane Doe'
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_extract.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.extract'`

- [ ] **Step 3: 实现**

`src/readbuddy/extract.py`:
```python
"""① EPUB → Book：按目录锚点切章，章节内按阅读顺序取段落和插图。

- 先把所有 spine 文档展平成一串「块」（文字段落、标题、图片），同时记下每个 id 落在第几块；
- 目录（nav/NCX）的每一项指向某个块，就是一章的起点；第一章之前的块（封面、扉页）丢弃；
- 每章开头的标题块不进正文（用作章名的后备）；没有目录时退回「一个文档一章」。
"""
from __future__ import annotations

import posixpath
import re

from lxml import etree

from .epub import NS, XHTML_TYPES, Epub
from .model import Book, Chapter, Para

HEADINGS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
TEXT_BLOCKS = HEADINGS | {'p', 'li', 'dt', 'dd', 'pre', 'div', 'blockquote', 'td', 'th', 'figcaption'}
CONTAINERS = TEXT_BLOCKS | {'section', 'article', 'ul', 'ol', 'dl', 'table', 'thead', 'tbody', 'tr',
                            'figure', 'aside', 'header', 'footer', 'main', 'body', 'hgroup'}
SKIP_TAGS = {'script', 'style', 'nav', 'head', 'rt', 'rp'}
SKIP_TYPES = {'toc', 'landmarks', 'page-list', 'loi', 'lot', 'copyright-page', 'cover', 'titlepage',
              'halftitlepage', 'imprint', 'colophon', 'footnote', 'footnotes', 'endnote', 'endnotes',
              'rearnote', 'rearnotes', 'noteref', 'pagebreak'}
SKIP_IDS = {'pg-header', 'pg-footer'}
EPUB_TYPE = f'{{{NS["epub"]}}}type'
XLINK_HREF = '{http://www.w3.org/1999/xlink}href'
HAS_LETTER = re.compile(r'[A-Za-z]')


def _ln(el) -> str:
    return etree.QName(el).localname.lower() if isinstance(el.tag, str) else ''


def _skipped(el) -> bool:
    if not isinstance(el.tag, str):
        return False
    if _ln(el) in SKIP_TAGS:
        return True
    types = set((el.get(EPUB_TYPE) or '').split()) | {r.removeprefix('doc-') for r in (el.get('role') or '').split()}
    if types & SKIP_TYPES:
        return True
    return el.get('id') in SKIP_IDS or 'pg-boilerplate' in (el.get('class') or '')


def _is_leaf(el) -> bool:
    return _ln(el) in TEXT_BLOCKS and not any(_ln(d) in CONTAINERS for d in el.iterdescendants())


def _text(el) -> str:
    out: list[str] = []

    def rec(e, top: bool = False) -> None:
        if top or not _skipped(e):
            if _ln(e) == 'br':
                out.append(' ')
            if isinstance(e.tag, str) and e.text:
                out.append(e.text)
            for c in e:
                rec(c)
        if not top and e.tail:
            out.append(e.tail)

    rec(el, top=True)
    return re.sub(r'\s+', ' ', ''.join(out)).strip()


def _image_src(el) -> str | None:
    return el.get('src') or el.get(XLINK_HREF) or el.get('href')


def _walk(el, path: str, ep: Epub, blocks: list[dict], anchors: dict) -> None:
    if not isinstance(el.tag, str):
        return
    if el.get('id'):
        anchors.setdefault((path, el.get('id')), len(blocks))
    if _skipped(el):
        return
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
        text = _text(el)
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'heading' if tag in HEADINGS else 'text', 'text': text})
        return
    for c in el:
        _walk(c, path, ep, blocks, anchors)


def extract(ep: Epub) -> tuple[Book, dict[str, bytes]]:
    blocks: list[dict] = []
    anchors: dict[tuple[str, str], int] = {}
    doc_start: dict[str, int] = {}
    for item in ep.spine():
        if not item.linear or item.media_type not in XHTML_TYPES or 'nav' in item.properties:
            continue
        root = ep.tree(item.path)
        body = next((e for e in root.iter() if _ln(e) == 'body'), None)
        if body is None:
            continue
        doc_start[item.path] = len(blocks)
        _walk(body, item.path, ep, blocks, anchors)

    starts: dict[int, str] = {}
    for label, path, frag in ep.toc():
        idx = anchors.get((path, frag)) if frag else doc_start.get(path)
        if idx is None or idx >= len(blocks):
            continue
        starts[idx] = label or starts.get(idx, '')      # 同一位置有多个目录项（部 + 章）时取后者
    if not starts:
        for idx in doc_start.values():
            if idx < len(blocks):
                starts.setdefault(idx, '')

    book = Book(title=ep.title or '未命名', author=ep.author)
    images: dict[str, bytes] = {}
    names: dict[str, str] = {}               # 包内路径 → 输出相对路径
    bounds = sorted(starts)
    for i, s in enumerate(bounds):
        e = bounds[i + 1] if i + 1 < len(bounds) else len(blocks)
        chunk = blocks[s:e]
        title = starts[s]
        while chunk and chunk[0]['kind'] == 'heading':      # 章首标题行不进正文
            title = title or chunk[0]['text']
            chunk = chunk[1:]
        if not any(b['kind'] != 'image' for b in chunk):
            continue
        n = len(book.chapters) + 1
        ch = Chapter(id=f'c{n}', title=title or f'Part {n}')
        for b in chunk:
            pid = f'c{n}-p{len(ch.paras) + 1}'
            if b['kind'] == 'image':
                data = ep.files.get(b['path'])
                if data is None:
                    continue
                if b['path'] not in names:
                    base = posixpath.basename(b['path'])
                    name = f'images/{base}'
                    if name in images:
                        name = f'images/{len(images)}-{base}'
                    names[b['path']] = name
                    images[name] = data
                ch.paras.append(Para(id=pid, kind='image', src=names[b['path']]))
            else:
                ch.paras.append(Para(id=pid, en=b['text']))
        book.chapters.append(ch)
    return book, images
```

- [ ] **Step 4: 运行，确认通过**

Run: `./dev pytest tests/test_extract.py -q`
Expected: `4 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/extract.py tests/test_extract.py
git commit -m "feat: EPUB 正文解析（按目录锚点切章、段落、插图）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: ECDICT 词库

**Files:**
- Create: `src/readbuddy/ecdict.py`
- Modify: `tests/helpers.py`（加 ECDICT 小样本）、`tests/conftest.py`（加 `dic` 夹具）
- Test: `tests/test_ecdict.py`

**Interfaces:**
- Produces: `readbuddy.ecdict`：`LEVEL_NAMES: dict[int, str]`、`BEYOND = 7`、`build_db(csv_path, db_path) -> int`、`fetch(data_dir) -> Path`、`Dictionary(db_path)`，方法 `entry(word) -> Entry | None`、`resolve(word, lemma=None) -> str | None`（返回能查到释义的词头）、`level(key) -> int`、`short_def(key) -> str`、`phonetic(key) -> str`（带斜杠，或空串）。
- Produces（测试）：夹具 `dic`（用小样本建好的 `Dictionary`）、`helpers.write_ecdict_csv(path)`。

- [ ] **Step 1: 加测试样本和夹具**

在 `tests/helpers.py` 末尾追加：
```python
import csv

# word, phonetic, translation, tag, bnc, frq, exchange（和真 ECDICT 一样，释义里的换行是字面的 \n）
ECDICT_ROWS = [
    ('truth', 'tru:θ', 'n. 真理；事实', 'zk gk cet4', 1000, 900, 's:truths'),
    ('Truth', '', 'n. 真理（大写）', '', 0, 0, ''),
    ('fortune', 'fɔ:tʃən', 'n. 财富；运气\\n[网络] 福气', 'gk cet4 cet6 ky', 2000, 2100, 's:fortunes'),
    ('acknowledge', "ək'nɒlidʒ", 'vt. 承认；致谢', 'cet4 cet6 ky ielts', 3000, 3100,
     'd:acknowledged/p:acknowledged/3:acknowledges/i:acknowledging'),
    ('acknowledged', '', '', '', 0, 0, '0:acknowledge/1:p'),
    ('universally', "ju:ni'və:səli", 'adv. 普遍地；全体地', 'ky toefl gre', 9000, 9500, ''),
    ('rightful', "'raitful", 'adj. 合法的；正当的', 'ky', 15000, 16000, ''),
    ('chaise', 'ʃeiz', 'n. 轻便马车', '', 40000, 45000, 's:chaises'),
    ('put', 'put', 'vt. 放；安置', 'zk gk cet4', 100, 120, 'd:put/p:put/3:puts/i:putting'),
    ('putting', '', '', '', 0, 0, '0:put/1:i'),
    ('root', 'ru:t', 'n. 根', 'zk gk cet4', 800, 900, 's:roots'),
    ('down', 'daun', 'adv. 向下', 'zk gk', 50, 60, ''),
    ('the', 'ðə', 'art. 这；那', 'zk gk', 1, 1, ''),
    ('okay', '', 'int. 好', '', 3000, 3000, ''),
    ('impatiently', "im'peiʃəntli", 'adv. 不耐烦地', 'cet4', 9000, 9000, ''),
    ('let', 'let', 'vt. 让；出租', 'zk gk cet4', 100, 100, ''),
    ('good', 'gud', 'adj. 好的', 'zk gk', 80, 90, ''),
]


def write_ecdict_csv(path) -> None:
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['word', 'phonetic', 'definition', 'translation', 'pos', 'collins', 'oxford', 'tag',
                    'bnc', 'frq', 'exchange', 'detail', 'audio'])
        for word, ph, tr, tag, bnc, frq, ex in ECDICT_ROWS:
            w.writerow([word, ph, '', tr, '', '', '', tag, bnc, frq, ex, '', ''])
```

`tests/conftest.py` 改为：
```python
"""公共夹具。"""
import pytest
from helpers import write_ecdict_csv

from readbuddy.ecdict import Dictionary, build_db


@pytest.fixture
def dic_path(tmp_path):
    csv_path = tmp_path / 'ecdict.csv'
    write_ecdict_csv(csv_path)
    db = tmp_path / 'ecdict.db'
    build_db(csv_path, db)
    return db


@pytest.fixture
def dic(dic_path):
    return Dictionary(dic_path)
```

- [ ] **Step 2: 写失败的测试**

`tests/test_ecdict.py`:
```python
import pytest

from readbuddy.ecdict import BEYOND, Dictionary


def test_levels(dic):
    assert dic.level('truth') == 0          # 中考词
    assert dic.level('fortune') == 1        # 高考
    assert dic.level('impatiently') == 2    # 四级
    assert dic.level('universally') == 4    # 考研
    assert dic.level('chaise') == BEYOND    # 没有词表标签、词频低
    assert dic.level('okay') == 0           # 没有词表标签、但很常用
    assert dic.level('zzzz') == BEYOND


def test_lowercase_entry_wins(dic):
    assert dic.entry('Truth').translation == 'n. 真理；事实'


def test_resolve(dic):
    assert dic.resolve('acknowledged') == 'acknowledge'    # 只是变形记录 → 原形
    assert dic.resolve('Putting') == 'put'
    assert dic.resolve('putting', 'put') == 'put'
    assert dic.resolve('roots', 'root') == 'root'
    assert dic.resolve('zzzz') is None


def test_short_def_and_phonetic(dic):
    assert dic.short_def('fortune') == 'n. 财富；运气'     # [网络] 行被去掉
    assert dic.phonetic('truth') == '/tru:θ/'
    assert dic.phonetic('okay') == ''
    assert dic.short_def('zzzz') == ''


def test_missing_db(tmp_path):
    with pytest.raises(FileNotFoundError):
        Dictionary(tmp_path / 'none.db')
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest tests/test_ecdict.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.ecdict'`

- [ ] **Step 4: 实现**

`src/readbuddy/ecdict.py`:
```python
"""ECDICT 词库（MIT，https://github.com/skywind3000/ECDICT）：下载 CSV → 建 SQLite → 查等级、音标、短释义、原形。"""
from __future__ import annotations

import csv
import os
import re
import sqlite3
import sys
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ECDICT_URL = 'https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv'
LEVEL_TAGS = {'zk': 0, 'gk': 1, 'cet4': 2, 'cet6': 3, 'ky': 4, 'toefl': 5, 'ielts': 5, 'gre': 6}
LEVEL_NAMES = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'}
BEYOND = 7
COMMON_RANK = 20000      # 不在任何词表里、但词频排名在此之内的词算「基础」，否则算「超纲」


@dataclass(frozen=True)
class Entry:
    word: str
    phonetic: str
    translation: str
    tags: tuple[str, ...]
    frq: int
    bnc: int
    exchange: str


def _int(v) -> int:
    v = (v or '').strip()
    return int(v) if v.isdigit() else 0


def build_db(csv_path, db_path) -> int:
    """CSV → SQLite。键是小写词形；大小写重复时保留本身就是小写的那条（truth 优先于 Truth）。"""
    db_path = Path(db_path)
    tmp = db_path.with_suffix('.tmp')
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT)')
    sql = ('INSERT INTO d VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(k) DO UPDATE SET word=excluded.word, '
           'phonetic=excluded.phonetic, translation=excluded.translation, tag=excluded.tag, frq=excluded.frq, '
           'bnc=excluded.bnc, exchange=excluded.exchange WHERE excluded.word = excluded.k')
    n = 0
    batch: list[tuple] = []
    with open(csv_path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            w = r['word'] or ''
            batch.append((w.lower(), w, r['phonetic'] or '', r['translation'] or '', r['tag'] or '',
                          _int(r['frq']), _int(r['bnc']), r['exchange'] or ''))
            if len(batch) >= 5000:
                con.executemany(sql, batch)
                n += len(batch)
                batch = []
    con.executemany(sql, batch)
    n += len(batch)
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    return n


def fetch(data_dir) -> Path:
    """下载 ECDICT（约 63 MB，已下载就跳过）并建库，返回数据库路径。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    csv_path, db = data_dir / 'ecdict.csv', data_dir / 'ecdict.db'
    if not csv_path.exists():
        print('下载 ECDICT（约 63 MB）…', file=sys.stderr)
        part = csv_path.with_suffix('.part')
        urllib.request.urlretrieve(ECDICT_URL, part)
        os.replace(part, csv_path)
    n = build_db(csv_path, db)
    print(f'词库已建好：{n} 条 → {db}', file=sys.stderr)
    return db


class Dictionary:
    def __init__(self, db_path):
        if not Path(db_path).exists():
            raise FileNotFoundError(f'找不到词库 {db_path}，请先运行：python -m readbuddy fetch-dict')
        self.con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, check_same_thread=False)
        self._cache: dict[str, Entry | None] = {}
        self._lock = threading.Lock()

    def entry(self, word: str) -> Entry | None:
        k = word.lower()
        if k in self._cache:
            return self._cache[k]
        with self._lock:
            row = self.con.execute('SELECT word, phonetic, translation, tag, frq, bnc, exchange FROM d WHERE k=?',
                                   (k,)).fetchone()
        e = None if row is None else Entry(row[0], row[1], row[2], tuple(row[3].split()), row[4], row[5], row[6])
        self._cache[k] = e
        return e

    def base_form(self, word: str) -> str | None:
        e = self.entry(word)
        if e is None:
            return None
        for part in e.exchange.split('/'):
            if part.startswith('0:') and part[2:]:
                return part[2:].lower()
        return None

    def resolve(self, word: str, lemma: str | None = None) -> str | None:
        """找出有释义的词头：先试 spaCy 原形，再试原词；碰到只记变形的条目（acknowledged）就跳到它的原形。"""
        for cand in (lemma, word.lower()):
            if not cand:
                continue
            e = self.entry(cand)
            if e is None:
                continue
            if not e.translation:
                base = self.base_form(cand)
                if base and self.entry(base) is not None and self.entry(base).translation:
                    return base
                continue
            return cand.lower()
        return None

    def level(self, key: str) -> int:
        e = self.entry(key)
        if e is None:
            return BEYOND
        lv = [LEVEL_TAGS[t] for t in e.tags if t in LEVEL_TAGS]
        if lv:
            return min(lv)
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        return 0 if ranks and min(ranks) <= COMMON_RANK else BEYOND

    def short_def(self, key: str, max_len: int = 60) -> str:
        e = self.entry(key)
        if e is None:
            return ''
        lines = [x.strip() for x in re.split(r'\\n|\n', e.translation)]
        lines = [x for x in lines if x and not x.startswith('[网络]')]
        s = '；'.join(lines[:2])
        return s if len(s) <= max_len else s[:max_len - 1] + '…'

    def phonetic(self, key: str) -> str:
        e = self.entry(key)
        return f'/{e.phonetic}/' if e and e.phonetic else ''
```

- [ ] **Step 5: 运行，确认通过**

Run: `./dev pytest tests/test_ecdict.py -q`
Expected: `5 passed`

- [ ] **Step 6: 用真实 ECDICT 建库并抽查**

Run: `./dev python -c "from readbuddy.ecdict import fetch, Dictionary; d=Dictionary(fetch('data')); print([(w, d.level(w), d.short_def(w)) for w in ('anticipate','fortune','chaise','universally')]); print(d.resolve('acknowledged'), d.resolve('putting','put'))"`
Expected: 打印「词库已建好：约 77 万条」；`anticipate` 等级 2、`fortune` 等级 1、`universally` 等级 4 左右；最后一行 `acknowledge put`。（真实数据的个别等级可能和小样本不同，只要不报错、看起来合理即可。）

- [ ] **Step 7: 提交**

```bash
git add src/readbuddy/ecdict.py tests/helpers.py tests/conftest.py tests/test_ecdict.py
git commit -m "feat: ECDICT 词库（建库、等级、短释义、原形解析）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: spaCy 断句、词形还原、专名候选

**Files:**
- Create: `src/readbuddy/nlp.py`
- Test: `tests/test_nlp.py`

**Interfaces:**
- Consumes: `Book`、`Para`（Task 1）。
- Produces: `readbuddy.nlp`：`Candidate(term: str, count: int = 0, example: str = '')`、`analyze(book: Book) -> dict[str, Candidate]`（就地写入每个文字段的 `sents` 和 `lem`，返回专名候选）。

- [ ] **Step 1: 写失败的测试**

`tests/test_nlp.py`:
```python
from readbuddy.model import Book, Chapter, Para
from readbuddy.nlp import analyze


def make(*texts):
    paras = [Para(id=f'c1-p{i}', en=t) for i, t in enumerate(texts, 1)]
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=paras + [Para(id='c1-px', kind='image', src='a')])])


def test_sentences():
    book = make('Mr. Bennet replied that he had not. She left.')
    analyze(book)
    p = book.chapters[0].paras[0]
    assert [p.en[a:b] for a, b in p.sents] == ['Mr. Bennet replied that he had not.', 'She left.']


def test_lemmas():
    en = 'She was putting down roots.'
    book = make(en)
    analyze(book)
    lem = dict(book.chapters[0].paras[0].lem)
    assert lem[en.index('putting')] == 'put'
    assert lem[en.index('was')] == 'be'
    assert lem[en.index('roots')] == 'root'
    assert en.index('She') not in lem          # 原形和小写相同的不记


def test_name_candidates():
    book = make('Mr. Bennet went to London with Elizabeth Bennet on Monday.', 'Mr. Bennet laughed.')
    cands = analyze(book)
    assert 'London' in cands
    assert any(t.endswith('Bennet') for t in cands)
    bennet = cands.get('Mr. Bennet')
    if bennet is not None:                     # 小模型偶尔认不出，存在时次数和例句要对
        assert bennet.count >= 1 and 'Bennet' in bennet.example
    assert 'Monday' not in cands               # DATE 不算专名
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_nlp.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.nlp'`

- [ ] **Step 3: 实现**

`src/readbuddy/nlp.py`:
```python
"""spaCy：断句、结合上下文的词形还原、专有名词候选。"""
from __future__ import annotations

from dataclasses import dataclass

from .model import Book

MODEL = 'en_core_web_sm'
TITLES = {'mr', 'mrs', 'miss', 'ms', 'dr', 'sir', 'lady', 'lord', 'captain', 'colonel', 'major', 'general',
          'uncle', 'aunt', 'st', 'saint', 'professor', 'prof', 'madame', 'monsieur'}
NAME_LABELS = {'PERSON', 'GPE', 'LOC', 'ORG', 'FAC', 'NORP', 'EVENT', 'WORK_OF_ART', 'LAW', 'PRODUCT'}
_nlp = None


def get_nlp():
    global _nlp
    if _nlp is None:
        import spacy
        try:
            _nlp = spacy.load(MODEL)
        except OSError as e:
            raise RuntimeError(f'没装 spaCy 模型 {MODEL}（开发容器里已预装，请用 ./dev 运行）') from e
    return _nlp


@dataclass
class Candidate:
    term: str
    count: int = 0
    example: str = ''


def analyze(book: Book) -> dict[str, Candidate]:
    """给每个文字段写入 sents、lem，并返回专名候选（带称谓，如 Mr. Bennet）。"""
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
    cands: dict[str, Candidate] = {}
    for p, doc in zip(paras, get_nlp().pipe((p.en for p in paras), batch_size=64)):
        p.sents = [(s.start_char, s.end_char) for s in doc.sents]
        p.lem = [(t.idx, t.lemma_.lower()) for t in doc if t.is_alpha and t.lemma_.lower() != t.lower_]
        for ent in doc.ents:
            if ent.label_ not in NAME_LABELS:
                continue
            span = ent
            if ent.start > 0 and doc[ent.start - 1].lower_.rstrip('.') in TITLES:
                span = doc[ent.start - 1:ent.end]
            term = span.text.strip()
            if term.endswith(("'s", '’s')):
                term = term[:-2]
            if not any(c.isalpha() for c in term) or term.lower() == term:
                continue
            c = cands.setdefault(term, Candidate(term))
            c.count += 1
            if not c.example:
                c.example = ent.sent.text.strip()[:300]
    return cands
```

- [ ] **Step 4: 运行，确认通过**

Run: `./dev pytest tests/test_nlp.py -q`
Expected: `3 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/nlp.py tests/test_nlp.py
git commit -m "feat: spaCy 断句、词形还原与专名候选

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 大模型配置与客户端

**Files:**
- Create: `src/readbuddy/llm/__init__.py`, `src/readbuddy/llm/settings.py`, `src/readbuddy/llm/client.py`
- Modify: `tests/helpers.py`（加 `FakeLLM`、`IDS`）
- Test: `tests/test_llm.py`

**Interfaces:**
- Produces: `readbuddy.llm`：`LLMSettings`（字段 `provider, base_url, api_key, auth_token, model_light, model_heavy, effort_light, effort_heavy, max_workers`；`from_env(env=None)`、`model(tier)`、`effort(tier)`、`effective_base_url`、`has_credentials`）；`LLMError`、`ContentBlocked(LLMError)`；`Usage`；`price_of(model) -> tuple[float, float] | None`；`BaseLLM.ask(tier, system, content, schema, max_tokens=8000, use_cache=True) -> schema 实例 | None`（拒答或解析失败返回 None）；`AnthropicLLM`；`OpenAICompatLLM(settings, cache_dir=None, transport=None)`；`make_llm(settings, cache_dir) -> BaseLLM`。
- Produces（测试）：`helpers.FakeLLM(responder)`，`responder(tier, content, schema, use_cache)` 返回结果或异常实例；`FakeLLM.calls` 是 `[(tier, content, schema 名, use_cache)]`；`helpers.IDS`：匹配提示词中 `[c1-p3]` 行的正则。

- [ ] **Step 1: 在 helpers 里加 FakeLLM**

在 `tests/helpers.py` 末尾追加：
```python
import re

IDS = re.compile(r'^\[(c\d+-p\d+)\]$', re.M)


class FakeLLM:
    """假的大模型：responder(tier, content, schema, use_cache) 返回结果；返回异常实例则抛出。"""

    def __init__(self, responder):
        from readbuddy.llm import Usage
        self.responder = responder
        self.usage = Usage()
        self.calls: list[tuple] = []

    def ask(self, tier, system, content, schema, max_tokens=8000, use_cache=True):
        self.calls.append((tier, content, schema.__name__, use_cache))
        r = self.responder(tier, content, schema, use_cache)
        if isinstance(r, Exception):
            raise r
        return r
```

- [ ] **Step 2: 写失败的测试**

`tests/test_llm.py`:
```python
import json

import httpx
import pytest
from pydantic import BaseModel

from readbuddy.llm import (BaseLLM, ContentBlocked, LLMError, LLMSettings, OpenAICompatLLM, make_llm, price_of)


class Out(BaseModel):
    x: int


class StubLLM(BaseLLM):
    def __init__(self, settings, cache_dir, results):
        super().__init__(settings, cache_dir)
        self.results = list(results)
        self.n = 0

    def _call(self, model, effort, system, content, schema, max_tokens):
        self.n += 1
        return self.results.pop(0)


def test_settings_from_env():
    s = LLMSettings.from_env({'READBUDDY_LLM_MODEL_HEAVY': 'm-h', 'READBUDDY_LLM_MAX_WORKERS': '2'})
    assert s.model('heavy') == 'm-h' and s.model('light') == 'claude-haiku-5-5'
    assert s.effort('heavy') == 'medium' and s.max_workers == 2


def test_cache_hit(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=1), False)])
    assert llm.ask('heavy', 'sys', 'c', Out).x == 1
    assert llm.ask('heavy', 'sys', 'c', Out).x == 1
    assert llm.n == 1 and llm.usage.cached == 1


def test_use_cache_false_refreshes(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=1), False), (Out(x=2), False)])
    llm.ask('heavy', 'sys', 'c', Out)
    assert llm.ask('heavy', 'sys', 'c', Out, use_cache=False).x == 2
    assert llm.ask('heavy', 'sys', 'c', Out).x == 2


def test_refusal_cached_failure_not(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(None, True)])
    assert llm.ask('heavy', 's', 'a', Out) is None and llm.usage.refused == 1
    assert llm.ask('heavy', 's', 'a', Out) is None and llm.n == 1
    llm2 = StubLLM(LLMSettings(), tmp_path, [(None, False), (Out(x=3), False)])
    assert llm2.ask('heavy', 's', 'b', Out) is None
    assert llm2.ask('heavy', 's', 'b', Out).x == 3


def test_openai_compat_parses_fenced_json(tmp_path):
    def handler(req):
        body = json.loads(req.content)
        assert body['response_format'] == {'type': 'json_object'} and body['model'] == 'ds'
        assert req.headers['authorization'] == 'Bearer k'
        return httpx.Response(200, json={'choices': [{'message': {'content': '```json\n{"x": 5}\n```'},
                                                      'finish_reason': 'stop'}],
                                         'usage': {'prompt_tokens': 10, 'completion_tokens': 3}})
    s = LLMSettings(provider='openai', base_url='http://x/v1', api_key='k', model_heavy='ds')
    llm = OpenAICompatLLM(s, tmp_path, transport=httpx.MockTransport(handler))
    assert llm.ask('heavy', 'sys', 'c', Out).x == 5
    assert llm.usage.input_tokens == 10 and llm.usage.output_tokens == 3


def test_openai_compat_content_blocked(tmp_path):
    s = LLMSettings(provider='openai', base_url='http://x/v1', api_key='k')
    llm = OpenAICompatLLM(s, tmp_path, transport=httpx.MockTransport(
        lambda req: httpx.Response(400, text='{"error":{"message":"Content Exists Risk"}}')))
    with pytest.raises(ContentBlocked):
        llm.ask('heavy', 'sys', 'c', Out)


def test_make_llm_requires_credentials(monkeypatch):
    for k in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(LLMError):
        make_llm(LLMSettings(), None)


def test_price_of():
    assert price_of('claude-sonnet-5-5') == (2.0, 10.0)
    assert price_of('deepseek-chat') is None
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest tests/test_llm.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.llm'`

- [ ] **Step 4: 实现**

`src/readbuddy/llm/settings.py`:
```python
"""大模型配置，只从环境变量读（仓库是公开的，令牌不进代码）：

- READBUDDY_LLM_PROVIDER：anthropic（默认，Claude 原生接口）或 openai（OpenAI 兼容接口，如 newapi）
- READBUDDY_LLM_BASE_URL / _API_KEY / _AUTH_TOKEN
- READBUDDY_LLM_MODEL_LIGHT / _MODEL_HEAVY / _EFFORT_LIGHT / _EFFORT_HEAVY / _MAX_WORKERS
- provider=anthropic 且上面没填时，Anthropic SDK 会自己读 ANTHROPIC_BASE_URL、ANTHROPIC_AUTH_TOKEN、ANTHROPIC_API_KEY。

两档模型：light 做专名译名、章节标题；heavy 做正文翻译。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, fields


@dataclass
class LLMSettings:
    provider: str = 'anthropic'
    base_url: str = ''
    api_key: str = ''
    auth_token: str = ''
    model_light: str = 'claude-haiku-5-5'
    model_heavy: str = 'claude-sonnet-5-5'
    effort_light: str = 'low'
    effort_heavy: str = 'medium'
    max_workers: int = 4

    @classmethod
    def from_env(cls, env=None) -> 'LLMSettings':
        env = os.environ if env is None else env
        s = cls()
        for f in fields(cls):
            v = env.get(f'READBUDDY_LLM_{f.name.upper()}')
            if v not in (None, ''):
                setattr(s, f.name, int(v) if f.type in ('int', int) else str(v).strip())
        return s

    @property
    def effective_base_url(self) -> str:
        if self.provider == 'openai':
            return self.base_url
        return self.base_url or os.environ.get('ANTHROPIC_BASE_URL', '') or 'https://api.anthropic.com'

    @property
    def has_credentials(self) -> bool:
        if self.provider == 'openai':
            return bool(self.api_key)
        return bool(self.api_key or self.auth_token or os.environ.get('ANTHROPIC_API_KEY')
                    or os.environ.get('ANTHROPIC_AUTH_TOKEN'))

    def model(self, tier: str) -> str:
        return self.model_heavy if tier == 'heavy' else self.model_light

    def effort(self, tier: str) -> str:
        return self.effort_heavy if tier == 'heavy' else self.effort_light
```

`src/readbuddy/llm/client.py`:
```python
"""调大模型：结构化输出、按内容哈希缓存、用量与费用统计。

改写自缮本 epub_typesetter/llm/client.py：去掉了服务端 fallbacks（中转不支持），加了 OpenAI 兼容接口。
同样的（接口类型、模型、effort、系统提示、输入、输出格式）只问一次，结果存在缓存目录，重跑不重复花钱。
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import anthropic
import httpx
from pydantic import BaseModel, ValidationError

from .settings import LLMSettings

# 每百万 token 的官方价（输入, 输出）；按前缀匹配，长的写前面
PRICES = {
    'claude-haiku-5-5': (0.10, 0.50), 'claude-sonnet-5-5': (2.0, 10.0), 'claude-opus-5-5': (4.0, 20.0),
    'claude-sonnet-5': (2.0, 10.0), 'claude-opus-5': (5.0, 25.0), 'claude-fable-5-1': (10.0, 50.0),
    'claude-haiku-4-5': (1.0, 5.0), 'claude-sonnet-4-6': (3.0, 15.0), 'claude-opus-4-8': (5.0, 25.0),
}
BLOCK_WORDS = ('risk', 'sensitive', 'content_filter', 'content policy', 'content_policy', '审')


def price_of(model: str) -> tuple[float, float] | None:
    for k, v in PRICES.items():
        if model.startswith(k):
            return v
    return None


class LLMError(RuntimeError):
    """给用户看的错误（配置不对、额度、网络）：整次运行应当停下。"""


class ContentBlocked(LLMError):
    """接口方的内容审核拦下了某一条：只影响这一条。"""


@dataclass
class Usage:
    calls: int = 0
    cached: int = 0
    refused: int = 0
    failed: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost: float = 0.0

    def to_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


class BaseLLM:
    def __init__(self, settings: LLMSettings, cache_dir=None):
        self.settings = settings
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.usage = Usage()
        self._lock = threading.Lock()

    # ---------- 缓存 ----------

    def _key(self, model, effort, system, content, schema) -> str:
        blob = json.dumps([self.settings.provider, model, effort, system, content, schema.model_json_schema()],
                          ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _get(self, key: str):
        if self.cache_dir is None:
            return None
        p = self.cache_dir / f'{key}.json'
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None

    def _put(self, key: str, value) -> None:
        if self.cache_dir is not None:
            p = self.cache_dir / f'{key}.json'
            tmp = p.with_suffix('.tmp')
            tmp.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
            tmp.replace(p)

    # ---------- 调用 ----------

    def ask(self, tier: str, system: str, content: str, schema: type[BaseModel], max_tokens: int = 8000,
            use_cache: bool = True):
        """问一次，返回 schema 实例；模型拒答或输出不合格返回 None。use_cache=False 时强制重问并覆盖缓存。"""
        model, effort = self.settings.model(tier), self.settings.effort(tier)
        key = self._key(model, effort, system, content, schema)
        if use_cache:
            hit = self._get(key)
            if hit is not None:
                with self._lock:
                    self.usage.cached += 1
                if hit.get('refused'):
                    return None
                try:
                    return schema.model_validate(hit['parsed'])
                except ValidationError:
                    pass                                    # 缓存是旧格式 → 重新问
        parsed, refused = self._call(model, effort, system, content, schema, max_tokens)
        if refused:
            with self._lock:
                self.usage.refused += 1
            self._put(key, {'refused': True})
            return None
        if parsed is None:
            with self._lock:
                self.usage.failed += 1
            return None
        self._put(key, {'parsed': parsed.model_dump()})
        return parsed

    def _call(self, model, effort, system, content, schema, max_tokens) -> tuple[BaseModel | None, bool]:
        """返回（解析结果或 None, 是否拒答）。"""
        raise NotImplementedError

    def _account(self, model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> None:
        p = price_of(model) or (0.0, 0.0)
        cost = (inp * p[0] + cache_write * p[0] * 1.25 + cache_read * p[0] * 0.1 + out * p[1]) / 1e6
        with self._lock:
            u = self.usage
            u.calls += 1
            u.input_tokens += inp
            u.output_tokens += out
            u.cache_read += cache_read
            u.cache_write += cache_write
            u.cost += cost


class AnthropicLLM(BaseLLM):
    def __init__(self, settings: LLMSettings, cache_dir=None):
        super().__init__(settings, cache_dir)
        kw = {'max_retries': 3, 'timeout': 300.0}
        if settings.base_url:
            kw['base_url'] = settings.base_url
        if settings.api_key:
            kw['api_key'] = settings.api_key
        if settings.auth_token:
            kw['auth_token'] = settings.auth_token
        self.client = anthropic.Anthropic(**kw)

    def _call(self, model, effort, system, content, schema, max_tokens):
        try:
            r = self.client.messages.parse(
                model=model, max_tokens=max_tokens, output_config={'effort': effort},
                system=[{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
                messages=[{'role': 'user', 'content': content}], output_format=schema)
        except anthropic.AuthenticationError:
            raise LLMError('令牌无效（401），请检查 READBUDDY_LLM_* 或 ANTHROPIC_* 环境变量') from None
        except anthropic.PermissionDeniedError as e:
            if any(w in str(e.message).lower() for w in BLOCK_WORDS):
                raise ContentBlocked('接口方的内容审核拦下了这条请求') from None
            raise LLMError(f'没有权限（403）：{e.message}') from None
        except anthropic.NotFoundError:
            raise LLMError(f'模型 {model} 或接口地址不存在（404）') from None
        except anthropic.RateLimitError:
            raise LLMError('请求太频繁或额度用完（429），稍后再试') from None
        except anthropic.BadRequestError as e:
            if any(w in str(e.message).lower() for w in BLOCK_WORDS):
                raise ContentBlocked('接口方的内容审核拦下了这条请求') from None
            raise LLMError(f'请求被拒绝（400）：{e.message}') from None
        except anthropic.APIStatusError as e:
            raise LLMError(f'接口出错（{e.status_code}）：{e.message}') from None
        except anthropic.APIConnectionError:
            raise LLMError(f'连不上 {self.settings.effective_base_url}，请检查网络或接口地址') from None
        except (ValidationError, ValueError):
            return None, False                                 # 输出不是合格 JSON（例如被 max_tokens 截断）
        u = r.usage
        self._account(model, u.input_tokens, u.output_tokens, getattr(u, 'cache_read_input_tokens', 0) or 0,
                      getattr(u, 'cache_creation_input_tokens', 0) or 0)
        if r.stop_reason == 'refusal':
            return None, True
        return r.parsed_output, False


class OpenAICompatLLM(BaseLLM):
    def __init__(self, settings: LLMSettings, cache_dir=None, transport=None):
        super().__init__(settings, cache_dir)
        if not settings.base_url:
            raise LLMError('provider=openai 时必须设置 READBUDDY_LLM_BASE_URL（如 https://xxx/v1）')
        self.http = httpx.Client(timeout=300.0, transport=transport)

    def _call(self, model, effort, system, content, schema, max_tokens):
        sys_prompt = (system + '\n\n只输出一个 JSON 对象，不要任何其他文字。它必须符合下面的 JSON Schema：\n'
                      + json.dumps(schema.model_json_schema(), ensure_ascii=False))
        body = {'model': model, 'max_tokens': max_tokens, 'response_format': {'type': 'json_object'},
                'messages': [{'role': 'system', 'content': sys_prompt}, {'role': 'user', 'content': content}]}
        url = self.settings.base_url.rstrip('/') + '/chat/completions'
        headers = {'Authorization': f'Bearer {self.settings.api_key}'}
        r = None
        for attempt in range(3):
            try:
                r = self.http.post(url, json=body, headers=headers)
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise LLMError(f'连不上 {url}：{e}') from None
                time.sleep(3 * 2 ** attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(3 * 2 ** attempt)
                continue
            break
        if r.status_code == 401:
            raise LLMError('令牌无效（401），请检查 READBUDDY_LLM_API_KEY')
        if r.status_code == 404:
            raise LLMError(f'模型 {model} 或接口地址不存在（404）')
        if r.status_code == 429:
            raise LLMError('请求太频繁或额度用完（429），稍后再试')
        if r.status_code >= 400:
            if any(w in r.text.lower() for w in BLOCK_WORDS):
                raise ContentBlocked('接口方的内容审核拦下了这条请求')
            raise LLMError(f'接口出错（{r.status_code}）：{r.text[:200]}')
        data = r.json()
        u = data.get('usage') or {}
        self._account(model, u.get('prompt_tokens', 0), u.get('completion_tokens', 0))
        choice = data['choices'][0]
        if choice.get('finish_reason') == 'content_filter':
            raise ContentBlocked('接口方的内容审核拦下了这条请求')
        msg = (choice.get('message') or {}).get('content') or ''
        msg = re.sub(r'^```(?:json)?\s*|\s*```$', '', msg.strip())
        try:
            return schema.model_validate_json(msg), False
        except ValidationError:
            return None, False


def make_llm(settings: LLMSettings, cache_dir) -> BaseLLM:
    if not settings.has_credentials:
        raise LLMError('没有配置大模型令牌：设置 ANTHROPIC_AUTH_TOKEN / ANTHROPIC_API_KEY，'
                       '或 READBUDDY_LLM_API_KEY / READBUDDY_LLM_AUTH_TOKEN')
    if settings.provider == 'openai':
        return OpenAICompatLLM(settings, cache_dir)
    if settings.provider != 'anthropic':
        raise LLMError(f'READBUDDY_LLM_PROVIDER 只能是 anthropic 或 openai，现在是 {settings.provider}')
    return AnthropicLLM(settings, cache_dir)
```

`src/readbuddy/llm/__init__.py`:
```python
from .client import (AnthropicLLM, BaseLLM, ContentBlocked, LLMError, OpenAICompatLLM, Usage, make_llm,
                     price_of)
from .settings import LLMSettings

__all__ = ['AnthropicLLM', 'BaseLLM', 'ContentBlocked', 'LLMError', 'LLMSettings', 'OpenAICompatLLM', 'Usage',
           'make_llm', 'price_of']
```

- [ ] **Step 5: 运行，确认通过**

Run: `./dev pytest tests/test_llm.py -q`
Expected: `8 passed`

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/llm tests/helpers.py tests/test_llm.py
git commit -m "feat: 大模型客户端（Claude/OpenAI 兼容、缓存、计费）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: 术语表、章节标题、正文中定位专名

**Files:**
- Create: `src/readbuddy/glossary.py`
- Test: `tests/test_glossary.py`

**Interfaces:**
- Consumes: `Candidate`（Task 5）、`ContentBlocked`（Task 6）、`Book/GlossEntry/NameRef`（Task 1）。
- Produces: `readbuddy.glossary`：`NameOut`、`NamesOut`、`TitleOut`、`TitlesOut`（pydantic 模型，测试和 CLI 端到端测试会用到）、`build_glossary(book, cands, llm) -> dict[str, GlossEntry]`、`translate_titles(book, llm) -> None`、`find_names(en, terms) -> list[NameRef]`（terms 须按长度降序）、`locate_names(book) -> None`。

- [ ] **Step 1: 写失败的测试**

`tests/test_glossary.py`:
```python
from helpers import FakeLLM

from readbuddy.glossary import (NameOut, NamesOut, TitleOut, TitlesOut, build_glossary, find_names, locate_names,
                                translate_titles)
from readbuddy.llm import ContentBlocked
from readbuddy.model import Book, Chapter, GlossEntry, Para
from readbuddy.nlp import Candidate


def test_build_glossary_keeps_only_confirmed_requested_names():
    book = Book(title='P', author='A')
    cands = {'Mr. Bennet': Candidate('Mr. Bennet', 3, 'ex'), 'Monday': Candidate('Monday', 1, 'ex')}

    def resp(tier, content, schema, use_cache):
        assert tier == 'light' and 'Mr. Bennet ｜ 3 ｜ ex' in content
        return NamesOut(items=[NameOut(term='Mr. Bennet', is_name=True, zh='班纳特先生', note='父亲'),
                               NameOut(term='Monday', is_name=False),
                               NameOut(term='Ghost', is_name=True, zh='鬼')])
    gl = build_glossary(book, cands, FakeLLM(resp))
    assert gl == {'Mr. Bennet': GlossEntry(zh='班纳特先生', note='父亲')}


def test_blocked_chunk_is_skipped():
    gl = build_glossary(Book(title='P'), {'X': Candidate('X', 1, 'e')},
                        FakeLLM(lambda *a: ContentBlocked('x')))
    assert gl == {}


def test_translate_titles():
    book = Book(title='P', chapters=[Chapter(id='c1', title='Chapter I'), Chapter(id='c2', title='Chapter II')])
    translate_titles(book, FakeLLM(lambda *a: TitlesOut(items=[TitleOut(id='c1', zh='第一章'),
                                                                TitleOut(id='c2', zh='第二章')])))
    assert [c.title_zh for c in book.chapters] == ['第一章', '第二章']


def test_find_names_longest_first_no_overlap():
    refs = find_names('Mr. Bennet met Bennet and Bennetts.', ['Mr. Bennet', 'Bennet'])
    assert [(r.start, r.text) for r in refs] == [(0, 'Mr. Bennet'), (15, 'Bennet')]


def test_locate_names():
    p = Para(id='c1-p1', en='Then London.')
    book = Book(title='P', glossary={'London': GlossEntry(zh='伦敦')},
                chapters=[Chapter(id='c1', title='I', paras=[p, Para(id='c1-p2', kind='image', src='a')])])
    locate_names(book)
    assert [(r.start, r.ref) for r in p.names] == [(5, 'London')]
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_glossary.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.glossary'`

- [ ] **Step 3: 实现**

`src/readbuddy/glossary.py`:
```python
"""② 专有名词统一译名、章节标题翻译；以及在正文里标出专名位置。"""
from __future__ import annotations

import re
import sys

from pydantic import BaseModel

from .llm import ContentBlocked
from .model import Book, GlossEntry, NameRef
from .nlp import Candidate

CHUNK = 120

SYSTEM_NAMES = """你在为一本英文书的中英对照版统一专有名词的中文译名。
输入是程序自动找出的候选（可能混有误判），每行格式：候选 ｜ 出现次数 ｜ 例句。
对每个候选输出一项（term 必须原样照抄候选）：
- is_name：是不是人名、地名、机构名、作品名、节日、民族等专有名词；普通词或误判填 false；
- zh：中文译名。有约定俗成译名的用约定俗成的（London=伦敦）；人名按新华社译名习惯音译，带称谓的连称谓一起译（Mr. Bennet=班纳特先生）；
- note：一句话说明（不超过 20 字），帮读者知道它是谁或是什么；不需要说明就留空。
同一人物或地点的不同写法（Bennet 与 Mr. Bennet）译名必须互相一致。"""

SYSTEM_TITLES = """把英文书的章节标题翻译成简洁的中文标题。每行格式：id ｜ 标题。
纯编号（Chapter I、IV、Part Two）译成「第一章」「第四章」「第二部」这类形式；有内容的标题意译。每个 id 输出一项。"""


class NameOut(BaseModel):
    term: str
    is_name: bool
    zh: str = ''
    note: str = ''


class NamesOut(BaseModel):
    items: list[NameOut]


class TitleOut(BaseModel):
    id: str
    zh: str


class TitlesOut(BaseModel):
    items: list[TitleOut]


def build_glossary(book: Book, cands: dict[str, Candidate], llm) -> dict[str, GlossEntry]:
    terms = sorted(cands.values(), key=lambda c: (-c.count, c.term))
    gl: dict[str, GlossEntry] = {}
    for i in range(0, len(terms), CHUNK):
        chunk = terms[i:i + CHUNK]
        content = (f'书名：{book.title}（{book.author}）\n\n'
                   + '\n'.join(f'{c.term} ｜ {c.count} ｜ {c.example}' for c in chunk))
        try:
            out = llm.ask('light', SYSTEM_NAMES, content, NamesOut, max_tokens=16000)
        except ContentBlocked:
            out = None
        if out is None:
            print(f'  术语预扫：第 {i // CHUNK + 1} 批没有结果，这批专名不统一译名', file=sys.stderr)
            continue
        wanted = {c.term for c in chunk}
        for it in out.items:
            if it.is_name and it.term in wanted and it.zh.strip():
                gl[it.term] = GlossEntry(zh=it.zh.strip(), note=it.note.strip())
    return gl


def translate_titles(book: Book, llm) -> None:
    if not book.chapters:
        return
    content = f'书名：{book.title}\n\n' + '\n'.join(f'{ch.id} ｜ {ch.title}' for ch in book.chapters)
    try:
        out = llm.ask('light', SYSTEM_TITLES, content, TitlesOut, max_tokens=8000)
    except ContentBlocked:
        out = None
    if out is None:
        return
    by_id = {t.id: t.zh.strip() for t in out.items if t.zh.strip()}
    for ch in book.chapters:
        ch.title_zh = by_id.get(ch.id, ch.title_zh)


def find_names(en: str, terms: list[str]) -> list[NameRef]:
    """在原文里找术语表里的专名（区分大小写、整词、互不重叠）。terms 必须按长度降序。"""
    refs: list[NameRef] = []
    taken: list[tuple[int, int]] = []
    for t in terms:
        for m in re.finditer(r'(?<![A-Za-z])' + re.escape(t) + r'(?![A-Za-z])', en):
            s, e = m.span()
            if all(e <= a or s >= b for a, b in taken):
                refs.append(NameRef(text=t, start=s, ref=t))
                taken.append((s, e))
    return sorted(refs, key=lambda r: r.start)


def locate_names(book: Book) -> None:
    terms = sorted(book.glossary, key=len, reverse=True)
    for ch in book.chapters:
        for p in ch.paras:
            if p.kind == 'text':
                p.names = find_names(p.en, terms)
```

- [ ] **Step 4: 运行，确认通过**

Run: `./dev pytest tests/test_glossary.py -q`
Expected: `5 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/glossary.py tests/test_glossary.py
git commit -m "feat: 专名统一译名、章节标题翻译、正文专名定位

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: 逐段翻译

**Files:**
- Create: `src/readbuddy/translate.py`
- Test: `tests/test_translate.py`

**Interfaces:**
- Consumes: `Dictionary`、`LEVEL_NAMES`、`BEYOND`（Task 4）；`ContentBlocked`、`LLMError`（Task 6）；`Para/Chapter/Book/Note/GlossEntry/WORD_RE`（Task 1）。
- Produces: `readbuddy.translate`：`NoteOut`、`ParaOut`、`BatchOut`（pydantic）、`Report(pending, suspect, blocked)`、`make_batches(paras) -> list[list[Para]]`、`candidate_words(p, dic) -> list[tuple[word, key, level]]`、`build_prompt(batch, context, glossary, dic) -> str`、`locate(en, needle, taken) -> int | None`、`make_note(p, n: NoteOut, taken, dic) -> Note | None`、`is_suspect(en, zh) -> bool`、`Translator(llm, dic, glossary, report)`（方法 `translate_chapter(ch)`）、`translate_book(book, llm, dic, workers) -> Report`。常量 `MIN_NOTE_LEVEL = 2`。

- [ ] **Step 1: 写失败的测试**

`tests/test_translate.py`:
```python
import pytest
from helpers import IDS, FakeLLM

from readbuddy.llm import ContentBlocked, LLMError
from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Para
from readbuddy.translate import (BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt, candidate_words,
                                 is_suspect, make_batches, make_note, translate_book)

EN1 = ('It is a truth universally acknowledged, that a single man in possession of a good fortune, '
       'must be in want of a wife.')
ZH_OK = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'


def para(pid, en, **kw):
    return Para(id=pid, en=en, sents=[(0, len(en))], **kw)


def batch_out(ids, notes=None):
    return BatchOut(paras=[ParaOut(id=i, zh=ZH_OK, notes=notes or []) for i in ids])


def test_make_batches():
    short = [para(f'c1-p{i}', 'Short.') for i in range(7)]
    assert [len(b) for b in make_batches(short)] == [5, 2]
    long = [para('c1-p1', 'a' * 2000), para('c1-p2', 'b')]
    assert [len(b) for b in make_batches(long)] == [1, 1]


def test_candidate_words(dic):
    words = candidate_words(para('c1-p1', EN1), dic)
    assert ('universally', 'universally', 4) in words
    assert ('acknowledged', 'acknowledge', 2) in words
    keys = [k for _, k, _ in words]
    assert 'truth' not in keys and 'fortune' not in keys     # 基础词、高考词不进候选


def test_candidate_words_skip_names(dic):
    p = para('c1-p1', 'Universally Chaise said.', names=[NameRef(text='Chaise', start=12, ref='Chaise')])
    assert [k for _, k, _ in candidate_words(p, dic)] == ['universally']


def test_build_prompt(dic):
    gl = {'Mr. Bennet': GlossEntry(zh='班纳特先生'), 'London': GlossEntry(zh='伦敦')}
    ctx = [para('c1-p1', 'Mr. Bennet spoke.', zh='班纳特先生说话了。')]
    s = build_prompt([para('c1-p2', EN1)], ctx, gl, dic)
    assert 'Mr. Bennet = 班纳特先生' in s and 'London' not in s
    assert '【上文' in s and '（译文）班纳特先生说话了。' in s
    assert '[c1-p2]' in s and 'universally（考研）' in s


def test_make_note_word_uses_dictionary_level(dic):
    p = para('c1-p1', EN1)
    n = make_note(p, NoteOut(text='universally', lemma='universally', kind='word', gloss='普遍地', level=2), [], dic)
    assert n.start == EN1.index('universally') and n.level == 4 and n.lemma == 'universally'


def test_make_note_drops_easy_missing_and_taken(dic):
    p = para('c1-p1', EN1)
    assert make_note(p, NoteOut(text='truth', lemma='truth', kind='word', gloss='真理'), [], dic) is None
    assert make_note(p, NoteOut(text='not here', lemma='x', kind='phrase', gloss='x'), [], dic) is None
    s = EN1.index('universally')
    assert make_note(p, NoteOut(text='universally', lemma='universally', kind='word', gloss='x'),
                     [(s, s + 11)], dic) is None


def test_make_note_phrase_key_and_downgrade(dic):
    p = para('c1-p1', EN1)
    n = make_note(p, NoteOut(text='be in want of', lemma='be in want of', kind='phrase', gloss='需要', level=5,
                             key=True, usage='u', example_en='e', example_zh='z'), [], dic)
    assert n.level == 5 and n.key and n.usage == 'u'
    n2 = make_note(p, NoteOut(text='in possession of', lemma='in possession of', kind='phrase', gloss='拥有',
                              level=0, key=True), [], dic)
    assert n2.level == 3 and not n2.key                        # 没给等级按六级；缺用法降为普通词条


def test_make_note_rejects_cross_sentence(dic):
    en = 'Aaaa bbbb. Cccc dddd.'
    p = Para(id='c1-p1', en=en, sents=[(0, 10), (11, 21)])
    assert make_note(p, NoteOut(text='bbbb. Cccc', lemma='x', kind='phrase', gloss='x', level=4), [], dic) is None


def test_is_suspect():
    assert not is_suspect(EN1, '凡是有钱的单身汉，总想娶位太太，这已经是一条举世公认的真理。')
    assert is_suspect(EN1, '好')
    assert not is_suspect('Short.', '')


def test_translate_chapter_batches_and_context(dic):
    ch = Chapter(id='c1', title='I', paras=[para(f'c1-p{i}', EN1) for i in range(1, 8)])
    llm = FakeLLM(lambda tier, content, schema, uc: batch_out(IDS.findall(content)))
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert all(p.status == 'ok' and p.zh == ZH_OK for p in ch.paras)
    assert len(llm.calls) == 2 and llm.calls[0][0] == 'heavy'
    assert '【上文' not in llm.calls[0][1] and '【上文' in llm.calls[1][1]


def test_retry_without_cache_then_ok(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])

    def resp(tier, content, schema, use_cache):
        return None if use_cache else batch_out(['c1-p1'])
    llm = FakeLLM(resp)
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert ch.paras[0].status == 'ok' and [c[3] for c in llm.calls] == [True, False]


def test_bad_batch_splits_then_pending(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])

    def resp(tier, content, schema, use_cache):
        ids = IDS.findall(content)
        if len(ids) > 1:
            return batch_out(ids[:1])                  # 少返回一段 → 不合规
        if ids == ['c1-p2']:
            return None                                # 单段也失败
        return batch_out(ids)
    rep = Report()
    Translator(FakeLLM(resp), dic, {}, rep).translate_chapter(ch)
    assert [p.status for p in ch.paras] == ['ok', 'pending']
    assert rep.pending == ['c1-p2'] and rep.blocked == []


def test_blocked_becomes_pending(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    rep = Report()
    Translator(FakeLLM(lambda *a: ContentBlocked('x')), dic, {}, rep).translate_chapter(ch)
    assert ch.paras[0].status == 'pending' and rep.pending == ['c1-p1'] and rep.blocked == ['c1-p1']


def test_suspect_reported(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    rep = Report()
    Translator(FakeLLM(lambda *a: BatchOut(paras=[ParaOut(id='c1-p1', zh='好')])), dic, {}, rep).translate_chapter(ch)
    assert ch.paras[0].status == 'suspect' and rep.suspect == ['c1-p1']


def test_translate_book_parallel_and_errors(dic):
    book = Book(title='T', chapters=[Chapter(id=f'c{n}', title='x', paras=[para(f'c{n}-p1', EN1)]) for n in (1, 2)])
    rep = translate_book(book, FakeLLM(lambda t, c, s, u: batch_out(IDS.findall(c))), dic, workers=2)
    assert rep.pending == [] and all(ch.paras[0].status == 'ok' for ch in book.chapters)
    with pytest.raises(LLMError):
        translate_book(book, FakeLLM(lambda *a: LLMError('401')), dic, workers=2)
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_translate.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.translate'`

- [ ] **Step 3: 实现**

`src/readbuddy/translate.py`:
```python
"""③ 逐段翻译：分批、组提示词、调用、校验、失败拆分重试、词条定位定级。"""
from __future__ import annotations

import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from .ecdict import BEYOND, LEVEL_NAMES, Dictionary
from .llm import ContentBlocked
from .model import WORD_RE, Chapter, GlossEntry, Note, Para

MAX_PARAS = 5
MAX_CHARS = 1800
CONTEXT_PARAS = 2
MIN_NOTE_LEVEL = 2
MAX_TOKENS = 16000
CJK = re.compile(r'[\u3400-\u9fff]')

SYSTEM = """你在把一本英文书翻译成中英对照的学习版，读者是母语为中文、在学英语的成年人。

【翻译】
- 以中文通顺自然为准，不增删内容、不合并段落；长句可以拆开，但意思要和原文一一对应。
- 每个输入段落输出一项，id 原样照抄，段落数必须和输入一致。
- 术语表里的专有名词必须用给定译名。中文里的引号用弯引号“”‘’。
- 「上文」只是帮你理解语境，不要翻译它。

【词条 notes】每段的 notes 包括两部分：
1. 程序列出的「候选难词」：每个都给出在本句中的语境释义。kind=word；text 照抄原文里的形式（如 acknowledged）；lemma 用原形；pos 用 n./v./adj./adv./prep./conj. 等缩写；gloss 简短（不超过 15 字，可用分号隔开两个近义）。
2. 你补充的（每段 0~4 条）：
   - 值得学的短语、习语、固定搭配：kind=phrase，text 必须是原文里逐字出现的片段（如 putting down roots），lemma 写原形（put down roots）；
   - 常见词在这里的生僻用法（如 let=出租、return=回答）：kind=word，rare=true；
   - 这两类要给 level 表示难度：2=四级 3=六级 4=考研 5=雅思/托福 6=GRE 7=超纲。
- 人名地名等专有名词不要做词条。

【重点表达 key】整批最多挑 2 条最值得学、能迁移到别处用的表达（可以是上面任意一条），把它的 key 设为 true，并给出：
- usage：用法、搭配或易错点（不超过 40 字）；
- example_en / example_zh：一组新造的英文例句和中文翻译（不要照抄原文）。"""


class NoteOut(BaseModel):
    text: str
    lemma: str
    kind: Literal['word', 'phrase']
    pos: str = ''
    gloss: str
    level: int = 0
    rare: bool = False
    key: bool = False
    usage: str = ''
    example_en: str = ''
    example_zh: str = ''


class ParaOut(BaseModel):
    id: str
    zh: str
    notes: list[NoteOut] = []


class BatchOut(BaseModel):
    paras: list[ParaOut]


@dataclass
class Report:
    pending: list[str] = field(default_factory=list)
    suspect: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)


def make_batches(paras: list[Para]) -> list[list[Para]]:
    batches: list[list[Para]] = []
    cur: list[Para] = []
    size = 0
    for p in paras:
        if cur and (len(cur) >= MAX_PARAS or size + len(p.en) > MAX_CHARS):
            batches.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += len(p.en)
    if cur:
        batches.append(cur)
    return batches


def candidate_words(p: Para, dic: Dictionary) -> list[tuple[str, str, int]]:
    """（原文形式, 词典词头, 等级）：四级及以上、按词头去重、避开专名。"""
    lem = dict(p.lem)
    name_spans = [(r.start, r.start + len(r.text)) for r in p.names]
    seen: set[str] = set()
    out = []
    for m in WORD_RE.finditer(p.en):
        s = m.start()
        if any(a <= s < b for a, b in name_spans):
            continue
        word = m.group()
        key = dic.resolve(word, lem.get(s))
        if key is None or key in seen:
            continue
        lv = dic.level(key)
        if lv < MIN_NOTE_LEVEL:
            continue
        if lv == BEYOND and word[0].isupper() and s > 0:
            continue                       # 句中大写、又不在任何词表 → 多半是没认出的专名
        seen.add(key)
        out.append((word, key, lv))
    return out


def build_prompt(batch: list[Para], context: list[Para], glossary: dict[str, GlossEntry], dic: Dictionary) -> str:
    lines: list[str] = []
    text = ' '.join(p.en for p in context + batch)
    terms = [t for t in glossary if t in text]
    if terms:
        lines.append('【术语表（译名必须一致）】')
        lines += [f'{t} = {glossary[t].zh}' for t in terms]
        lines.append('')
    if context:
        lines.append('【上文（只供理解，不要翻译）】')
        for p in context:
            lines.append(p.en)
            if p.zh:
                lines.append(f'（译文）{p.zh}')
        lines.append('')
    lines.append('【待翻译段落】')
    for p in batch:
        lines.append(f'[{p.id}]')
        lines.append(p.en)
        cands = candidate_words(p, dic)
        if cands:
            lines.append('候选难词：' + '，'.join(f'{w}（{LEVEL_NAMES[lv]}）' for w, _, lv in cands))
        lines.append('')
    return '\n'.join(lines).strip()


def locate(en: str, needle: str, taken: list[tuple[int, int]]) -> int | None:
    """needle 在 en 中第一个整词、且不和已占位置重叠的出现；先区分大小写，找不到再不区分。"""
    if not needle.strip():
        return None
    pat = r'(?<![A-Za-z])' + re.escape(needle) + r'(?![A-Za-z])'
    for flags in (0, re.I):
        for m in re.finditer(pat, en, flags):
            s, e = m.span()
            if all(e <= a or s >= b for a, b in taken):
                return s
    return None


def _in_one_sentence(sents: list[tuple[int, int]], s: int, e: int) -> bool:
    return not sents or any(a <= s and e <= b for a, b in sents)


def make_note(p: Para, n: NoteOut, taken: list[tuple[int, int]], dic: Dictionary) -> Note | None:
    if not n.gloss.strip():
        return None
    s = locate(p.en, n.text, taken)
    if s is None:
        return None
    text = p.en[s:s + len(n.text)]
    if not _in_one_sentence(p.sents, s, s + len(text)):
        return None
    if n.kind == 'word' and not n.rare:
        key = dic.resolve(text, dict(p.lem).get(s)) or n.lemma.strip().lower()
        level = dic.level(key)
        if level < MIN_NOTE_LEVEL:
            return None
        lemma = key
    else:
        level = min(max(n.level or 3, MIN_NOTE_LEVEL), BEYOND)
        lemma = n.lemma.strip() or text.lower()
    key_ok = bool(n.key and n.usage.strip() and n.example_en.strip() and n.example_zh.strip())
    return Note(text=text, start=s, lemma=lemma, kind=n.kind, level=level, gloss=n.gloss.strip(),
                pos=n.pos.strip(), key=key_ok, rare=n.rare,
                usage=n.usage.strip() if key_ok else '',
                example_en=n.example_en.strip() if key_ok else '',
                example_zh=n.example_zh.strip() if key_ok else '')


def is_suspect(en: str, zh: str) -> bool:
    if len(en) < 40:
        return False
    r = len(CJK.findall(zh)) / len(en)
    return not (0.12 <= r <= 1.2)


def _valid(out: BatchOut | None, batch: list[Para]) -> bool:
    return (out is not None and sorted(o.id for o in out.paras) == sorted(p.id for p in batch)
            and all(o.zh.strip() for o in out.paras))


class Translator:
    def __init__(self, llm, dic: Dictionary, glossary: dict[str, GlossEntry], report: Report):
        self.llm, self.dic, self.glossary, self.report = llm, dic, glossary, report
        self._lock = threading.Lock()

    def translate_chapter(self, ch: Chapter) -> None:
        batches = make_batches([p for p in ch.paras if p.kind == 'text'])
        context: list[Para] = []
        for i, batch in enumerate(batches, 1):
            self._run(batch, context)
            context = batch[-CONTEXT_PARAS:]
            print(f'  {ch.id} {ch.title[:24]}：{i}/{len(batches)}', file=sys.stderr)

    def _apply(self, p: Para, o: ParaOut) -> None:
        p.zh = o.zh.strip()
        taken = [(r.start, r.start + len(r.text)) for r in p.names]
        p.notes = []
        for n in o.notes:
            note = make_note(p, n, taken, self.dic)
            if note is not None:
                p.notes.append(note)
                taken.append((note.start, note.start + len(note.text)))
        p.notes.sort(key=lambda x: x.start)
        p.status = 'suspect' if is_suspect(p.en, p.zh) else 'ok'
        if p.status == 'suspect':
            with self._lock:
                self.report.suspect.append(p.id)

    def _run(self, batch: list[Para], context: list[Para]) -> None:
        content = build_prompt(batch, context, self.glossary, self.dic)
        blocked = False
        for use_cache in (True, False):
            try:
                out = self.llm.ask('heavy', SYSTEM, content, BatchOut, max_tokens=MAX_TOKENS, use_cache=use_cache)
            except ContentBlocked:
                blocked = True
                break
            if _valid(out, batch):
                by_id = {o.id: o for o in out.paras}
                for p in batch:
                    self._apply(p, by_id[p.id])
                return
        if len(batch) > 1:
            for p in batch:
                self._run([p], context)
            return
        p = batch[0]
        p.status, p.zh, p.notes = 'pending', '', []
        with self._lock:
            self.report.pending.append(p.id)
            if blocked:
                self.report.blocked.append(p.id)


def translate_book(book, llm, dic: Dictionary, workers: int) -> Report:
    report = Report()
    t = Translator(llm, dic, book.glossary, report)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(t.translate_chapter, ch) for ch in book.chapters]
        try:
            for f in futs:
                f.result()
        except BaseException:
            for f in futs:
                f.cancel()
            raise
    order = {p.id: i for i, p in enumerate(p for ch in book.chapters for p in ch.paras)}
    for lst in (report.pending, report.suspect, report.blocked):
        lst.sort(key=lambda x: order.get(x, 0))
    return report
```

- [ ] **Step 4: 运行，确认通过**

Run: `./dev pytest tests/test_translate.py -q`
Expected: `15 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/translate.py tests/test_translate.py
git commit -m "feat: 分批翻译、校验与拆分重试、词条定位定级

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: 词头解析与本书小词典

**Files:**
- Create: `src/readbuddy/enrich.py`
- Test: `tests/test_enrich.py`

**Interfaces:**
- Consumes: `Dictionary`（Task 4）、`Book`、`WORD_RE`（Task 1）。
- Produces: `finalize(book, dic) -> None`：把每个文字段的 `lem` 改写为「和原文小写不同的词典词头」列表，并把 `book.dictionary` 设为 `{词头: (音标, 短释义)}`。

- [ ] **Step 1: 写失败的测试**

`tests/test_enrich.py`:
```python
from readbuddy.enrich import finalize
from readbuddy.model import Book, Chapter, Para


def test_finalize(dic):
    p = Para(id='c1-p1', en='Putting the truth acknowledged zzzz.', lem=[(0, 'put')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p, Para(id='c1-p2', kind='image', src='a')])])
    finalize(book, dic)
    assert dict(p.lem) == {0: 'put', 18: 'acknowledge'}
    assert book.dictionary['truth'] == ('/tru:θ/', 'n. 真理；事实')
    assert set(book.dictionary) == {'put', 'the', 'truth', 'acknowledge'}
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_enrich.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.enrich'`

- [ ] **Step 3: 实现**

`src/readbuddy/enrich.py`:
```python
"""④ 把正文每个单词解析成词典词头，并收集本书小词典（网页点词查义用）。"""
from __future__ import annotations

from .ecdict import Dictionary
from .model import WORD_RE, Book


def finalize(book: Book, dic: Dictionary) -> None:
    d: dict[str, tuple[str, str]] = {}
    for ch in book.chapters:
        for p in ch.paras:
            if p.kind != 'text':
                continue
            lem = dict(p.lem)
            new: list[tuple[int, str]] = []
            for m in WORD_RE.finditer(p.en):
                s, w = m.start(), m.group()
                key = dic.resolve(w, lem.get(s))
                if key is None:
                    continue
                if key != w.lower():
                    new.append((s, key))
                if key not in d:
                    d[key] = (dic.phonetic(key), dic.short_def(key))
            p.lem = new
    book.dictionary = d
```

- [ ] **Step 4: 运行，确认通过**

Run: `./dev pytest tests/test_enrich.py -q`
Expected: `1 passed`

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/enrich.py tests/test_enrich.py
git commit -m "feat: 词头解析与本书小词典

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: 生成网页（HTML + reader.css + reader.js）

**Files:**
- Create: `src/readbuddy/render.py`, `src/readbuddy/assets/reader.css`, `src/readbuddy/assets/reader.js`
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `Book/Chapter/Para/Note/WORD_RE`（Task 1）、`LEVEL_NAMES`（Task 4）。
- Produces: `readbuddy.render`：`render_en(p) -> str`、`chapter_html(book, i, slug) -> str`、`index_html(book, slug) -> str`、`render_book(book, out_dir, slug) -> Path`（写 `index.html`、`c{n}.html`、`assets/reader.css`、`assets/reader.js`、`assets/dict.js`；图片由 CLI 写入 `images/`）。
- 页面约定（reader.js 依赖）：`<html data-book="{slug}">`；每章 `<script>window.RB_CH={"book","chapter","notes":{nid:{hw,lv,pos,gl,key,rare,us,ex}},"names":{ref:[zh,note]}}</script>`；`assets/dict.js` 定义 `window.RB_DICT={词头:[音标,释义]}`；正文 span：`.s#c1-p1-s0`、`.v[data-n][data-lv]`（重点表达再加 `.key`）、`.pn[data-p]`、`.w[data-l]`；边注 `.note[data-n][data-lv]`；词汇表 `tr[data-lv]`；回到原文 `a.back[href="#段id"]`。

- [ ] **Step 1: 写失败的测试**

`tests/test_render.py`:
```python
import re

from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Note, Para
from readbuddy.render import render_book, render_en

EN = 'Mr. Bennet had a good fortune. He was putting down roots.'


def sample_book():
    s2 = EN.index('He')
    p = Para(id='c1-p1', en=EN, zh='班纳特先生很有钱。他在扎根。', sents=[(0, s2 - 1), (s2, len(EN))],
             lem=[(EN.index('putting'), 'put')], names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')],
             notes=[Note(text='fortune', start=EN.index('fortune'), lemma='fortune', kind='word', level=2,
                         gloss='财产', pos='n.'),
                    Note(text='putting down roots', start=EN.index('putting'), lemma='put down roots', kind='phrase',
                         level=5, gloss='扎根', key=True, usage='比喻安定下来', example_en='She put down roots here.',
                         example_zh='她在这里扎了根。')],
             status='ok')
    p2 = Para(id='c1-p2', en='Another fortune.', zh='又一笔财产。', sents=[(0, 16)],
              notes=[Note(text='fortune', start=8, lemma='fortune', kind='word', level=2, gloss='财产')], status='ok')
    img = Para(id='c1-p3', kind='image', src='images/a.png')
    pend = Para(id='c1-p4', en='Untranslated <b> text.', status='pending', sents=[(0, 22)])
    return Book(title='Pride & Prejudice', author='Austen',
                glossary={'Mr. Bennet': GlossEntry(zh='班纳特先生', note='父亲')},
                chapters=[Chapter(id='c1', title='Chapter I', title_zh='第一章', paras=[p, p2, img, pend]),
                          Chapter(id='c2', title='Chapter II', paras=[Para(id='c2-p1', en='End.', zh='完。',
                                                                          sents=[(0, 4)])])],
                dictionary={'put': ('/put/', 'vt. 放'), 'good': ('', 'adj. 好的')})


def test_render_en_marks():
    h = render_en(sample_book().chapters[0].paras[0])
    assert h.startswith('<span class="s" id="c1-p1-s0"><span class="pn" data-p="Mr. Bennet">Mr. Bennet</span>')
    assert '<span class="v" data-n="c1-p1-n0" data-lv="2">fortune</span>' in h
    assert '<span class="v key" data-n="c1-p1-n1" data-lv="5">putting down roots</span>' in h
    assert '<span class="w">good</span>' in h and 'id="c1-p1-s1"' in h


def test_render_en_escapes():
    h = render_en(sample_book().chapters[0].paras[3])
    assert '&lt;' in h and '<b>' not in h


def test_render_book(tmp_path):
    render_book(sample_book(), tmp_path, 'pride')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert 'data-book="pride"' in c1 and 'Pride &amp; Prejudice' in c1
    assert '<option value="3" selected>' in c1
    assert len(re.findall(r'class="note( key)?"', c1)) == 2          # fortune 第二次出现不再进边注
    assert c1.count('data-n="c1-p2-n0"') == 1                        # 但正文里仍然高亮
    assert '例句' in c1 and '本章重点表达' in c1 and 'put down roots' in c1
    assert '（待翻译）' in c1 and '<img src="images/a.png"' in c1
    assert 'href="c2.html"' in c1
    assert '"Mr. Bennet": ["班纳特先生", "父亲"]' in c1
    assert len(re.findall(r'<tr data-lv=', c1)) == 2                 # 词汇表按词头去重
    dict_js = (tmp_path / 'assets/dict.js').read_text('utf-8')
    assert dict_js.startswith('window.RB_DICT={"put":["/put/","vt. 放"]')
    assert (tmp_path / 'assets/reader.js').exists() and (tmp_path / 'assets/reader.css').exists()
    idx = (tmp_path / 'index.html').read_text('utf-8')
    assert 'href="c1.html"' in idx and '第一章' in idx and 'id="resume"' in idx
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_render.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.render'`

- [ ] **Step 3: 实现 render.py**

`src/readbuddy/render.py`:
```python
"""⑤ book.json → 静态网页（index.html + 每章一页 + assets/）。可直接用 file:// 打开。"""
from __future__ import annotations

import html
import json
from importlib import resources
from pathlib import Path

from .ecdict import LEVEL_NAMES
from .model import WORD_RE, Book, Note, Para

LEVEL_OPTIONS = [(2, '四级及以上'), (3, '六级及以上'), (4, '考研及以上'), (5, '雅思/托福及以上'), (6, 'GRE 及以上')]
DEFAULT_LEVEL = 3


def esc(s: str) -> str:
    return html.escape(s or '', quote=True)


def _words(en: str, a: int, b: int, lem: dict[int, str]) -> str:
    out, pos = [], a
    for m in WORD_RE.finditer(en, a, b):
        out.append(esc(en[pos:m.start()]))
        k = lem.get(m.start())
        dl = f' data-l="{esc(k)}"' if k else ''
        out.append(f'<span class="w"{dl}>{m.group()}</span>')
        pos = m.end()
    out.append(esc(en[pos:b]))
    return ''.join(out)


def render_en(p: Para) -> str:
    en, lem = p.en, dict(p.lem)
    marks = ([(n.start, n.start + len(n.text), 'n', i, n) for i, n in enumerate(p.notes)]
             + [(r.start, r.start + len(r.text), 'p', 0, r) for r in p.names])
    marks.sort(key=lambda m: m[0])
    out, pos = [], 0
    for k, (ss, se) in enumerate(p.sents or [(0, len(en))]):
        ss = max(ss, pos)
        out.append(esc(en[pos:ss]))
        out.append(f'<span class="s" id="{p.id}-s{k}">')
        cur = ss
        for s, e, kind, i, obj in marks:
            if s < cur or e > se:
                continue
            out.append(_words(en, cur, s, lem))
            if kind == 'n':
                cls = 'v key' if obj.key else 'v'
                out.append(f'<span class="{cls}" data-n="{p.id}-n{i}" data-lv="{obj.level}">{esc(en[s:e])}</span>')
            else:
                out.append(f'<span class="pn" data-p="{esc(obj.ref)}">{esc(en[s:e])}</span>')
            cur = e
        out.append(_words(en, cur, se, lem))
        out.append('</span>')
        pos = se
    out.append(esc(en[pos:]))
    return ''.join(out)


def note_html(nid: str, n: Note) -> str:
    tags = (('<span class="tag k">重点</span>' if n.key else '')
            + ('<span class="tag">熟词僻义</span>' if n.rare else '')
            + f'<span class="tag">{LEVEL_NAMES[n.level]}</span>')
    pos = f'<span class="pos">{esc(n.pos)}</span>' if n.pos else ''
    cls = 'note key' if n.key else 'note'
    h = (f'<div class="{cls}" data-n="{nid}" data-lv="{n.level}"><div class="hw" lang="en">{esc(n.lemma)}{tags}</div>'
         f'<div class="gl">{pos}{esc(n.gloss)}</div>')
    if n.key:
        h += (f'<div class="us">{esc(n.usage)}</div><details><summary>例句</summary>'
              f'<div class="ex-en" lang="en">{esc(n.example_en)}</div><div lang="zh-CN">{esc(n.example_zh)}</div>'
              f'</details>')
    return h + '</div>'


def review_html(keys: list[tuple[str, Note]], vocab: dict[str, tuple[str, Note]]) -> str:
    if not vocab:
        return ''
    h = '<section class="review" id="review">'
    if keys:
        cards = ''.join(
            f'<div class="card"><a class="back" href="#{pid}">↩ 回到原文</a><div class="hw" lang="en">{esc(n.lemma)}</div>'
            f'<div class="gl">{esc(n.gloss)}</div><div class="us">{esc(n.usage)}</div>'
            f'<div class="ex-en" lang="en">{esc(n.example_en)}</div><div class="ex-zh">{esc(n.example_zh)}</div></div>'
            for pid, n in keys)
        h += f'<h2><span>■</span>本章重点表达</h2><div class="cards">{cards}</div>'
    rows = ''.join(
        f'<tr data-lv="{n.level}"><td lang="en">{esc(n.lemma)}</td>'
        f'<td class="gl">{"<i>" + esc(n.pos) + "</i> " if n.pos else ""}{esc(n.gloss)}</td>'
        f'<td><span class="tag">{LEVEL_NAMES[n.level]}</span></td>'
        f'<td><a class="back" href="#{pid}" aria-label="回到原文">↩</a></td></tr>'
        for pid, n in vocab.values())
    h += f'<h2><span>■</span>本章词汇 <small id="vcount"></small></h2><table class="vocab">{rows}</table></section>'
    return h


def _head(title: str, slug: str) -> str:
    return ('<!DOCTYPE html>\n'
            f'<html lang="zh-CN" data-theme="paper" data-zh="on" data-book="{esc(slug)}">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{esc(title)}</title>\n<link rel="stylesheet" href="assets/reader.css">\n</head>\n')


def chapter_html(book: Book, i: int, slug: str) -> str:
    ch = book.chapters[i]
    rows: list[str] = []
    notes_data: dict[str, dict] = {}
    names_data: dict[str, list[str]] = {}
    seen_aside: set[str] = set()
    vocab: dict[str, tuple[str, Note]] = {}
    keys: list[tuple[str, Note]] = []
    for p in ch.paras:
        if p.kind == 'image':
            rows.append(f'<div class="row img" id="{p.id}"><figure><img src="{esc(p.src)}" alt="" loading="lazy">'
                        f'</figure></div>')
            continue
        aside = []
        for j, n in enumerate(p.notes):
            nid = f'{p.id}-n{j}'
            notes_data[nid] = {'hw': n.lemma, 'lv': n.level, 'pos': n.pos, 'gl': n.gloss, 'key': n.key,
                               'rare': n.rare, 'us': n.usage, 'ex': [n.example_en, n.example_zh] if n.key else None}
            k = n.lemma.lower()
            if k not in seen_aside:
                seen_aside.add(k)
                aside.append(note_html(nid, n))
            vocab.setdefault(k, (p.id, n))
            if n.key and all(x[1].lemma.lower() != k for x in keys):
                keys.append((p.id, n))
        for r in p.names:
            g = book.glossary.get(r.ref)
            if g:
                names_data[r.ref] = [g.zh, g.note]
        zh = (f'<p class="zh" lang="zh-CN">{esc(p.zh)}</p>' if p.zh
              else '<p class="zh pending" lang="zh-CN">（待翻译）</p>')
        rows.append(f'<div class="row" id="{p.id}"><div class="pair"><p class="en" lang="en">{render_en(p)}</p>{zh}</div>'
                    f'<aside class="notes">{"".join(aside)}</aside></div>')

    opts = ''.join(f'<option value="{v}"{" selected" if v == DEFAULT_LEVEL else ""}>{t}</option>'
                   for v, t in LEVEL_OPTIONS)
    toc_links = []
    for c in book.chapters:
        cur = ' class="cur"' if c.id == ch.id else ''
        toc_links.append(f'<a href="{c.id}.html"{cur}>{esc(c.title_zh or c.title)}</a>')
    prev_link = (f'<a href="{book.chapters[i - 1].id}.html">← {esc(book.chapters[i - 1].title_zh or book.chapters[i - 1].title)}</a>'
                 if i > 0 else '<a href="index.html">← 目录</a>')
    next_link = (f'<a href="{book.chapters[i + 1].id}.html">{esc(book.chapters[i + 1].title_zh or book.chapters[i + 1].title)} →</a>'
                 if i + 1 < len(book.chapters) else '<a href="index.html">目录 →</a>')
    data = json.dumps({'book': slug, 'chapter': ch.id, 'notes': notes_data, 'names': names_data},
                      ensure_ascii=False).replace('</', '<\\/')
    ch_title = ch.title_zh or ch.title
    return (_head(f'{ch_title} · {book.title}', slug)
            + '<body>\n'
            f'<nav class="toc" id="toc" aria-label="目录"><h3>目 录</h3><a href="index.html">书名页</a>{"".join(toc_links)}</nav>\n'
            '<header class="bar">\n'
            '  <button class="iconbtn" id="tocBtn" title="目录" aria-label="打开目录">☰</button>\n'
            f'  <div class="title" lang="en">{esc(book.title)}<small lang="zh-CN">{esc(ch_title)}</small></div>\n'
            '  <div class="sp"></div>\n'
            f'  <label class="ctl">难度 <select id="level">{opts}</select></label>\n'
            '  <div class="ctl">中文 <span class="seg" data-group="zh"><button data-v="on">显示</button>'
            '<button data-v="blur">模糊</button><button data-v="off">隐藏</button></span></div>\n'
            '  <div class="ctl">底色 <span class="seg" data-group="theme"><button data-v="paper">纸</button>'
            '<button data-v="white">白</button><button data-v="night">夜</button></span></div>\n'
            '  <div class="ctl"><span class="seg"><button id="fsDown" aria-label="缩小字号">A−</button>'
            '<button id="fsUp" aria-label="放大字号">A+</button></span></div>\n'
            '</header>\n<main>\n'
            f'<div class="chap-head"><div class="no">{i + 1:02d}</div><h1 lang="en">{esc(ch.title)}</h1>'
            f'<div class="zh-title">{esc(ch.title_zh)}</div></div>\n'
            + '\n'.join(rows) + '\n'
            + review_html(keys, vocab) + '\n'
            f'<nav class="chapnav">{prev_link}{next_link}</nav>\n</main>\n'
            '<div class="pop" id="pop" role="dialog"></div>\n'
            f'<script>window.RB_CH={data};</script>\n'
            '<script src="assets/dict.js"></script>\n<script src="assets/reader.js"></script>\n</body>\n</html>\n')


def index_html(book: Book, slug: str) -> str:
    items = ''.join(f'<li><a href="{c.id}.html"><span class="en-t" lang="en">{esc(c.title)}</span>'
                    f'<span class="zh-t">{esc(c.title_zh)}</span></a></li>' for c in book.chapters)
    return (_head(book.title, slug)
            + '<body>\n<main class="index">\n'
            f'<h1 lang="en">{esc(book.title)}</h1><div class="author" lang="en">{esc(book.author)}</div>\n'
            '<a id="resume" href="#" hidden>▶ 继续阅读</a>\n'
            f'<ol>{items}</ol>\n</main>\n<script src="assets/reader.js"></script>\n</body>\n</html>\n')


def render_book(book: Book, out_dir, slug: str) -> Path:
    out = Path(out_dir)
    (out / 'assets').mkdir(parents=True, exist_ok=True)
    for name in ('reader.css', 'reader.js'):
        text = resources.files('readbuddy').joinpath('assets', name).read_text(encoding='utf-8')
        (out / 'assets' / name).write_text(text, encoding='utf-8')
    dict_json = json.dumps(book.dictionary, ensure_ascii=False, separators=(',', ':'))
    (out / 'assets' / 'dict.js').write_text(f'window.RB_DICT={dict_json};\n', encoding='utf-8')
    for i, ch in enumerate(book.chapters):
        (out / f'{ch.id}.html').write_text(chapter_html(book, i, slug), encoding='utf-8')
    (out / 'index.html').write_text(index_html(book, slug), encoding='utf-8')
    return out
```

- [ ] **Step 4: 写 reader.css**（视觉规范来自 spec §6.2 与已认可的 `mockup/sample.html`，去掉中文竖线）

`src/readbuddy/assets/reader.css`:
```css
/* 书搭子阅读页样式。配色、字号、间距见设计文档 §6.2。只用系统字体。 */
:root {
  --font-en: Charter, "Bitstream Charter", "Iowan Old Style", "Sitka Text", Cambria, Georgia, "Noto Serif", serif;
  --font-zh: "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", sans-serif;
  --fs: 19px;
}
[data-theme="paper"] { --bg:#F7F3EA; --panel:#EFE9DC; --ink:#23201B; --zh:#47423A; --muted:#857D70; --rule:#E2DACB; --accent:#A23B2A; --tint:rgba(162,59,42,.10); }
[data-theme="white"] { --bg:#FFFFFF; --panel:#F4F4F2; --ink:#1E1E1E; --zh:#444444; --muted:#7E7E7E; --rule:#E6E6E6; --accent:#A23B2A; --tint:rgba(162,59,42,.08); }
[data-theme="night"] { --bg:#1A1917; --panel:#24231F; --ink:#E4DFD4; --zh:#BCB5A7; --muted:#8C8578; --rule:#34322D; --accent:#E2836B; --tint:rgba(226,131,107,.16); }

* { box-sizing: border-box; }
html { background: var(--bg); color: var(--ink); font-size: var(--fs); }
body { margin: 0; font-family: var(--font-zh); -webkit-font-smoothing: antialiased; }
button, select { font: inherit; color: inherit; }
a { color: inherit; }

/* ---------- 顶栏 ---------- */
.bar { position: sticky; top: 0; z-index: 20; display: flex; align-items: center; gap: 1rem;
  padding: .55rem 1.2rem; background: color-mix(in srgb, var(--bg) 92%, transparent);
  backdrop-filter: blur(6px); border-bottom: 1px solid var(--rule); font-size: 13px; }
.bar .title { font-family: var(--font-en); font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bar .title small { font-family: var(--font-zh); color: var(--muted); font-weight: 400; margin-left: .5em; }
.bar .sp { flex: 1; }
.ctl { display: flex; align-items: center; gap: .4rem; color: var(--muted); white-space: nowrap; }
.seg { display: inline-flex; border: 1px solid var(--rule); border-radius: 6px; overflow: hidden; }
.seg button { border: 0; background: none; padding: .25rem .6rem; cursor: pointer; color: var(--muted); }
.seg button + button { border-left: 1px solid var(--rule); }
.seg button[aria-pressed="true"] { background: var(--panel); color: var(--ink); }
select { background: var(--bg); border: 1px solid var(--rule); border-radius: 6px; padding: .2rem .4rem; }
.iconbtn { border: 1px solid var(--rule); background: none; border-radius: 6px; padding: .2rem .55rem; cursor: pointer; }

/* ---------- 目录抽屉 ---------- */
.toc { position: fixed; top: 0; left: 0; bottom: 0; width: 260px; z-index: 30; overflow-y: auto; background: var(--panel);
  border-right: 1px solid var(--rule); padding: 1.2rem 1rem; transform: translateX(-100%); transition: transform .2s; font-size: 14px; }
.toc.open { transform: none; box-shadow: 0 0 40px rgba(0,0,0,.15); }
.toc h3 { margin: 0 0 1rem; font-size: 12px; letter-spacing: .15em; color: var(--muted); }
.toc a { display: block; padding: .45rem .5rem; color: var(--muted); text-decoration: none; border-radius: 4px; }
.toc a.cur { color: var(--ink); background: var(--bg); }

/* ---------- 正文 + 边注 ---------- */
main { max-width: calc(33em + 3em + 15em); margin: 0 auto; padding: 3.5rem 1.5rem 6rem; }
.chap-head { margin-bottom: 3rem; }
.chap-head .no { font-family: var(--font-en); color: var(--accent); letter-spacing: .2em; font-size: .7rem; }
.chap-head h1 { font-family: var(--font-en); font-weight: 400; font-size: 2.1rem; margin: .3rem 0 .2rem; }
.chap-head .zh-title { color: var(--zh); font-size: 1rem; }

.row { display: grid; grid-template-columns: minmax(0, 33em) 15em; column-gap: 3em; margin-bottom: 2.1rem; scroll-margin-top: 4.5rem; }
.row.img { display: block; max-width: 33em; }
.row.img figure { margin: 0; }
.row.img img { display: block; max-width: 100%; height: auto; margin: 0 auto; }
.en { font-family: var(--font-en); font-size: 1.12rem; line-height: 1.62; margin: 0; hyphens: auto; }
.zh { margin: .35rem 0 0; color: var(--zh); font-family: var(--font-zh); font-size: .9rem; line-height: 1.85; transition: filter .2s; }
.zh.pending { color: var(--muted); font-style: italic; }

/* 中文三种模式 */
[data-zh="blur"] .zh:not(.shown) { filter: blur(5px); cursor: pointer; user-select: none; }
[data-zh="blur"] .zh:not(.shown):hover { filter: blur(3px); }
[data-zh="off"] .zh { display: none; }

/* 正文标记：普通难词 / 重点表达 / 专名 / 普通词 */
.v { cursor: pointer; text-decoration: underline; text-decoration-thickness: 1px;
  text-decoration-color: color-mix(in srgb, var(--accent) 55%, transparent); text-underline-offset: .22em; border-radius: 2px; }
.v.key { color: var(--accent); font-weight: 600; text-decoration-thickness: 2px; text-decoration-color: var(--accent); }
.v.off { text-decoration: none; color: inherit; font-weight: inherit; }
.pn { cursor: pointer; text-decoration: underline dotted; text-decoration-color: var(--muted); text-underline-offset: .22em; }
.w { cursor: pointer; border-radius: 2px; }
.w:hover, .pn:hover, .v:hover, .v.hot { background: var(--tint); }

/* 边注 */
.notes { font-size: .78rem; line-height: 1.5; padding-top: .3rem; }
.note { padding: .1rem 0 .1rem .7rem; margin-bottom: .9rem; border-left: 2px solid transparent; transition: border-color .15s, background .15s; }
.note.hot { border-left-color: var(--accent); background: var(--tint); }
.note.off { display: none; }
.note .hw { font-family: var(--font-en); font-size: .98rem; font-weight: 600; }
.note.key .hw { color: var(--accent); }
.tag { display: inline-block; font-size: 10px; padding: 0 .4em; margin-left: .35em; border-radius: 3px; vertical-align: 2px;
  border: 1px solid var(--rule); color: var(--muted); font-family: var(--font-zh); font-weight: 400; }
.tag.k { border-color: var(--accent); color: var(--accent); }
.note .gl { color: var(--zh); }
.note .pos, .vocab i { color: var(--muted); font-style: italic; font-family: var(--font-en); margin-right: .3em; }
.note .us { color: var(--muted); margin-top: .2rem; }
.note details { margin-top: .2rem; color: var(--muted); }
.note summary { cursor: pointer; font-size: 11px; list-style: none; }
.note summary::-webkit-details-marker { display: none; }
.note summary::before { content: "▸ "; }
.note details[open] summary::before { content: "▾ "; }
.ex-en { font-family: var(--font-en); font-style: italic; color: var(--zh); margin-top: .25rem; }

/* 章末复习 */
.review { margin-top: 4rem; padding-top: 2rem; border-top: 1px solid var(--rule); }
.review h2 { font-size: 13px; letter-spacing: .2em; color: var(--muted); font-weight: 600; margin: 0 0 1.2rem; }
.review h2 span { color: var(--accent); margin-right: .5em; }
.review h2 small { letter-spacing: 0; font-weight: 400; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(17em, 1fr)); gap: 1rem; margin-bottom: 3rem; }
.card { background: var(--panel); border-radius: 8px; padding: 1rem 1.1rem; font-size: .85rem; line-height: 1.6; }
.card .hw { font-family: var(--font-en); font-size: 1.12rem; color: var(--accent); font-weight: 600; }
.card .gl { margin: .2rem 0; }
.card .us { color: var(--muted); }
.card .ex-en { margin-top: .5rem; }
.card .ex-zh { color: var(--zh); }
.back { font-size: 12px; color: var(--muted); text-decoration: none; float: right; }
.back:hover { color: var(--accent); }
table.vocab { width: 100%; border-collapse: collapse; font-size: .82rem; }
.vocab td { padding: .5rem .4rem; border-bottom: 1px solid var(--rule); vertical-align: top; }
.vocab td:first-child { font-family: var(--font-en); font-weight: 600; white-space: nowrap; font-size: .95rem; }
.vocab tr.off { display: none; }
.vocab .gl { color: var(--zh); }

.chapnav { display: flex; justify-content: space-between; gap: 1rem; margin-top: 3rem; padding-top: 1.2rem;
  border-top: 1px solid var(--rule); font-size: .85rem; }
.chapnav a { text-decoration: none; color: var(--muted); }
.chapnav a:hover { color: var(--accent); }

/* 弹出卡片 */
.pop { position: absolute; z-index: 40; max-width: 19rem; background: var(--bg); border: 1px solid var(--rule);
  border-radius: 8px; box-shadow: 0 8px 28px rgba(0,0,0,.14); padding: .7rem .9rem; font-size: .82rem; line-height: 1.55; display: none; }
.pop.show { display: block; }
.pop .hw { font-family: var(--font-en); font-size: 1.05rem; font-weight: 600; }
.pop .ph { color: var(--muted); font-family: var(--font-en); font-weight: 400; margin-left: .4em; }
.pop .src { margin-top: .35rem; font-size: 11px; color: var(--muted); }

.flash { animation: flash 1.6s ease-out; }
@keyframes flash { 0% { background: var(--tint); } 100% { background: transparent; } }

/* 书名页 */
.index { max-width: 40em; padding-top: 4rem; }
.index h1 { font-family: var(--font-en); font-weight: 400; font-size: 2.2rem; margin: 0; }
.index .author { color: var(--muted); margin: .4rem 0 2rem; font-family: var(--font-en); }
.index ol { list-style: none; padding: 0; margin: 0; }
.index li a { display: flex; gap: 1em; align-items: baseline; padding: .6rem 0; border-bottom: 1px solid var(--rule); text-decoration: none; }
.index li a:hover .en-t { color: var(--accent); }
.index .en-t { font-family: var(--font-en); }
.index .zh-t { color: var(--muted); font-size: .9rem; }
#resume { display: inline-block; margin-bottom: 1.5rem; color: var(--accent); text-decoration: none; }

/* 窄屏：边注收起，靠点词弹窗 */
@media (max-width: 900px) {
  .row { grid-template-columns: minmax(0, 1fr); }
  .notes { display: none; }
  .bar { flex-wrap: wrap; gap: .5rem .8rem; }
  .bar .sp { display: none; }
  main { padding-top: 2rem; }
}
```

- [ ] **Step 5: 写 reader.js**

`src/readbuddy/assets/reader.js`:
```js
// 书搭子阅读页交互：难度筛选、中文显示模式、底色、字号、目录、正文与边注联动、点词弹窗、阅读进度。
// 数据：window.RB_CH（本章词条与专名，书名页没有）、window.RB_DICT（本书小词典）。
(() => {
  'use strict';
  const D = window.RB_CH || null;
  const DICT = window.RB_DICT || {};
  const LV = {2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'};
  const root = document.documentElement;
  const book = root.dataset.book || 'book';
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const get = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } };
  const set = (k, v) => { try { localStorage.setItem(k, v); } catch { /* 隐私模式等无法存储时忽略 */ } };

  // ---- 外观设置（全局，所有书共用）----
  function setSeg(group, v) {
    $$(`.seg[data-group="${group}"] button`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
    if (group === 'zh') { root.dataset.zh = v; $$('.zh.shown').forEach(e => e.classList.remove('shown')); }
    else root.dataset.theme = v;
    set(`rb.${group}`, v);
  }
  $$('.seg[data-group] button').forEach(b => b.addEventListener('click', () => setSeg(b.parentElement.dataset.group, b.dataset.v)));
  setSeg('zh', get('rb.zh', 'on'));
  setSeg('theme', get('rb.theme', 'paper'));

  let fs = +get('rb.fs', 19) || 19;
  const setFs = v => { fs = Math.min(26, Math.max(15, v)); root.style.setProperty('--fs', fs + 'px'); set('rb.fs', fs); };
  setFs(fs);
  $('#fsDown')?.addEventListener('click', () => setFs(fs - 1));
  $('#fsUp')?.addEventListener('click', () => setFs(fs + 1));

  // ---- 难度 ----
  const level = $('#level');
  function applyLevel(t) {
    $$('.v[data-lv], .note[data-lv], .vocab tr[data-lv]').forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
    const c = $('#vcount');
    if (c) c.textContent = `（${$$('.vocab tr[data-lv]:not(.off)').length} 条）`;
  }
  if (level) {
    level.value = get('rb.level', level.value);
    level.addEventListener('change', () => { set('rb.level', level.value); applyLevel(+level.value); });
    applyLevel(+level.value);
  }

  // ---- 目录抽屉 ----
  const toc = $('#toc');
  $('#tocBtn')?.addEventListener('click', e => { e.stopPropagation(); toc?.classList.toggle('open'); });

  // ---- 正文 ↔ 边注联动 ----
  const hot = (id, on) => $$(`[data-n="${id}"]`).forEach(e => e.classList.toggle('hot', on));
  document.addEventListener('mouseover', e => { const t = e.target.closest('.v, .note'); if (t) hot(t.dataset.n, true); });
  document.addEventListener('mouseout', e => { const t = e.target.closest('.v, .note'); if (t) hot(t.dataset.n, false); });

  // ---- 点词弹窗 ----
  const pop = $('#pop');
  function showPop(anchor, html) {
    pop.innerHTML = html;
    pop.classList.add('show');
    const r = anchor.getBoundingClientRect();
    const pw = pop.offsetWidth;
    pop.style.left = Math.max(8, Math.min(scrollX + r.left, scrollX + innerWidth - pw - 8)) + 'px';
    pop.style.top = (scrollY + r.bottom + 6) + 'px';
  }
  const hidePop = () => pop?.classList.remove('show');
  function noteHtml(n, off) {
    const tags = `<span class="tag">${LV[n.lv] || ''}</span>` + (n.key ? '<span class="tag k">重点</span>' : '')
      + (n.rare ? '<span class="tag">熟词僻义</span>' : '');
    return `<div class="hw" lang="en">${esc(n.hw)}${tags}</div><div>${n.pos ? `<i>${esc(n.pos)}</i> ` : ''}${esc(n.gl)}</div>`
      + (n.key && n.us ? `<div class="src">${esc(n.us)}</div>` : '')
      + `<div class="src">${off ? '低于当前难度 · 仍可查看' : '语境释义'}</div>`;
  }
  function wordHtml(w) {
    const raw = w.textContent;
    const low = raw.toLowerCase();
    const bare = low.replace(/['’]s$/, '');
    const key = w.dataset.l || (DICT[low] ? low : bare);
    const d = DICT[key];
    return d
      ? `<div class="hw" lang="en">${esc(key)}<span class="ph">${esc(d[0])}</span></div><div>${esc(d[1])}</div><div class="src">词典 · ECDICT</div>`
      : `<div class="hw" lang="en">${esc(raw)}</div><div class="src">词典里没有这个词</div>`;
  }
  document.addEventListener('click', e => {
    const t = e.target;
    if (toc && !t.closest('#toc') && !t.closest('#tocBtn')) toc.classList.remove('open');
    const zh = t.closest('.zh');
    if (zh && root.dataset.zh === 'blur') { zh.classList.toggle('shown'); return; }
    const back = t.closest('.back');
    if (back) {
      e.preventDefault();
      const row = document.getElementById(back.getAttribute('href').slice(1));
      if (row) {
        row.scrollIntoView({behavior: 'smooth', block: 'center'});
        row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash');
      }
      return;
    }
    if (!D || !pop) return;
    const v = t.closest('.v'), p = t.closest('.pn'), w = t.closest('.w');
    if (v) { const n = D.notes[v.dataset.n]; if (n) showPop(v, noteHtml(n, v.classList.contains('off'))); return; }
    if (p) {
      const n = D.names[p.dataset.p];
      if (n) showPop(p, `<div class="hw" lang="en">${esc(p.textContent)}</div><div><b>${esc(n[0])}</b>${n[1] ? '　' + esc(n[1]) : ''}</div><div class="src">专有名词 · 全书统一译名</div>`);
      return;
    }
    if (w) { showPop(w, wordHtml(w)); return; }
    if (!t.closest('.pop')) hidePop();
  });
  addEventListener('scroll', hidePop, {passive: true});
  addEventListener('keydown', e => { if (e.key === 'Escape') { hidePop(); toc?.classList.remove('open'); } });

  // ---- 阅读进度（按书记）----
  const posKey = `rb.${book}.pos`;
  const rows = $$('.row[id]');
  if (D && rows.length) {
    let timer = 0;
    addEventListener('scroll', () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const r = rows.find(x => x.getBoundingClientRect().bottom > 80);
        if (r) set(posKey, JSON.stringify({ch: D.chapter, p: r.id}));
      }, 300);
    }, {passive: true});
    if (!location.hash) {
      try {
        const pos = JSON.parse(get(posKey, 'null'));
        if (pos && pos.ch === D.chapter) document.getElementById(pos.p)?.scrollIntoView({block: 'start'});
      } catch { /* 进度数据坏了就从头读 */ }
    }
  }
  const resume = $('#resume');
  if (resume) {
    try {
      const pos = JSON.parse(get(posKey, 'null'));
      if (pos) { resume.href = `${pos.ch}.html#${pos.p}`; resume.hidden = false; }
    } catch { /* 没有进度 */ }
  }
})();
```

- [ ] **Step 6: 运行，确认通过**

Run: `./dev pytest tests/test_render.py -q`
Expected: `3 passed`

- [ ] **Step 7: 截图人工检查**

Run:
```bash
./dev python -c "
import sys; sys.path.insert(0, 'tests')
from test_render import sample_book
from readbuddy.render import render_book
render_book(sample_book(), 'out/render-check', 'check')"
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,1200 --screenshot=out/render-check/wide.png out/render-check/c1.html
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=420,1400 --screenshot=out/render-check/narrow.png out/render-check/c1.html
```
Expected: 两张截图都生成了。用 Read 工具打开 `out/render-check/wide.png` 和 `narrow.png` 查看：宽屏下边注在右边、和段落对齐，「putting down roots」是砖红色加粗，中文左边没有竖线；窄屏下边注不显示。和 `mockup/sample.html` 的观感应该一致。

- [ ] **Step 8: 提交**

```bash
git add src/readbuddy/render.py src/readbuddy/assets tests/test_render.py
git commit -m "feat: 生成静态网页（边注、点词弹窗、章末复习、进度）

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: 费用预估与命令行

**Files:**
- Create: `src/readbuddy/cost.py`, `src/readbuddy/cli.py`, `src/readbuddy/__main__.py`, `README.md`
- Test: `tests/test_cost.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: 前面所有任务的公开函数（名字见各任务的 Interfaces）。
- Produces: `estimate(book, settings) -> dict`（键 `chapters, paragraphs, chars, batches, input_tokens, output_tokens, model, cost_usd`，未知价格的模型 `cost_usd=None`）；`cli.main(argv=None) -> int`；子命令 `fetch-dict`、`translate EPUB [-o OUT] [--chapters 1-3] [--yes] [--dry-run]`、`render BOOK_JSON [-o OUT]`、`ping`。数据目录取环境变量 `READBUDDY_DATA`（默认 `./data`），词库在 `{data}/ecdict.db`，大模型缓存在 `{data}/llm-cache/`。

- [ ] **Step 1: 写失败的测试**

`tests/test_cost.py`:
```python
from readbuddy.cost import estimate
from readbuddy.llm import LLMSettings
from readbuddy.model import Book, Chapter, Para


def test_estimate():
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='a' * 4000),
                                                                       Para(id='c1-p2', kind='image', src='x')])])
    e = estimate(book, LLMSettings(model_heavy='claude-sonnet-5-5'))
    assert e['chars'] == 4000 and e['paragraphs'] == 1 and e['batches'] == 1
    assert e['output_tokens'] == 2500 and e['cost_usd'] > 0
    assert estimate(book, LLMSettings(provider='openai', model_heavy='deepseek-x'))['cost_usd'] is None
```

`tests/test_cli.py`:
```python
import json
import re

import pytest
from helpers import IDS, FakeLLM, make_epub

import readbuddy.cli as cli
from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
from readbuddy.model import Book
from readbuddy.translate import BatchOut, NoteOut, ParaOut

ZH = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'
BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged, that Mr. Bennet went to London '
        'with a good fortune.</p><p>She was putting down roots.</p>'
        '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>')


def responder(tier, content, schema, use_cache):
    if schema is NamesOut:
        return NamesOut(items=[NameOut(term=t, is_name=True, zh='某名', note='')
                               for t in re.findall(r'^(.+?) ｜ \d+ ｜', content, re.M)])
    if schema is TitlesOut:
        return TitlesOut(items=[TitleOut(id=i, zh='第一章') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
    return BatchOut(paras=[ParaOut(id=i, zh=ZH, notes=[NoteOut(text='universally', lemma='universally', kind='word',
                                                               gloss='普遍地')])
                           for i in IDS.findall(content)])


@pytest.fixture
def env(tmp_path, monkeypatch, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    monkeypatch.setenv('READBUDDY_DATA', str(data))
    epub = make_epub(tmp_path / 'My Book.epub', {'text.xhtml': BODY},
                     [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    return tmp_path, epub


def test_translate_end_to_end(env, monkeypatch):
    tmp_path, epub = env
    llm = FakeLLM(responder)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes']) == 0
    book = Book.load(out / 'book.json')
    assert [c.title_zh for c in book.chapters] == ['第一章', '第一章']
    p1 = book.chapters[0].paras[0]
    assert p1.status == 'ok' and p1.zh == ZH and p1.sents
    assert [n.lemma for n in p1.notes] == ['universally']
    c1 = (out / 'c1.html').read_text('utf-8')
    assert 'data-book="my-book"' in c1 and 'data-n="c1-p1-n0"' in c1
    assert (out / 'assets/dict.js').exists() and (out / 'index.html').exists()
    report = json.loads((out / 'report.json').read_text('utf-8'))
    assert report['pending'] == [] and 'usage' in report


def test_chapters_option_and_dry_run(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))
    assert cli.main(['translate', str(epub), '--chapters', '2', '--dry-run']) == 0


def test_render_command(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    out = tmp_path / 'out'
    cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1'])
    (out / 'c1.html').unlink()
    assert cli.main(['render', str(out / 'book.json')]) == 0
    assert (out / 'c1.html').exists()


def test_missing_dictionary_is_friendly(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'empty'))
    epub = make_epub(tmp_path / 'b.epub', {'a.xhtml': '<p>Hi.</p>'}, [])
    assert cli.main(['translate', str(epub), '--yes']) == 1
    assert 'fetch-dict' in capsys.readouterr().err


def test_parse_chapters():
    assert cli.parse_chapters('1-3,5', 6) == [0, 1, 2, 4]
    assert cli.parse_chapters('9', 3) == []
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest tests/test_cost.py tests/test_cli.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'readbuddy.cost'`

- [ ] **Step 3: 实现 cost.py**

`src/readbuddy/cost.py`:
```python
"""开跑前的费用预估（粗估，只为让人心里有数；走中转时以中转计费为准）。"""
from __future__ import annotations

from .llm import LLMSettings, price_of
from .model import Book
from .translate import make_batches

SYSTEM_TOKENS = 1500     # 系统提示约 1500 token，命中提示缓存后按 0.1 倍计


def estimate(book: Book, settings: LLMSettings) -> dict:
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
    chars = sum(len(p.en) for p in paras)
    batches = sum(len(make_batches([p for p in ch.paras if p.kind == 'text'])) for ch in book.chapters)
    en_tokens = chars / 4
    inp = en_tokens * 1.8 + batches * 150         # 原文 + 上文 + 术语表 + 候选词
    sys_tok = batches * SYSTEM_TOKENS
    out = en_tokens * 2.5                         # 译文 + 词条 + 重点表达
    price = price_of(settings.model_heavy) if settings.provider == 'anthropic' else None
    cost = None if price is None else (inp * price[0] + sys_tok * price[0] * 0.1 + out * price[1]) / 1e6
    return {'chapters': len(book.chapters), 'paragraphs': len(paras), 'chars': chars, 'batches': batches,
            'input_tokens': int(inp + sys_tok), 'output_tokens': int(out), 'model': settings.model_heavy,
            'cost_usd': None if cost is None else round(cost, 2)}
```

- [ ] **Step 4: 实现 cli.py 和 __main__.py**

`src/readbuddy/cli.py`:
```python
"""命令行：python -m readbuddy <子命令>。"""
from __future__ import annotations

import argparse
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
from .render import render_book
from .translate import translate_book


def data_dir() -> Path:
    return Path(os.environ.get('READBUDDY_DATA', 'data'))


def slugify(name: str) -> str:
    return re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-').lower() or 'book'


def parse_chapters(spec: str, n: int) -> list[int]:
    """'1-3,5' → [0, 1, 2, 4]（从 1 开始计，超出范围的忽略）。"""
    keep: list[int] = []
    for part in spec.split(','):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition('-')
        lo, hi = int(a), int(b or a)
        keep += [i - 1 for i in range(lo, hi + 1) if 1 <= i <= n and i - 1 not in keep]
    return keep


def print_estimate(e: dict) -> None:
    cost = f'约 ${e["cost_usd"]}' if e['cost_usd'] is not None else '（这个模型没有价目，无法估算费用）'
    print(f'预估：{e["chapters"]} 章 / {e["paragraphs"]} 段 / {e["chars"]:,} 字符 / {e["batches"]} 批；'
          f'输入约 {e["input_tokens"]:,}、输出约 {e["output_tokens"]:,} tokens；模型 {e["model"]}，{cost}',
          file=sys.stderr)


def cmd_translate(a, data: Path) -> int:
    dic = Dictionary(data / 'ecdict.db')
    book, images = extract(Epub.load(a.epub))
    if a.chapters:
        book.chapters = [book.chapters[i] for i in parse_chapters(a.chapters, len(book.chapters))]
    if not book.chapters:
        raise EpubError('没有找到要翻译的正文章节')
    print(f'《{book.title}》共 {len(book.chapters)} 章，正在分析英文…', file=sys.stderr)
    cands = analyze(book)
    settings = LLMSettings.from_env()
    print_estimate(estimate(book, settings))
    if a.dry_run:
        return 0
    if not a.yes and input('开始翻译？[y/N] ').strip().lower() not in ('y', 'yes'):
        print('已取消', file=sys.stderr)
        return 0
    t0 = time.time()
    llm = make_llm(settings, data / 'llm-cache')
    print('统一专名译名、翻译章节标题…', file=sys.stderr)
    book.glossary = build_glossary(book, cands, llm)
    translate_titles(book, llm)
    locate_names(book)
    print('翻译正文…', file=sys.stderr)
    report = translate_book(book, llm, dic, settings.max_workers)
    finalize(book, dic)

    slug = slugify(Path(a.epub).stem)
    out = Path(a.out) if a.out else Path('out') / slug
    (out / 'images').mkdir(parents=True, exist_ok=True)
    used = {p.src for ch in book.chapters for p in ch.paras if p.kind == 'image'}
    for src, blob in images.items():
        if src in used:
            (out / src).write_bytes(blob)
    book.save(out / 'book.json')
    render_book(book, out, slug)

    u = llm.usage
    summary = {'seconds': round(time.time() - t0), 'usage': u.to_dict(), 'pending': report.pending,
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


def cmd_render(a) -> int:
    path = Path(a.book_json)
    book = Book.load(path)
    out = Path(a.out) if a.out else path.parent
    render_book(book, out, slugify(out.name))
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_ping(data: Path) -> int:
    class Pong(BaseModel):
        ok: bool
    settings = LLMSettings.from_env()
    t0 = time.time()
    r = make_llm(settings, None).ask('light', '按要求回答。', '请回答 ok=true。', Pong, max_tokens=1000, use_cache=False)
    print(f'{"连接正常" if r and r.ok else "有回应但结果不对"}：{settings.model_light} @ '
          f'{settings.effective_base_url}，{time.time() - t0:.1f} 秒', file=sys.stderr)
    return 0 if r and r.ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='readbuddy', description='书搭子：英文 EPUB → 中英对照学习网页')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('fetch-dict', help='下载 ECDICT 并建词库（只需一次）')
    t = sub.add_parser('translate', help='翻译一本书并生成网页')
    t.add_argument('epub')
    t.add_argument('-o', '--out', help='输出目录（默认 out/<书名>）')
    t.add_argument('--chapters', help='只翻译部分章节，如 1-3 或 2,5')
    t.add_argument('--yes', action='store_true', help='不询问，直接开始')
    t.add_argument('--dry-run', action='store_true', help='只解析和估算费用，不调用大模型')
    r = sub.add_parser('render', help='用已有的 book.json 重新生成网页（不调用大模型）')
    r.add_argument('book_json')
    r.add_argument('-o', '--out')
    sub.add_parser('ping', help='测试大模型连接')
    a = ap.parse_args(argv)
    data = data_dir()
    try:
        if a.cmd == 'fetch-dict':
            fetch(data)
            return 0
        if a.cmd == 'render':
            return cmd_render(a)
        if a.cmd == 'ping':
            return cmd_ping(data)
        return cmd_translate(a, data)
    except (EpubError, LLMError, FileNotFoundError, RuntimeError) as e:
        print(f'错误：{e}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\n已中断。已完成的批次都在缓存里，重跑同一条命令会接着翻。', file=sys.stderr)
        return 130
```

`src/readbuddy/__main__.py`:
```python
import sys

from .cli import main

sys.exit(main())
```

- [ ] **Step 5: 运行，确认通过**

Run: `./dev pytest tests/test_cost.py tests/test_cli.py -q`
Expected: `6 passed`

- [ ] **Step 6: 跑全部测试**

Run: `./dev pytest -q`
Expected: 全部通过（约 58 个），没有失败。

- [ ] **Step 7: 写 README**

`README.md`:
````markdown
# 书搭子（readbuddy）

把英文 EPUB 翻译成中英对照的静态网页：一段英文配一段中文，难词和重点表达放在右侧边注，每章末尾汇总复习，任何单词都能点开查意思。生成的网页用浏览器直接打开即可（包括 `file://`）。

## 准备

所有命令都在 Docker 开发容器里跑（`./dev` 是包装脚本）：

```bash
docker compose -f compose.dev.yml build     # 第一次
./dev python -m readbuddy fetch-dict         # 下载 ECDICT 词库（约 63 MB，只需一次）
./dev python -m readbuddy ping               # 测试大模型连接
```

大模型凭据从环境变量读取，**不要写进仓库**：

- 默认用 Claude：宿主机已有的 `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`（或 `ANTHROPIC_API_KEY`）会自动传进容器；
- 也可以在仓库根目录建 `.env`（已在 .gitignore 里），可用的变量：
  - `READBUDDY_LLM_PROVIDER=anthropic|openai`（openai 表示 OpenAI 兼容接口，例如 newapi，此时 `BASE_URL` 要带 `/v1`）
  - `READBUDDY_LLM_BASE_URL`、`READBUDDY_LLM_API_KEY`、`READBUDDY_LLM_AUTH_TOKEN`
  - `READBUDDY_LLM_MODEL_LIGHT`（默认 claude-haiku-5-5）、`READBUDDY_LLM_MODEL_HEAVY`（默认 claude-sonnet-5-5）
  - `READBUDDY_LLM_EFFORT_LIGHT` / `_EFFORT_HEAVY`、`READBUDDY_LLM_MAX_WORKERS`（并行章节数，默认 4）

## 使用

```bash
./dev python -m readbuddy translate books/pride.epub --chapters 1-2   # 先试两章
./dev python -m readbuddy translate books/pride.epub                  # 整本书
./dev python -m readbuddy render out/pride/book.json                  # 只改了样式时重新生成网页，不花钱
```

- 开跑前会先估算费用，确认后才开始（加 `--yes` 跳过确认，加 `--dry-run` 只估算）。
- 每次 AI 调用都缓存在 `data/llm-cache/`，中断后重跑同一条命令会从断点继续；翻译失败的段落标为「待翻译」，下次运行自动补上。
- 结果在 `out/<书名>/`：打开 `index.html` 开始读；`report.json` 里有用量、待翻译和可疑段落。

## 开发

```bash
./dev pytest -q
```

设计文档：`docs/superpowers/specs/2026-12-20-readbuddy-design.md`。
````

- [ ] **Step 8: 提交**

```bash
git add src/readbuddy/cost.py src/readbuddy/cli.py src/readbuddy/__main__.py README.md tests/test_cost.py tests/test_cli.py
git commit -m "feat: 命令行（translate/render/fetch-dict/ping）与费用预估

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: 用《傲慢与偏见》真实跑两章

**Files:**
- 不改代码（发现问题就回到对应任务修，修完补测试再提交）
- 产物：`books/pride.epub`、`out/pride/`（都不进仓库）

**Interfaces:**
- Consumes: 完整的命令行（Task 11）。

- [ ] **Step 1: 下载样书**

Run: `mkdir -p /home/ops/projects/readbuddy/books && curl -fsSL -o /home/ops/projects/readbuddy/books/pride.epub https://www.gutenberg.org/ebooks/1342.epub3.images && ls -la /home/ops/projects/readbuddy/books/pride.epub`
Expected: 文件存在，大小在几百 KB 以上。

- [ ] **Step 2: 只解析、估算**

Run: `./dev python -m readbuddy translate books/pride.epub --dry-run`
Expected: 打印「《Pride and Prejudice》共 6x 章」（Gutenberg 版约 61 章）和预估费用。如果章数明显不对（比如 1 章或几百章），检查 `extract` 对这本书目录的处理，修好并加回归测试。

- [ ] **Step 3: 测试连接**

Run: `./dev python -m readbuddy ping`
Expected: `连接正常：claude-haiku-5-5 @ https://sub2api...`。如果报模型不存在（404），说明中转没有这个模型名：改 `.env` 的 `READBUDDY_LLM_MODEL_HEAVY` / `_LIGHT`，或者告诉用户。

- [ ] **Step 4: 真实翻译前两章**

Run: `./dev python -m readbuddy translate books/pride.epub --chapters 1-2 --yes -o out/pride`
Expected: 结束时打印用量和「网页：out/pride/index.html」，待翻译为 0 段。

- [ ] **Step 5: 检查产物质量**

Run: `./dev python -c "
from readbuddy.model import Book
b = Book.load('out/pride/book.json')
print(sorted(b.glossary.items())[:15])
for p in b.chapters[0].paras[:3]:
    print(p.en[:80]); print(p.zh[:60]); print([(n.lemma, n.level, n.key, n.gloss) for n in p.notes]); print()
"`
Expected（人工判断）：术语表里有 Mr. Bennet、Netherfield 等，译名合理；译文通顺；词条以四级以上的词为主，有短语和至少一条重点表达。问题明显时（例如大量漏掉词条、都是简单词）调整 `translate.SYSTEM` 提示词；注意改提示词会让缓存失效、需要重新花钱，改之前先和用户确认。

- [ ] **Step 6: 截图并发给用户看**

Run:
```bash
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,2400 --screenshot=out/pride/wide.png out/pride/c1.html
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=420,2400 --screenshot=out/pride/narrow.png out/pride/c1.html
cd out && tar czf pride-sample.tgz pride && cd ..
~/.local/bin/tg -d out/pride-sample.tgz "书搭子：《傲慢与偏见》前两章样张，解压后打开 index.html"
```
Expected: 截图用 Read 工具查看：边注对齐、标记层级、中文无竖线。压缩包已发到用户的 Telegram。

- [ ] **Step 7: 收尾**

若这一步修了代码：`./dev pytest -q` 全部通过后提交（提交信息说明修了什么）。没有改动就不用提交。

---

### Task 13: 界面审查与打磨

**Files:**
- Modify: `src/readbuddy/assets/reader.css`、`src/readbuddy/assets/reader.js`、`src/readbuddy/render.py`（按审查结果）
- Test: `tests/test_render.py`（结构有变化时同步更新）

**Interfaces:**
- Consumes: Task 12 生成的 `out/pride/`。

- [ ] **Step 1: 用 frontend-design skill 审视觉**

调用 Skill `frontend-design`，审查对象是 `src/readbuddy/assets/reader.css` 和 `out/pride/c1.html` 的截图。约束（必须告诉 skill）：只用系统字体；中英文之间不加竖线或分隔符；配色和两级标记按设计文档 §6.2；不引入框架和外部资源；必须能用 `file://` 打开。

- [ ] **Step 2: 用 web-design-guidelines skill 审可访问性和交互**

调用 Skill `web-design-guidelines`，审查 `render.py` 生成的 HTML 和 `reader.js`（键盘可达、焦点样式、对比度、`aria-*`、减少动态效果偏好等）。

- [ ] **Step 3: 按审查结果修改**

只改有明确理由的点；每改一类问题都重跑 `./dev python -m readbuddy render out/pride/book.json` 并截图对比。结构变化要同步更新 `tests/test_render.py`。

- [ ] **Step 4: 回归测试**

Run: `./dev pytest -q`
Expected: 全部通过。

- [ ] **Step 5: 发给用户确认并提交**

截图和重新打包的样张通过 `~/.local/bin/tg -d` 发给用户。然后：
```bash
git add src/readbuddy tests
git commit -m "style: 按 frontend-design / web-design-guidelines 审查打磨阅读页

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
