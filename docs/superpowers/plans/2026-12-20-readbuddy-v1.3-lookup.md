# 书搭子（readbuddy）v1.3 查词与熟词僻义 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按通用规则解决读书时发现的 5 个「哪些词该标、怎么解释」的问题：没有名次的词（cannot、a.m.）用牛津 3000 / 柯林斯星级兜底定级；点词弹窗按这个词在句中的词性先显示对得上的那行释义（can 作情态动词先显示「aux. 能，可以」）；a.m.、e.g.、U.S. 这类缩写算一个词，单字母不再成为词条；程序列出「熟词僻义候选」让 AI 逐个判断（addressed her）；费用预估用两次实测重新校准、算上轻量模型、显示 ±30% 区间。

**Architecture:** ① `ecdict.py`：建库多存 `oxford`、`collins` 两列；`Dictionary.level` 加第 3 条兜底规则；释义改成「行」（`senses`，每行一个词性、最多 4 行），派生出小词典释义 `dict_def`（换行连接）、熟词僻义的常用义 `common_def`、是否多义 `polysemous`；纯函数 `best_sense(lines, upos)` 按 spaCy 词性挑行。旧库（缺两列）`legacy=True`，照旧规则定级，命令行提示重建。② `model.WORD_RE` 先试缩写分支；`candidate_words` / `make_note` 丢单字母。③ `nlp.analyze` 记每个词的 spaCy 词性（`Para.tokpos`，不写进 book.json）；`enrich.finalize` 写多行小词典，并把「词性能让弹窗换一行打头」的词记进 `Para.wpos`（写进 book.json，默认空）；`render` 据此给 `.w` 加 `data-s`（先显示第几行），`reader.js` 按 `data-s` 调整行序、最多 3 行。④ `translate.rare_candidates` 选熟词僻义候选，`build_prompt` 在每段后面加一行「熟词僻义候选：…」，`SYSTEM` 说明怎么判断。⑤ `cost.estimate` 换成实测系数，加轻量模型调用和区间，`cli.print_estimate` 显示「约 $a~$b」。

**Tech Stack:** 同第一版：Python 3.13、pydantic 2、lxml、spaCy 3.8 + `en_core_web_sm` 3.8.0、SQLite（ECDICT）、anthropic SDK 1.x、pytest；前端原生 HTML/CSS/JS。

**Spec:** `docs/superpowers/specs/2026-12-20-readbuddy-lookup-design.md`（本计划的依据）；第一版设计 `docs/superpowers/specs/2026-12-20-readbuddy-design.md`、v1.1 `…-phrases-design.md`、v1.2 `…-extract-robustness-design.md`。

## Global Constraints

- 宿主机没有 pip，**所有 Python 命令都在开发容器里跑**：`./dev <命令>`（例：`./dev pytest -q`、`./dev python -m readbuddy ...`）。开发容器只挂载项目目录，`/tmp` 等宿主机路径在容器里看不到。
- `anthropic>=1.17,<2`：2.x 会发 `anthropic-version 2026-10-21`，sub2api 只认 `2023-06-01`。不要升级。
- 凭据只从环境变量读（`.env` 由 `./dev` 自动加载）；`.env`、`data/`、`out/`、`books/` 不进仓库。
- 稳定 id：章 `c{n}`，段 `c{n}-p{m}`，句 `c{n}-p{m}-s{k}`，词条 `c{n}-p{m}-n{i}`，脚注上标 `c{n}-p{m}-f{j}`。本计划不新增 id，只给普通词 `.w` 加一个 `data-s` 属性。
- 网页：只用系统字体；中英文之间**不加竖线或分隔符**；配色沿用第一版；视口 ≤900px 隐藏边注；必须能用 `file://` 直接打开（不用 fetch）。`assets/dict.js` 仍是 `window.RB_DICT={…};` 一行，由 `_js_json` 生成（释义里的换行在 JSON 里是 `\n` 转义）。
- 网页里所有来自 EPUB 或大模型的文字都要转义：HTML 里用 `esc()`，内联 `<script>` 的 JSON 一律用 `_js_json()`；`reader.js` 里拼 HTML 一律 `esc()`，按键取数据一律先 `has(obj, key)`（`hasOwnProperty`）再取。
- 中文界面文案、注释用中文；代码标识符用英文。
- 已有机制必须保留：翻译缓存键是 `build_prompt(batch, [], glossary, dic)`（不含上文）；`ask(..., meta=meta)` 的 `meta['cached']` 用于「缓存里的整批回复不合格就直接拆」；词条按 `start` 排序、不和专名重叠、不跨句；`locate()` 容忍引号和空白差异，返回 `(起, 止)`。
- **偏移一致**：`WORD_RE` 的匹配起点 = spaCy token 的 `idx`。已在真模型上核对：`a.m.`、`p.m.`、`e.g.`、`i.e.`、`U.S.` 都是 spaCy 的一个 token（`is_alpha=False`，所以不进 `p.lem`，查词时 `resolve` 直接按整体查 ECDICT）；句末的 `a.m.` 也是一个 token、句子边界在它后面；`cannot` 被 spaCy 拆成 `can`+`not`，`can` 的 `idx` 正好是 `cannot` 的起点。所以 `p.lem`、`p.tokpos`、`p.wpos` 都按「单词起始偏移」做键，和候选难词、小词典、弹窗用的是同一套偏移，不需要额外换算。
- **提示词确定性**：熟词僻义候选只取决于段落原文、spaCy 结果（`tokpos`、`lem`）、专名、候选短语和词库，排序键是（词性组, 位置），同一段两次 `build_prompt` 完全相同。`SYSTEM` 变了、含缩写或有熟词僻义候选的段落提示词变了，**正文翻译缓存全部失效，这是预期的**（规格 §4、§7）。
- `book.json` 向后兼容：新字段 `Para.wpos` 默认 `[]`；`Para.tokpos` 和 `Para.phrases` 一样 `exclude=True`，不写进 book.json；`Book.dictionary` 类型不变（`词头 → (音标, 释义)`），释义里多行用 `\n` 连接——旧 book.json 的释义只有一行（`；` 连接），`render` 出来和以前一样（没有 `data-s`，弹窗一行）。
- 词库：`data/ecdict.db` 需要用 `./dev python -m readbuddy fetch-dict` 重建一次（CSV 已在 `data/ecdict.csv`、短语表 `.doc` 已在，都不会重新下载）。旧库照样能用：按旧规则定级、不报错，`translate` 开头打印一行提示。
- 测试规模：单元测试一律用 `tests/helpers.py` 的小 EPUB 和 ECDICT 小样本（不读真书）；真实翻译只跑《傲慢与偏见》`--chapters 3`（CHAPTER II）和战时日记 `--chapters 11,17`（Day 2、Day 5），合计预估约 $0.33~$0.61，**不要跑整本书**。
- 每个任务结束都要提交，提交信息末尾加：`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## 文件结构

```
src/readbuddy/
├── ecdict.py       # 改：建库存 oxford/collins；Entry 两个新字段；level 兜底；senses/dict_def/common_def/polysemous；
│                   #     best_sense、line_tags、UPOS_TAGS；Dictionary.legacy（旧库兼容）
├── model.py        # 改：WORD_RE 认缩写；Para.wpos（写进 book.json）、Para.tokpos（不写）
├── nlp.py          # 改：analyze 写 p.tokpos
├── enrich.py       # 改：小词典多行释义；记 p.wpos
├── translate.py    # 改：单字母过滤；rare_candidates；build_prompt 加「熟词僻义候选」行；SYSTEM 第 3 条
├── render.py       # 改：sense_marks；_words / render_en 输出 data-s
├── cost.py         # 重写：实测系数、轻量模型、区间
├── cli.py          # 改：旧库提示；estimate 传专名和标题个数；print_estimate 显示区间
└── assets/
    └── reader.js   # 改：wordHtml 多行释义、按 data-s 调整行序、最多 3 行
tests/
├── helpers.py      # 改：ECDICT 小样本加 v1.3 用的词和星级（ECDICT_STARS）；write_legacy_db
└── test_ecdict.py, test_model.py, test_translate.py, test_enrich.py, test_nlp.py, test_render.py,
    test_cost.py, test_cli.py   # 追加 / 改写用例
```

## 规格里没说死、本计划的取舍

实现前已在仓库副本（`/tmp/rbchk-v13`）里按本计划写完代码、跑通全部测试（241 → 266 个），并在重建后的真词库和两本真书上核对过候选和预估。以下取舍都基于这次核对：

1. **缩写的正则**：`[A-Za-z](?:\.[A-Za-z])+\.?(?![A-Za-z])`，放在普通单词分支前面。规格写「字母 + (点 + 字母) 若干次」，这里取**每段单个字母**：a.m.、p.m.、e.g.、i.e.、U.S.、U.K. 都认；Ph.D. 不认（仍是 Ph 和 D）；排版错误的 `him.She`、`Mr.Bennet`、`a.The` 不会被误并成一个词（后面紧跟字母的不算）。可选的末尾点**总是吃进去**，所以句末的 `a.m.` 也是 `a.m.`（ECDICT 的词头就带点；spaCy 也是这样切的）。
2. **单字母过滤**：`candidate_words` 跳过长度为 1 的词；`make_note` 丢掉 `kind=word` 且原文只有 1 个字符的词条（含 AI 自己补的 rare 词条）。点词弹窗里 `I`、`a` 仍可点查。
3. **小词典多行**：每个词头最多 4 行（`MAX_SENSE_LINES`），每行沿用 v1 的紧凑规则（去领域标签、最多 4 个义项），每行超过 60 字截断；`[网络]` 行、领域行（`[计]…`）照旧优先丢掉。`Book.dictionary` 的类型不变，多行用 `\n` 连接，`short_def`（两行、`；` 连接）保留不动。
4. **每词词性记什么**：规格说「只在 ECDICT 有不止一种词性时才需要」。这里再收紧一步：**只记会改变弹窗第一行的词**（`best_sense(行, 词性) != 0`，例如 can 作 AUX、作 NOUN；can 作 VERB 时第一行本来就是 vt.，不记）。弹窗效果完全相同，book.json 小得多。记的是 spaCy 词性（`AUX`），`render` 时用 `best_sense` 和小词典现算出行号写成 `data-s`，所以「词性对照表」只在 Python 一处（`ecdict.UPOS_TAGS`），`reader.js` 只按行号挪行。对照表在规格的基础上：AUX 找不到 `aux.` 时退到 `v./vt./vi.`；INTJ 也认 ECDICT 常见的 `interj.`。
5. **熟词僻义的「常用义」**：规格正文说「第一行」，例子却是两行（n. 和 vt.）。这里取**两行**，并且**词性对得上的那行放前面**：addressed（VERB）→「vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧」，最多 40 字。这样 AI 拿来对比的是同一词性的常用义，不会因为第一行是名词义就误判。
6. **熟词僻义候选的排除**：专名（`p.names` 范围）、候选短语（`select_phrases` 的范围，和提示词里列的是同一批）里的词不算；单字母不算；只看 VERB/NOUN/ADJ/ADV，所以 AUX（can、have 作助动词）、PROPN、虚词自然不在里面。「已经是候选难词」不需要另写代码：候选难词是四级（2）及以上，熟词僻义候选是基础/高考（0~1），两者不会重叠。**按词头去重**时保留第一次出现的那个（不管词性），然后按（词性组, 位置）排序取前 12 个。没有 `tokpos` 的段落（旧测试、只 render 的流程）不列候选。
7. **「有多个义项」**：紧凑后至少 2 行，或者只有 1 行但有 4 个义项（紧凑后每行最多 4 个，所以就是「满 4 个」）。
8. **没有另加高频词黑名单**：say、have、get、know 这类最常见的动词也会进候选（真书上占比最高）。规格要求通用规则，而且 have、get 的僻义正是熟词僻义的典型。实测每段平均 5.2~5.5 个候选、约 130 token。
9. **费用预估**：系数和推算见 Task 5。轻量模型按**全书**的专名候选数和标题数估（术语表、章节标题本来就看全书）；提示缓存的写入次数按 `min(章数, 并发数, 批数)`；轻量模型没有价目时按 0 计（它占比约 1/20），重模型没有价目时整个费用为 `None`（和以前一样）。显示 `约 $0.10~$0.18`（两位小数），返回值里保留 `cost_usd`（中间值）并新增 `cost_low`、`cost_high`、`light_calls`、`model_light`。
10. **p.m.、i.e. 在 ECDICT 里标了 cet4**：按规则它们会成为「四级」候选难词（默认难度「六级及以上」时不显示）。这是词库本身的标注，不另作特殊处理；Task 6 实测时记录一下。
11. **旧库提示**：只在 `translate` 开头打印（`render` 不查词库）。旧库下 `senses` 等释义功能不受影响，只有定级兜底不生效。
12. **实测章节**：《傲慢与偏见》`--chapters 3` = CHAPTER II（cannot ×3、addressed、can ×3 都在这章，v1.1 实测 `out/pride-v11/` 里有同一章可对比）；战时日记 `--chapters 11,17` = Day 2（a.m./p.m. 多处，v1.2 实测 `out/war-v12/` 里有同一章，当时有 8 个 m 词条）+ Day 5（短，a.m. ×3）。

---

### Task 1: 词库存牛津 3000 / 柯林斯星级，没名次的词兜底定级；释义按行、按词性挑行；旧库兼容

**Files:**
- Modify: `src/readbuddy/ecdict.py`
- Modify: `src/readbuddy/cli.py`（旧库提示）
- Modify: `tests/helpers.py`（小样本加词、`ECDICT_STARS`、`write_legacy_db`）
- Test: `tests/test_ecdict.py`、`tests/test_cli.py`

**Interfaces:**
- Produces: 常量 `COLLINS_BASIC = 2`、`COLLINS_ONE_LEVEL = 4`、`MAX_SENSE_LINES = 4`、`UPOS_TAGS: dict[str, tuple[tuple[str, ...], ...]]`。
- Produces: `Entry.oxford: int = 0`、`Entry.collins: int = 0`；`Dictionary.legacy: bool`。
- Produces: `line_tags(line: str) -> set[str]`；`best_sense(lines: list[str], upos: str) -> int`（对不上返回 0）。
- Produces: `Dictionary.senses(key, limit=MAX_SENSE_LINES) -> list[str]`；`Dictionary.dict_def(key, max_len=60) -> str`（`\n` 连接）；`Dictionary.common_def(key, upos='', max_len=40) -> str`；`Dictionary.polysemous(key) -> bool`；`short_def` 行为不变。
- Produces（测试用）：`helpers.ECDICT_STARS: dict[str, tuple[str, str]]`（word → (collins, oxford)）；`helpers.write_legacy_db(path) -> path`。
- 命令行：词库是旧版时 `translate` 开头打印 `提示：词库是旧版（缺牛津 3000 和柯林斯星级）…运行 python -m readbuddy fetch-dict 重建…`。

- [ ] **Step 1: 扩充测试用的 ECDICT 小样本**

`tests/helpers.py`：把 `ECDICT_ROWS` 的结尾

```python
    ('he is', '', '他是', '', 0, 0, ''),
    ('such a', '', '这样的', '', 0, 0, ''),
    ('to be', '', '将来的', '', 0, 0, ''),
]
```

替换为：

```python
    ('he is', '', '他是', '', 0, 0, ''),
    ('such a', '', '这样的', '', 0, 0, ''),
    ('to be', '', '将来的', '', 0, 0, ''),
    # v1.3：没有名次的词靠牛津 3000 / 柯林斯星级定级（星级见 ECDICT_STARS）；多词性的词按词性挑行；缩写；单字母
    ('cannot', '', 'aux. 无法, 不能', '', 0, 0, ''),
    ('a.m.', '', '上午, 午前', '', 0, 0, ''),
    ('e.g.', '', '举例来说', '', 0, 0, ''),
    ('U.S.', '', '美国\\n[经] 美国', '', 0, 0, ''),
    ('perchance', '', 'adv. 或许, 偶然', '', 0, 0, ''),
    ('can', 'kæn', 'vt. 装罐\\nn. 罐头, 容器\\naux. 能, 可以\\n[计] 作废字符', 'zk gk toefl', 35, 37, ''),
    ('address', "ə'dres", 'n. 住址, 演说, 举止, 灵巧, 求爱\\nvt. 发表(演说或讲话), 对付, 写地址\\n[计] 地址, 寻址',
     'zk gk cet4', 1522, 1028, 'd:addressed/p:addressed/3:addresses/i:addressing'),
    ('addressed', '', '', '', 0, 0, '0:address/1:p/1:d'),
    ('say', 'sei', 'vt. 说, 讲, 念\\nvi. 说, 讲\\nn. 意见, 发言权', 'zk gk', 32, 19, 'p:said/d:said'),
    ('house', 'haus', 'n. 房子, 住宅, 家庭, 议院\\nvt. 给…房子住', 'zk gk', 200, 210, ''),
    ('quickly', "'kwikli", 'adv. 快速地', 'zk gk', 900, 950, ''),
    ('m', '', '[计] 尾数, 主要', '', 34055, 4442, ''),
]
# 柯林斯星级、牛津 3000（只列有的）：word → (collins, oxford)
ECDICT_STARS = {'cannot': ('', '1'), 'a.m.': ('2', ''), 'e.g.': ('2', ''), 'perchance': ('1', ''), 'can': ('2', '1'),
                'address': ('4', '1'), 'say': ('5', '1'), 'house': ('5', '1')}
```

把 `write_ecdict_csv` 里的

```python
        for word, ph, tr, tag, bnc, frq, ex in ECDICT_ROWS:
            w.writerow([word, ph, '', tr, '', '', '', tag, bnc, frq, ex, '', ''])
```

替换为：

```python
        for word, ph, tr, tag, bnc, frq, ex in ECDICT_ROWS:
            collins, oxford = ECDICT_STARS.get(word, ('', ''))
            w.writerow([word, ph, '', tr, '', collins, oxford, tag, bnc, frq, ex, '', ''])


def write_legacy_db(path):
    """v1.3 之前的建库方式：没有 oxford、collins 两列（用来测旧库兼容）。"""
    import sqlite3
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT)')
    con.executemany('INSERT OR IGNORE INTO d VALUES (?,?,?,?,?,?,?,?)',
                    [(w.lower(), w, ph, tr, tag, frq, bnc, ex) for w, ph, tr, tag, bnc, frq, ex in ECDICT_ROWS])
    con.commit()
    con.close()
    return path
```

（注意 `ECDICT_ROWS` 里的 `\\n` 是两个字符的字面 `\n`，和真 ECDICT 一样。）

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `241 passed`（加词不影响已有用例）。

- [ ] **Step 2: 写失败的测试**

`tests/test_ecdict.py` 第一行 `import pytest` 后面加一行：

```python
from helpers import write_legacy_db
```

文件末尾追加：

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


def test_new_db_not_legacy(dic):
    assert not dic.legacy


def test_senses_keep_pos_lines(dic):
    assert dic.senses('can') == ['vt. 装罐', 'n. 罐头，容器', 'aux. 能，可以']     # [计] 行丢掉
    assert dic.dict_def('can') == 'vt. 装罐\nn. 罐头，容器\naux. 能，可以'
    assert dic.short_def('can') == 'vt. 装罐；n. 罐头，容器'                       # 旧的两行短释义不变
    assert dic.senses('a.m.') == ['上午，午前'] and dic.senses('zzzz') == []


def test_best_sense_by_pos():
    from readbuddy.ecdict import best_sense
    lines = ['vt. 装罐', 'n. 罐头，容器', 'aux. 能，可以']
    assert best_sense(lines, 'AUX') == 2
    assert best_sense(lines, 'NOUN') == 1
    assert best_sense(lines, 'VERB') == 0
    assert best_sense(['n. 希望', 'v. 希望，期望'], 'AUX') == 1          # 没有 aux. 行就退到 v.
    assert best_sense(['n./v. 希望'], 'VERB') == 0
    assert best_sense(lines, 'X') == 0 and best_sense(['上午'], 'NOUN') == 0 and best_sense([], 'NOUN') == 0


def test_common_def_and_polysemous(dic):
    assert dic.common_def('address', 'VERB') == 'vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧'
    assert dic.common_def('address', 'NOUN') == 'n. 住址，演说，举止，灵巧；vt. 发表(演说或讲话)，对付，写地址'
    s = dic.common_def('wordy', max_len=20)
    assert len(s) == 20 and s.endswith('…')
    assert dic.common_def('zzzz') == ''
    assert dic.polysemous('address') and dic.polysemous('universal')     # 2 行；1 行 4 个义项
    assert not dic.polysemous('truth') and not dic.polysemous('quickly') and not dic.polysemous('zzzz')
```

`tests/test_cli.py` 文件末尾追加：

```python


def test_legacy_dictionary_hint(env, capsys):
    from helpers import write_legacy_db
    tmp_path, epub = env
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '词库是旧版' not in capsys.readouterr().err
    db = tmp_path / 'data' / 'ecdict.db'
    db.unlink()
    write_legacy_db(db)
    assert cli.main(['translate', str(epub), '--dry-run']) == 0           # 旧库照样能跑
    err = capsys.readouterr().err
    assert '提示：词库是旧版' in err and 'python -m readbuddy fetch-dict' in err and '预估：' in err
```

- [ ] **Step 3: 运行，确认失败**

Run: `./dev pytest -q tests/test_ecdict.py tests/test_cli.py 2>&1 | tail -9`
Expected: `7 failed`——`test_level_fallback_oxford_collins`（cannot 现在是 7）、`test_legacy_db_uses_old_rules` / `test_new_db_not_legacy`（没有 `legacy`）、`test_senses_keep_pos_lines` / `test_common_def_and_polysemous`（没有 `senses` / `common_def`）、`test_best_sense_by_pos`（ImportError）、`test_legacy_dictionary_hint`（没有提示）。

- [ ] **Step 4: 实现 ecdict.py**

① 把

```python
# 无考试标签的词按词频（frq/bnc 取较小的非零排名）定级：(排名上限, 等级)，超出最后一档或无排名 → 超纲
FREQ_BANDS = [(3000, 0), (6000, 3), (10000, 4), (15000, 5), (25000, 6)]
```

替换为：

```python
# 无考试标签的词按词频（frq/bnc 取较小的非零排名）定级：(排名上限, 等级)，超出最后一档 → 超纲
FREQ_BANDS = [(3000, 0), (6000, 3), (10000, 4), (15000, 5), (25000, 6)]
# 既没有考试标签、也没有词频名次的词（cannot、a.m.）：牛津 3000 或柯林斯 ≥2 星算基础，柯林斯 1 星算考研
COLLINS_BASIC = 2
COLLINS_ONE_LEVEL = 4
MAX_SENSE_LINES = 4      # 本书小词典每个词头最多几行释义（每行一个词性）
# spaCy 词性 → ECDICT 词性前缀，按优先级分组：先找第一组，找不到再找下一组
UPOS_TAGS: dict[str, tuple[tuple[str, ...], ...]] = {
    'VERB': (('v.', 'vt.', 'vi.'),),
    'AUX': (('aux.',), ('v.', 'vt.', 'vi.')),
    'NOUN': (('n.',),), 'PROPN': (('n.',),),
    'ADJ': (('a.', 'adj.'),),
    'ADV': (('adv.',),),
    'ADP': (('prep.',),),
    'CCONJ': (('conj.',),), 'SCONJ': (('conj.',),),
    'PRON': (('pron.',),),
    'DET': (('art.', 'a.'),),
    'NUM': (('num.',),),
    'INTJ': (('int.', 'interj.'),),
}
```

② `Entry` 里 `exchange: str` 后面加两行：

```python
    oxford: int = 0      # 1 = 牛津 3000 核心词
    collins: int = 0     # 柯林斯星级 1~5，0 = 没有
```

③ 在 `def build_db(` 前面（`_int` 之后）插入：

```python
def _cut(s: str, max_len: int) -> str:
    return s if len(s) <= max_len else s[:max_len - 1] + '…'


def line_tags(line: str) -> set[str]:
    """一行释义开头的词性前缀（'n./v. 希望' → {'n.', 'v.'}）；没有前缀返回空集。"""
    m = _POS_RE.match(line)
    return set(m.group(1).split('/')) if m else set()


def best_sense(lines: list[str], upos: str) -> int:
    """和 spaCy 词性对得上的那一行释义的序号；都对不上（或没有词性）返回 0，即照原来的行序。"""
    for tier in UPOS_TAGS.get(upos, ()):
        for i, line in enumerate(lines):
            if line_tags(line) & set(tier):
                return i
    return 0


```

④ `build_db` 里把

```python
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT)')
    sql = ('INSERT INTO d VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(k) DO UPDATE SET word=excluded.word, '
           'phonetic=excluded.phonetic, translation=excluded.translation, tag=excluded.tag, frq=excluded.frq, '
           'bnc=excluded.bnc, exchange=excluded.exchange WHERE excluded.word = excluded.k')
```

替换为：

```python
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT, oxford INTEGER, collins INTEGER)')
    sql = ('INSERT INTO d VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(k) DO UPDATE SET word=excluded.word, '
           'phonetic=excluded.phonetic, translation=excluded.translation, tag=excluded.tag, frq=excluded.frq, '
           'bnc=excluded.bnc, exchange=excluded.exchange, oxford=excluded.oxford, collins=excluded.collins '
           'WHERE excluded.word = excluded.k')
```

并把

```python
                          _int(r['frq']), _int(r['bnc']), r['exchange'] or ''))
```

替换为：

```python
                          _int(r['frq']), _int(r['bnc']), r['exchange'] or '', _int(r.get('oxford')),
                          _int(r.get('collins'))))
```

⑤ `Dictionary.__init__` 里 `self._lock = threading.Lock()` 后面加：

```python
        cols = {r[1] for r in self.con.execute('PRAGMA table_info(d)')}
        # v1.3 之前建的库没有 oxford、collins 两列：照旧规则定级（没名次 = 超纲），由命令行提示重建
        self.legacy = not {'oxford', 'collins'} <= cols
        self._cols = ('word, phonetic, translation, tag, frq, bnc, exchange'
                      + (', 0, 0' if self.legacy else ', oxford, collins'))
```

⑥ `entry` 里把

```python
            row = self.con.execute('SELECT word, phonetic, translation, tag, frq, bnc, exchange FROM d WHERE k=?',
                                   (k,)).fetchone()
        e = None if row is None else Entry(row[0], row[1], row[2], tuple(row[3].split()), row[4], row[5], row[6])
```

替换为：

```python
            row = self.con.execute(f'SELECT {self._cols} FROM d WHERE k=?', (k,)).fetchone()
        e = None if row is None else Entry(row[0], row[1], row[2], tuple(row[3].split()), row[4], row[5], row[6],
                                           row[7] or 0, row[8] or 0)
```

⑦ `level` 的最后两行

```python
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        return freq_level(min(ranks)) if ranks else BEYOND
```

替换为：

```python
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        if ranks:
            return freq_level(min(ranks))
        if e.oxford or e.collins >= COLLINS_BASIC:
            return 0
        return COLLINS_ONE_LEVEL if e.collins == 1 else BEYOND
```

⑧ 把整个 `short_def` 方法

```python
    def short_def(self, key: str, max_len: int = 60) -> str:
        e = self.entry(key)
        if e is None:
            return ''
        lines = [x.strip() for x in re.split(r'\\n|\n', e.translation)]
        lines = [x for x in lines if x and not x.startswith('[网络]')]
        plain = [x for x in lines if not _DOMAIN_RE.match(x)]    # 专业领域行（[医] …）优先丢掉
        out = [self._compact(x) for x in (plain or lines)[:2]]
        s = '；'.join(x for x in out if x)
        return s if len(s) <= max_len else s[:max_len - 1] + '…'
```

替换为：

```python
    def senses(self, key: str, limit: int = MAX_SENSE_LINES) -> list[str]:
        """紧凑后的释义行（每行带词性前缀、最多 4 个义项），按词典原来的行序，最多 limit 行。"""
        e = self.entry(key)
        if e is None:
            return []
        lines = [x.strip() for x in re.split(r'\\n|\n', e.translation)]
        lines = [x for x in lines if x and not x.startswith('[网络]')]
        plain = [x for x in lines if not _DOMAIN_RE.match(x)]    # 专业领域行（[医] …）优先丢掉
        return [c for c in (self._compact(x) for x in (plain or lines)) if c][:limit]

    def short_def(self, key: str, max_len: int = 60) -> str:
        return _cut('；'.join(self.senses(key, limit=2)), max_len)

    def dict_def(self, key: str, max_len: int = 60) -> str:
        """本书小词典里的释义：最多 4 行（每行超长截断），用换行连接；网页弹窗按词性挑行。"""
        return '\n'.join(_cut(x, max_len) for x in self.senses(key))

    def common_def(self, key: str, upos: str = '', max_len: int = 40) -> str:
        """熟词僻义候选后面附的「常用义」：词性对得上的那一行在前，再跟原来的下一行，最多两行。"""
        lines = self.senses(key)
        if not lines:
            return ''
        i = best_sense(lines, upos)
        return _cut('；'.join(([lines[i]] + lines[:i] + lines[i + 1:])[:2]), max_len)

    def polysemous(self, key: str) -> bool:
        """有多个义项：至少 2 行释义，或者 1 行里至少 4 个义项。"""
        lines = self.senses(key)
        if len(lines) != 1:
            return len(lines) >= 2
        return len(_SENSE_SEP.split(_POS_RE.sub('', lines[0]))) // 2 + 1 >= 4
```

- [ ] **Step 5: 实现 cli.py 的旧库提示**

把

```python
def _translate(a, data: Path, dic: Dictionary) -> int:
    ranks = load_list(data / 'phrase-list.tsv')
```

替换为：

```python
def _translate(a, data: Path, dic: Dictionary) -> int:
    if dic.legacy:
        print('提示：词库是旧版（缺牛津 3000 和柯林斯星级），cannot 这类没有词频名次的词会被当成超纲；'
              '运行 python -m readbuddy fetch-dict 重建（已下载的文件不会重新下载）', file=sys.stderr)
    ranks = load_list(data / 'phrase-list.tsv')
```

- [ ] **Step 6: 运行测试**

Run: `./dev pytest -q tests/test_ecdict.py tests/test_cli.py 2>&1 | tail -1 && ./dev pytest -q 2>&1 | tail -1`
Expected: 两个文件全过；全量 `248 passed`。

- [ ] **Step 7: 提交**

```bash
git add src/readbuddy/ecdict.py src/readbuddy/cli.py tests/helpers.py tests/test_ecdict.py tests/test_cli.py
git commit -m "feat: 词库存牛津 3000 和柯林斯星级，没名次的词兜底定级；释义按行、按词性挑行；旧库提示重建

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 缩写算一个词；单字母不当候选、不成词条

**Files:**
- Modify: `src/readbuddy/model.py`（`WORD_RE`）
- Modify: `src/readbuddy/translate.py`（`candidate_words`、`make_note`）
- Test: `tests/test_model.py`、`tests/test_translate.py`、`tests/test_enrich.py`、`tests/test_render.py`

**Interfaces:**
- Consumes: Task 1 的小样本（`a.m.`、`e.g.`、`U.S.`、`m`）和 `level` 兜底（a.m. → 基础）。
- Produces: `WORD_RE` 新增缩写分支（在前）；`candidate_words` 跳过 `len(word) == 1`；`make_note` 对 `kind == 'word'` 且原文 1 个字符的返回 `None`。`enrich.finalize`、`render._words` 不用改，自动按新 `WORD_RE` 切词。

- [ ] **Step 1: 写失败的测试**

`tests/test_model.py` 文件末尾追加：

```python


def test_word_re_abbreviations():
    en = 'At 7 a.m., e.g. the U.S. army left; back by 5 p.m.'
    assert [m.group() for m in WORD_RE.finditer(en)] == ['At', 'a.m.', 'e.g.', 'the', 'U.S.', 'army', 'left',
                                                          'back', 'by', 'p.m.']
    assert [m.group() for m in WORD_RE.finditer('It ended at 6 a.m.')][-1] == 'a.m.'     # 句末的点也算进去
    assert [m.group() for m in WORD_RE.finditer('Mr. Bennet, Mr.Bennet, him.She, Ph.D., a.The')] == [
        'Mr', 'Bennet', 'Mr', 'Bennet', 'him', 'She', 'Ph', 'D', 'a', 'The']              # 只认单字母分段的缩写
```

`tests/test_translate.py` 文件末尾追加：

```python


def test_candidate_words_skip_single_letters(dic):
    en = 'At 7 a.m. the m was gone.'
    assert [w for w, _, _ in candidate_words(para('c1-p1', en), dic)] == []      # m 的词频档是六级，但单字母不算
    assert '候选难词' not in build_prompt([para('c1-p1', en)], [], {}, dic)       # a.m. 是基础词（柯林斯 2 星）


def test_make_note_drops_single_letter_word(dic):
    p = para('c1-p1', 'We left at 7 a.m. and came back.')
    assert make_note(p, NoteOut(text='m', lemma='m', kind='word', gloss='上午', level=3), [], dic) is None
    assert make_note(p, NoteOut(text='m', lemma='m', kind='word', gloss='上午', rare=True, level=3), [], dic) is None
```

`tests/test_enrich.py` 文件末尾追加：

```python


def test_finalize_abbreviation_is_one_word(dic):
    p = Para(id='c1-p1', en='We left at 7 a.m. and the U.S. army came.')
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])
    finalize(book, dic)
    assert book.dictionary['a.m.'] == ('', '上午，午前') and 'm' not in book.dictionary
    assert book.dictionary['u.s.'] == ('', '美国')
    assert p.lem == []                                    # 词头就是原文小写，不用记
```

`tests/test_render.py` 文件末尾追加：

```python


def test_render_en_abbreviation_one_word():
    en = 'We left at 7 a.m. It ended at 6 a.m.'
    h = render_en(Para(id='c1-p1', en=en, sents=[(0, 17), (18, len(en))]))
    assert h.count('<span class="w">a.m.</span>') == 2 and '>m<' not in h
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest -q tests/test_model.py tests/test_translate.py tests/test_enrich.py tests/test_render.py 2>&1 | tail -7`
Expected: `5 failed`——新加的 5 个用例（a.m. 还被拆成 a 和 m；m 是六级候选；m 词条没被丢）。

- [ ] **Step 3: 实现**

`src/readbuddy/model.py`：把

```python
# 英文单词：字母开头，可带撇号（don't、Bennet's）。连字符、数字处断开。
WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
```

替换为：

```python
# 英文单词：字母开头，可带撇号（don't、Bennet's）。连字符、数字处断开。
# 缩写（a.m.、e.g.、U.S.）算一个词：单个字母 +（点 + 单个字母）若干次 + 可选的点，后面不能紧跟字母。
WORD_RE = re.compile(r"[A-Za-z](?:\.[A-Za-z])+\.?(?![A-Za-z])|[A-Za-z]+(?:['’][A-Za-z]+)*")
```

`src/readbuddy/translate.py` 的 `candidate_words`：把

```python
        word = m.group()
        key = dic.resolve(word, lem.get(s))
        if key is None or key in seen:
```

替换为：

```python
        word = m.group()
        if len(word) == 1:
            continue                       # 单个字母（I、a、缩写拆剩的 m）不作候选
        key = dic.resolve(word, lem.get(s))
        if key is None or key in seen:
```

`make_note`：把

```python
    s, e = span
    text = p.en[s:e]
    if not _in_one_sentence(p.sents, s, e):
        return None
```

替换为：

```python
    s, e = span
    text = p.en[s:e]
    if not _in_one_sentence(p.sents, s, e):
        return None
    if n.kind == 'word' and len(text) == 1:
        return None                        # 单字母词条（AI 把 a.m. 的 m 当生词）丢掉
```

- [ ] **Step 4: 运行测试**

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `253 passed`。

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/translate.py tests/test_model.py tests/test_translate.py tests/test_enrich.py tests/test_render.py
git commit -m "feat: a.m.、e.g.、U.S. 这类缩写算一个词；单字母不当候选难词、不成词条

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: 构建时记每个词的词性；小词典多行释义；点词弹窗按词性先显示对得上的那行

**Files:**
- Modify: `src/readbuddy/model.py`（`Para.wpos`、`Para.tokpos`）
- Modify: `src/readbuddy/nlp.py`（`analyze` 写 `tokpos`）
- Modify: `src/readbuddy/enrich.py`（多行释义、`wpos`）
- Modify: `src/readbuddy/render.py`（`sense_marks`、`_words`、`render_en`、`chapter_html`）
- Modify: `src/readbuddy/assets/reader.js`（`wordHtml`）
- Test: `tests/test_nlp.py`、`tests/test_enrich.py`、`tests/test_render.py`

**Interfaces:**
- Consumes: Task 1 的 `best_sense`、`Dictionary.dict_def`。
- Produces: `Para.wpos: list[tuple[int, str]] = []`（[单词起始偏移, spaCy 词性]，写进 book.json）；`Para.tokpos: list[tuple[int, str]]`（`exclude=True`，[词起始偏移, spaCy 词性]，所有以字母开头的 token）。
- Produces: `book.dictionary[key] = (音标, dict_def(key))`。
- Produces: `render.sense_marks(p: Para, dictionary: Mapping[str, tuple[str, str]]) -> dict[int, int]`；`_words(..., sense: dict[int, int] | None = None)`；`render_en(p, targets=None, dictionary=None)`；`.w` 上的 `data-s="{行号}"`（只在行号 ≠ 0 时有）。
- `reader.js`：`wordHtml` 把 `d[1]` 按 `\n` 分行，`data-s` 指的那行挪到最前，最多显示 3 行，每行一个 `<div>`。

- [ ] **Step 1: 写失败的测试**

`tests/test_nlp.py` 文件末尾追加：

```python


def test_tokpos_records_pos_by_word_start():
    en = 'I can go at 7 a.m. You cannot.'
    book = make(en)
    analyze(book)
    p = book.chapters[0].paras[0]
    tp = dict(p.tokpos)
    assert tp[en.index('can')] == 'AUX' and tp[en.index('go')] == 'VERB'
    assert en.index('a.m.') in tp and en.index('7') not in tp          # 缩写整体一个词；数字、标点不记
    assert tp[en.index('cannot')] == 'AUX'                             # spaCy 拆成 can + not，按起始偏移对上
    assert 'tokpos' not in p.model_dump_json()                         # 只在构建时用，不写进 book.json
```

`tests/test_enrich.py` 文件末尾追加：

```python


def test_finalize_multiline_defs_and_wpos(dic):
    en = 'I can open a can.'
    s1, s2 = en.index('can'), en.rindex('can')
    p = Para(id='c1-p1', en=en, tokpos=[(0, 'PRON'), (s1, 'AUX'), (en.index('open'), 'VERB'), (s2, 'NOUN')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])
    finalize(book, dic)
    assert book.dictionary['can'] == ('/kæn/', 'vt. 装罐\nn. 罐头，容器\naux. 能，可以')
    assert p.wpos == [(s1, 'AUX'), (s2, 'NOUN')]      # 第一行（vt.）本来就对得上的不记；没有词性的不记


def test_finalize_without_tokpos_records_nothing(dic):
    p = Para(id='c1-p1', en='I can go.')
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])
    finalize(book, dic)
    assert p.wpos == []
```

`tests/test_render.py` 文件末尾追加：

```python


def _can_book(wpos):
    en = 'I can open a can.'
    p = Para(id='c1-p1', en=en, zh='我能打开一个罐头。', sents=[(0, len(en))], wpos=wpos, status='ok')
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])],
                dictionary={'can': ('/kæn/', 'vt. 装罐\nn. 罐头，容器\naux. 能，可以'), 'open': ('', 'vt. 打开')}), en


def test_render_word_sense_index(tmp_path):
    book, en = _can_book([(2, 'AUX'), (13, 'NOUN')])
    h = render_en(book.chapters[0].paras[0], None, book.dictionary)
    assert '<span class="w" data-s="2">can</span>' in h and '<span class="w" data-s="1">can</span>' in h
    assert '<span class="w">open</span>' in h
    assert 'data-s' not in render_en(book.chapters[0].paras[0])                  # 不给词典就不挑行
    render_book(book, tmp_path, 't')
    assert 'data-s="2"' in (tmp_path / 'c1.html').read_text('utf-8')
    dict_js = (tmp_path / 'assets/dict.js').read_text('utf-8')
    assert '"can":["/kæn/","vt. 装罐\\nn. 罐头，容器\\naux. 能，可以"]' in dict_js        # 换行在 JSON 里转义，file:// 照常加载


def test_old_book_json_without_wpos_renders_as_before(tmp_path):
    old = ('{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "I can go.", '
           '"sents": [[0, 9]]}]}], "dictionary": {"can": ["/kæn/", "vt. 装罐；n. 罐头，容器"]}}')
    (tmp_path / 'book.json').write_text(old, encoding='utf-8')
    book = Book.load(tmp_path / 'book.json')
    assert book.chapters[0].paras[0].wpos == []
    render_book(book, tmp_path, 't')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert '<span class="w">can</span>' in c1 and 'data-s' not in c1


def test_reader_word_popup_orders_senses():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    assert "split('\\n')" in js and 'w.dataset.s' in js and 'lines.slice(0, 3)' in js and 'esc(x)' in js
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest -q tests/test_nlp.py tests/test_enrich.py tests/test_render.py 2>&1 | tail -8`
Expected: `6 failed`——新加的 6 个用例（`Para` 没有 `tokpos` / `wpos`，`render_en` 不收第三个参数，小词典还是两行 `；` 连接，reader.js 没有分行）。

- [ ] **Step 3: 实现 model.py 和 nlp.py**

`src/readbuddy/model.py` 的 `Para`：把

```python
    lem: list[tuple[int, str]] = []     # [单词起始偏移, 词典词头]，只记和原文小写不同的
```

替换为：

```python
    lem: list[tuple[int, str]] = []     # [单词起始偏移, 词典词头]，只记和原文小写不同的
    wpos: list[tuple[int, str]] = []    # [单词起始偏移, spaCy 词性]，只记词性能让弹窗换一行释义打头的（can 作 AUX）
```

把

```python
    phrases: list[PhraseCand] = Field(default_factory=list, exclude=True)   # 候选短语，nlp.analyze 填
```

替换为：

```python
    phrases: list[PhraseCand] = Field(default_factory=list, exclude=True)   # 候选短语，nlp.analyze 填
    tokpos: list[tuple[int, str]] = Field(default_factory=list, exclude=True)   # [词起始偏移, spaCy 词性]，nlp.analyze 填
```

`src/readbuddy/nlp.py` 的 `analyze`：docstring 改为

```python
    """给每个文字段写入 sents、lem、tokpos（给了 phrases 时还写入候选短语 p.phrases），并返回专名候选（带称谓，如 Mr. Bennet）。"""
```

并把

```python
        p.lem = [(t.idx, t.lemma_.lower()) for t in doc if t.is_alpha and t.lemma_.lower() != t.lower_]
```

替换为：

```python
        p.lem = [(t.idx, t.lemma_.lower()) for t in doc if t.is_alpha and t.lemma_.lower() != t.lower_]
        p.tokpos = [(t.idx, t.pos_) for t in doc if t.text[:1].isalpha()]     # 含 a.m. 这类整体成词的缩写
```

- [ ] **Step 4: 实现 enrich.py（整个文件替换）**

```python
"""④ 把正文每个单词解析成词典词头，并收集本书小词典（网页点词查义用）。"""
from __future__ import annotations

from .ecdict import Dictionary, best_sense
from .model import WORD_RE, Book


def finalize(book: Book, dic: Dictionary) -> None:
    """写入 p.lem（词头）、p.wpos（词性能让弹窗换一行释义打头的词）和 book.dictionary（每词最多 4 行释义）。"""
    d: dict[str, tuple[str, str]] = {}
    for ch in book.chapters:
        for p in ch.paras:
            if p.kind != 'text':
                continue
            lem, tokpos = dict(p.lem), dict(p.tokpos)
            new: list[tuple[int, str]] = []
            wpos: list[tuple[int, str]] = []
            for m in WORD_RE.finditer(p.en):
                s, w = m.start(), m.group()
                key = dic.resolve(w, lem.get(s))
                if key is None:
                    continue
                if key != w.lower():
                    new.append((s, key))
                if key not in d:
                    d[key] = (dic.phonetic(key), dic.dict_def(key))
                upos = tokpos.get(s, '')
                if upos and best_sense(d[key][1].split('\n'), upos):
                    wpos.append((s, upos))
            p.lem, p.wpos = new, wpos
    book.dictionary = d
```

- [ ] **Step 5: 实现 render.py**

① 导入：把

```python
import html
import json
from collections.abc import Container
```

替换为：

```python
import html
import json
import re
from collections.abc import Container, Mapping
```

把 `from .ecdict import LEVEL_NAMES` 替换为 `from .ecdict import LEVEL_NAMES, best_sense`。

② 把整个 `_words` 函数

```python
def _words(en: str, a: int, b: int, lem: dict[int, str], after_mark: bool = False) -> str:
    """把 [a, b) 里的词包成可点的 .w。after_mark：紧跟在专名/词条后面，开头的 ’s 是所有格，不单独成词。"""
    out, pos = [], a
    for m in WORD_RE.finditer(en, a, b):
        if after_mark and m.start() == a + 1 and en[a] in "'’" and m.group() == 's':
            continue
        out.append(esc(en[pos:m.start()]))
        k = lem.get(m.start())
        dl = f' data-l="{esc(k)}"' if k else ''
        out.append(f'<span class="w"{dl}>{m.group()}</span>')
        pos = m.end()
    out.append(esc(en[pos:b]))
    return ''.join(out)
```

替换为：

```python
def _words(en: str, a: int, b: int, lem: dict[int, str], after_mark: bool = False,
           sense: dict[int, int] | None = None) -> str:
    """把 [a, b) 里的词包成可点的 .w。after_mark：紧跟在专名/词条后面，开头的 ’s 是所有格，不单独成词。
    sense：单词起始偏移 → 弹窗里先显示第几行释义（data-s，没有就按原来的行序）。"""
    out, pos = [], a
    for m in WORD_RE.finditer(en, a, b):
        if after_mark and m.start() == a + 1 and en[a] in "'’" and m.group() == 's':
            continue
        out.append(esc(en[pos:m.start()]))
        k = lem.get(m.start())
        dl = f' data-l="{esc(k)}"' if k else ''
        si = (sense or {}).get(m.start())
        ds = f' data-s="{si}"' if si else ''
        out.append(f'<span class="w"{dl}{ds}>{m.group()}</span>')
        pos = m.end()
    out.append(esc(en[pos:b]))
    return ''.join(out)


def sense_marks(p: Para, dictionary: Mapping[str, tuple[str, str]]) -> dict[int, int]:
    """按 p.wpos（单词的 spaCy 词性）算出弹窗先显示第几行释义；词头的找法和 reader.js 的 wordHtml 一致。"""
    lem, out = dict(p.lem), {}
    for s, upos in p.wpos:
        m = WORD_RE.match(p.en, s)
        if m is None:
            continue
        low = m.group().lower()
        key = lem.get(s) or (low if low in dictionary else re.sub(r"['’]s$", '', low))
        if key in dictionary:
            i = best_sense(dictionary[key][1].split('\n'), upos)
            if i:
                out[s] = i
    return out
```

（`m.group()` 只含字母、撇号和点，原样输出和以前一致。）

③ 把

```python
def render_en(p: Para, targets: Container[str] | None = None) -> str:
    """targets：网页里有的段落 id（脚注弹窗要从那里取注释）；None 表示不检查。"""
    en, lem = p.en, dict(p.lem)
```

替换为：

```python
def render_en(p: Para, targets: Container[str] | None = None,
              dictionary: Mapping[str, tuple[str, str]] | None = None) -> str:
    """targets：网页里有的段落 id（脚注弹窗要从那里取注释）；None 表示不检查。
    dictionary：本书小词典（按词性挑弹窗第一行释义用）；None 表示不挑。"""
    en, lem = p.en, dict(p.lem)
    sense = sense_marks(p, dictionary) if dictionary else {}
```

④ `render_en` 里三处 `_words(...)` 调用都加上 `sense=sense`：

```python
                    out.append(_words(en, cur, max(s, cur), lem, after_mark=cur != ss, sense=sense))
```
```python
            out.append(_words(en, cur, s, lem, after_mark=cur != ss, sense=sense))
```
```python
        out.append(_words(en, cur, se, lem, after_mark=cur != ss, sense=sense))
```

⑤ `chapter_html` 里把 `{back}{render_en(p, paras)}</p>` 替换为 `{back}{render_en(p, paras, book.dictionary)}</p>`。

- [ ] **Step 6: 实现 reader.js**

`wordHtml` 里把

```js
    const d = has(DICT, key) ? DICT[key] : null;
    return d
      ? `<div class="hw" lang="en">${esc(key)}<span class="ph">${esc(d[0])}</span></div><div>${esc(d[1])}</div><div class="src">词典 · ECDICT</div>`
      : `<div class="hw" lang="en">${esc(raw)}</div><div class="src">词典里没有这个词</div>`;
```

替换为：

```js
    const d = has(DICT, key) ? DICT[key] : null;
    if (!d) return `<div class="hw" lang="en">${esc(raw)}</div><div class="src">词典里没有这个词</div>`;
    // 释义一行一个词性；data-s = 和这个词在句中词性对得上的那一行，放到最前面，最多显示 3 行
    let lines = String(d[1] ?? '').split('\n');
    const s = +(w.dataset.s || 0);
    if (s > 0 && s < lines.length) lines = [lines[s], ...lines.slice(0, s), ...lines.slice(s + 1)];
    return `<div class="hw" lang="en">${esc(key)}<span class="ph">${esc(d[0])}</span></div>`
      + lines.slice(0, 3).map(x => `<div>${esc(x)}</div>`).join('') + '<div class="src">词典 · ECDICT</div>';
```

（旧 book.json 的释义没有 `\n`，就是一行，弹窗和以前一样。）

- [ ] **Step 7: 运行测试**

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `259 passed`。

- [ ] **Step 8: 浏览器里核对弹窗（file://）**

```bash
mkdir -p out/sense-check
cat > out/sense-check/make.py <<'EOF'
"""造一页：两个 can（AUX、NOUN），自动依次点开，把两次弹窗的内容写到 body 的 data-r 上。"""
from readbuddy.model import Book, Chapter, Para
from readbuddy.render import render_book

en = 'I can open a can.'
p = Para(id='c1-p1', en=en, zh='我能打开一个罐头。', sents=[(0, len(en))], wpos=[(2, 'AUX'), (13, 'NOUN')], status='ok')
b = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])],
         dictionary={'can': ('/kæn/', 'vt. 装罐\nn. 罐头，容器\naux. 能，可以\nn. 第四行')})
render_book(b, 'out/sense-check', 't')
h = open('out/sense-check/c1.html', encoding='utf-8').read()
h = h.replace('</body>', '<script>const ws=document.querySelectorAll(".w");ws[1].click();'
              'const a=document.getElementById("pop").innerHTML;ws[ws.length-1].click();'
              'document.body.dataset.r=a+" ||| "+document.getElementById("pop").innerHTML;</script></body>')
open('out/sense-check/c1.html', 'w', encoding='utf-8').write(h)
EOF
./dev python out/sense-check/make.py
./dev chromium --headless=new --no-sandbox --disable-gpu --dump-dom out/sense-check/c1.html 2>/dev/null | grep -o 'data-r="[^"]*"'
```
Expected: 输出一行 `data-r="…"`（弹窗 HTML 被转义成 `&lt;div&gt;…`）：`|||` 前面是情态动词 can 的弹窗，三个释义 `<div>` 依次是 `aux. 能，可以`、`vt. 装罐`、`n. 罐头，容器`；`|||` 后面是名词 can 的弹窗，依次是 `n. 罐头，容器`、`vt. 装罐`、`aux. 能，可以`；两个都没有「第四行」（最多 3 行），结尾都是 `词典 · ECDICT`。（`out/` 不进仓库。）

- [ ] **Step 9: 提交**

```bash
git add src/readbuddy/model.py src/readbuddy/nlp.py src/readbuddy/enrich.py src/readbuddy/render.py src/readbuddy/assets/reader.js tests/test_nlp.py tests/test_enrich.py tests/test_render.py
git commit -m "feat: 小词典每词最多 4 行释义；构建时记词性，点词弹窗先显示词性对得上的那行

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: 熟词僻义候选写进提示词

**Files:**
- Modify: `src/readbuddy/translate.py`（`MAX_RARE`、`RARE_UPOS`、`SYSTEM`、`rare_candidates`、`build_prompt`）
- Test: `tests/test_translate.py`

**Interfaces:**
- Consumes: Task 1 的 `Dictionary.level`（0~1）、`polysemous`、`common_def`；Task 3 的 `Para.tokpos`。
- Produces: `MAX_RARE = 12`、`RARE_UPOS = ('VERB', 'NOUN', 'ADJ', 'ADV')`；`rare_candidates(p: Para, dic: Dictionary, phrases: list[PhraseCand] | None = None, limit: int = MAX_RARE) -> list[tuple[str, str, str]]`（原文形式, 词头, 常用义）。
- 提示词：每段在「候选短语」行后面（有候选时）加一行 `熟词僻义候选：addressed（常用：vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧），said（常用：…）`。
- `SYSTEM`：「每段的 notes 包括四部分」，新的第 3 条讲熟词僻义候选怎么判断，原第 3 条（你补充的）改为第 4 条。

- [ ] **Step 1: 写失败的测试**

`tests/test_translate.py` 开头的导入

```python
from readbuddy.translate import (SYSTEM, BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt,
                                 candidate_words, is_suspect, make_batches, make_note, place_notes, translate_book)
```

替换为：

```python
from readbuddy.translate import (SYSTEM, BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt,
                                 candidate_words, is_suspect, make_batches, make_note, place_notes, rare_candidates,
                                 translate_book)
```

文件末尾追加：

```python


RARE_EN = 'He addressed her quickly in the universal house, and said so.'


def rare_para(**kw):
    en = RARE_EN
    pos = [('He', 'PRON'), ('addressed', 'VERB'), ('her', 'PRON'), ('quickly', 'ADV'), ('in', 'ADP'), ('the', 'DET'),
           ('universal', 'ADJ'), ('house', 'NOUN'), ('and', 'CCONJ'), ('said', 'VERB'), ('so', 'ADV')]
    return para('c1-p1', en, lem=[(en.index('addressed'), 'address'), (en.index('said'), 'say')],
                tokpos=[(en.index(w), u) for w, u in pos], **kw)


def test_rare_candidates_selection_and_order(dic):
    got = rare_candidates(rare_para(), dic)
    assert [(w, k) for w, k, _ in got] == [('addressed', 'address'), ('said', 'say'), ('house', 'house'),
                                           ('universal', 'universal')]       # 动词 → 名词 → 形容词；quickly 只有一个义项
    assert got[0][2] == 'vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧'   # 词性对得上的那行在前
    assert [w for w, _, _ in rare_candidates(rare_para(), dic, limit=2)] == ['addressed', 'said']
    assert rare_candidates(para('c1-p1', RARE_EN), dic) == []                # 没有词性信息 → 不列


def test_rare_candidates_exclusions(dic):
    en = RARE_EN
    p = rare_para(names=[NameRef(text='house', start=en.index('house'), ref='house')],
                  phrases=[PhraseCand(start=en.index('said'), end=en.index('said') + 7, lemma='say so', src='ecdict')])
    assert [w for w, _, _ in rare_candidates(p, dic)] == ['addressed', 'universal']   # 专名、候选短语里的词不算
    en2 = 'The house and the house, a can.'
    p2 = para('c1-p1', en2, tokpos=[(en2.index('house'), 'NOUN'), (en2.rindex('house'), 'NOUN'),
                                    (en2.index('can'), 'NOUN')])
    assert [w for w, _, _ in rare_candidates(p2, dic)] == ['house', 'can']        # 按词头去重


def test_build_prompt_lists_rare_candidates(dic):
    s = build_prompt([rare_para()], [], {}, dic)
    assert ('熟词僻义候选：addressed（常用：vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧），'
            'said（常用：vt. 说，讲，念；vi. 说，讲），house（常用：n. 房子，住宅，家庭，议院；vt. 给…房子住），'
            'universal（常用：a. 宇宙的，全世界的，普遍的，一般的）') in s
    assert s == build_prompt([rare_para()], [], {}, dic)                         # 确定性：缓存键稳定
    assert '熟词僻义候选' not in build_prompt([para('c1-p1', RARE_EN)], [], {}, dic)


def test_system_prompt_explains_rare_candidates():
    assert '熟词僻义候选' in SYSTEM and 'rare=true' in SYSTEM and '四部分' in SYSTEM
    assert '是常用义的，什么都不用输出' in SYSTEM


def test_rare_note_from_candidate_kept(dic):
    p = rare_para()
    n = make_note(p, NoteOut(text='addressed', lemma='address', kind='word', gloss='对…说话', rare=True, level=4),
                  [], dic)
    assert n.rare and n.level == 4 and n.lemma == 'address'
```

（上限 12 用 `limit` 参数测：小样本里凑不出 13 个多义基础词。`can` 作 NOUN 时是候选；作 AUX 时不是——AUX 不在 `RARE_UPOS` 里。）

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest -q tests/test_translate.py 2>&1 | tail -3`
Expected: 收集阶段报错 `ImportError: cannot import name 'rare_candidates'`（`1 error`）。

- [ ] **Step 3: 实现**

① 常量：把

```python
MIN_NOTE_LEVEL = 2
```

替换为：

```python
MIN_NOTE_LEVEL = 2
MAX_RARE = 12                                  # 每段最多几个熟词僻义候选
RARE_UPOS = ('VERB', 'NOUN', 'ADJ', 'ADV')     # 熟词僻义候选只看实词，按这个顺序排（动词优先）
```

② `SYSTEM`：把 `【词条 notes】每段的 notes 包括三部分：` 替换为 `【词条 notes】每段的 notes 包括四部分：`；再把

```
3. 你补充的（每段 0~3 条）：
   - 候选里没有的短语、习语、固定搭配：kind=phrase，text 必须是原文里逐字出现的片段（如 putting down roots），lemma 写原形（put down roots）。文学化、有时代感的表达（如 chaise and four、I dare say）是补充的重点；
   - 常见词在这里的生僻用法（如 let=出租、return=回答）：kind=word，rare=true。
```

替换为：

```
3. 程序列出的「熟词僻义候选」（写法：原文里的样子（常用：词典里的常用义））：逐个判断这个词在本句里用的是不是常用义。是常用义的，什么都不用输出；不是的（例如 addressed her 是「对她说话」，不是「发表演说」），作为熟词僻义词条输出：kind=word，rare=true，text 照抄原文，lemma 用原形，gloss 写语境释义，并按下面的标准给 level。
4. 你补充的（每段 0~3 条）：
   - 候选里没有的短语、习语、固定搭配：kind=phrase，text 必须是原文里逐字出现的片段（如 putting down roots），lemma 写原形（put down roots）。文学化、有时代感的表达（如 chaise and four、I dare say）是补充的重点；
   - 熟词僻义候选以外、常见词在这里的生僻用法（如 let=出租、return=回答）：kind=word，rare=true。
```

（后面「短语和熟词僻义要给 level 表示难度，标准如下：2=四级…7=超纲」不变，所以第 3 条说「按下面的标准给 level」。）

③ 在 `def phrase_label(` 前面插入：

```python
def rare_candidates(p: Para, dic: Dictionary, phrases: list[PhraseCand] | None = None,
                    limit: int = MAX_RARE) -> list[tuple[str, str, str]]:
    """熟词僻义候选（原文形式, 词典词头, 常用义）：基础级（0~1）的实词（动词、名词、形容词、副词），在 ECDICT 里
    有多个义项；专名、候选短语里的词不算（候选难词是四级及以上，和这里天然不重叠）。按词头去重，
    动词、名词、形容词、副词依次排、同类按出现先后，最多 limit 个。没有词性信息（p.tokpos 为空）时返回空表。
    phrases：本段的候选短语（select_phrases 的结果），不给就现算。"""
    tokpos = dict(p.tokpos)
    if not tokpos:
        return []
    lem = dict(p.lem)
    phrases = select_phrases(p) if phrases is None else phrases
    skip = [(r.start, r.start + len(r.text)) for r in p.names] + [(c.start, c.end) for c in phrases]
    seen: set[str] = set()
    found: list[tuple[int, int, str, str, str]] = []
    for m in WORD_RE.finditer(p.en):
        s, word = m.start(), m.group()
        upos = tokpos.get(s, '')
        if upos not in RARE_UPOS or len(word) == 1 or any(a <= s < b for a, b in skip):
            continue
        key = dic.resolve(word, lem.get(s))
        if key is None or key in seen or dic.level(key) > 1 or not dic.polysemous(key):
            continue
        seen.add(key)
        found.append((RARE_UPOS.index(upos), s, word, key, upos))
    found.sort(key=lambda x: (x[0], x[1]))
    return [(w, k, dic.common_def(k, u)) for _, _, w, k, u in found[:limit]]


```

④ `build_prompt` 里把

```python
        phrases = select_phrases(p)
        if phrases:
            lines.append('候选短语：' + '，'.join(phrase_label(p.en, c) for c in phrases))
```

替换为：

```python
        phrases = select_phrases(p)
        if phrases:
            lines.append('候选短语：' + '，'.join(phrase_label(p.en, c) for c in phrases))
        rare = rare_candidates(p, dic, phrases)
        if rare:
            lines.append('熟词僻义候选：' + '，'.join(f'{w}（常用：{d}）' for w, _, d in rare))
```

- [ ] **Step 4: 运行测试**

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `264 passed`（已有的提示词用例都没有 `tokpos`，提示词不变）。

- [ ] **Step 5: 提交**

```bash
git add src/readbuddy/translate.py tests/test_translate.py
git commit -m "feat: 程序列出熟词僻义候选（基础级多义实词，每段最多 12 个），AI 逐个判断是不是常用义

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: 费用预估用实测校准，算上轻量模型，显示 ±30% 区间

**Files:**
- Modify: `src/readbuddy/cost.py`（整个文件替换）
- Modify: `src/readbuddy/cli.py`（`print_estimate`、调用 `estimate` 的地方）
- Test: `tests/test_cost.py`（整个文件替换）、`tests/test_cli.py`

**Interfaces:**
- Produces: `estimate(book: Book, settings: LLMSettings, names: int = 0, titles: int = 0) -> dict`，返回键：`chapters`、`paragraphs`、`chars`、`batches`、`light_calls`、`input_tokens`、`output_tokens`、`model`、`model_light`、`cost_usd`、`cost_low`、`cost_high`（后三个在重模型没有价目时都是 `None`）。
- Produces: 常量 `IN_PER_KCHAR = 1310`、`RARE_IN_PER_KCHAR = 940`、`OUT_PER_KCHAR = 2080`、`RARE_OUT_PER_KCHAR = 210`、`SYSTEM_TOKENS = 2200`、`NAME_IN = 37`、`NAME_OUT = 59`、`TITLE_IN = 12`、`TITLE_OUT = 15`、`LIGHT_CALL_IN = 1200`、`SPREAD = 0.3`。
- 命令行预估行：`预估：1 章 / 28 段 / 4,255 字符 / 6 批；输入约 40,650、输出约 30,335 tokens；模型 claude-sonnet-5-5（术语表和章节标题用 claude-haiku-5-5，4 次），约 $0.10~$0.18`。

**系数怎么来的**（两次实测都用默认模型：重 `claude-sonnet-5-5` $2/$10、轻 `claude-haiku-5-5` $0.10/$0.50 每百万 token；`usage` 是两种模型的合计，下面先把轻量模型拆出去）：

| | v1.1 傲慢与偏见 c2–c3 | v1.2 战时日记 c6/11/19/60 |
|---|---|---|
| 英文字符 / 段 / 批 | 8,776 / 66 / 14 | 28,387 / 204 / 43 |
| 调用次数 | 18 = 14 批 + 3 批专名 + 1 次标题 | 47 = 43 批 + 3 批专名 + 1 次标题 |
| input / output | 35,493 / 43,347 | 48,054 / 73,723 |
| cache_write / cache_read | 4,914 / 26,452 | 9,600 / 82,558 |
| 实际费用 | $0.2458 | $0.7065 |
| 全书专名候选 / 标题（含副标题） | 333 / 63 | 309 / 77 |

1. **系统提示（只有重模型走缓存）**：(4,914 + 26,452) / 14 = 2,240；(9,600 + 82,558) / 43 = 2,143 → `SYSTEM_TOKENS = 2200`。写缓存 4,914 / 2,240 ≈ 2.2 次（2 章）、9,600 / 2,143 ≈ 4.5 次（4 章）→ 写入次数 ≈ 同时在翻的章数 = `min(章数, 并发数, 批数)`。
2. **轻量模型输入**：专名候选行（`候选 ｜ 次数 ｜ 例句`）按真书算出的字符折 token（英文 4 字符 1 token、中文 1 字 1 token）：傲慢与偏见 15,537、战时日记 8,164 → 合计 23,701 / 642 个候选 = 36.9 → `NAME_IN = 37`。每次调用的系统提示 + 输出格式不走缓存，按约 1,200 估（专名系统提示约 300；输出格式约 900 = 重模型缓存的 2,200 − 正文系统提示约 1,300）→ `LIGHT_CALL_IN = 1200`。标题每个约 12 → `TITLE_IN = 12`。所以轻量输入 Li：傲慢 15,537 + 4×1,200 + 63×12 = **21,093**；战时 8,164 + 4,800 + 77×12 = **13,888**。
3. **重模型正文输入** Hi = input − Li：傲慢 35,493 − 21,093 = 14,400（1,641 / 千字符）；战时 48,054 − 13,888 = 34,166（1,204 / 千字符）。两次合并：(14,400 + 34,166) / (8.776 + 28.387) = 48,566 / 37.163 = 1,307 → `IN_PER_KCHAR = 1310`。（傲慢与偏见对话多、段短，每千字符的候选和上文更多，所以偏高；输入只占费用约 1/5，合并值够用。）
4. **用费用把输出拆开**：去掉缓存部分（写 1.25 倍、读 0.1 倍）后，剩下 = 2·Hi + 0.1·Li + 10·Ho + 0.5·Lo（单位 $/百万），且 Ho + Lo = output。
   - 傲慢：缓存 (4,914×1.25 + 26,452×0.1)×2 / 1e6 = $0.017575，剩 $0.228225 → 228,225 = 2×14,400 + 0.1×21,093 + 10×(43,347 − Lo) + 0.5·Lo → 9.5·Lo = 236,155 → **Lo = 24,858，Ho = 18,489**（2,107 / 千字符）。
   - 战时：缓存 (9,600×1.25 + 82,558×0.1)×2 / 1e6 = $0.040512，剩 $0.665988 → 9.5·Lo = 140,963 → **Lo = 14,838，Ho = 58,885**（2,074 / 千字符）。
   - 合并：(18,489 + 58,885) / 37.163 = 2,082 → `OUT_PER_KCHAR = 2080`（两次只差 1.6%，这个系数最稳）。
   - 轻量输出减去标题（每个约 15 → `TITLE_OUT = 15`）后按专名分摊：(24,858 − 945 + 14,838 − 1,155) / 642 = 58.6 → `NAME_OUT = 59`（含 haiku 的思考 token）。
5. **v1.3 新增的熟词僻义候选**（不在两次实测里）：用新代码在同样的章节上算候选行：傲慢 8,550 token、战时 26,277 token → 34,827 / 37.163 = 937 → `RARE_IN_PER_KCHAR = 940`（每段约 4.7 个候选、约 130 token）。输出按每千字符约 7 段、每段约半条熟词僻义词条（约 30 token）估 → `RARE_OUT_PER_KCHAR = 210`；Task 6 实测后核对。
6. **回代检验**（不含第 5 条，即和实测时同样的提示词）：傲慢 $0.23（实际 $0.2458，−6%）、战时 $0.72（实际 $0.7065，+2%）；旧公式分别是 $0.10、$0.33。加上第 5 条后同样章节是 $0.27、$0.83（+16%，在规格估的 10%~20% 里）；全本《傲慢与偏见》约 $13.80~$25.64。

- [ ] **Step 1: 写失败的测试**

`tests/test_cost.py` 整个文件替换为：

```python
from readbuddy.cost import estimate
from readbuddy.llm import LLMSettings
from readbuddy.model import Book, Chapter, Para


def _book():
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='a' * 4000),
                                                                       Para(id='c1-p2', kind='image', src='x')])])


def test_estimate():
    e = estimate(_book(), LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'),
                 names=120, titles=10)
    assert e['chars'] == 4000 and e['paragraphs'] == 1 and e['batches'] == 1
    assert e['light_calls'] == 2 and e['model_light'] == 'claude-haiku-5-5'      # 术语表 1 批 + 标题 1 次
    heavy_in, heavy_out = 4 * (1310 + 940), 4 * (2080 + 210)                     # 每千字符：正文 + 熟词僻义候选
    light_in, light_out = 120 * 37 + 10 * 12 + 2 * 1200, 120 * 59 + 10 * 15
    assert e['input_tokens'] == heavy_in + 2200 + light_in                      # 一批：系统提示写一次缓存
    assert e['output_tokens'] == heavy_out + light_out
    cost = ((heavy_in + 2200 * 1.25) * 2.0 + heavy_out * 10.0 + light_in * 0.10 + light_out * 0.50) / 1e6
    assert e['cost_usd'] == round(cost, 2) == 0.12
    assert (e['cost_low'], e['cost_high']) == (round(cost * 0.7, 2), round(cost * 1.3, 2)) == (0.08, 0.16)


def test_estimate_cache_reads_and_unknown_prices():
    paras = [Para(id=f'c1-p{i}', en='b' * 1500) for i in range(4)]                 # 每批最多 1800 字符 → 4 批
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=paras)])
    e = estimate(book, LLMSettings(model_heavy='claude-sonnet-5-5', model_light='no-such-model'))
    assert e['batches'] == 4 and e['light_calls'] == 0
    assert e['input_tokens'] == int(6 * (1310 + 940)) + 4 * 2200                 # 1 次写缓存 + 3 次读缓存
    assert e['cost_usd'] is not None                                             # 轻量模型没价目：按 0 计
    none = estimate(book, LLMSettings(provider='openai', model_heavy='deepseek-x'))
    assert none['cost_usd'] is None and none['cost_low'] is None and none['cost_high'] is None
```

`tests/test_cli.py` 文件末尾追加：

```python


def test_dry_run_estimate_shows_range_and_light_model(env, monkeypatch, capsys):
    tmp_path, epub = env
    for k in ('READBUDDY_LLM_PROVIDER', 'READBUDDY_LLM_MODEL_HEAVY', 'READBUDDY_LLM_MODEL_LIGHT'):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    line = next(x for x in capsys.readouterr().err.splitlines() if x.startswith('预估：'))
    assert re.search(r'约 \$\d+\.\d\d~\$\d+\.\d\d$', line)
    assert '术语表和章节标题用 claude-haiku-5-5，2 次' in line          # 1 批专名候选 + 1 次标题
```

- [ ] **Step 2: 运行，确认失败**

Run: `./dev pytest -q tests/test_cost.py tests/test_cli.py 2>&1 | tail -5`
Expected: `3 failed`——两个费用用例（`estimate` 不收 `names`）和 `test_dry_run_estimate_shows_range_and_light_model`。

- [ ] **Step 3: 实现 cost.py（整个文件替换）**

```python
"""开跑前的费用预估（粗估，只为让人心里有数；走中转时以中转计费为准）。

系数来自两次实测：v1.1《傲慢与偏见》第 2~3 章（8,776 字符，$0.25）和 v1.2 战时日记第 6、11、19、60 章
（28,387 字符，$0.71），推算过程见 docs/superpowers/plans/2026-12-20-readbuddy-v1.3-lookup.md 的 Task 5。
"""
from __future__ import annotations

import math

from .glossary import CHUNK
from .llm import LLMSettings, price_of
from .model import Book
from .translate import make_batches

IN_PER_KCHAR = 1310          # 正文每千个英文字符的输入 token：原文、上文、术语表、候选难词和短语（不含系统提示）
RARE_IN_PER_KCHAR = 940      # 熟词僻义候选行（v1.3 新增；实测每段约 4.7 个候选、约 130 token）
OUT_PER_KCHAR = 2080         # 正文每千个英文字符的输出 token：译文、词条、重点表达（含模型思考）
RARE_OUT_PER_KCHAR = 210     # 熟词僻义词条（估：每千字符约 7 段，每段约半条、30 token）
SYSTEM_TOKENS = 2200         # 每批的系统提示（含输出格式），走提示缓存：写入按 1.25 倍、读取按 0.1 倍计
NAME_IN, NAME_OUT = 37, 59   # 轻量模型 · 术语表：每个专名候选的输入、输出 token
TITLE_IN, TITLE_OUT = 12, 15  # 轻量模型 · 章节标题（含副标题）：每个标题的输入、输出 token
LIGHT_CALL_IN = 1200         # 轻量模型每次调用的系统提示和输出格式（太短，不走提示缓存）
SPREAD = 0.3                 # 预估区间 ±30%


def estimate(book: Book, settings: LLMSettings, names: int = 0, titles: int = 0) -> dict:
    """book：本次要翻的章节；names：专名候选个数；titles：要翻的章节标题和副标题个数（这两项都按全书算）。"""
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
    chars = sum(len(p.en) for p in paras)
    batches = sum(len(make_batches([p for p in ch.paras if p.kind == 'text'])) for ch in book.chapters)
    k = chars / 1000
    heavy_in = k * (IN_PER_KCHAR + RARE_IN_PER_KCHAR)
    heavy_out = k * (OUT_PER_KCHAR + RARE_OUT_PER_KCHAR)
    writes = min(len(book.chapters), settings.max_workers, batches)     # 同时在翻的几章各写一次提示缓存
    sys_write, sys_read = writes * SYSTEM_TOKENS, (batches - writes) * SYSTEM_TOKENS
    light_calls = math.ceil(names / CHUNK) + (1 if titles else 0)
    light_in = names * NAME_IN + titles * TITLE_IN + light_calls * LIGHT_CALL_IN
    light_out = names * NAME_OUT + titles * TITLE_OUT
    anthropic = settings.provider == 'anthropic'
    hp = price_of(settings.model_heavy) if anthropic else None
    lp = (price_of(settings.model_light) if anthropic else None) or (0.0, 0.0)
    cost = None
    if hp is not None:
        cost = ((heavy_in + sys_write * 1.25 + sys_read * 0.1) * hp[0] + heavy_out * hp[1]
                + light_in * lp[0] + light_out * lp[1]) / 1e6
    return {'chapters': len(book.chapters), 'paragraphs': len(paras), 'chars': chars, 'batches': batches,
            'light_calls': light_calls, 'input_tokens': int(heavy_in + sys_write + sys_read + light_in),
            'output_tokens': int(heavy_out + light_out), 'model': settings.model_heavy,
            'model_light': settings.model_light,
            'cost_usd': None if cost is None else round(cost, 2),
            'cost_low': None if cost is None else round(cost * (1 - SPREAD), 2),
            'cost_high': None if cost is None else round(cost * (1 + SPREAD), 2)}
```

（`cost` → `glossary` → `nlp` → `phrases` → `ecdict` 没有回到 `cost` 的导入，不会循环；spaCy 只在 `get_nlp()` 里才导入。）

- [ ] **Step 4: 实现 cli.py**

把整个 `print_estimate`

```python
def print_estimate(e: dict) -> None:
    cost = f'约 ${e["cost_usd"]}' if e['cost_usd'] is not None else '（这个模型没有价目，无法估算费用）'
    print(f'预估：{e["chapters"]} 章 / {e["paragraphs"]} 段 / {e["chars"]:,} 字符 / {e["batches"]} 批；'
          f'输入约 {e["input_tokens"]:,}、输出约 {e["output_tokens"]:,} tokens；模型 {e["model"]}，{cost}',
          file=sys.stderr)
```

替换为：

```python
def print_estimate(e: dict) -> None:
    cost = (f'约 ${e["cost_low"]:.2f}~${e["cost_high"]:.2f}' if e['cost_usd'] is not None
            else '（这个模型没有价目，无法估算费用）')
    print(f'预估：{e["chapters"]} 章 / {e["paragraphs"]} 段 / {e["chars"]:,} 字符 / {e["batches"]} 批；'
          f'输入约 {e["input_tokens"]:,}、输出约 {e["output_tokens"]:,} tokens；'
          f'模型 {e["model"]}（术语表和章节标题用 {e["model_light"]}，{e["light_calls"]} 次），{cost}',
          file=sys.stderr)
```

`_translate` 里把

```python
    print_estimate(estimate(book.model_copy(update={'chapters': chosen}), settings))
```

替换为：

```python
    titles = sum(1 + bool(ch.subtitle) for ch in book.chapters)       # 术语表、标题都按全书翻
    print_estimate(estimate(book.model_copy(update={'chapters': chosen}), settings, names=len(cands), titles=titles))
```

- [ ] **Step 5: 运行测试**

Run: `./dev pytest -q 2>&1 | tail -1`
Expected: `266 passed`。

- [ ] **Step 6: 提交**

```bash
git add src/readbuddy/cost.py src/readbuddy/cli.py tests/test_cost.py tests/test_cli.py
git commit -m "feat: 费用预估按两次实测重新校准，算上轻量模型和熟词僻义候选，显示 ±30% 区间

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 用真书实测（重建词库 + 傲慢与偏见第二章 + 战时日记 Day 2、Day 5）

**Files:**
- 不改代码（发现问题回到对应任务修，补测试再提交）
- 产物：`out/pride-v13/`、`out/war-v13/`、`out/v13-*.py`、`out/v13-shots/*.png`（都在 `out/`，不进仓库）

**Interfaces:**
- Consumes: Task 1–5 的完整命令行；v1.1、v1.2 的实测结果 `out/pride-v11/`、`out/war-v12/`（对比用，不要覆盖）。

- [ ] **Step 1: 前置检查**

Run: `ls -la books/pride.epub books/war-diary.epub data/ecdict.csv data/phrase-list.doc out/pride-v11/book.json out/war-v12/book.json && ./dev pytest -q 2>&1 | tail -1`
Expected: 文件都在；`266 passed`。

- [ ] **Step 2: 重建词库（不下载）**

Run: `./dev python -m readbuddy fetch-dict`
Expected: 只有两行 `词库已建好：770611 条 → /app/data/ecdict.db`、`短语表已建好：478 条 → /app/data/phrase-list.tsv`，**没有**「下载 ECDICT」「下载 PHRASE List」（本地文件已在）。约 10 秒。

- [ ] **Step 3: 不花钱的预检（候选和预估）**

```bash
cat > out/v13-prompt.py <<'EOF'
"""不花钱的预检：真书上看提示词里的候选（cannot 不在候选难词里、addressed 在熟词僻义候选里、没有 m）。"""
from pathlib import Path

from readbuddy.cli import parse_chapters
from readbuddy.ecdict import Dictionary
from readbuddy.epub import Epub
from readbuddy.extract import extract
from readbuddy.nlp import analyze
from readbuddy.phrases import PhraseIndex, load_list
from readbuddy.translate import candidate_words, rare_candidates

dic = Dictionary('data/ecdict.db')
idx = PhraseIndex(load_list(Path('data/phrase-list.tsv')), dic)
print('旧库？', dic.legacy, {w: dic.level(w) for w in ('cannot', 'a.m.', 'e.g.', 'p.m.', 'chaise')})
for epub, spec in (('books/pride.epub', '3'), ('books/war-diary.epub', '11,17')):
    book, _ = extract(Epub.load(epub))
    analyze(book, idx)
    paras = [p for i in parse_chapters(spec, len(book.chapters)) for p in book.chapters[i].paras if p.kind == 'text']
    hard = [(p.id, w) for p in paras for w, _, _ in candidate_words(p, dic)]
    rare = [(p.id, w, d) for p in paras for w, _, d in rare_candidates(p, dic)]
    print(epub, spec, '段', len(paras), '候选难词', len(hard), '熟词僻义候选', len(rare),
          '每段', round(len(rare) / len(paras), 1))
    print('  cannot/m/a.m. 进了候选难词：', [x for x in hard if x[1].lower() in ('cannot', 'm', 'a.m.')])
    print('  addressed：', [x for x in rare if x[1] == 'addressed'])
EOF
./dev python out/v13-prompt.py
./dev python -m readbuddy translate books/pride.epub --chapters 3 --dry-run 2>&1 | grep '^预估'
./dev python -m readbuddy translate books/war-diary.epub --chapters 11,17 --dry-run 2>&1 | grep '^预估'
```
Expected：
- `旧库？ False {'cannot': 0, 'a.m.': 0, 'e.g.': 0, 'p.m.': 2, 'chaise': 6}`（p.m. 在 ECDICT 里标了 cet4，见取舍第 10 条）；
- 傲慢与偏见：`段 28 候选难词 54 熟词僻义候选 153 每段 5.5`，`cannot/m/a.m. 进了候选难词： []`，`addressed： [('c3-p3', 'addressed', 'vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧')]`；
- 战时日记：`段 80 候选难词 107 熟词僻义候选 420 每段 5.2`，`cannot/m/a.m. 进了候选难词： []`；
- 预估行（默认模型时）：`预估：1 章 / 28 段 / 4,255 字符 / 6 批；输入约 40,650、输出约 30,335 tokens；模型 claude-sonnet-5-5（术语表和章节标题用 claude-haiku-5-5，4 次），约 $0.10~$0.18`；`预估：2 章 / 80 段 / 11,125 字符 / 17 批；输入约 79,588、输出约 44,862 tokens；…，约 $0.23~$0.43`。如果 `.env` 换了模型，数字会不同，记下来即可。

- [ ] **Step 4: 真实翻译（只跑这 3 章）**

```bash
./dev python -m readbuddy translate books/pride.epub --chapters 3 --yes -o out/pride-v13
./dev python -m readbuddy translate books/war-diary.epub --chapters 11,17 --yes -o out/war-v13
```
Expected：各自打印预估（同 Step 3）、结束时打印用量和 `网页：…/index.html`，待翻译 0 段。正文缓存全部失效（`SYSTEM` 变了），所以每批都是新调用；专名和标题的轻量模型调用会命中旧缓存（提示词没变）。

- [ ] **Step 5: 对比 v1.1 / v1.2**

```bash
cat > out/v13-check.py <<'EOF'
"""核对 v1.3 实测：cannot 不再标、addressed 有熟词僻义词条、can 作情态动词时弹窗先显示 aux.、没有单字母词条、费用落在区间。"""
import json
import os
import re

from readbuddy.model import Book


def notes(b, prefix=''):
    return [(p.id, n) for c in b.chapters for p in c.paras for n in p.notes if p.id.startswith(prefix)]


old, new = Book.load('out/pride-v11/book.json'), Book.load('out/pride-v13/book.json')
for tag, ns in (('v1.1', notes(old, 'c3-')), ('v1.3', notes(new, 'c3-'))):
    print(tag, 'c3 词条', len(ns), '熟词僻义', sum(n.rare for _, n in ns),
          'cannot', [(i, n.level) for i, n in ns if n.lemma == 'cannot'],
          'address', [(i, n.text, n.gloss, n.level, n.rare) for i, n in ns if n.lemma.startswith('address')])
print('v1.3 熟词僻义：', [(i, n.text, n.gloss, n.level) for i, n in notes(new) if n.rare])
print('小词典 can：', new.dictionary.get('can'))
c3 = open('out/pride-v13/c3.html', encoding='utf-8').read()
print('正文里的 can：', re.findall(r'<span class="w"[^>]*>can</span>', c3))
ow, nw = Book.load('out/war-v12/book.json'), Book.load('out/war-v13/book.json')
print('v1.2 c11 单字母词条', [(i, n.text) for i, n in notes(ow, 'c11-') if len(n.text) == 1])
print('v1.3 c11/c17 单字母词条', [(i, n.text) for i, n in notes(nw) if len(n.text) == 1])
print('小词典 a.m./p.m./m：', [nw.dictionary.get(k) for k in ('a.m.', 'p.m.', 'm')])
print('p.m./i.e. 词条：', [(i, n.text, n.level) for i, n in notes(nw) if n.lemma in ('p.m.', 'i.e.')][:5])
for d, est in (('out/pride-v13', (0.10, 0.18)), ('out/war-v13', (0.23, 0.43))):
    u = json.load(open(f'{d}/report.json'))['usage']
    print(d, '实际 $', round(u['cost'], 3), '预估区间', est, '在区间里' if est[0] <= u['cost'] <= est[1] else '不在区间里',
          'in', u['input_tokens'], 'out', u['output_tokens'], 'cache_read', u['cache_read'],
          'dict.js', os.path.getsize(f'{d}/assets/dict.js'))
print('旧 dict.js：', os.path.getsize('out/pride-v11/assets/dict.js'), os.path.getsize('out/war-v12/assets/dict.js'))
EOF
./dev python out/v13-check.py
```
Expected：
- `v1.1 … cannot [('c3-p17', 7), ('c3-p19', 7), ('c3-p23', 7)]` → `v1.3 … cannot []`；
- `v1.3 … address` 至少有一条 `('c3-p3', 'addressed', …, rare=True)`，释义是「对……说话 / 跟……讲话」一类（这一条取决于 AI 的判断：候选已在提示词里（Step 3），如果 AI 仍判成常用义，记进汇报，不改代码）；
- `小词典 can：('/kæn/', 'vt. 装罐\nn. 罐头，容器\naux. 能，可以')`；正文里的 can 都带 `data-s="2"`（c3 的 3 处 can 都是情态动词）；
- `v1.2 c11 单字母词条` 有 8 条 m → `v1.3 c11/c17 单字母词条 []`；`小词典 a.m./p.m./m` 前两个有释义（`上午，午前`、`下午，午后`），`m` 为 `None`（正文里没有单独的 m 时）；
- 两本的实际费用都在预估区间里；不在的话记下实际 / 预估比值（Task 5 第 5 条的 `RARE_OUT_PER_KCHAR` 是估的，这是校准它的依据），汇报给主控决定要不要调系数；
- dict.js 比旧版大，但每本书都远小于 1 MB。

- [ ] **Step 6: 截图检查**

```bash
mkdir -p out/v13-shots
./dev chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,1400 --screenshot=out/v13-shots/pride-c3.png out/pride-v13/c3.html
agent-browser open "file://$PWD/out/pride-v13/c3.html"
agent-browser eval "const e=[...document.querySelectorAll('.w[data-s]')].find(x=>x.textContent==='can'); e.scrollIntoView({block:'center'}); e.id='shot-can'"
agent-browser click "#shot-can"
agent-browser screenshot out/v13-shots/can-popup.png
agent-browser eval "const e=[...document.querySelectorAll('.v')].find(x=>x.textContent==='addressed'); e.scrollIntoView({block:'center'}); e.id='shot-addr'"
agent-browser click "#shot-addr"
agent-browser screenshot out/v13-shots/addressed-popup.png
agent-browser open "file://$PWD/out/war-v13/c11.html"
agent-browser eval "const e=[...document.querySelectorAll('.w')].find(x=>x.textContent==='a.m.'); e.scrollIntoView({block:'center'}); e.id='shot-am'"
agent-browser click "#shot-am"
agent-browser screenshot out/v13-shots/am-popup.png
agent-browser close
```
Expected：用 Read 工具查看四张图：
- `pride-c3.png`：正文里 cannot 不再是高亮词条，没有「超纲」标签；
- `can-popup.png`：弹窗词头 can，第一行「aux. 能，可以」，后面是「vt. 装罐」「n. 罐头，容器」，底部「词典 · ECDICT」，中英文之间没有竖线；
- `addressed-popup.png`：弹窗有「熟词僻义」标签和语境释义（如果 Step 5 里没有 addressed 词条，这一步的 `eval` 会报错，跳过这张图并在汇报里说明）；
- `am-popup.png`：词头 a.m.，释义「上午，午前」；正文里 a.m. 是一个整体（不是 a 和 m 两个词）。

- [ ] **Step 7: 汇报**

**不要发 Telegram**（由主控发）。汇报给主控：Step 2 的建库输出、Step 3 的候选统计和两条预估、Step 4 的用时和费用、Step 5 的完整输出（尤其 addressed 是否被判成熟词僻义、实际费用是否在区间里、p.m./i.e. 是否成了四级词条）、四张截图的路径和观感。这一步不改代码，没有要提交的内容。

---

## 自查

- **规格覆盖**：§2 定级兜底 → Task 1（`level`、建库两列、`fetch-dict` 重建在 Task 6 Step 2）；§3 按词性挑义项 → Task 1（`senses`/`best_sense`/`UPOS_TAGS`）+ Task 3（`tokpos`/`wpos`/`data-s`/reader.js、最多 3 行、dict.js 多行）；§4 缩写和单字母 → Task 2（`WORD_RE` 被 candidate_words、finalize、render 共用，自动一起生效）；§5 熟词僻义候选 → Task 4（实词、动词优先、基础级、多义、排除专名和短语、每段 12 个、常用义、SYSTEM 第 3 条，AI 自主补充保留在第 4 条）；§6 费用校准 → Task 5（实测系数、轻量模型、±30%）；§7 兼容 → Task 1（旧库 `legacy` + 提示）、Task 3（`wpos` 默认空、旧 book.json 渲染用例）；§8 单元测试 → 各任务 Step 1，实测 → Task 6。
- **命名一致**：`Para.tokpos`（构建时、不序列化）/ `Para.wpos`（序列化）；`best_sense`、`line_tags`、`UPOS_TAGS` 在 `ecdict`；`sense_marks` 在 `render`；`rare_candidates`、`MAX_RARE`、`RARE_UPOS` 在 `translate`；`estimate(..., names, titles)` 的返回键和 `print_estimate` 一致。
- **测试数**：241 → 248（Task 1）→ 253（Task 2）→ 259（Task 3）→ 264（Task 4）→ 266（Task 5）。
