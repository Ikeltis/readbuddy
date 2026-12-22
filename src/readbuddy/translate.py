"""③ 逐段翻译：分批、组提示词、调用、校验、失败拆分重试、词条定位定级。"""
from __future__ import annotations

import re
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from .ecdict import BEYOND, LEVEL_NAMES, Dictionary, _cut, line_tags
from .llm import ContentBlocked
from .model import WORD_RE, Chapter, GlossEntry, Note, Para, Part, PhraseCand
from .phrases import select_phrases

MAX_PARAS = 5
MAX_CHARS = 1800
CONTEXT_PARAS = 2
MIN_NOTE_LEVEL = 2
MAX_RARE = 12                                  # 每段最多几个熟词僻义候选
RARE_UPOS = ('VERB', 'NOUN', 'ADJ', 'ADV')     # 熟词僻义候选只看实词，按这个顺序排（动词优先）
RARE_COMMON_LEN = 20                           # 提示词里每个熟词僻义候选的常用义最多几个字（只给一行）
RARE_VERB_LEN = 28                             # 动词给及物、不及物两行时，两行合计最多几个字
RARE_STOP = frozenset('be have do go get make say take come see know give put let seem become tell think look want '
                      'use find keep'.split())     # 超高频动词不列为候选（按词头比）；let=出租 之类靠模型自己补
MAX_TOKENS = 16000
CJK = re.compile(r'[\u3400-\u9fff]')

SYSTEM = """你在把一本英文书翻译成中英对照的学习版，读者是母语为中文、在学英语的成年人。

【翻译】
- 以中文通顺自然为准，不增删内容、不合并段落；长句可以拆开，但意思要和原文一一对应。
- 每个输入段落输出一项，id 原样照抄，段落数必须和输入一致。
- 术语表里的专有名词必须用给定译名。中文里的引号用弯引号“”‘’。
- 「上文」只是帮你理解语境，不要翻译它。

【词条 notes】每段的 notes 包括四部分：
1. 程序列出的「候选难词」：每个都给出在本句中的语境释义。kind=word；text 照抄原文里的形式（如 acknowledged）；lemma 用原形；pos 用 n./v./adj./adv./prep./conj. 等缩写；gloss 简短（不超过 15 字，可用分号隔开两个近义）。候选难词就算是某个短语的一部分，也照样单独给出，程序会把它挂到短语下面。
2. 程序列出的「候选短语」（写法：原文里的样子（原形））：逐个给出语境释义。kind=phrase；text 照抄原文里的样子；lemma 照抄括号里的原形，没有括号就照抄 text。如果某个候选在这里只是字面意思、不构成短语（例如 at last 只表示「在最后」），就不要收录。
3. 程序列出的「熟词僻义候选」（写法：原文里的样子（常用：词典里的常用义））：逐个判断这个词在本句里用的是不是常用义。括号里只是词典的一两行，不全；请按一般英语常识判断，常见用法即使括号里没列出，也不算熟词僻义。是常用义的，什么都不用输出；不是的（例如 addressed her 是「对她说话」，不是「发表演说」），作为熟词僻义词条输出：kind=word，rare=true，text 照抄原文，lemma 用原形，gloss 写语境释义，pos 同第 1 条，并按下面的标准给 level。
4. 你补充的（每段 0~3 条）：
   - 候选里没有的短语、习语、固定搭配：kind=phrase，text 必须是原文里逐字出现的片段（如 putting down roots），lemma 写原形（put down roots）。文学化、有时代感的表达（如 chaise and four、I dare say）是补充的重点；
   - 熟词僻义候选以外、常见词在这里的生僻用法（如 let=出租、return=回答）：kind=word，rare=true。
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
    lem, tokpos = dict(p.lem), dict(p.tokpos)
    name_spans = [(r.start, r.start + len(r.text)) for r in p.names]
    seen: set[str] = set()
    out = []
    for m in WORD_RE.finditer(p.en):
        s = m.start()
        if any(a <= s < b for a, b in name_spans):
            continue
        word = m.group()
        if len(word) == 1 or '.' in word:
            continue                       # 单个字母（I、a、缩写拆剩的 m）、缩写（U.S.、p.m.）不作候选
        key = dic.resolve(word, lem.get(s))
        if key is None or key in seen:
            continue
        lv = dic.level(key, tokpos.get(s, ''))
        if lv < MIN_NOTE_LEVEL:
            continue
        if lv == BEYOND and word[0].isupper() and s > 0:
            continue                       # 句中大写、又不在任何词表 → 多半是没认出的专名
        seen.add(key)
        out.append((word, key, lv))
    return out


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
        if key is None or key in seen or key in RARE_STOP or dic.level(key) > 1 or not dic.polysemous(key):
            continue
        seen.add(key)
        found.append((RARE_UPOS.index(upos), s, word, key, upos))
    found.sort(key=lambda x: (x[0], x[1]))
    return [(w, k, rare_common_def(dic, k, u)) for _, _, w, k, u in found[:limit]]


def rare_common_def(dic: Dictionary, key: str, upos: str) -> str:
    """熟词僻义候选后面附的常用义：动词给及物、不及物各一行（v. 两边都算；两行用；连接，合计 ≤RARE_VERB_LEN 字），
    其他词性只给词性对得上的那一行（≤RARE_COMMON_LEN 字）。"""
    if upos == 'VERB':
        lines = dic.senses(key)
        vt = next((x for x in lines if line_tags(x) & {'vt.', 'v.'}), None)
        vi = next((x for x in lines if x is not vt and line_tags(x) & {'vi.', 'v.'}), None)
        if vt and vi:
            return _cut(vt + '；' + vi, RARE_VERB_LEN)
    return dic.common_def(key, upos, RARE_COMMON_LEN, one_line=True)


def phrase_label(en: str, c: PhraseCand) -> str:
    """提示词里的候选短语：原文和原形一样就只写原文，不一样写「原文（原形）」。"""
    text = en[c.start:c.end]
    return text if ' '.join(text.lower().split()) == c.lemma else f'{text}（{c.lemma}）'


def build_prompt(batch: list[Para], context: list[Para], glossary: dict[str, GlossEntry], dic: Dictionary) -> str:
    lines: list[str] = []
    text = ' '.join(p.en for p in context + batch)
    terms = [t for t in glossary if re.search(r'(?<![A-Za-z])' + re.escape(t) + r'(?![A-Za-z])', text)]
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
        phrases = select_phrases(p)
        if phrases:
            lines.append('候选短语：' + '，'.join(phrase_label(p.en, c) for c in phrases))
        rare = rare_candidates(p, dic, phrases)
        if rare:
            lines.append('熟词僻义候选：' + '，'.join(f'{w}（常用：{d}）' for w, _, d in rare))
        lines.append('')
    return '\n'.join(lines).strip()


def _needle_pattern(needle: str) -> str:
    """直/弯引号互认、连续空白互认，其余字符照原样匹配。"""
    parts = []
    for tok in re.findall(r'\s+|.', needle.strip(), re.S):
        if tok.isspace():
            parts.append(r'\s+')
        elif tok in "'’‘":
            parts.append("['’‘]")
        elif tok in '"“”':
            parts.append('["“”]')
        else:
            parts.append(re.escape(tok))
    return ''.join(parts)


def locate(en: str, needle: str, taken: list[tuple[int, int]]) -> tuple[int, int] | None:
    """needle 在 en 中第一个整词、且不和已占位置重叠的出现，返回（起, 止）；先区分大小写，找不到再不区分。"""
    if not needle.strip():
        return None
    pat = r'(?<![A-Za-z])' + _needle_pattern(needle) + r'(?![A-Za-z])'
    for flags in (0, re.I):
        for m in re.finditer(pat, en, flags):
            s, e = m.span()
            if all(e <= a or s >= b for a, b in taken):
                return s, e
    return None


def _in_one_sentence(sents: list[tuple[int, int]], s: int, e: int) -> bool:
    return not sents or any(a <= s and e <= b for a, b in sents)


def make_note(p: Para, n: NoteOut, taken: list[tuple[int, int]], dic: Dictionary) -> Note | None:
    if not n.gloss.strip():
        return None
    span = locate(p.en, n.text, taken)
    if span is None:
        return None
    s, e = span
    text = p.en[s:e]
    if not _in_one_sentence(p.sents, s, e):
        return None
    if n.kind == 'word' and (len(text) == 1 or '.' in text):
        return None                        # 单字母词条（AI 把 a.m. 的 m 当生词）、缩写（U.S.、p.m.）丢掉
    if n.kind == 'word' and not n.rare:
        key = dic.resolve(text, dict(p.lem).get(s))
        if key is None:
            return None                    # 词典里查不到的普通词：不按模型给的原形硬算超纲
        upos = dict(p.tokpos).get(s, '')
        lemma = dic.lemma(key, upos)       # spaCy 没还原的变形（comes、rang）先换成原形，再定级
        level = dic.level(lemma, upos)
        if level < MIN_NOTE_LEVEL:
            return None
    else:
        level = min(max(n.level or 3, MIN_NOTE_LEVEL), BEYOND)
        lemma = n.lemma.strip() or text.lower()
    key_ok = bool(n.key and n.usage.strip() and n.example_en.strip() and n.example_zh.strip())
    return Note(text=text, start=s, lemma=lemma, kind=n.kind, level=level, gloss=n.gloss.strip(),
                pos=n.pos.strip(), key=key_ok, rare=n.rare,
                usage=n.usage.strip() if key_ok else '',
                example_en=n.example_en.strip() if key_ok else '',
                example_zh=n.example_zh.strip() if key_ok else '')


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
                if w.key and not host.key:                  # 子条目没有这些字段：重点表达的信息挪给短语
                    host.key, host.usage, host.example_en, host.example_zh = True, w.usage, w.example_en, w.example_zh
        elif not any(_overlap(w, k) for k in kept + singles):
            singles.append(w)
    for k in kept:
        k.parts.sort(key=lambda x: x.start)
    return sorted(kept + singles, key=lambda x: x.start)


def is_suspect(en: str, zh: str) -> bool:
    if len(en) < 40:
        return False
    r = len(CJK.findall(zh)) / len(en)
    return not (0.12 <= r <= 1.2)


def _norm_id(i: str) -> str:
    return i.strip().strip('[]').strip()


def _valid(out: BatchOut | None, batch: list[Para]) -> bool:
    return (out is not None and sorted(_norm_id(o.id) for o in out.paras) == sorted(p.id for p in batch)
            and all(o.zh.strip() for o in out.paras))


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

    def _apply(self, p: Para, o: ParaOut) -> None:
        p.zh = o.zh.strip()
        p.notes = place_notes(p, o.notes, self.dic)
        p.status = 'suspect' if is_suspect(p.en, p.zh) else 'ok'
        if p.status == 'suspect':
            with self._lock:
                self.report.suspect.append(p.id)

    def _run(self, batch: list[Para], context: list[Para]) -> None:
        content = build_prompt(batch, context, self.glossary, self.dic)
        cache_key = build_prompt(batch, [], self.glossary, self.dic)      # 缓存只按本批原文认，不受上文译文影响
        blocked = False
        for use_cache in (True, False):
            meta: dict = {}
            try:
                out = self.llm.ask('heavy', SYSTEM, content, BatchOut, max_tokens=MAX_TOKENS, use_cache=use_cache,
                                   cache_key=cache_key, meta=meta)
            except ContentBlocked:
                blocked = True
                break
            if _valid(out, batch):
                by_id = {_norm_id(o.id): o for o in out.paras}
                for p in batch:
                    self._apply(p, by_id[p.id])
                return
            if meta.get('cached') and len(batch) > 1:
                break                              # 缓存里的整批回复不合格 = 上次已经重问过又拆开了：直接拆，走缓存
        if len(batch) > 1:
            for p in batch:
                if self.halted():
                    return
                self._run([p], context)
            return
        p = batch[0]
        p.status, p.zh, p.notes = 'pending', '', []
        with self._lock:
            self.report.pending.append(p.id)
            if blocked:
                self.report.blocked.append(p.id)


def translate_book(book, llm, dic: Dictionary, workers: int, stop: threading.Event | None = None,
                   progress: Callable[[Chapter, int, int], None] | None = None) -> Report:
    """翻译 book.chapters 里的所有章节（各章并行）。stop、progress 见 Translator。"""
    report = Report()
    t = Translator(llm, dic, book.glossary, report, stop=stop, progress=progress)

    def run(ch: Chapter) -> None:
        try:
            t.translate_chapter(ch)
        except BaseException:
            t._stop.set()
            raise

    ex = ThreadPoolExecutor(max_workers=max(1, workers))
    try:
        futs = [ex.submit(run, ch) for ch in book.chapters]
        for f in futs:
            f.result()
    except BaseException:
        t._stop.set()
        ex.shutdown(wait=True, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    order = {p.id: i for i, p in enumerate(p for ch in book.chapters for p in ch.paras)}
    for lst in (report.pending, report.suspect, report.blocked):
        lst.sort(key=lambda x: order.get(x, 0))
    return report
