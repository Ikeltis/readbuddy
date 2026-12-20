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
    if n.kind == 'word' and not n.rare:
        key = dic.resolve(text, dict(p.lem).get(s))
        if key is None:
            return None                    # 词典里查不到的普通词：不按模型给的原形硬算超纲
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


def _norm_id(i: str) -> str:
    return i.strip().strip('[]').strip()


def _valid(out: BatchOut | None, batch: list[Para]) -> bool:
    return (out is not None and sorted(_norm_id(o.id) for o in out.paras) == sorted(p.id for p in batch)
            and all(o.zh.strip() for o in out.paras))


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
                if self._stop.is_set():
                    return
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
