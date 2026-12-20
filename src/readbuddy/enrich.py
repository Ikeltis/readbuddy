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
