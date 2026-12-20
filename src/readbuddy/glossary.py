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
SUBTITLE_HINT = '\nid 以 -sub 结尾的是这一章的副标题，按意思译成简洁的中文，原文里的分隔符号（如 •）照样保留。'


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


def find_names(en: str, terms: list[str], sents: list[tuple[int, int]] | None = None) -> list[NameRef]:
    """在原文里找术语表里的专名（区分大小写、整词、互不重叠）。terms 必须按长度降序。
    给了 sents 时跳过跨句子边界的匹配（没有断句信息就不检查）。"""
    refs: list[NameRef] = []
    taken: list[tuple[int, int]] = []
    for t in terms:
        for m in re.finditer(r'(?<![A-Za-z])' + re.escape(t) + r'(?![A-Za-z])', en):
            s, e = m.span()
            if sents and not any(a <= s and e <= b for a, b in sents):
                continue
            if all(e <= a or s >= b for a, b in taken):
                refs.append(NameRef(text=t, start=s, ref=t))
                taken.append((s, e))
    return sorted(refs, key=lambda r: r.start)


def locate_names(book: Book) -> None:
    terms = sorted(book.glossary, key=len, reverse=True)
    for ch in book.chapters:
        for p in ch.paras:
            if p.kind == 'text':
                p.names = find_names(p.en, terms, p.sents)
