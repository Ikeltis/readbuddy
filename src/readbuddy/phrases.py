"""短语：PHRASE List（Martinez & Schmitt 2012）的下载与解析；候选短语的匹配与筛选；全书统一定级。"""
from __future__ import annotations

import itertools
import os
import re
import sys
import urllib.request
from pathlib import Path

from .ecdict import Dictionary, freq_level
from .model import Book, Para, PhraseCand

PHRASE_LIST_URL = ('https://www.norbertschmitt.co.uk/_files/ugd/5f2482_63c555de9e3f4c09af4170ba051b3bbe.doc'
                   '?dn=AL%20Martinez%20and%20Schmitt%20-%20PHRASE%20List.doc')
_RUN_RE = re.compile(rb'[\x20-\x7e\r\t]{2,}')
_ENTRY_RE = re.compile(r"\n(\d{2,5})\n([A-Z][A-Z '\-\(\)/,\.]+)\n(\d{2,6})\n")
_TOKEN_RE = re.compile(r"[a-z]+(?=n't)|n't|'[a-z]+|[a-z]+")
SOURCE_ORDER = {'list': 0, 'ecdict': 1, 'prt': 2}    # 一样长的候选短语重叠时，排前面的来源优先
MAX_GAP = 2                                          # 动词短语里动词后面最多隔几个词（put it down）
MAX_PHRASES = 6                                      # 每段最多几个候选短语
_BE = {'be', 'am', 'is', 'are', 'was', 'were', 'been', 'being'}
_HAVE = {'have', 'has', 'had', 'having'}
_DO = {'do', 'does', 'did'}
_MODALS = {'will', 'would', 'shall', 'should', 'can', 'could', 'may', 'might', 'must'}
_PRONOUNS = {'i', 'me', 'my', 'you', 'your', 'he', 'him', 'his', 'she', 'her', 'it', 'its', 'we', 'us', 'our',
             'they', 'them', 'their'}
_ARTICLES = {'a', 'an', 'the'}
FUNCTION_WORDS = frozenset(_BE | _HAVE | _DO | _MODALS | _PRONOUNS | _ARTICLES | {
    'this', 'that', 'these', 'those', 'to', 'of', 'in', 'on', 'at', 'by', 'for', 'with', 'as', 'and', 'or', 'but',
    'not', 'no', 'so', 'such', 'than', 'there', 'here', 'what', 'which', 'who', 'whom', 'whose', 'all', 'some', 'any',
    'each', 'every'})
_WEAK_FIRST = frozenset(_BE | _HAVE | _DO | _MODALS | _PRONOUNS | _ARTICLES)   # 这些词开头的两词条（have been）不要
_OBJECT_DEPS = {'dobj', 'dative', 'obj'}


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


# ---------- 候选短语匹配 ----------

def _norm(s: str) -> str:
    return s.lower().replace('’', "'").replace('‘', "'")


def split_words(phrase: str) -> tuple[str, ...]:
    """按 spaCy 的切分习惯拆词：i'm → i 'm；that's → that 's；don't → do n't。"""
    return tuple(_TOKEN_RE.findall(_norm(phrase)))


Entries = dict[str, list[tuple[tuple[str, ...], str]]]   # 第二个词 → [(词序列, 词头)]


def is_noise(ws: tuple[str, ...]) -> bool:
    """ECDICT 多词词条里的虚词组合：全是虚词（such a、to be），或以助动词/情态词/代词/冠词开头、
    且只有两个词或后面全是虚词（have been、he is）。have no objection to、be delighted with 留下。"""
    if all(w in FUNCTION_WORDS for w in ws):
        return True
    return ws[0] in _WEAK_FIRST and (len(ws) == 2 or all(w in FUNCTION_WORDS for w in ws[1:]))


class PhraseIndex:
    """候选短语词库：PHRASE List（全部在内存里）+ ECDICT 多词词条（按第一个词现查、过滤虚词组合后缓存在这里）。
    两级索引「第一个词 → 第二个词 → 词条」，匹配时每个位置只看很少几条。"""

    def __init__(self, ranks: dict[str, int], dic: Dictionary | None = None):
        self.dic = dic
        self._rank: dict[tuple[str, ...], int] = {}
        self._list: dict[str, Entries] = {}
        for ph, r in ranks.items():
            ws = split_words(ph)
            if len(ws) >= 2:
                self._rank[ws] = r
                if freq_level(r) == 0:               # 基础级（名次 ≤3000）永远不显示，不作候选
                    continue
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
                if len(ws) >= 2 and ws[0] == w1 and not is_noise(ws):
                    d.setdefault(ws[1], []).append((ws, k))
            self._ecdict[w1] = d
        return d

    def entries(self, w1: str, w2: str) -> list[tuple[tuple[str, ...], str, str]]:
        """以 w1 w2 开头的词条：[(词序列, 词头, 来源)]，PHRASE List 在前。"""
        out = [(ws, ph, 'list') for ws, ph in self._list.get(w1, {}).get(w2, [])]
        out += [(ws, k, 'ecdict') for ws, k in self._ecdict_by_first(w1).get(w2, [])]
        return out


def _forms(t) -> tuple[str, ...]:
    """一个 spaCy 词能匹配的写法：原文小写、原形（was → was、be；所以词条里的 be 匹配 be 的任何形式）。
    用有序元组而不是集合，命中顺序才不随 PYTHONHASHSEED 变。"""
    a, b = _norm(t.text), _norm(t.lemma_)
    return (a,) if a == b else (a, b)


def _is_particle(t, verb) -> bool:
    """put it down 里的 down：真小品词（依存 prt）或副词，而且挂在这个动词上；介词（take X as、ask her for）不算。"""
    return (t.dep_ == 'prt' or t.pos_ == 'ADV') and t.head.i == verb.i


def _gap_ok(skipped: list) -> bool:
    """动词和小品词之间隔开的词只能是宾语（代词或名词，前面可带一个限定词）：put it down、put the book down。"""
    for k, x in enumerate(skipped):
        is_obj = x.dep_ in _OBJECT_DEPS or x.pos_ == 'PRON'
        is_det = (x.pos_ == 'DET' and k + 1 < len(skipped)
                  and (skipped[k + 1].dep_ in _OBJECT_DEPS or skipped[k + 1].pos_ == 'PRON'))
        if not (is_obj or is_det):
            return False
    return True


def _match_rest(toks: list, j: int, words: tuple[str, ...]) -> int | None:
    """从 toks[j] 起逐个连续匹配 words，成功返回最后一个词之后的下标。"""
    for w in words:
        if j >= len(toks) or w not in _forms(toks[j]):
            return None
        j += 1
    return j


def find_phrases(sent, idx: PhraseIndex) -> list[PhraseCand]:
    """一个句子（spaCy Span）里命中的全部候选短语，还没去重叠。
    词表词条按原形连续匹配；只有「动词 + 小品词」两词条（put down）允许中间隔最多 MAX_GAP 个宾语（put it down）。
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
            if skip and not (_is_particle(toks[j], t) and _gap_ok(toks[i + 1:j])):
                continue
            for f1 in _forms(t):
                for f2 in _forms(toks[j]):
                    for ws, head, src in idx.entries(f1, f2):
                        if skip and len(ws) != 2:
                            continue
                        stop = _match_rest(toks, j + 1, ws[2:])
                        if stop is None:
                            continue
                        last = toks[stop - 1]
                        hits.append(PhraseCand(start=t.idx, end=last.idx + len(last.text), lemma=head, src=src,
                                               rank=idx.rank(head) if src == 'list' else 0))
    pos = {t.i: k for k, t in enumerate(toks)}         # 和上面用同一串词（去掉空白）数间隔
    for k, t in enumerate(toks):
        h = t.head
        if (t.dep_ == 'prt' and h.pos_ == 'VERB' and h.i in pos and pos[h.i] < k and k - pos[h.i] - 1 <= MAX_GAP
                and not any(x.is_punct for x in toks[pos[h.i] + 1:k])):
            hits.append(PhraseCand(start=h.idx, end=t.idx + len(t.text), lemma=f'{_norm(h.lemma_)} {_norm(t.text)}',
                                   src='prt'))
    return hits


def select_phrases(p: Para, limit: int = MAX_PHRASES) -> list[PhraseCand]:
    """一段的候选短语：避开专名 → 重叠时保留词条词数多的，再比字符长度、来源（PHRASE List > ECDICT > 句法）、
    位置、原形 → 同一原形只留一个 → 最多 limit 个（PHRASE List 优先，其次靠前的）→ 按位置排序。
    排序键覆盖到原形和来源，结果和输入顺序无关。"""
    names = [(r.start, r.start + len(r.text)) for r in p.names]
    pool = [c for c in p.phrases if all(c.end <= a or c.start >= b for a, b in names)]
    pool.sort(key=lambda c: (-len(split_words(c.lemma)), -(c.end - c.start), SOURCE_ORDER[c.src], c.start, c.lemma,
                             c.src))
    kept: list[PhraseCand] = []
    for c in pool:
        if any(c.lemma == k.lemma for k in kept):
            continue
        if all(c.end <= k.start or c.start >= k.end for k in kept):
            kept.append(c)
    kept.sort(key=lambda c: (SOURCE_ORDER[c.src], c.start))
    return sorted(kept[:limit], key=lambda c: c.start)


# ---------- 全书统一定级 ----------

def unify_phrase_levels(book: Book, idx: PhraseIndex | None) -> None:
    """短语定级「词表优先、AI 兜底、全书统一」，在全书翻译完成后调用，分两遍：
    - 第一遍按段落顺序走全书，每个短语（按原形）收集 PHRASE List 名次（按原形查；查不到时看同一位置的候选短语，
      任何一处查到都算）和第一次出现时 AI 给的级别；
    - 第二遍：查到名次的按名次套单词的分档，不看 AI 给的级别；没查到的沿用 AI 第一次给的级别。
    这样同一短语全书级别一致，且与各章并行翻译的完成先后无关。
    定级后级别低于 MIN_NOTE_LEVEL（整条短语连子词都不显示）的短语不再算重点表达。"""
    from .translate import MIN_NOTE_LEVEL      # translate 也引用本模块，放函数内避免循环导入
    rank_of: dict[tuple[str, ...], int] = {}
    first: dict[tuple[str, ...], int] = {}
    notes = [(p, n) for ch in book.chapters for p in ch.paras for n in p.notes if n.kind == 'phrase']
    for p, n in notes:
        key = split_words(n.lemma)
        rank = idx.rank(n.lemma) if idx is not None else 0
        if not rank:
            end = n.start + len(n.text)
            rank = next((c.rank for c in p.phrases if c.rank and c.start == n.start and c.end == end), 0)
        if rank and key not in rank_of:
            rank_of[key] = rank
        first.setdefault(key, n.level)
    for _, n in notes:
        key = split_words(n.lemma)
        n.level = freq_level(rank_of[key]) if key in rank_of else first[key]
        if n.max_level() < MIN_NOTE_LEVEL:
            n.key, n.usage, n.example_en, n.example_zh = False, '', '', ''
