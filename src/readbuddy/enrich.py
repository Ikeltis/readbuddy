"""④ 按现在的规则重算单词等级，把正文每个单词解析成词典词头，并收集本书小词典（网页点词查义用）。"""
from __future__ import annotations

from .ecdict import Dictionary, best_sense
from .model import WORD_RE, Book


def relevel(book: Book, dic: Dictionary) -> None:
    """按现在的规则（Dictionary.level）重算全书单词词条和短语子条目的等级，不调用大模型。
    每次重新生成阅读页都会调用（翻译、补翻、补做长难句），已经翻好的书不用重翻就能用上新规则。
    - spaCy 没还原的变形（comes、rang）顺手换成原形，但只在语境词性（p.tokpos）对得上变形类型时换
      （Dictionary.context_lemma）：作名词的 rose、longing 不换，没有 tokpos（照搬 book.json 的章节、render）时不换；
    - 熟词僻义（等级是 AI 按语境给的）和短语本身的等级不动；词头不在词库里的（换过词库）不动；
    - 重算后整条（连子条目）低于 MIN_NOTE_LEVEL 的词条不再算重点表达（和 unify_phrase_levels 同一条规则）。"""
    from .translate import MIN_NOTE_LEVEL      # translate 也引用本模块的上游，放函数内避免循环导入
    for ch in book.chapters:
        for p in ch.paras:
            if p.kind != 'text' or not p.notes:
                continue
            tokpos = dict(p.tokpos)
            for n in p.notes:
                words = [n] if n.kind == 'word' and not n.rare else []
                for x in words + list(n.parts):
                    if dic.entry(x.lemma) is None:
                        continue
                    upos = tokpos.get(x.start, '')
                    x.lemma = dic.context_lemma(x.lemma, upos)
                    x.level = dic.level(x.lemma, upos)
                if not n.rare and n.max_level() < MIN_NOTE_LEVEL:
                    n.key, n.usage, n.example_en, n.example_zh = False, '', '', ''


def finalize(book: Book, dic: Dictionary) -> None:
    """先按现在的规则重算单词等级（relevel），再写入 p.lem（词头）、p.wpos（词性能让弹窗换一行释义打头的词）
    和 book.dictionary（每词最多 4 行释义）。没有语境词性（p.tokpos，不写进 book.json）的段落保留原来的 wpos。"""
    relevel(book, dic)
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
            p.lem = new
            if p.tokpos:                        # 照搬 book.json 的章节没有 tokpos：保留原来的 wpos
                p.wpos = wpos
    book.dictionary = d
