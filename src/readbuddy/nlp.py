"""spaCy：断句、结合上下文的词形还原、专有名词候选。"""
from __future__ import annotations

from dataclasses import dataclass

from .model import Book
from .phrases import PhraseIndex, find_phrases
from .sentences import candidates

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


def analyze(book: Book, phrases: PhraseIndex | None = None) -> dict[str, Candidate]:
    """给每个文字段写入 sents、lem、tokpos、lscand（长难句候选；给了 phrases 时还写入候选短语 p.phrases），
    并返回专名候选（带称谓，如 Mr. Bennet）。"""
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
    cands: dict[str, Candidate] = {}
    for p, doc in zip(paras, get_nlp().pipe((p.en for p in paras), batch_size=64)):
        p.sents = [(s.start_char, s.end_char) for s in doc.sents]
        p.lem = [(t.idx, t.lemma_.lower()) for t in doc if t.is_alpha and t.lemma_.lower() != t.lower_]
        p.tokpos = [(t.idx, t.pos_) for t in doc if t.text[:1].isalpha()]     # 含 a.m. 这类整体成词的缩写
        p.lscand = candidates(doc)
        if phrases is not None:
            p.phrases = [c for s in doc.sents for c in find_phrases(s, phrases)]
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
