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
