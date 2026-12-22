"""③′ 长难句的程序初筛（免费）：用 spaCy 依存树给每个句子算指标、认结构，挑出交给 AI 判定的候选句。

候选只是交给 AI 判定的范围，宽一点没关系；真正决定标不标的是 AI（或 Jev）。
结构标签是自写的规则（不依赖外部语法表），只用 en_core_web_sm 的词性、依存关系和词形。
"""
from __future__ import annotations

from .model import WORD_RE, LongCand

CONCESSIVE = '让步倒装'
NEG_INV = '否定倒装'
SUBJ_INV = '虚拟倒装'
CLEFT = '强调句'
ABSOLUTE = '独立主格'
PARTICIPLE = '前置分词状语'
LONG_SUBJ = '长主语'
INTERRUPT = '插入语隔断'
NESTED = '多层嵌套'
COMPARE = '比较结构'
SO_THAT = 'so/such…that 结果状语'
TAGS = (CONCESSIVE, NEG_INV, SUBJ_INV, CLEFT, ABSOLUTE, PARTICIPLE, LONG_SUBJ, INTERRUPT, NESTED, COMPARE, SO_THAT)
STRONG = frozenset({CONCESSIVE, NEG_INV, SUBJ_INV, CLEFT, ABSOLUTE})    # 有一个就成为候选

CLAUSE_DEPS = frozenset({'advcl', 'relcl', 'ccomp', 'csubj', 'csubjpass', 'acl'})
SUBJ_DEPS = ('nsubj', 'nsubjpass', 'csubj', 'csubjpass')
WH_EVER = frozenset({'whatever', 'whoever', 'whichever', 'wherever', 'whenever'})
NEG_OPENERS = (('not', 'only'), ('no', 'sooner'), ('not', 'until'),
               ('never',), ('seldom',), ('hardly',), ('scarcely',), ('rarely',), ('little',), ('nowhere',),
               ('nor',), ('neither',))
# Only + 状语开头的倒装（Only after the war ended did he return）：only 后面紧跟的词
ONLY_ADVERBIALS = frozenset({'after', 'by', 'if', 'in', 'then', 'when', 'once', 'until', 'through', 'with', 'on',
                             'at', 'because', 'later', 'now'})
BREAKS = frozenset({',', '—', '–', '--', '(', ')'})
QUOTES = frozenset('"“”‘’\'')
LONG_SUBJ_WORDS = 8
MIN_WORDS = 20                 # 结构复杂（从句、长主语、插入语）的句子至少这么多词才成为候选
MID_WORDS = 25                 # 这么长、有一个从句就成为候选（校准时发现「很长、只有一个从句」的难句常被漏掉）
LONG_WORDS = 40                # 没有特别结构、但很长的句子
FLAT_COORD = 0.15              # 并列占比不低于这个就算平铺的列举句


def _is_clause(t) -> bool:
    if t.dep_ == 'acl':
        return t.pos_ in ('VERB', 'AUX')
    if t.dep_ == 'xcomp':
        return any(c.dep_ in ('nsubj', 'nsubjpass') for c in t.children)
    return t.dep_ in CLAUSE_DEPS


def _depth(t) -> int:
    """t 到句子根之间有几层从句（spaCy 的 Token 每次取都是新对象，只能按下标比）。"""
    n = 0
    while t.head.i != t.i:
        if _is_clause(t):
            n += 1
        t = t.head
    return n


def _words(span) -> int:
    return len(WORD_RE.findall(span.text))


def _toks(sent):
    """去掉句首的引号，返回 token 列表。"""
    toks = list(sent)
    while toks and toks[0].text in QUOTES:
        toks = toks[1:]
    return toks


def _concessive(toks) -> bool:
    if len(toks) < 3:
        return False
    a, b = toks[0].lower_, toks[1]
    if a == 'however':
        return b.pos_ in ('ADJ', 'ADV') and b.text not in BREAKS
    if a == 'no' and b.lower_ == 'matter':
        return True
    return a in WH_EVER and toks[0].head.dep_ in ('advcl', 'ccomp') and ',' in toks[0].sent.text


def _is_subject(t) -> bool:
    return t.dep_ in ('nsubj', 'nsubjpass') or t.pos_ in ('PRON', 'PROPN')


def _only_inversion(toks) -> bool:
    """Only + 状语开头，后面某处助动词提到了主语前面（Only when the guests had gone was she able to rest）。
    状语本身可以很长，所以不要求助动词紧跟在状语后面；主语必须挂在这个助动词所在的谓语上。"""
    if len(toks) < 4 or toks[0].lower_ != 'only' or toks[1].lower_ not in ONLY_ADVERBIALS:
        return False
    for aux, subj in zip(toks[2:], toks[3:]):
        verb = aux.i if aux.dep_ == 'ROOT' else aux.head.i
        if aux.pos_ == 'AUX' and _is_subject(subj) and subj.head.i == verb:
            return True
    return False


def _neg_inversion(toks) -> bool:
    low = [t.lower_ for t in toks]
    for op in NEG_OPENERS:
        n = len(op)
        if tuple(low[:n]) == op and len(toks) > n + 1:
            aux, subj = toks[n], toks[n + 1]
            if aux.pos_ == 'AUX' and _is_subject(subj):
                return True
    return _only_inversion(toks)


def _subj_inversion(toks, sent) -> bool:
    if len(toks) < 3 or toks[0].lower_ not in ('had', 'were', 'should'):
        return False
    if sent.text.rstrip(' "”’\'').endswith('?') or ',' not in sent.text:
        return False
    return toks[1].dep_ in ('nsubj', 'nsubjpass') or toks[1].pos_ in ('PRON', 'PROPN')


def _cleft(toks) -> bool:
    if len(toks) < 5 or toks[0].lower_ != 'it' or toks[1].lemma_ != 'be':
        return False
    if toks[2].pos_ == 'ADJ':                       # It is clear that …（形式主语，不是强调句）
        return False
    for t in toks[2:9]:
        if t.text in BREAKS or t.lower_ in ('so', 'such'):    # It was such a cold day that …（结果状语）
            return False
        if t.lower_ in ('that', 'who', 'whom') and t.i > toks[2].i:
            return True
    return False


def _segments(sent):
    """按逗号、破折号切开的片段（token 列表，不含分隔符）。"""
    seg, out = [], []
    for t in sent:
        if t.text in BREAKS:
            if seg:
                out.append(seg)
            seg = []
        elif not t.is_punct:
            seg.append(t)
    if seg:
        out.append(seg)
    return out


def _finite_aux(t) -> bool:
    """助动词，但不算 being、having 这类 -ing 形式（The weather being fine 里的 being 被标成 AUX）。"""
    return t.pos_ == 'AUX' and t.tag_ != 'VBG'


def _absolute(sent) -> bool:
    segs = _segments(sent)
    if len(segs) < 2:
        return False
    for i, seg in enumerate(segs):
        if not 2 <= len(seg) <= 12 or any(t.dep_ == 'ROOT' for t in seg):
            continue
        if any(t.dep_ in ('mark', 'cc') or t.pos_ in ('SCONJ', 'CCONJ', 'ADP') or _finite_aux(t)
               or t.tag_ in ('WDT', 'WP', 'WRB') for t in seg[:2]):
            continue
        if any(t.dep_ == 'mark' or t.tag_ in ('WDT', 'WP', 'WP$', 'WRB') or _finite_aux(t) for t in seg):
            continue
        first = seg[0]
        if first.pos_ in ('VERB', 'ADV', 'ADP') or (first.pos_ == 'PRON' and first.tag_ != 'PRP$'):
            continue
        tags_ok = ('VBG', 'VBN', 'VBD') if i == 0 else ('VBG', 'VBN')      # 句首片段：小模型常把 finished 标成 VBD
        for j, t in enumerate(seg[1:], 1):
            if t.tag_ in tags_ok and any(x.pos_ in ('NOUN', 'PROPN') for x in seg[:j]):
                return True
    return False


def _participle(toks, sent) -> bool:
    return bool(toks) and toks[0].tag_ in ('VBG', 'VBN') and ',' in sent.text and toks[0].dep_ != 'ROOT'


def _main_subject(root):
    return next((c for c in root.children if c.dep_ in SUBJ_DEPS), None)


def _interrupted(root, subj) -> bool:
    if subj is None or subj.i > root.i:
        return False
    between = root.doc[subj.left_edge.i:root.i]
    return sum(1 for t in between if t.text in BREAKS) >= 2


def _compare(toks) -> bool:
    low = [t.lower_ for t in toks]
    text = ' '.join(low)
    if ' no more ' in f' {text} ' and 'than' in low or ' no less ' in f' {text} ' and 'than' in low:
        return True
    if low[:1] == ['the'] and len(low) > 1 and (low[1] in ('more', 'less') or toks[1].tag_ in ('JJR', 'RBR')):
        return ', the ' in ' '.join(t.text for t in toks).lower()
    for i in range(len(toks) - 2):
        if low[i] == 'as' and low[i + 2] == 'as' and toks[i + 1].pos_ in ('ADJ', 'ADV'):
            if any(t.dep_ in ('nsubj', 'nsubjpass') for t in toks[i + 3:i + 7]):
                return True
    return False


def _so_that(toks) -> bool:
    for i, t in enumerate(toks[:-1]):
        nxt = toks[i + 1]
        if (t.lower_ == 'so' and nxt.pos_ in ('ADJ', 'ADV') and nxt.lower_ != 'that') or t.lower_ == 'such':
            if any(x.lower_ == 'that' and x.pos_ in ('SCONJ', 'PRON') and x.dep_ != 'det' for x in toks[i + 2:]):
                return True
    return False


def features(sent, k: int) -> LongCand:
    """一个 spaCy 句子（Span）的指标和结构标签。k 是它在段落 p.sents 里的下标。"""
    toks = _toks(sent)
    root = sent.root
    words = _words(sent)
    clauses = sum(1 for t in sent if _is_clause(t))
    depth = max((_depth(t) for t in sent), default=0)
    subj = _main_subject(root)
    subj_words = _words(sent.doc[subj.left_edge.i:subj.right_edge.i + 1]) if subj is not None else 0
    gap = len(WORD_RE.findall(sent.doc[subj.left_edge.i:root.i].text)) if subj is not None and subj.i < root.i else 0
    content = [t for t in sent if not t.is_punct]
    coord = sum(1 for t in content if t.dep_ in ('conj', 'cc')) / max(1, len(content))
    tags = []
    if _concessive(toks):
        tags.append(CONCESSIVE)
    if _neg_inversion(toks):
        tags.append(NEG_INV)
    if _subj_inversion(toks, sent):
        tags.append(SUBJ_INV)
    if _cleft(toks):
        tags.append(CLEFT)
    if _absolute(sent):
        tags.append(ABSOLUTE)
    if _participle(toks, sent):
        tags.append(PARTICIPLE)
    if subj_words >= LONG_SUBJ_WORDS:
        tags.append(LONG_SUBJ)
    if _interrupted(root, subj):
        tags.append(INTERRUPT)
    if depth >= 2:
        tags.append(NESTED)
    if _compare(toks):
        tags.append(COMPARE)
    if _so_that(toks):
        tags.append(SO_THAT)
    return LongCand(sent=k, words=words, clauses=clauses, depth=depth, subj=subj_words, gap=gap,
                    coord=round(coord, 3), tags=tags)


def is_candidate(c: LongCand) -> bool:
    if STRONG & set(c.tags):
        return True
    if c.words >= MIN_WORDS and (c.clauses >= 2 or c.depth >= 2 or LONG_SUBJ in c.tags or INTERRUPT in c.tags):
        return True
    if c.words >= MID_WORDS and c.clauses >= 1:
        return True
    return c.words >= LONG_WORDS and c.coord < FLAT_COORD


def candidates(doc) -> list[LongCand]:
    """一段（spaCy Doc）里的候选句；sent 是 doc.sents 的下标（和 nlp.analyze 写入的 p.sents 一致）。"""
    return [c for c in (features(s, k) for k, s in enumerate(doc.sents)) if is_candidate(c)]
