# 书搭子（readbuddy）v1.1 短语改进 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 候选短语由程序确定性地找出（PHRASE List + ECDICT 多词词条 + spaCy 动词小品词），AI 只做语境释义和补充；短语里的难词作为子条目保留；短语定级「词表优先、AI 兜底、全书统一」。

**Architecture:** 新模块 `phrases.py` 负责三件事：① 下载并解析 PHRASE List（.doc → `data/phrase-list.tsv`）；② 在 spaCy 分析时按原形序列匹配候选短语（写进 `Para.phrases`，不进 book.json），翻译时按「避开专名 → 长者优先 → 每段 6 个」筛选后列进提示词；③ 全书翻完后统一短语级别。`translate.py` 用 `place_notes` 取代第一版的「先到先得」：短语之间长者优先，落在短语里的单词挂到短语的 `parts` 下。`render.py`/`reader.js`/`reader.css` 显示子条目，短语的 `data-lv` 取短语和子词里较大的级别。

**Tech Stack:** 同第一版：Python 3.13、pydantic 2、spaCy 3.8 + `en_core_web_sm` 3.8.0、SQLite（ECDICT）、anthropic SDK 1.x、pytest；前端原生 HTML/CSS/JS。

**Spec:** `docs/superpowers/specs/2026-12-20-readbuddy-phrases-design.md`（本计划的依据）；第一版设计 `docs/superpowers/specs/2026-12-20-readbuddy-design.md`。

## Global Constraints

- 宿主机没有 pip，**所有 Python 命令都在开发容器里跑**：`./dev <命令>`（例：`./dev pytest -q`、`./dev python -m readbuddy ...`）。开发容器只挂载项目目录，`/tmp` 等宿主机路径在容器里看不到。
- `anthropic>=1.17,<2`：2.x 会发 `anthropic-version 2026-10-21`，sub2api 只认 `2023-06-01`。不要升级。
- 凭据只从环境变量读（`.env` 由 `./dev` 自动加载）；`.env`、`data/`、`out/`、`books/` 不进仓库。**PHRASE List 的 .doc 和 tsv 都只放在 `data/`，不进仓库。**
- 难度等级：0 基础 / 1 高考 / 2 四级 / 3 六级 / 4 考研 / 5 雅思/托福 / 6 GRE / 7 超纲；网页难度档位最低是四级(2)，默认「六级及以上」(3)。
- 稳定 id：章 `c{n}`，段 `c{n}-p{m}`，句 `c{n}-p{m}-s{k}`，词条 `c{n}-p{m}-n{i}`（子条目不单独编 id）。
- 网页：只用系统字体；中英文之间**不加竖线或分隔符**；配色沿用第一版；视口 ≤900px 隐藏边注；必须能用 `file://` 直接打开（不用 fetch）。
- 中文界面文案、注释用中文；代码标识符用英文。
- 已有机制必须保留：翻译缓存键是 `build_prompt(batch, [], glossary, dic)`（不含上文）；`ask(..., meta=meta)` 的 `meta['cached']` 用于「缓存里的整批回复不合格就直接拆」；词条按 `start` 排序、不和专名重叠、不跨句；`locate()` 容忍引号和空白差异，返回 `(起, 止)`。
- `book.json` 向后兼容：第一版生成的文件没有 `parts`，读取时默认空列表；候选短语 `Para.phrases` 不写进 book.json。
- 测试规模：单元测试用 `tests/helpers.py` 里的 ECDICT 小样本和 `FakeLLM`；真实翻译只跑《傲慢与偏见》第 2–3 章（`--chapters 2-3`），**不要跑整本书**。
- 每个任务结束都要提交，提交信息末尾加：`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## 文件结构

```
src/readbuddy/
├── phrases.py      # 新：PHRASE List 下载解析；PhraseIndex、find_phrases、select_phrases；unify_phrase_levels
├── ecdict.py       # 改：freq_level()（单词与 PHRASE List 共用的词频分档）；Dictionary.multiword()
├── model.py        # 改：PhraseCand、Para.phrases（不序列化）；Part、Note.parts、Note.max_level()
├── nlp.py          # 改：analyze(book, phrases=None) 顺带填 Para.phrases
├── translate.py    # 改：提示词（三部分词条 + 定级标准）、候选短语进提示词、place_notes 取代先到先得
├── render.py       # 改：data-lv 取 max_level、边注子条目、弹窗数据带 parts、词汇表子词各占一行
├── cli.py          # 改：fetch-dict 顺带下载 PHRASE List；translate 用 PhraseIndex、翻完统一定级
├── cost.py         # 改：预估加上候选短语的输入输出
└── assets/
    ├── reader.js   # 改：.part 按级别显隐、弹窗列可见子条目、LV 补 0/1
    └── reader.css  # 改：子条目缩进样式
tests/
├── helpers.py      # 改：make_phrase_doc()；ECDICT 小样本加 possession 和多词词条
├── test_phrases.py # 新
└── test_ecdict.py, test_model.py, test_translate.py, test_render.py, test_cli.py, test_cost.py   # 追加用例
```

## 规格里没说死、本计划的取舍

1. **PHRASE List 规范化**：括号整段去掉（`IN (THE SENSE) THAT` → `in that`，`SUCH A(N)` → `such a`，`DO(ING) SO` → `do so`）；斜杠按词展开（`A GOOD/GREAT DEAL` → 两条）；去重后同一短语取最靠前的名次（`USED TO` 两个义项合并为 892）。真实文件 480 行 → 478 条。
2. **ECDICT「全小写、不含数字」**：实现为词头原样必须全小写（所以 `I dare say` 不进候选，留给 AI 补充），且只由字母和撇号组成、2~5 个词（连字符、`sb.`、数字都排除）。「领域标签」只看第一行释义是否以 `[xx]` 开头。
3. **动词短语隔词**：词表词条的第一个词匹配到 spaCy 词性为 VERB 的词时，第一、二个词之间允许隔 0~2 个非标点词（`put it down`、`took formal possession of`）；其余位置必须连续。`prt` 依存同样限 2 个词以内、中间不能有标点。
4. **候选「更长」按字符跨度算**；一样长时 PHRASE List > ECDICT > prt，再按位置。同一原形每段只留一个。**超过 6 个时**先留 PHRASE List 的，再按 ECDICT、prt，同来源按位置。不额外加停用词过滤（ECDICT 里 `tell me`、`had not` 这类字面组合交给 AI 按提示词「字面意思就不收录」去掉；Task 7 会观察噪声）。
5. **PHRASE List 级别低于四级**（名次 ≤3000 → 基础）：词条照样保留，`data-lv=0` 使它在任何档位都不进边注、正文不划线，但仍可点开弹窗查看（reader.js 已有「低于当前难度 · 仍可查看」）。`make_note` 对 AI 级别的 2~7 夹取不变，词表级别在 `unify_phrase_levels` 里覆盖。
6. **PHRASE List 定级的查法**：先按 AI 给的原形查表（经 `split_words` 规范化）；查不到再看同一位置（起止完全相同）有没有来自 PHRASE List 的候选短语。全书统一的键也是 `split_words(lemma)`。
7. **子条目的范围**：只有 AI 返回的单词词条（候选难词、熟词僻义）会被挂成子条目；单词完全落在保留下来的短语里才挂，挂上去后 `key`/`rare` 标记不保留（`Part` 只有规格列的 6 个字段）。短语之间重叠时较短的整个丢掉，它范围内的单词若落在保留的短语里就并入，否则作为独立词条。
8. **词汇表**：短语行的 `data-lv` 用 `max_level()`（和边注一致），级别标签显示短语自己的级别；子词行用自己的级别，已作为独立词条出现过的词不重复。
9. **弹窗**：点短语任何位置都只会命中整个 `.v`（子词本来就不单独包 `.w`），弹窗列出 `lv ≥ 当前档位` 的子条目。
10. **没有 phrase-list.tsv 时**（老用户没重跑 fetch-dict）：translate 不报错，打印提示后只用 ECDICT + prt，定级全靠 AI + 全书统一。

---

### Task 1: PHRASE List 下载与解析、词频分档函数

**Files:**
- Create: `src/readbuddy/phrases.py`
- Create: `tests/test_phrases.py`
- Modify: `src/readbuddy/ecdict.py`（抽出 `freq_level`）
- Modify: `src/readbuddy/cli.py`（`fetch-dict` 顺带下载 PHRASE List）
- Modify: `tests/helpers.py`（`make_phrase_doc`）、`tests/test_ecdict.py`、`tests/test_cli.py`

**Interfaces:**
- Produces: `readbuddy.ecdict.freq_level(rank: int) -> int`（≤3000→0，≤6000→3，≤10000→4，≤15000→5，≤25000→6，其他/≤0→7；`Dictionary.level` 改为调用它）。
- Produces: `readbuddy.phrases`：常量 `PHRASE_LIST_URL`；`doc_text(data: bytes) -> str`、`parse_doc(data: bytes) -> list[tuple[int, str, int]]`（名次, 原样短语, 频次）、`normalize(raw: str) -> list[str]`、`build_list(data: bytes) -> list[tuple[int, str, int]]`、`save_list(rows, path) -> None`、`load_list(path) -> dict[str, int]`（短语 → 名次；文件不存在返回 `{}`）、`fetch_list(data_dir) -> Path`（下载到 `data/phrase-list.doc`、写 `data/phrase-list.tsv`）。
- Produces: 测试工具 `helpers.make_phrase_doc(rows: list[tuple[str, str, str]]) -> bytes`。

- [ ] **Step 1: 写失败的测试**

`tests/helpers.py` 文件末尾追加：
```python


def make_phrase_doc(rows: list[tuple[str, str, str]]) -> bytes:
    """仿 PHRASE List 的 Word 97 .doc：表格单元格之间是不可打印字节（\\x07 是 Word 的单元格结束符），
    抽文本后每个单元格各占一行；单个字符的单元格（X）会被丢掉，和真文件一样。"""
    head = (b'\xd0\xcf\x11\xe0\x00\x00Integrated        \rList \rRank\x07Phrase\x07Frequency\r(per 100 million)'
            b'\x07Spoken general\x07Example\x07')
    body = b''.join(b'\x07'.join([r.encode(), p.encode(), f.encode(), b'* * *', b'* ', b'X',
                                  b'An example sentence.']) + b'\x07' for r, p, f in rows)
    return head + body + b'\x00\x00'
```

新建 `tests/test_phrases.py`：
```python
import pytest
from helpers import make_phrase_doc

import readbuddy.phrases as phrases
from readbuddy.phrases import build_list, load_list, normalize, parse_doc, save_list

ROWS = [('107', 'HAVE TO', '83092'), ('165', 'THERE IS/ARE', '59833'), ('892', 'USED TO (PAST)', '14411'),
        ('1920', "A GOOD/GREAT DEAL ('MUCH')", '5126'), ('2752', 'USED TO (ACCUSTOMED)', '2831'),
        ('3733', 'DO(ING) SO', '1647'), ('3947', "I'M AFRAID", '1495'), ('5504', 'COME ABOUT', '787')]


def test_parse_doc():
    rows = parse_doc(make_phrase_doc(ROWS))
    assert len(rows) == 8
    assert rows[0] == (107, 'HAVE TO', 83092)
    assert rows[3] == (1920, "A GOOD/GREAT DEAL ('MUCH')", 5126)
    assert rows[-1] == (5504, 'COME ABOUT', 787)


def test_normalize():
    assert normalize('UP TO (MAXIMUM)') == ['up to']
    assert normalize('THERE IS/ARE') == ['there is', 'there are']
    assert normalize("A GOOD/GREAT DEAL ('MUCH')") == ['a good deal', 'a great deal']
    assert normalize('DO(ING) SO') == ['do so']
    assert normalize('SUCH A(N)') == ['such a']
    assert normalize("I'M AFRAID") == ["i'm afraid"]
    assert normalize('TO COME (FUTURE)') == ['to come']


def test_build_list_merges_and_keeps_best_rank():
    rows = build_list(make_phrase_doc(ROWS))
    d = {ph: r for r, ph, _ in rows}
    assert len(rows) == 9                      # 8 行：两处斜杠各多一条，USED TO 两个义项合并
    assert d['used to'] == 892 and d['there is'] == d['there are'] == 165 and d['a great deal'] == 1920
    assert [r for r, _, _ in rows] == sorted(r for r, _, _ in rows)


def test_save_and_load(tmp_path):
    rows = build_list(make_phrase_doc(ROWS))
    save_list(rows, tmp_path / 'p.tsv')
    assert (tmp_path / 'p.tsv').read_text('utf-8').splitlines()[0] == '107\thave to\t83092'
    assert load_list(tmp_path / 'p.tsv') == {ph: r for r, ph, _ in rows}
    assert load_list(tmp_path / 'none.tsv') == {}


def test_fetch_list_downloads_once(tmp_path, monkeypatch):
    calls = []

    def fake(url, path):
        calls.append(url)
        with open(path, 'wb') as f:
            f.write(make_phrase_doc(ROWS))
    monkeypatch.setattr(phrases.urllib.request, 'urlretrieve', fake)
    tsv = phrases.fetch_list(tmp_path / 'd')
    assert tsv == tmp_path / 'd' / 'phrase-list.tsv' and load_list(tsv)['come about'] == 5504
    phrases.fetch_list(tmp_path / 'd')
    assert calls == [phrases.PHRASE_LIST_URL]               # .doc 已在就不再下载，只重新解析
    assert not list((tmp_path / 'd').glob('*.part'))


def test_fetch_list_errors_are_friendly(tmp_path, monkeypatch):
    import urllib.error

    def boom(url, path):
        with open(path, 'wb') as f:
            f.write(b'half')
        raise urllib.error.URLError('no route')
    monkeypatch.setattr(phrases.urllib.request, 'urlretrieve', boom)
    with pytest.raises(RuntimeError, match='下载 PHRASE List 失败'):
        phrases.fetch_list(tmp_path / 'd1')
    assert not list((tmp_path / 'd1').iterdir())
    (tmp_path / 'd2').mkdir()
    (tmp_path / 'd2' / 'phrase-list.doc').write_bytes(b'\x00garbage\x00')
    with pytest.raises(RuntimeError, match='解析不出短语'):
        phrases.fetch_list(tmp_path / 'd2')
```

`tests/test_ecdict.py`：第 3 行导入改为
```python
from readbuddy.ecdict import BEYOND, Dictionary, freq_level
```
文件末尾追加：
```python


def test_freq_level():
    assert [freq_level(r) for r in (1, 3000, 3001, 6000, 10000, 15000, 25000, 25001, 0)] == [0, 0, 3, 3, 4, 5, 6, 7, 7]
```

`tests/test_cli.py` 文件末尾追加：
```python


def test_fetch_dict_also_fetches_phrase_list(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'd'))
    monkeypatch.setattr(cli, 'fetch', lambda d: calls.append(('ecdict', d)))
    monkeypatch.setattr(cli, 'fetch_list', lambda d: calls.append(('phrases', d)))
    assert cli.main(['fetch-dict']) == 0
    assert calls == [('ecdict', tmp_path / 'd'), ('phrases', tmp_path / 'd')]
```

- [ ] **Step 2: 确认测试失败**

Run: `./dev pytest -q tests/test_phrases.py tests/test_ecdict.py tests/test_cli.py`
Expected: 收集阶段报错 `ModuleNotFoundError: No module named 'readbuddy.phrases'`，`test_ecdict.py` 报 `ImportError: cannot import name 'freq_level'`。

- [ ] **Step 3: 实现**

`src/readbuddy/ecdict.py`：在 `def _int(v) -> int:` 前面插入
```python
def freq_level(rank: int) -> int:
    """按词频名次分档（FREQ_BANDS）；名次 ≤0 或超出最后一档 → 超纲。单词和 PHRASE List 短语共用。"""
    if rank > 0:
        for limit, level in FREQ_BANDS:
            if rank <= limit:
                return level
    return BEYOND


```
并把 `Dictionary.level` 末尾的
```python
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        if ranks:
            r = min(ranks)
            for limit, level in FREQ_BANDS:
                if r <= limit:
                    return level
        return BEYOND
```
替换为
```python
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        return freq_level(min(ranks)) if ranks else BEYOND
```

新建 `src/readbuddy/phrases.py`：
```python
"""短语：PHRASE List（Martinez & Schmitt 2012）的下载与解析。"""
from __future__ import annotations

import itertools
import os
import re
import sys
import urllib.request
from pathlib import Path

PHRASE_LIST_URL = ('https://www.norbertschmitt.co.uk/_files/ugd/5f2482_63c555de9e3f4c09af4170ba051b3bbe.doc'
                   '?dn=AL%20Martinez%20and%20Schmitt%20-%20PHRASE%20List.doc')
_RUN_RE = re.compile(rb'[\x20-\x7e\r\t]{2,}')
_ENTRY_RE = re.compile(r"\n(\d{2,5})\n([A-Z][A-Z '\-\(\)/,\.]+)\n(\d{2,6})\n")


def doc_text(data: bytes) -> str:
    """Word 97 二进制 .doc → 粗文本：取出连续的可打印 ASCII 片段（至少 2 个字符），每段一行。"""
    return '\n'.join(m.decode('latin1') for m in _RUN_RE.findall(data))


def parse_doc(data: bytes) -> list[tuple[int, str, int]]:
    """表格里的每一行 →（名次, 原样短语, 频次）。表格单元格在 .doc 里被不可打印字符隔开，抽出来正好各占一行。"""
    return [(int(r), p.strip(), int(f)) for r, p, f in _ENTRY_RE.findall(doc_text(data))]


def normalize(raw: str) -> list[str]:
    """去掉括号里的义项说明、斜杠展开、转小写：UP TO (MAXIMUM) → [up to]；THERE IS/ARE → [there is, there are]。"""
    s = re.sub(r'\([^)]*\)', ' ', raw).lower().replace('’', "'")
    s = re.sub(r'[,.]', ' ', s)
    out: list[str] = []
    for combo in itertools.product(*[w.split('/') for w in s.split()]):
        ph = ' '.join(x for x in combo if x)
        if len(ph.split()) >= 2 and ph not in out:
            out.append(ph)
    return out


def build_list(data: bytes) -> list[tuple[int, str, int]]:
    """.doc → [(名次, 短语, 频次)]，按名次排序；同一短语出现多次（USED TO 两个义项）取名次最靠前的。"""
    best: dict[str, tuple[int, int]] = {}
    for rank, raw, freq in parse_doc(data):
        for ph in normalize(raw):
            if ph not in best or rank < best[ph][0]:
                best[ph] = (rank, freq)
    return sorted(((r, ph, f) for ph, (r, f) in best.items()), key=lambda x: (x[0], x[1]))


def save_list(rows: list[tuple[int, str, int]], path) -> None:
    Path(path).write_text(''.join(f'{r}\t{ph}\t{f}\n' for r, ph, f in rows), encoding='utf-8')


def load_list(path) -> dict[str, int]:
    """phrase-list.tsv → {短语: 名次}；文件不存在时返回空表。"""
    p = Path(path)
    if not p.exists():
        return {}
    out: dict[str, int] = {}
    for line in p.read_text(encoding='utf-8').splitlines():
        cols = line.split('\t')
        if len(cols) >= 2 and cols[0].isdigit() and cols[1].strip():
            out[cols[1].strip()] = int(cols[0])
    return out


def fetch_list(data_dir) -> Path:
    """下载 PHRASE List（.doc，约 800 KB，已下载就跳过）并解析成 data/phrase-list.tsv，返回 tsv 路径。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    doc, tsv = data_dir / 'phrase-list.doc', data_dir / 'phrase-list.tsv'
    if not doc.exists():
        print('下载 PHRASE List（约 800 KB）…', file=sys.stderr)
        part = doc.with_suffix('.part')
        try:
            urllib.request.urlretrieve(PHRASE_LIST_URL, part)
            os.replace(part, doc)
        except OSError as e:                     # 含 URLError / HTTPError / 磁盘写入错误
            try:
                part.unlink()
            except OSError:
                pass
            raise RuntimeError(f'下载 PHRASE List 失败：{e}。请检查网络后重试') from None
    rows = build_list(doc.read_bytes())
    if not rows:
        raise RuntimeError(f'PHRASE List 里解析不出短语：{doc}。删掉这个文件后重新运行 fetch-dict')
    save_list(rows, tsv)
    print(f'短语表已建好：{len(rows)} 条 → {tsv}', file=sys.stderr)
    return tsv
```

`src/readbuddy/cli.py`：
- 在 `from .nlp import analyze` 下面加一行 `from .phrases import fetch_list`；
- `sub.add_parser('fetch-dict', help='下载 ECDICT 并建词库（只需一次）')` 改为 `sub.add_parser('fetch-dict', help='下载 ECDICT 和 PHRASE List 并建词库（只需一次）')`；
- 把
```python
        if a.cmd == 'fetch-dict':
            fetch(data)
            return 0
```
改为
```python
        if a.cmd == 'fetch-dict':
            fetch(data)
            fetch_list(data)
            return 0
```

- [ ] **Step 4: 测试通过**

Run: `./dev pytest -q`
Expected: 全部通过（151 passed：原 143 + 本任务 8）。

- [ ] **Step 5: 用真实文件验证解析**

Run: `./dev python -c "from readbuddy.phrases import fetch_list; fetch_list('data')" && head -3 data/phrase-list.tsv && wc -l data/phrase-list.tsv`
Expected: 打印「下载 PHRASE List（约 800 KB）…」「短语表已建好：478 条 → data/phrase-list.tsv」；前三行是 `107	have to	83092`、`165	there are	59833`、`165	there is	59833`；共 478 行。（只下载 PHRASE List，不重建 ECDICT。若下载失败，可把宿主机上已有的 `/tmp/phraselist.FK0v/phrase.doc` 复制成 `data/phrase-list.doc` 再跑同一命令，它会跳过下载只解析。）`git status` 里不应出现 `data/` 下的文件。

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/phrases.py src/readbuddy/ecdict.py src/readbuddy/cli.py tests/helpers.py tests/test_phrases.py tests/test_ecdict.py tests/test_cli.py
git commit -m "feat: 下载解析 PHRASE List（fetch-dict 顺带），抽出词频分档函数

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 候选短语匹配（PHRASE List + ECDICT 多词词条 + 动词小品词）

**Files:**
- Modify: `src/readbuddy/model.py`（`PhraseCand`、`Para.phrases`）
- Modify: `src/readbuddy/ecdict.py`（`Dictionary.multiword`）
- Modify: `src/readbuddy/phrases.py`（`split_words`、`PhraseIndex`、`find_phrases`、`select_phrases`）
- Modify: `src/readbuddy/nlp.py`（`analyze(book, phrases=None)`）
- Modify: `tests/helpers.py`（ECDICT 小样本）、`tests/test_phrases.py`

**Interfaces:**
- Consumes: `load_list`（Task 1）。
- Produces: `readbuddy.model.PhraseCand(start: int, end: int, lemma: str, src: Literal['list','ecdict','prt'], rank: int = 0)`；`Para.phrases: list[PhraseCand]`（`exclude=True`，不进 book.json）。
- Produces: `Dictionary.multiword(first: str) -> tuple[str, ...]`（以 first 开头、过滤后的多词词头，按字母序）。
- Produces: `readbuddy.phrases`：常量 `SOURCE_ORDER`、`MAX_GAP = 2`、`MAX_PHRASES = 6`；`split_words(phrase: str) -> tuple[str, ...]`；`PhraseIndex(ranks: dict[str, int], dic: Dictionary | None = None)`，方法 `rank(lemma: str) -> int`（不在表里返回 0）、`entries(w1, w2)`；`find_phrases(sent, idx) -> list[PhraseCand]`（sent 是 spaCy Span，结果未去重叠）；`select_phrases(p: Para, limit: int = MAX_PHRASES) -> list[PhraseCand]`。
- Produces: `readbuddy.nlp.analyze(book, phrases: PhraseIndex | None = None)`（给了 phrases 才填 `p.phrases`）。

- [ ] **Step 1: 扩充 ECDICT 小样本**

`tests/helpers.py` 的 `ECDICT_ROWS` 里，把最后一项
```python
    ('wordy', '', 'n. 一二三四五六七八九十, 甲乙丙丁戊己庚辛壬癸, 子丑寅卯辰巳午未申酉, 天地玄黄宇宙洪荒', '', 0, 0, ''),
]
```
替换为
```python
    ('wordy', '', 'n. 一二三四五六七八九十, 甲乙丙丁戊己庚辛壬癸, 子丑寅卯辰巳午未申酉, 天地玄黄宇宙洪荒', '', 0, 0, ''),
    ('possession', "pə'zeʃən", 'n. 拥有；财产', 'cet4 cet6 ky', 4000, 4100, 's:possessions'),
    # 多词词条（候选短语）：后四条分别因为数字、[法] 开头、大写、连字符被过滤掉
    ('take possession of', '', '占有, 占领', '', 0, 0, ''),
    ('take part in', '', '参与, 参加\\n[经] 参加, 参与', '', 0, 0, ''),
    ('in possession of', '', '拥有, 占有', '', 0, 0, ''),
    ('in want of', '', '需要,缺少', '', 0, 0, ''),
    ('put down', '', '放下, 镇压\\n[法] 放下', '', 0, 0, ''),
    ('be fond of', '', '喜欢', '', 0, 0, ''),
    ('take 5', '', '休息五分钟', '', 0, 0, ''),
    ('single man', '', '[法] 独身男子', '', 0, 0, ''),
    ('I dare say', '', '我想, 大概', '', 0, 0, ''),
    ('take a well-earned rest', '', '好好休息', '', 0, 0, ''),
]
```
（`possession` 是四级词，会出现在含 EN1 的候选难词里；现有测试只用 `in` 断言，不受影响。）

- [ ] **Step 2: 写失败的测试**

`tests/test_phrases.py` 开头的导入
```python
import readbuddy.phrases as phrases
from readbuddy.phrases import build_list, load_list, normalize, parse_doc, save_list
```
替换为
```python
import readbuddy.phrases as phrases
from readbuddy.model import Book, Chapter, NameRef, Para, PhraseCand
from readbuddy.nlp import analyze, get_nlp
from readbuddy.phrases import (PhraseIndex, build_list, find_phrases, load_list, normalize, parse_doc, save_list,
                               select_phrases, split_words)
```
文件末尾追加：
```python


def hits(text, idx):
    doc = get_nlp()(text)
    return [(text[c.start:c.end], c.lemma, c.src) for s in doc.sents for c in find_phrases(s, idx)]


def test_split_words():
    assert split_words("I'm afraid") == ('i', "'m", 'afraid')
    assert split_words('that’s it') == ('that', "'s", 'it')
    assert split_words("don't care") == ('do', "n't", 'care')


def test_multiword_filters(dic):
    assert dic.multiword('take') == ('take part in', 'take possession of')   # take 5 有数字、well-earned 有连字符
    assert dic.multiword('Put') == ('put down',)                             # 第二行才有 [法]，不算专业术语
    assert dic.multiword('single') == ()                                      # 第一条释义以 [法] 开头
    assert dic.multiword('i') == ()                                           # I dare say 不是全小写
    assert dic.multiword('zzzz') == ()


def test_match_inflection_and_be(dic):
    idx = PhraseIndex({}, dic)
    assert ('took possession of', 'take possession of', 'ecdict') in hits('He took possession of the house.', idx)
    assert ('was fond of', 'be fond of', 'ecdict') in hits('She was fond of him.', idx)


def test_match_verb_gap_and_particle(dic):
    idx = PhraseIndex({}, dic)
    h = hits('She put it down and gave over the attempt.', idx)
    assert ('put it down', 'put down', 'ecdict') in h
    assert ('gave over', 'give over', 'prt') in h
    assert not [x for x in hits('She put the old red book down.', idx) if x[1] == 'put down']   # 隔了 4 个词


def test_match_phrase_list_and_contraction():
    idx = PhraseIndex({'there are': 165, "i'm afraid": 3947, 'at last': 2173})
    h = hits("I'm afraid there are many men. At last he left.", idx)
    assert ("I'm afraid", "i'm afraid", 'list') in h and ('there are', 'there are', 'list') in h
    assert ('At last', 'at last', 'list') in h
    doc = get_nlp()('At last he left.')
    assert [c.rank for s in doc.sents for c in find_phrases(s, idx)] == [2173]
    assert idx.rank('There are') == 165 and idx.rank("I’m afraid") == 3947 and idx.rank('in want of') == 0


def test_analyze_fills_phrases(dic):
    en = 'It is a truth that a single man in possession of a good fortune must be in want of a wife.'
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en=en)])])
    analyze(book, PhraseIndex({}, dic))
    p = book.chapters[0].paras[0]
    assert {(en[c.start:c.end], c.src) for c in p.phrases} >= {('in possession of', 'ecdict'), ('in want of', 'ecdict')}
    assert 'phrases' not in p.model_dump()                     # 候选短语不写进 book.json
    book2 = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en=en)])])
    analyze(book2)
    assert book2.chapters[0].paras[0].phrases == []


def _cand(en, text, lemma, src, rank=0):
    s = en.index(text)
    return PhraseCand(start=s, end=s + len(text), lemma=lemma, src=src, rank=rank)


def test_select_phrases_overlap_and_names():
    en = 'Mr. Bennet took possession of it, and was in want of a wife.'
    p = Para(id='c1-p1', en=en, names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')], phrases=[
        _cand(en, 'Bennet took', 'bennet take', 'ecdict'),               # 和专名重叠 → 丢
        _cand(en, 'possession of', 'possession of', 'list', 900),        # 被更长的包住 → 丢
        _cand(en, 'took possession of', 'take possession of', 'ecdict'),
        _cand(en, 'in want', 'in want', 'ecdict'),                       # 和 want of 一样长，ECDICT 让给 PHRASE List
        _cand(en, 'want of', 'want of', 'list', 5000),
        _cand(en, 'was in', 'be in', 'prt'),
    ])
    assert [(en[c.start:c.end], c.lemma) for c in select_phrases(p)] == [
        ('took possession of', 'take possession of'), ('was in', 'be in'), ('want of', 'want of')]


def test_select_phrases_dedup_and_limit():
    en = 'at last aa bb cc dd ee ff gg hh ii jj kk ll at last'
    p = Para(id='c1-p1', en=en, phrases=[
        PhraseCand(start=0, end=7, lemma='at last', src='list', rank=2173),
        PhraseCand(start=len(en) - 7, end=len(en), lemma='at last', src='list', rank=2173),   # 同一原形只留第一个
        *[_cand(en, w, w, 'ecdict') for w in ('aa bb', 'cc dd', 'ee ff', 'ii jj', 'kk ll')],
        _cand(en, 'gg hh', 'gg hh', 'prt'),                                                  # 超过 6 个，句法来源先让
    ])
    got = select_phrases(p)
    assert [(c.lemma, c.start) for c in got] == [('at last', 0), ('aa bb', 8), ('cc dd', 14), ('ee ff', 20),
                                                ('ii jj', 32), ('kk ll', 38)]
```
（spaCy 的断句、词性、依存结果已在 `en_core_web_sm` 3.8.0 上核对过：`took` 原形 take/VERB、`was` 原形 be、`down`/`over` 依存为 prt。）

- [ ] **Step 3: 确认测试失败**

Run: `./dev pytest -q tests/test_phrases.py`
Expected: 收集报错 `ImportError: cannot import name 'PhraseCand' from 'readbuddy.model'`。

- [ ] **Step 4: 实现**

`src/readbuddy/model.py`：
- `from pydantic import BaseModel` 改为 `from pydantic import BaseModel, Field`；
- 在 `class Para(BaseModel):` 前面插入
```python
class PhraseCand(BaseModel):
    """程序找出的候选短语（只在翻译时用，不写进 book.json）。start/end 是在段落 en 里的字符偏移。"""
    start: int
    end: int
    lemma: str                     # 词表里的原形（take possession of）
    src: Literal['list', 'ecdict', 'prt']   # PHRASE List / ECDICT 多词词条 / 依存分析的动词+小品词
    rank: int = 0                  # PHRASE List 名次，其他来源为 0


```
- `Para` 的最后一个字段 `status: Literal['new', 'ok', 'pending', 'suspect'] = 'new'` 下面加一行
```python
    phrases: list[PhraseCand] = Field(default_factory=list, exclude=True)   # 候选短语，nlp.analyze 填
```

`src/readbuddy/ecdict.py`：
- 在 `_SENSE_SEP = re.compile(r'(,\s*|，|；)')` 下面加
```python
# 候选短语只用 2~5 个词、全小写、只有字母（可带撇号）的多词词条：数字、连字符、sb./sth. 之类的都不要
_MULTIWORD_RE = re.compile(r"^[a-z]+(?:'[a-z]+)*(?: [a-z]+(?:'[a-z]+)*){1,4}$")
```
- `Dictionary.__init__` 里 `self._cache: dict[str, Entry | None] = {}` 下面加一行 `self._multi: dict[str, tuple[str, ...]] = {}`；
- 在 `def base_form(self, word: str) -> str | None:` 前面插入
```python
    def multiword(self, first: str) -> tuple[str, ...]:
        """以 first 开头的多词词条（小写词头，按字母序）。只要 2~5 个词、全小写、不含数字的；
        第一条释义以领域标签（[医]、[法]、[计]……）开头的是专业术语，不要。"""
        first = first.lower()
        if first in self._multi:
            return self._multi[first]
        with self._lock:
            rows = self.con.execute('SELECT word, translation FROM d WHERE k >= ? AND k < ? ORDER BY k',
                                    (first + ' ', first + '!')).fetchall()
        out = []
        for word, tr in rows:
            lines = [x.strip() for x in re.split(r'\\n|\n', tr or '') if x.strip()]
            if word == word.lower() and _MULTIWORD_RE.match(word) and lines and not _DOMAIN_RE.match(lines[0]):
                out.append(word)
        self._multi[first] = tuple(out)
        return self._multi[first]

```
（`k >= 'take ' AND k < 'take!'` 走主键范围扫描：空格 0x20 的下一个字符是 `!`。）

`src/readbuddy/phrases.py`：
- 把文件开头从第 1 行到 `_ENTRY_RE = ...` 这一行，整段替换为
```python
"""短语：PHRASE List（Martinez & Schmitt 2012）的下载与解析；候选短语的匹配与筛选。"""
from __future__ import annotations

import itertools
import os
import re
import sys
import urllib.request
from pathlib import Path

from .ecdict import Dictionary
from .model import Para, PhraseCand

PHRASE_LIST_URL = ('https://www.norbertschmitt.co.uk/_files/ugd/5f2482_63c555de9e3f4c09af4170ba051b3bbe.doc'
                   '?dn=AL%20Martinez%20and%20Schmitt%20-%20PHRASE%20List.doc')
_RUN_RE = re.compile(rb'[\x20-\x7e\r\t]{2,}')
_ENTRY_RE = re.compile(r"\n(\d{2,5})\n([A-Z][A-Z '\-\(\)/,\.]+)\n(\d{2,6})\n")
_TOKEN_RE = re.compile(r"[a-z]+(?=n't)|n't|'[a-z]+|[a-z]+")
SOURCE_ORDER = {'list': 0, 'ecdict': 1, 'prt': 2}    # 一样长的候选短语重叠时，排前面的来源优先
MAX_GAP = 2                                          # 动词短语里动词后面最多隔几个词（put it down）
MAX_PHRASES = 6                                      # 每段最多几个候选短语
```
- 文件末尾追加：
```python


# ---------- 候选短语匹配 ----------

def _norm(s: str) -> str:
    return s.lower().replace('’', "'").replace('‘', "'")


def split_words(phrase: str) -> tuple[str, ...]:
    """按 spaCy 的切分习惯拆词：i'm → i 'm；that's → that 's；don't → do n't。"""
    return tuple(_TOKEN_RE.findall(_norm(phrase)))


Entries = dict[str, list[tuple[tuple[str, ...], str]]]   # 第二个词 → [(词序列, 词头)]


class PhraseIndex:
    """候选短语词库：PHRASE List（全部在内存里）+ ECDICT 多词词条（按第一个词现查现缓存）。
    两级索引「第一个词 → 第二个词 → 词条」，匹配时每个位置只看很少几条。"""

    def __init__(self, ranks: dict[str, int], dic: Dictionary | None = None):
        self.dic = dic
        self._rank: dict[tuple[str, ...], int] = {}
        self._list: dict[str, Entries] = {}
        for ph, r in ranks.items():
            ws = split_words(ph)
            if len(ws) >= 2:
                self._rank[ws] = r
                self._list.setdefault(ws[0], {}).setdefault(ws[1], []).append((ws, ph))
        self._ecdict: dict[str, Entries] = {}

    def rank(self, lemma: str) -> int:
        """PHRASE List 名次；不在表里返回 0。"""
        return self._rank.get(split_words(lemma), 0)

    def _ecdict_by_first(self, w1: str) -> Entries:
        if self.dic is None:
            return {}
        d = self._ecdict.get(w1)
        if d is None:
            d = {}
            for k in self.dic.multiword(w1):
                ws = split_words(k)
                if len(ws) >= 2 and ws[0] == w1:
                    d.setdefault(ws[1], []).append((ws, k))
            self._ecdict[w1] = d
        return d

    def entries(self, w1: str, w2: str) -> list[tuple[tuple[str, ...], str, str]]:
        """以 w1 w2 开头的词条：[(词序列, 词头, 来源)]，PHRASE List 在前。"""
        out = [(ws, ph, 'list') for ws, ph in self._list.get(w1, {}).get(w2, [])]
        out += [(ws, k, 'ecdict') for ws, k in self._ecdict_by_first(w1).get(w2, [])]
        return out


def _forms(t) -> set[str]:
    """一个 spaCy 词能匹配的写法：原文小写和原形（was → was、be；所以词条里的 be 匹配 be 的任何形式）。"""
    return {_norm(t.text), _norm(t.lemma_)}


def _match_rest(toks: list, j: int, words: tuple[str, ...]) -> int | None:
    """从 toks[j] 起逐个连续匹配 words，成功返回最后一个词之后的下标。"""
    for w in words:
        if j >= len(toks) or w not in _forms(toks[j]):
            return None
        j += 1
    return j


def find_phrases(sent, idx: PhraseIndex) -> list[PhraseCand]:
    """一个句子（spaCy Span）里命中的全部候选短语，还没去重叠。
    词表词条按原形连续匹配；第一个词是动词时，它和第二个词之间最多隔 MAX_GAP 个词（put it down）。
    另外收依存关系为 prt 的「动词 + 小品词」（gave over）。"""
    toks = [t for t in sent if not t.is_space]
    hits: list[PhraseCand] = []
    for i, t in enumerate(toks):
        if t.is_punct:
            continue
        gap = MAX_GAP if t.pos_ == 'VERB' else 0
        for skip in range(gap + 1):
            j = i + 1 + skip
            if j >= len(toks) or toks[j].is_punct:
                break
            for f1 in _forms(t):
                for f2 in _forms(toks[j]):
                    for ws, head, src in idx.entries(f1, f2):
                        stop = _match_rest(toks, j + 1, ws[2:])
                        if stop is None:
                            continue
                        last = toks[stop - 1]
                        hits.append(PhraseCand(start=t.idx, end=last.idx + len(last.text), lemma=head, src=src,
                                               rank=idx.rank(head) if src == 'list' else 0))
    for t in toks:
        h = t.head
        if (t.dep_ == 'prt' and h.pos_ == 'VERB' and sent.start <= h.i < t.i and t.i - h.i - 1 <= MAX_GAP
                and not any(x.is_punct for x in t.doc[h.i + 1:t.i])):
            hits.append(PhraseCand(start=h.idx, end=t.idx + len(t.text), lemma=f'{_norm(h.lemma_)} {_norm(t.text)}',
                                   src='prt'))
    return hits


def select_phrases(p: Para, limit: int = MAX_PHRASES) -> list[PhraseCand]:
    """一段的候选短语：避开专名 → 重叠时保留更长的（一样长时 PHRASE List > ECDICT > 句法）→ 同一原形只留一个
    → 最多 limit 个（PHRASE List 优先，其次靠前的）→ 按位置排序。"""
    names = [(r.start, r.start + len(r.text)) for r in p.names]
    pool = [c for c in p.phrases if all(c.end <= a or c.start >= b for a, b in names)]
    pool.sort(key=lambda c: (-(c.end - c.start), SOURCE_ORDER[c.src], c.start))
    kept: list[PhraseCand] = []
    for c in pool:
        if any(c.lemma == k.lemma for k in kept):
            continue
        if all(c.end <= k.start or c.start >= k.end for k in kept):
            kept.append(c)
    kept.sort(key=lambda c: (SOURCE_ORDER[c.src], c.start))
    return sorted(kept[:limit], key=lambda c: c.start)
```

`src/readbuddy/nlp.py`：
- `from .model import Book` 下面加一行 `from .phrases import PhraseIndex, find_phrases`；
- 把
```python
def analyze(book: Book) -> dict[str, Candidate]:
    """给每个文字段写入 sents、lem，并返回专名候选（带称谓，如 Mr. Bennet）。"""
```
改为
```python
def analyze(book: Book, phrases: PhraseIndex | None = None) -> dict[str, Candidate]:
    """给每个文字段写入 sents、lem（给了 phrases 时还写入候选短语 p.phrases），并返回专名候选（带称谓，如 Mr. Bennet）。"""
```
- 在 `p.lem = [(t.idx, t.lemma_.lower()) for t in doc if t.is_alpha and t.lemma_.lower() != t.lower_]` 下面加
```python
        if phrases is not None:
            p.phrases = [c for s in doc.sents for c in find_phrases(s, phrases)]
```

- [ ] **Step 5: 测试通过**

Run: `./dev pytest -q`
Expected: 全部通过（159 passed）。`test_model.py::test_roundtrip` 不受影响（`phrases` 不序列化）。

- [ ] **Step 6: 真实数据抽查（不调用大模型）**

```bash
mkdir -p out && cat > out/v11-cands.py <<'EOF'
import time
from readbuddy.ecdict import Dictionary
from readbuddy.epub import Epub
from readbuddy.extract import extract
from readbuddy.nlp import analyze
from readbuddy.phrases import PhraseIndex, load_list, select_phrases
dic = Dictionary('data/ecdict.db')
book, _ = extract(Epub.load('books/pride.epub'))
t = time.time()
analyze(book, PhraseIndex(load_list('data/phrase-list.tsv'), dic))
print('analyze（全书）', round(time.time() - t, 1), '秒')
for ch in book.chapters[1:3]:
    for p in ch.paras[:6]:
        if p.kind == 'text':
            print(p.id, [(p.en[c.start:c.end], c.lemma, c.src) for c in select_phrases(p)])
EOF
./dev python out/v11-cands.py
```
Expected: 全书分析约 20 秒（第一版约 18 秒）；`c2-p2` 的候选里有 `('in possession of', 'in possession of', 'ecdict')` 和 `('in want of', 'in want of', 'ecdict')`；`c2-p4` 有 `('at last', 'at last', 'list')`。会看到 `had not`、`tell me` 这类字面组合——这是预期的，提示词让 AI 不收录字面意思的候选。

- [ ] **Step 7: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/ecdict.py src/readbuddy/phrases.py src/readbuddy/nlp.py tests/helpers.py tests/test_phrases.py
git commit -m "feat: 按原形匹配候选短语（PHRASE List、ECDICT 多词词条、动词小品词），去重叠后每段最多 6 个

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: 子条目模型、提示词改版、候选短语进提示词、重叠规则

**Files:**
- Modify: `src/readbuddy/model.py`（`Part`、`Note.parts`、`Note.max_level()`）
- Modify: `src/readbuddy/translate.py`（`SYSTEM`、`phrase_label`、`build_prompt`、`place_notes`、`Translator._apply`）
- Modify: `tests/test_model.py`、`tests/test_translate.py`

**Interfaces:**
- Consumes: `PhraseCand`、`Para.phrases`、`select_phrases`（Task 2）。
- Produces: `readbuddy.model.Part(text: str, start: int, lemma: str, level: int, gloss: str, pos: str = '')`；`Note.parts: list[Part] = []`；`Note.max_level() -> int`。
- Produces: `readbuddy.translate.phrase_label(en: str, c: PhraseCand) -> str`；`place_notes(p: Para, outs: list[NoteOut], dic: Dictionary) -> list[Note]`。`make_note` 签名不变（`taken` 现在只传专名位置）。

现有测试都不需要改：`make_note` 行为没变；`test_build_prompt` 的段落没有候选短语，不出现「候选短语」一行；缓存键仍是 `build_prompt(batch, [], ...)`，候选短语由 `p.phrases` 决定、和上文无关。

- [ ] **Step 1: 写失败的测试**

`tests/test_model.py`：第 1 行导入改为
```python
from readbuddy.model import WORD_RE, Book, Chapter, GlossEntry, NameRef, Note, Para, Part
```
文件末尾追加：
```python


def test_note_parts_and_max_level(tmp_path):
    n = Note(text='in want of', start=0, lemma='in want of', kind='phrase', level=3, gloss='需要',
             parts=[Part(text='want', start=3, lemma='want', level=6, gloss='缺少', pos='n.')])
    assert n.max_level() == 6
    b = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='in want of', notes=[n])])])
    b.save(tmp_path / 'book.json')
    assert Book.load(tmp_path / 'book.json') == b


def test_old_book_json_without_parts(tmp_path):
    old = ('{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "x", "notes": '
           '[{"text": "x", "start": 0, "lemma": "x", "kind": "word", "level": 2, "gloss": "g"}]}]}]}')
    (tmp_path / 'book.json').write_text(old, encoding='utf-8')
    n = Book.load(tmp_path / 'book.json').chapters[0].paras[0].notes[0]
    assert n.parts == [] and n.max_level() == 2
```

`tests/test_translate.py`：开头的两条导入
```python
from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Para
from readbuddy.translate import (BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt, candidate_words,
                                 is_suspect, make_batches, make_note, translate_book)
```
替换为
```python
from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Para, PhraseCand
from readbuddy.translate import (SYSTEM, BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt,
                                 candidate_words, is_suspect, make_batches, make_note, place_notes, translate_book)
```
文件末尾追加：
```python


def test_system_prompt_has_level_rubric():
    for s in ('候选短语', '2=四级：字面就能理解', '7=超纲：历史专有表达（chaise and four）', '固定搭配优先', '括号补一句'):
        assert s in SYSTEM


def test_build_prompt_lists_candidate_phrases(dic):
    en = 'He took possession of it, and was in want of a wife.'
    s1, s2 = en.index('took'), en.index('in want')
    p = para('c1-p1', en, phrases=[PhraseCand(start=s2, end=s2 + 10, lemma='in want of', src='ecdict'),
                                   PhraseCand(start=s1, end=s1 + 18, lemma='take possession of', src='ecdict')])
    s = build_prompt([p], [], {}, dic)
    assert '候选难词：possession（四级）' in s
    assert '候选短语：took possession of（take possession of），in want of' in s
    assert '候选短语' not in build_prompt([para('c1-p2', en)], [], {}, dic)


def note_out(text, kind='word', **kw):
    kw.setdefault('lemma', text)
    kw.setdefault('gloss', '释义')
    return NoteOut(text=text, kind=kind, **kw)


def test_place_notes_word_becomes_part(dic):
    notes = place_notes(para('c1-p1', EN1), [note_out('possession', pos='n.', gloss='拥有'),      # 单词先给也不抢位置
                                            note_out('in possession of', 'phrase', level=3),
                                            note_out('universally')], dic)
    assert [(n.lemma, n.kind) for n in notes] == [('universally', 'word'), ('in possession of', 'phrase')]
    ph = notes[1]
    assert [(x.text, x.lemma, x.level, x.pos, x.gloss, x.start) for x in ph.parts] == [
        ('possession', 'possession', 2, 'n.', '拥有', EN1.index('possession'))]
    assert ph.level == 3 and ph.max_level() == 3


def test_place_notes_longer_phrase_wins_and_takes_words(dic):
    notes = place_notes(para('c1-p1', EN1), [note_out('in possession of', 'phrase', level=3),
                                            note_out('possession', gloss='拥有'),
                                            note_out('possession of a good fortune', 'phrase', level=4)], dic)
    assert [n.text for n in notes] == ['possession of a good fortune']
    assert [x.lemma for x in notes[0].parts] == ['possession']


def test_place_notes_names_win_and_words_dont_overlap(dic):
    en = 'Mr. Bennet was universally in want of a wife.'
    p = para('c1-p1', en, names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')])
    notes = place_notes(p, [note_out('Mr. Bennet was', 'phrase', level=4), note_out('in want of', 'phrase', level=4),
                            note_out('universally'), note_out('universally', gloss='又一次')], dic)
    assert [(n.text, n.gloss) for n in notes] == [('universally', '释义'), ('in want of', '释义')]


def test_translate_attaches_parts(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    outs = [note_out('possession', gloss='拥有'), note_out('in possession of', 'phrase', level=4, gloss='拥有')]
    Translator(FakeLLM(lambda t, c, s, u: batch_out(IDS.findall(c), outs)), dic, {}, Report()).translate_chapter(ch)
    n, = ch.paras[0].notes
    assert n.kind == 'phrase' and [x.lemma for x in n.parts] == ['possession']
```

- [ ] **Step 2: 确认测试失败**

Run: `./dev pytest -q tests/test_model.py tests/test_translate.py`
Expected: 收集报错 `ImportError: cannot import name 'Part' from 'readbuddy.model'` 和 `cannot import name 'place_notes'`。

- [ ] **Step 3: 实现模型**

`src/readbuddy/model.py`：在 `class Note(BaseModel):` 前面插入
```python
class Part(BaseModel):
    """短语里的难词（子条目）。start 是在段落 en 里的字符偏移。级别按 ECDICT 定，释义用 AI 给的语境释义。"""
    text: str
    start: int
    lemma: str
    level: int
    gloss: str
    pos: str = ''


```
并把 `Note` 的最后一个字段 `example_zh: str = ''` 之后（`class NameRef` 之前）补上：
```python
    parts: list[Part] = []         # 短语的子条目（落在短语范围里的难词），按 start 排序

    def max_level(self) -> int:
        """难度筛选用的级别：短语级别和最高子词级别中较大的那个。"""
        return max([self.level] + [x.level for x in self.parts])
```

- [ ] **Step 4: 实现翻译部分**

`src/readbuddy/translate.py`：

导入
```python
from .model import WORD_RE, Chapter, GlossEntry, Note, Para
```
改为
```python
from .model import WORD_RE, Chapter, GlossEntry, Note, Para, Part, PhraseCand
from .phrases import select_phrases
```

`SYSTEM` 里从 `【词条 notes】每段的 notes 包括两部分：` 到 `- 人名地名等专有名词不要做词条。` 这一整段（共 7 行）替换为：
```
【词条 notes】每段的 notes 包括三部分：
1. 程序列出的「候选难词」：每个都给出在本句中的语境释义。kind=word；text 照抄原文里的形式（如 acknowledged）；lemma 用原形；pos 用 n./v./adj./adv./prep./conj. 等缩写；gloss 简短（不超过 15 字，可用分号隔开两个近义）。候选难词就算是某个短语的一部分，也照样单独给出，程序会把它挂到短语下面。
2. 程序列出的「候选短语」（写法：原文里的样子（原形））：逐个给出语境释义。kind=phrase；text 照抄原文里的样子；lemma 照抄括号里的原形，没有括号就照抄 text。如果某个候选在这里只是字面意思、不构成短语（例如 at last 只表示「在最后」），就不要收录。
3. 你补充的（每段 0~3 条）：
   - 候选里没有的短语、习语、固定搭配：kind=phrase，text 必须是原文里逐字出现的片段（如 putting down roots），lemma 写原形（put down roots）。文学化、有时代感的表达（如 chaise and four、I dare say）是补充的重点；
   - 常见词在这里的生僻用法（如 let=出租、return=回答）：kind=word，rare=true。
- 固定搭配优先：候选难词如果是某个固定搭配的一部分，就把整个搭配作为一条 kind=phrase 的词条（难词本身仍按第 1 条单独给出）。
- 词条带历史或文化背景时，在 gloss 后面用括号补一句（如「四匹马拉的马车（当时有钱人的排场）」），括号不计入字数。
- 短语和熟词僻义要给 level 表示难度，标准如下：
  2=四级：字面就能理解（as soon as、at last）；
  3=六级：常见固定搭配，意思略有引申（take part in、by no means）；
  4=考研：书面语，或意思偏离字面（in want of、on that account）；
  5=雅思/托福：较少见的习语（give over、throw in a good word for）；
  6=GRE：古旧或文学化（I dare say、to be sure 表「当然」）；
  7=超纲：历史专有表达（chaise and four）。
- 人名地名等专有名词不要做词条。
```
（`【翻译】` 和 `【重点表达 key】` 两段不动。提示词变了，第一版的翻译缓存会全部失效，这是规格 §6 预期的。）

在 `def build_prompt(` 前面插入：
```python
def phrase_label(en: str, c: PhraseCand) -> str:
    """提示词里的候选短语：原文和原形一样就只写原文，不一样写「原文（原形）」。"""
    text = en[c.start:c.end]
    return text if ' '.join(text.lower().split()) == c.lemma else f'{text}（{c.lemma}）'


```

`build_prompt` 里把
```python
        if cands:
            lines.append('候选难词：' + '，'.join(f'{w}（{LEVEL_NAMES[lv]}）' for w, _, lv in cands))
        lines.append('')
```
改为
```python
        if cands:
            lines.append('候选难词：' + '，'.join(f'{w}（{LEVEL_NAMES[lv]}）' for w, _, lv in cands))
        phrases = select_phrases(p)
        if phrases:
            lines.append('候选短语：' + '，'.join(phrase_label(p.en, c) for c in phrases))
        lines.append('')
```

在 `def is_suspect(` 前面插入：
```python
def _overlap(a: Note, b: Note) -> bool:
    return a.start < b.start + len(b.text) and b.start < a.start + len(a.text)


def place_notes(p: Para, outs: list[NoteOut], dic: Dictionary) -> list[Note]:
    """定位全部词条并处理重叠（取代第一版的先到先得）：
    - 专名优先：和专名重叠的词条丢掉（定位时避开专名）；
    - 短语和短语重叠：保留更长的（一样长时保留模型先给的）；
    - 单词落在保留下来的短语里：成为这个短语的子条目（parts），不作为独立词条；
    - 其余单词之间互不重叠，先到先得。
    返回按位置排序的词条。"""
    names = [(r.start, r.start + len(r.text)) for r in p.names]
    phrases: list[Note] = []
    words: list[Note] = []
    for n in outs:
        note = make_note(p, n, names, dic)
        if note is not None:
            (phrases if note.kind == 'phrase' else words).append(note)
    kept: list[Note] = []
    for ph in sorted(phrases, key=lambda x: -len(x.text)):          # 稳定排序：一样长时保持模型给的顺序
        if not any(_overlap(ph, k) for k in kept):
            kept.append(ph)
    singles: list[Note] = []
    for w in words:
        host = next((k for k in kept if k.start <= w.start and w.start + len(w.text) <= k.start + len(k.text)), None)
        if host is not None:
            if all(x.start != w.start for x in host.parts):
                host.parts.append(Part(text=w.text, start=w.start, lemma=w.lemma, level=w.level, gloss=w.gloss,
                                       pos=w.pos))
        elif not any(_overlap(w, k) for k in kept + singles):
            singles.append(w)
    for k in kept:
        k.parts.sort(key=lambda x: x.start)
    return sorted(kept + singles, key=lambda x: x.start)


```

`Translator._apply` 里把
```python
        p.zh = o.zh.strip()
        taken = [(r.start, r.start + len(r.text)) for r in p.names]
        p.notes = []
        for n in o.notes:
            note = make_note(p, n, taken, self.dic)
            if note is not None:
                p.notes.append(note)
                taken.append((note.start, note.start + len(note.text)))
        p.notes.sort(key=lambda x: x.start)
```
改为
```python
        p.zh = o.zh.strip()
        p.notes = place_notes(p, o.notes, self.dic)
```

- [ ] **Step 5: 测试通过**

Run: `./dev pytest -q`
Expected: 全部通过（167 passed）。

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/translate.py tests/test_model.py tests/test_translate.py
git commit -m "feat: 候选短语进提示词并写明定级标准；短语里的难词挂成子条目，取代先到先得

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: 短语定级——词表优先、AI 兜底、全书统一

**Files:**
- Modify: `src/readbuddy/phrases.py`（`unify_phrase_levels`）
- Modify: `tests/test_phrases.py`

**Interfaces:**
- Consumes: `freq_level`（Task 1）；`PhraseIndex.rank`、`split_words`、`Para.phrases`（Task 2）；`Note`（含 `parts`，Task 3）。
- Produces: `readbuddy.phrases.unify_phrase_levels(book: Book, idx: PhraseIndex | None) -> None`（原地改 `Note.level`，只动 `kind == 'phrase'` 的词条）。

- [ ] **Step 1: 写失败的测试**

`tests/test_phrases.py` 开头的导入
```python
from readbuddy.model import Book, Chapter, NameRef, Para, PhraseCand
from readbuddy.nlp import analyze, get_nlp
from readbuddy.phrases import (PhraseIndex, build_list, find_phrases, load_list, normalize, parse_doc, save_list,
                               select_phrases, split_words)
```
替换为
```python
from readbuddy.model import Book, Chapter, NameRef, Note, Para, PhraseCand
from readbuddy.nlp import analyze, get_nlp
from readbuddy.phrases import (PhraseIndex, build_list, find_phrases, load_list, normalize, parse_doc, save_list,
                               select_phrases, split_words, unify_phrase_levels)
```
文件末尾追加：
```python


def _phrase(en, text, lemma, level):
    return Note(text=text, start=en.index(text), lemma=lemma, kind='phrase', level=level, gloss='释义')


def test_unify_phrase_levels():
    en1 = 'At last he was in want of a wife, and took part in it.'
    en2 = 'At last she was in want of money.'
    en3 = 'He did so at once.'
    p1 = Para(id='c1-p1', en=en1, notes=[_phrase(en1, 'At last', 'at last', 5),
                                         _phrase(en1, 'in want of', 'in want of', 4),
                                         _phrase(en1, 'took part in', 'took part in', 6)],   # AI 原形写错，靠位置认出
              phrases=[PhraseCand(start=en1.index('took'), end=en1.index('took') + 12, lemma='take part in',
                                  src='list', rank=3044)])
    p2 = Para(id='c2-p1', en=en2, notes=[_phrase(en2, 'At last', 'At  last', 2),
                                         _phrase(en2, 'in want of', 'in want of', 6)])
    p3 = Para(id='c2-p2', en=en3, notes=[Note(text='once', start=en3.index('once'), lemma='once', kind='word',
                                              level=2, gloss='一次')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p1]), Chapter(id='c2', title='II', paras=[p2, p3])])
    unify_phrase_levels(book, PhraseIndex({'at last': 2173, 'take part in': 3044}))
    assert [n.level for n in p1.notes] == [0, 4, 3]       # 词表：2173 → 基础；不在词表：AI 的 4；靠位置查到 3044 → 六级
    assert [n.level for n in p2.notes] == [0, 4]          # 同一原形全书沿用第一次的级别
    assert p3.notes[0].level == 2                         # 单词不动
    unify_phrase_levels(book, None)                       # 没有词表时只做全书统一
    assert [n.level for n in p2.notes] == [0, 4]
```

- [ ] **Step 2: 确认测试失败**

Run: `./dev pytest -q tests/test_phrases.py`
Expected: 收集报错 `ImportError: cannot import name 'unify_phrase_levels'`。

- [ ] **Step 3: 实现**

`src/readbuddy/phrases.py`：
- 第 1 行文档字符串改为 `"""短语：PHRASE List（Martinez & Schmitt 2012）的下载与解析；候选短语的匹配与筛选；全书统一定级。"""`；
- 两行导入
```python
from .ecdict import Dictionary
from .model import Para, PhraseCand
```
改为
```python
from .ecdict import Dictionary, freq_level
from .model import Book, Para, PhraseCand
```
- 文件末尾追加：
```python


# ---------- 全书统一定级 ----------

def unify_phrase_levels(book: Book, idx: PhraseIndex | None) -> None:
    """短语定级「词表优先、AI 兜底、全书统一」，在全书翻译完成后调用：
    - PHRASE List 收录的（按原形查；查不到时看同一位置的候选短语）：按名次套单词的分档，不看 AI 给的级别；
    - 其他短语：沿用全书第一次出现（按章节、段落顺序）时的级别。
    并行翻译时各章完成先后不定，按段落顺序走一遍，结果是确定的。"""
    first: dict[tuple[str, ...], int] = {}
    for ch in book.chapters:
        for p in ch.paras:
            for n in p.notes:
                if n.kind != 'phrase':
                    continue
                key = split_words(n.lemma)
                rank = idx.rank(n.lemma) if idx is not None else 0
                if not rank:
                    end = n.start + len(n.text)
                    rank = next((c.rank for c in p.phrases if c.rank and c.start == n.start and c.end == end), 0)
                level = freq_level(rank) if rank else first.get(key, n.level)
                first.setdefault(key, level)
                n.level = level
```

- [ ] **Step 4: 测试通过**

Run: `./dev pytest -q`
Expected: 全部通过（168 passed）。

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/phrases.py tests/test_phrases.py
git commit -m "feat: 短语定级词表优先、AI 兜底，同一短语全书沿用第一次的级别

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: 网页显示子条目，短语 data-lv 取较大级别

**Files:**
- Modify: `src/readbuddy/render.py`
- Modify: `src/readbuddy/assets/reader.js`、`src/readbuddy/assets/reader.css`
- Modify: `tests/test_render.py`

**Interfaces:**
- Consumes: `Part`、`Note.parts`、`Note.max_level()`（Task 3）。
- Produces: `readbuddy.render.part_html(x: Part) -> str`；章节页 `window.RB_CH.notes[nid].parts = [{hw, lv, pos, gl}]`；HTML 约定：正文 `.v` 和边注 `.note` 的 `data-lv` = `max_level()`，子条目 `<div class="part" data-lv="{自己的级别}">`；词汇表短语行 `data-lv` = `max_level()`，子词各占一行。

现有渲染测试都不需要改（样例书没有子条目，`max_level() == level`）。

- [ ] **Step 1: 写失败的测试**

`tests/test_render.py`：第 3 行导入改为
```python
from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Note, Para, Part
```
文件末尾追加：
```python


EN_P = 'He was in want of a wife.'


def parts_book():
    s = EN_P.index('in want')
    w = EN_P.index('want')
    ph = Note(text='in want of', start=s, lemma='in want of', kind='phrase', level=3, gloss='需要',
              parts=[Part(text='want', start=w, lemma='want', level=6, gloss='缺少', pos='n.')])
    p = Para(id='c1-p1', en=EN_P, zh='他需要一位太太。', sents=[(0, len(EN_P))], notes=[ph], status='ok')
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])


def test_render_en_phrase_with_parts():
    h = render_en(parts_book().chapters[0].paras[0])
    assert '<span class="v" data-n="c1-p1-n0" data-lv="6">in want of</span>' in h     # 取短语和子词里较大的级别
    assert '<span class="w">want</span>' not in h                                    # 子词不单独划线、不单独可点


def test_render_parts_in_margin_popup_and_vocab(tmp_path):
    import json
    render_book(parts_book(), tmp_path, 'b')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert '<div class="note" data-n="c1-p1-n0" data-lv="6">' in c1
    assert ('<div class="part" data-lv="6"><span class="hw" lang="en">want</span><span class="pos">n.</span>'
            '<span class="gl">缺少</span><span class="tag">GRE</span></div>') in c1
    assert '<span class="tag">六级</span>' in c1                                      # 短语标签仍是它自己的级别
    data = json.loads(re.search(r'<script>window\.RB_CH=(.*?);</script>', c1, re.S).group(1))
    assert data['notes']['c1-p1-n0']['parts'] == [{'hw': 'want', 'lv': 6, 'pos': 'n.', 'gl': '缺少'}]
    rows = re.findall(r'<tr data-lv="(\d)"><td lang="en">([^<]+)</td>', c1)
    assert rows == [('6', 'in want of'), ('6', 'want')]                               # 短语和子词各占一行


def test_reader_assets_handle_parts():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    css = resources.files('readbuddy').joinpath('assets', 'reader.css').read_text('utf-8')
    assert '.part[data-lv]' in js and 'n.parts' in js and "0: '基础'" in js
    assert '.part.off { display: none; }' in css
```

- [ ] **Step 2: 确认测试失败**

Run: `./dev pytest -q tests/test_render.py`
Expected: 新加的 3 个用例 FAIL（`data-lv="3"` 不等于 `"6"`、没有 `class="part"`、资源里没有 `.part[data-lv]`），其余通过。

- [ ] **Step 3: 实现 render.py**

- 导入 `from .model import WORD_RE, Book, Note, Para` 改为 `from .model import WORD_RE, Book, Note, Para, Part`；
- `render_en` 里
```python
                out.append(f'<span class="{cls}" data-n="{p.id}-n{i}" data-lv="{obj.level}">{esc(en[s:e])}</span>')
```
改为
```python
                out.append(f'<span class="{cls}" data-n="{p.id}-n{i}" data-lv="{obj.max_level()}">{esc(en[s:e])}</span>')
```
- 把 `def note_html` 开头到 `f'<div class="gl">{pos}{esc(n.gloss)}</div>')` 这一段
```python
def note_html(nid: str, n: Note) -> str:
    tags = (('<span class="tag k">重点</span>' if n.key else '')
            + ('<span class="tag">熟词僻义</span>' if n.rare else '')
            + f'<span class="tag">{LEVEL_NAMES[n.level]}</span>')
    pos = f'<span class="pos">{esc(n.pos)}</span>' if n.pos else ''
    cls = 'note key' if n.key else 'note'
    h = (f'<div class="{cls}" data-n="{nid}" data-lv="{n.level}"><div class="hw" lang="en">{esc(n.lemma)}{tags}</div>'
         f'<div class="gl">{pos}{esc(n.gloss)}</div>')
```
替换为
```python
def part_html(x: Part) -> str:
    """短语下面缩进的子条目：词、词性、释义、级别标签；按自己的级别单独显示或隐藏。"""
    pos = f'<span class="pos">{esc(x.pos)}</span>' if x.pos else ''
    return (f'<div class="part" data-lv="{x.level}"><span class="hw" lang="en">{esc(x.lemma)}</span>{pos}'
            f'<span class="gl">{esc(x.gloss)}</span><span class="tag">{LEVEL_NAMES[x.level]}</span></div>')


def note_html(nid: str, n: Note) -> str:
    tags = (('<span class="tag k">重点</span>' if n.key else '')
            + ('<span class="tag">熟词僻义</span>' if n.rare else '')
            + f'<span class="tag">{LEVEL_NAMES[n.level]}</span>')
    pos = f'<span class="pos">{esc(n.pos)}</span>' if n.pos else ''
    cls = 'note key' if n.key else 'note'
    h = (f'<div class="{cls}" data-n="{nid}" data-lv="{n.max_level()}"><div class="hw" lang="en">{esc(n.lemma)}{tags}</div>'
         f'<div class="gl">{pos}{esc(n.gloss)}</div>' + ''.join(part_html(x) for x in n.parts))
```
- `review_html` 里 `f'<tr data-lv="{n.level}"><td lang="en">{esc(n.lemma)}</td>'` 改为 `f'<tr data-lv="{n.max_level()}"><td lang="en">{esc(n.lemma)}</td>'`；
- `chapter_html` 里把
```python
            notes_data[nid] = {'hw': n.lemma, 'lv': n.level, 'pos': n.pos, 'gl': n.gloss, 'key': n.key,
                               'rare': n.rare, 'us': n.usage, 'ex': [n.example_en, n.example_zh] if n.key else None}
            k = n.lemma.lower()
            if k not in seen_aside:
                seen_aside.add(k)
                aside.append(note_html(nid, n))
            vocab.setdefault(k, (p.id, n))
```
改为
```python
            notes_data[nid] = {'hw': n.lemma, 'lv': n.level, 'pos': n.pos, 'gl': n.gloss, 'key': n.key,
                               'rare': n.rare, 'us': n.usage, 'ex': [n.example_en, n.example_zh] if n.key else None,
                               'parts': [{'hw': x.lemma, 'lv': x.level, 'pos': x.pos, 'gl': x.gloss} for x in n.parts]}
            k = n.lemma.lower()
            if k not in seen_aside:
                seen_aside.add(k)
                aside.append(note_html(nid, n))
            vocab.setdefault(k, (p.id, n))
            for x in n.parts:                      # 章末词汇表里短语和子词各占一行
                vocab.setdefault(x.lemma.lower(), (p.id, Note(text=x.text, start=x.start, lemma=x.lemma, kind='word',
                                                              level=x.level, gloss=x.gloss, pos=x.pos)))
```

- [ ] **Step 4: 实现 reader.js**

- `const LV = {2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'};` 改为
```js
  const LV = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'};
```
- `applyLevel` 里的
```js
    $$('.v[data-lv], .note[data-lv], .vocab tr[data-lv]').forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
```
改为
```js
    // 短语的 data-lv 已取「短语级别」和「最高子词级别」中较大的；子条目（.part）按自己的级别单独显示或隐藏
    $$('.v[data-lv], .note[data-lv], .part[data-lv], .vocab tr[data-lv]').forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
```
- `noteHtml` 的开头
```js
  function noteHtml(n, off) {
    const tags = `<span class="tag">${LV[n.lv] || ''}</span>` + (n.key ? '<span class="tag k">重点</span>' : '')
      + (n.rare ? '<span class="tag">熟词僻义</span>' : '');
    return `<div class="hw" lang="en">${esc(n.hw)}${tags}</div><div>${n.pos ? `<i>${esc(n.pos)}</i> ` : ''}${esc(n.gl)}</div>`
      + (n.key && n.us ? `<div class="src">${esc(n.us)}</div>` : '')
```
改为（后面 `+ \`<div class="src">${off ? ...` 那一行不动）
```js
  function noteHtml(n, off) {
    const tags = `<span class="tag">${LV[n.lv] || ''}</span>` + (n.key ? '<span class="tag k">重点</span>' : '')
      + (n.rare ? '<span class="tag">熟词僻义</span>' : '');
    // 子条目只列当前难度下可见的（和边注一致）
    const t = level ? +level.value : 0;
    const parts = (n.parts || []).filter(x => x.lv >= t).map(x => `<div class="part"><b lang="en">${esc(x.hw)}</b> `
      + `${x.pos ? `<i>${esc(x.pos)}</i> ` : ''}${esc(x.gl)}<span class="tag">${LV[x.lv] || ''}</span></div>`).join('');
    return `<div class="hw" lang="en">${esc(n.hw)}${tags}</div><div>${n.pos ? `<i>${esc(n.pos)}</i> ` : ''}${esc(n.gl)}</div>`
      + parts
      + (n.key && n.us ? `<div class="src">${esc(n.us)}</div>` : '')
```
（`level` 是文件前面「难度」一节定义的 `const level = $('#level');`，弹窗打开时早已存在。）

- [ ] **Step 5: 实现 reader.css**

在 `.ex-en { font-family: var(--font-en); font-style: italic; color: var(--zh); margin-top: .25rem; }` 下面加
```css
/* 短语的子条目：缩进列在短语释义下面，按自己的级别单独显示或隐藏 */
.note .part { margin: .2rem 0 0 .9em; color: var(--zh); }
.note .part .hw { font-size: .9rem; color: var(--ink); margin-right: .35em; }
.note .part .tag { vertical-align: 1px; }
.part.off { display: none; }
```
在 `.pop .src { margin-top: .35rem; font-size: 11px; color: var(--muted); }` 下面加
```css
.pop .part { margin-top: .3rem; padding-left: .8em; color: var(--zh); }
.pop .part b { font-family: var(--font-en); color: var(--ink); }
```
（子条目只靠缩进区分，不加竖线或分隔符。）

- [ ] **Step 6: 测试通过**

Run: `./dev pytest -q`
Expected: 全部通过（171 passed）。

- [ ] **Step 7: 浏览器里确认筛选和样式**

```bash
mkdir -p out && cat > out/v11-parts.py <<'EOF'
from readbuddy.model import Book, Chapter, Note, Para, Part
from readbuddy.render import render_book
en = 'He was in want of a wife, and took possession of the house at last.'
s, t = en.index('in want'), en.index('took')
notes = [Note(text='in want of', start=s, lemma='in want of', kind='phrase', level=4, gloss='需要',
              parts=[Part(text='want', start=en.index('want'), lemma='want', level=2, gloss='缺少', pos='n.')]),
         Note(text='took possession of', start=t, lemma='take possession of', kind='phrase', level=3, gloss='占有',
              parts=[Part(text='possession', start=en.index('possession'), lemma='possession', level=6, gloss='占有',
                          pos='n.')]),
         Note(text='at last', start=en.index('at last'), lemma='at last', kind='phrase', level=0, gloss='终于')]
p = Para(id='c1-p1', en=en, zh='他需要一位太太，终于占有了房子。', sents=[(0, len(en))], notes=notes, status='ok')
render_book(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])]), 'out/parts-check', 't')
EOF
./dev python out/v11-parts.py
./dev chromium --headless=new --no-sandbox --disable-gpu --dump-dom out/parts-check/c1.html 2>/dev/null | grep -o '<div class="part[^"]*" data-lv="[0-9]"\|<span class="v[^"]*" data-n="[^"]*" data-lv="[0-9]"'
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,700 --screenshot=out/parts-check/wide.png out/parts-check/c1.html
```
Expected: dump 出
```
<span class="v" data-n="c1-p1-n0" data-lv="4"
<span class="v" data-n="c1-p1-n1" data-lv="6"
<span class="v off" data-n="c1-p1-n2" data-lv="0"
<div class="part off" data-lv="2"
<div class="part" data-lv="6"
```
（默认六级档：in want of 显示但子词 want 隐藏；take possession of 自身六级、子词 GRE，`data-lv=6`；at last 基础级，正文不划线。）用 Read 查看 `out/parts-check/wide.png`：边注里 possession 缩进在 take possession of 下面，带「GRE」标签；中英文之间没有竖线。

- [ ] **Step 8: 提交**

```bash
git add src/readbuddy/render.py src/readbuddy/assets/reader.js src/readbuddy/assets/reader.css tests/test_render.py
git commit -m "feat: 网页显示短语子条目，短语按短语和子词中较高的级别筛选

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 命令行接线与费用预估

**Files:**
- Modify: `src/readbuddy/cli.py`
- Modify: `src/readbuddy/cost.py`
- Modify: `tests/test_cli.py`、`tests/test_cost.py`

**Interfaces:**
- Consumes: `load_list`、`fetch_list`（Task 1）；`PhraseIndex`、`analyze(book, phrases)`（Task 2）；`unify_phrase_levels`（Task 4）。
- Produces: `cost.PHRASE_IN_TOKENS = 40`、`cost.PHRASE_OUT_TOKENS = 40`，`cost.SYSTEM_TOKENS` 1500 → 2100。

**需要改的现有测试：** `tests/test_cost.py::test_estimate` 断言 `output_tokens == 2500`，改为 2540——预估现在每段多算 40 个输出 token（短语释义），这是规格 §6「费用增加」的体现。

- [ ] **Step 1: 写失败的测试**

`tests/test_cost.py` 里
```python
    assert e['output_tokens'] == 2500 and e['cost_usd'] > 0
```
改为
```python
    assert e['output_tokens'] == 2540 and e['cost_usd'] > 0               # 1000 × 2.5 + 1 段 × 40（短语释义）
    assert e['input_tokens'] == 1000 * 1.8 + 150 + 40 + 2100                # 原文 + 每批固定 + 候选短语 + 系统提示
```

`tests/test_cli.py` 文件末尾追加：
```python


def test_translate_uses_phrase_list_and_unifies_levels(env, monkeypatch, capsys):
    tmp_path, epub = env
    (tmp_path / 'data' / 'phrase-list.tsv').write_text('1352\tput down\t8733\n', encoding='utf-8')

    def resp(tier, content, schema, use_cache):
        if schema is not BatchOut:
            return responder(tier, content, schema, use_cache)
        return BatchOut(paras=[ParaOut(id=i, zh=ZH, notes=[NoteOut(text='putting down', lemma='put down', kind='phrase',
                                                                   gloss='放下', level=5)])
                               for i in IDS.findall(content)])
    llm = FakeLLM(resp)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes']) == 0
    prompts = [c[1] for c in llm.calls if c[2] == 'BatchOut']
    assert any('候选短语：putting down（put down）' in x for x in prompts)
    note = Book.load(out / 'book.json').chapters[0].paras[1].notes[0]
    assert (note.lemma, note.level) == ('put down', 0)              # 词表名次 1352 → 基础，不用 AI 给的 5
    assert '没有短语表' not in capsys.readouterr().err


def test_translate_without_phrase_list_hints(env, monkeypatch, capsys):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    assert cli.main(['translate', str(epub), '-o', str(tmp_path / 'o'), '--yes']) == 0
    err = capsys.readouterr().err
    assert '没有短语表' in err and 'fetch-dict' in err
```
（`env` 夹具的 ECDICT 小样本含 `put down`，正文「She was putting down roots.」会命中；词表里也放了 `put down` 以便验证定级覆盖 AI。）

- [ ] **Step 2: 确认测试失败**

Run: `./dev pytest -q tests/test_cli.py tests/test_cost.py`
Expected: `test_estimate`、`test_translate_uses_phrase_list_and_unifies_levels`、`test_translate_without_phrase_list_hints` FAIL，其余通过。

- [ ] **Step 3: 实现 cli.py**

- 导入 `from .phrases import fetch_list` 改为
```python
from .phrases import PhraseIndex, fetch_list, load_list, unify_phrase_levels
```
- `cmd_translate` 开头
```python
    dic = Dictionary(data / 'ecdict.db')
    book, images = extract(Epub.load(a.epub))
```
改为
```python
    dic = Dictionary(data / 'ecdict.db')
    ranks = load_list(data / 'phrase-list.tsv')
    if not ranks:
        print(f'提示：没有短语表 {data / "phrase-list.tsv"}，候选短语只用 ECDICT 和句法分析、短语级别全靠 AI；'
              f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
    phrases = PhraseIndex(ranks, dic)
    book, images = extract(Epub.load(a.epub))
```
- `cands = analyze(book)                   # 专名预扫看全书：...` 改为
```python
    cands = analyze(book, phrases)          # 专名预扫看全书：试译几章和整本跑出来的术语表（也就是缓存键）一致
```
- 把
```python
    report = translate_book(book, llm, dic, settings.max_workers)
    finalize(book, dic)
```
改为
```python
    report = translate_book(book, llm, dic, settings.max_workers)
    unify_phrase_levels(book, phrases)      # 各章并行翻完后，按全书顺序统一短语级别
    finalize(book, dic)
```

- [ ] **Step 4: 实现 cost.py**

把
```python
SYSTEM_TOKENS = 1500     # 系统提示约 1500 token，命中提示缓存后按 0.1 倍计
```
改为
```python
SYSTEM_TOKENS = 2100     # 系统提示约 2100 token（含定级标准），命中提示缓存后按 0.1 倍计
PHRASE_IN_TOKENS = 40    # 每段的候选短语列表
PHRASE_OUT_TOKENS = 40   # 每段多出来的短语释义
```
把
```python
    inp = en_tokens * 1.8 + batches * 150         # 原文 + 上文 + 术语表 + 候选词
    sys_tok = batches * SYSTEM_TOKENS
    out = en_tokens * 2.5                         # 译文 + 词条 + 重点表达
```
改为
```python
    inp = en_tokens * 1.8 + batches * 150 + len(paras) * PHRASE_IN_TOKENS   # 原文 + 上文 + 术语表 + 候选词和短语
    sys_tok = batches * SYSTEM_TOKENS
    out = en_tokens * 2.5 + len(paras) * PHRASE_OUT_TOKENS                  # 译文 + 词条 + 重点表达
```

- [ ] **Step 5: 测试通过**

Run: `./dev pytest -q`
Expected: 全部通过（173 passed）。

- [ ] **Step 6: 用真书做一次 dry-run（不花钱）**

Run: `./dev python -m readbuddy translate books/pride.epub --chapters 2-3 --dry-run 2>&1 | grep -v '^  [0-9]'`
Expected: 不出现「没有短语表」提示（Task 1 已生成 tsv）；打印「《Pride and Prejudice》共 62 章（本次翻译 2 章）」和「预估：2 章 / 66 段 / 8,776 字符 / 14 批；输入约 38,089、输出约 8,125 tokens；模型 …，约 $0.1」（数字随模型价目可能略有出入）。

- [ ] **Step 7: 提交**

```bash
git add src/readbuddy/cli.py src/readbuddy/cost.py tests/test_cli.py tests/test_cost.py
git commit -m "feat: 翻译时用短语表找候选短语、翻完统一短语级别；预估计入候选短语

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: 用《傲慢与偏见》第 2–3 章实测并对比第一版

**Files:**
- 不改代码（发现问题回到对应任务修，补测试再提交）
- 产物：`out/pride-v11/`、`out/pride-v11.tgz`、`out/v11-compare.py`（都在 `out/`，不进仓库）

**Interfaces:**
- Consumes: 完整命令行（Task 6）；第一版产物 `out/pride/book.json`、`out/pride/report.json`（章 c2、c3）。

- [ ] **Step 1: 前置检查**

Run: `ls -la data/phrase-list.tsv out/pride/book.json books/pride.epub && ./dev pytest -q 2>&1 | tail -1`
Expected: 三个文件都在；`173 passed`。缺 tsv 就先跑 Task 1 Step 5 的命令。

- [ ] **Step 2: 看一眼提示词里的候选短语（不花钱）**

```bash
cat > out/v11-prompt.py <<'EOF'
from readbuddy.ecdict import Dictionary
from readbuddy.epub import Epub
from readbuddy.extract import extract
from readbuddy.nlp import analyze
from readbuddy.phrases import PhraseIndex, load_list
from readbuddy.translate import build_prompt, make_batches
dic = Dictionary('data/ecdict.db')
book, _ = extract(Epub.load('books/pride.epub'))
analyze(book, PhraseIndex(load_list('data/phrase-list.tsv'), dic))
ch = book.chapters[1]
print(build_prompt(make_batches([p for p in ch.paras if p.kind == 'text'])[0], [], {}, dic))
EOF
./dev python out/v11-prompt.py
```
Expected: 每段下面有「候选难词：…」和「候选短语：…」两行；第一段（It is a truth universally acknowledged…）的候选短语含 `in possession of` 和 `in want of`。

- [ ] **Step 3: 真实翻译第 2–3 章（只这两章，不跑整本）**

Run: `./dev python -m readbuddy translate books/pride.epub --chapters 2-3 --yes -o out/pride-v11`
Expected: 结束时打印用量（提示词变了，正文批次全部重新付费，约 $0.2；专名和标题走缓存）和「网页：out/pride-v11/index.html」，待翻译 0 段。

- [ ] **Step 4: 对比第一版**

```bash
cat > out/v11-compare.py <<'EOF'
"""对比第一版（out/pride）和 v1.1（out/pride-v11）第 2、3 章的短语。"""
import collections
import json

from readbuddy.ecdict import LEVEL_NAMES
from readbuddy.model import Book

RUNS = [('第一版', 'out/pride'), ('v1.1', 'out/pride-v11')]
WATCH = ['chaise and four', 'in want of', 'take possession', 'in possession of']


def load(d):
    b = Book.load(f'{d}/book.json')
    notes = [(p, n) for ch in b.chapters for p in ch.paras for n in p.notes]
    return b, notes, [n for _, n in notes if n.kind == 'phrase']


for name, d in RUNS:
    b, notes, phrases = load(d)
    lv = collections.Counter(n.level for n in phrases)
    usage = json.load(open(f'{d}/report.json', encoding='utf-8'))['usage']
    print(f'== {name}：章 {[c.id for c in b.chapters]}；词条 {len(notes)}，短语 {len(phrases)}，'
          f'子条目 {sum(len(n.parts) for n in phrases)}；费用 ${usage["cost"]}（调用 {usage["calls"]}，缓存命中 {usage["cached"]}）')
    print('   短语级别：' + '，'.join(f'{LEVEL_NAMES[k]} {lv[k]}' for k in sorted(lv)))
    print('   边注可见（≥六级）短语：', sum(1 for n in phrases if n.max_level() >= 3))

for name, d in RUNS:
    _, notes, _ = load(d)
    print(f'== {name} 例子')
    for w in WATCH:
        found = [(p.id, n) for p, n in notes if w in n.lemma.lower() or w in n.text.lower()]
        if not found:
            print(f'   {w}：没有收录')
        for pid, n in found:
            sub = '；'.join(f'{x.lemma}（{LEVEL_NAMES[x.level]}）{x.gloss}' for x in n.parts)
            print(f'   {w}：[{pid}] {n.text} → {n.lemma}（{n.kind}，{LEVEL_NAMES[n.level]}）{n.gloss}'
                  + (f'｜子条目：{sub}' if sub else ''))

_, _, phrases = load('out/pride-v11')
by = collections.defaultdict(set)
for n in phrases:
    by[n.lemma.lower()].add(n.level)
bad = {k: v for k, v in by.items() if len(v) > 1}
print('== v1.1 同一短语级别不一致：', bad or '无')
EOF
./dev python out/v11-compare.py
```
Expected（人工判断，把输出原样贴给用户）：
- v1.1 的短语数不少于第一版（57），级别分布里出现「基础」（PHRASE List 的常用短语，如 at last），不再有同一原形多个级别（最后一行是「无」）；
- `in want of`、`in possession of` 都被收录为短语；`take possession` 以 `take possession of` 收录；`possession` 等难词出现在它们的子条目里；
- `chaise and four` 由 AI 补充收录、级别为超纲且释义带文化背景括注；若没有收录，记下来告诉用户（提示词已点名它，不要为此再改提示词重跑，先问用户）；
- 费用比第一版高，但正文部分增加应在一成左右（第一版的数字里含专名和标题调用，v1.1 这些走了缓存，比较时说明这一点）。

- [ ] **Step 5: 截图检查**

Run: `./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,2400 --screenshot=out/pride-v11/wide.png out/pride-v11/c2.html`
Expected: 用 Read 查看 `out/pride-v11/wide.png`：正文只给短语划线，短语里的难词不单独划线；边注里子条目缩进列在短语下面，带词性、释义、级别标签；中英文之间没有竖线或分隔符。

- [ ] **Step 6: 打包发给用户**

```bash
cd out && tar czf pride-v11.tgz pride-v11 && cd ..
~/.local/bin/tg -d out/pride-v11.tgz "书搭子 v1.1：《傲慢与偏见》第 2–3 章（短语改进后），解压后打开 index.html，可和上次的样张对比"
```
Expected: `tg` 返回成功，压缩包已发到用户的 Telegram。把 Step 4 的对比输出和截图要点一并汇报给用户。

- [ ] **Step 7: 收尾**

若这一步修了代码：`./dev pytest -q` 全部通过后提交（提交信息说明修了什么，末尾加 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`）。没有改动就不用提交。改提示词会让缓存失效、需要重新付费，改之前先问用户。
