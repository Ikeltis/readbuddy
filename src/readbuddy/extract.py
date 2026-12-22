"""① EPUB → Book：按目录锚点切章，章节内按阅读顺序取段落和插图。

- 先把所有 spine 文档展平成一串「块」（文字段落、标题、图片），同时记下每个 id 落在第几块；
- 目录（nav/NCX）的每一项指向某个块，就是一章的起点；第一章之前的块（封面、扉页）丢弃；
- 每章开头的标题块不进正文（用作章名的后备）；没有目录时退回「一个文档一章」；
- 章名写成普通段落（和目录标签相同）的也不进正文，紧跟的强调短行作为副标题；
- 版权页、出版社广告这类书末杂项在切章之前按文档整个跳过（标记 / 名称 / 内容特征，见 doc_skip_reason）；
- 脚注编号不进正文：位置记在 Para.refs，指向注释所在段落；注释开头的「编号 + 回链」也去掉，记在 Para.backref。
"""
from __future__ import annotations

import posixpath
import re
from urllib.parse import unquote

from lxml import etree

from .epub import NS, XHTML_TYPES, Epub
from .model import Book, Chapter, NoteRef, Para

HEADINGS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
TEXT_BLOCKS = HEADINGS | {'p', 'li', 'dt', 'dd', 'pre', 'div', 'blockquote', 'td', 'th', 'figcaption'}
CONTAINERS = TEXT_BLOCKS | {'section', 'article', 'ul', 'ol', 'dl', 'table', 'thead', 'tbody', 'tr',
                            'figure', 'aside', 'header', 'footer', 'main', 'body', 'hgroup'}
_MARKER = re.compile(r'(chapter|book|part|letter|volume)\s+([ivxlcdm]+|\d+)\.?\s*$', re.I)


def _clean_title(label: str) -> str:
    """目录标签若是「插图说明 + 章号」（Gutenberg 常见），只留章号。"""
    m = _MARKER.search(label)
    if m and label[:m.start()].strip():
        return m.group(0).strip()
    return label


SKIP_TAGS = {'script', 'style', 'nav', 'head', 'rt', 'rp'}
SKIP_TYPES = {'toc', 'landmarks', 'page-list', 'loi', 'lot', 'copyright-page', 'cover', 'titlepage',
              'halftitlepage', 'imprint', 'colophon', 'footnote', 'footnotes', 'endnote', 'endnotes',
              'rearnote', 'rearnotes', 'noteref', 'pagebreak'}
SKIP_IDS = {'pg-header', 'pg-footer'}
EPUB_TYPE = f'{{{NS["epub"]}}}type'
XLINK_HREF = '{http://www.w3.org/1999/xlink}href'
HAS_LETTER = re.compile(r'[A-Za-z]')
LABEL_RE = re.compile(r'[0-9*†‡§]{1,3}')           # 脚注编号：1~3 个数字或 * † ‡ §
SCHEME = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*:')    # 外部链接（http:、mailto:）
SENT = '\ue000'                              # 抽文字时脚注编号的占位符（私用区字符）
OPEN_QUOTES = ('', '“', '"', '‘', "'")
CAP_ALT = re.compile(r'[“"‘\']?[A-Za-z]')     # 花体首字母图片的替代文字：可带开引号的单个字母
CAP = '\ue001'                               # 抽文字时花体首字母图片的占位符（私用区字符）
BACK_PUNCT = re.compile(r'[.):\]]?\s*')             # 注释开头回链后面的「.」「)」等
BACK_GLYPH = re.compile(r'[↩↑^][\ufe0e\ufe0f]?|back|return', re.I)   # 注释末尾的回链符号


def _compact(name: str) -> str:
    """名称规范化：转小写，只留字母和数字。"""
    return re.sub(r'[\W_]+', '', name.lower())


def _ln(el) -> str:
    return etree.QName(el).localname.lower() if isinstance(el.tag, str) else ''


def _types(el) -> set[str]:
    """epub:type 和 role（去掉 doc- 前缀）合在一起。"""
    return set((el.get(EPUB_TYPE) or '').split()) | {r.removeprefix('doc-') for r in (el.get('role') or '').split()}


def _skipped(el) -> bool:
    if not isinstance(el.tag, str):
        return False
    if _ln(el) in SKIP_TAGS:
        return True
    if _types(el) & SKIP_TYPES:
        return True
    return el.get('id') in SKIP_IDS or 'pg-boilerplate' in (el.get('class') or '')


STYLE_TAGS = {'em', 'i', 'strong', 'b'}
MAX_SUBTITLE_WORDS = 25


def _all_styled(el) -> bool:
    """块里所有文字都在 em/i/strong/b 里。"""
    def styled(e) -> bool:
        while e is not None and e is not el:
            if _ln(e) in STYLE_TAGS:
                return True
            e = e.getparent()
        return False

    if (el.text or '').strip():
        return False
    for d in el.iterdescendants():
        if isinstance(d.tag, str) and (d.text or '').strip() and not styled(d):
            return False
        if (d.tail or '').strip() and not styled(d.getparent()):
            return False
    return True


def _is_subtitle(b: dict) -> bool:
    """副标题：不超过 25 个词、全在强调标签里、不是全大写、结尾不是句号/问号/叹号/省略号/冒号/分号。"""
    t = b['text']
    letters = [c for c in t if c.isalpha()]
    end = t.rstrip(' "\'’”)]')
    return (b.get('styled', False) and len(t.split()) <= MAX_SUBTITLE_WORDS and bool(letters)
            and not all(c.isupper() for c in letters) and not end.endswith(('.', '?', '!', '…', ':', ';')))


MAX_TITLE_PARA_WORDS = 10
IMAGE_EXTS = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'avif', 'bmp'}   # 只拷这些图片进阅读页


def _title_like(b: dict) -> bool:
    """已去掉标题块时，和章名相同的首段是否也是章名：全在强调标签里，或不超过 10 个词且结尾没有标点（诗的首行常带标点）。"""
    end = b['text'].rstrip(' "\'’”)]')
    return b.get('styled', False) or (len(b['text'].split()) <= MAX_TITLE_PARA_WORDS
                                      and not end.endswith((',', '.', ';', ':', '–', '—', '-', '…', '!', '?')))


def _block_of(el):
    """el 所在的文字块（自己或最近的 p、li、div 等祖先）；都不是就返回 el 自己。"""
    for x in [el, *el.iterancestors()]:
        if _ln(x) in TEXT_BLOCKS:
            return x
    return el


def _own_ids(a) -> set[str]:
    """一个链接「自己的」id：它和里面元素的 id，加上外层行内元素（如 sup、span）的 id，到所在文字块为止（不含文字块）。"""
    ids = {d.get('id') for d in a.iter() if isinstance(d.tag, str) and d.get('id')}
    for x in a.iterancestors():
        if _ln(x) in TEXT_BLOCKS:
            break
        if x.get('id'):
            ids.add(x.get('id'))
    return ids


def _alone(a, axis: str) -> bool:
    """a 所在的最近一层块或容器（p、li、aside……）里，a 前面（axis='preceding'）或后面（'following'）没有别的文字。
    只走这个块本身（开销和块的大小成正比，与整篇文档无关）。"""
    box = next((x for x in a.iterancestors() if _ln(x) in CONTAINERS), a.getparent())
    state = 'before'                                    # before → inside（a 里面）→ after
    for ev, e in etree.iterwalk(box, events=('start', 'end', 'comment', 'pi')):
        if ev == 'start':
            if e is a:
                if axis == 'preceding':
                    return True
                state = 'inside'
            elif state != 'inside' and isinstance(e.tag, str) and (e.text or '').strip():
                if (state == 'before') == (axis == 'preceding'):
                    return False
        else:
            if e is a:
                state = 'after'
            elif e is box or state == 'inside':
                continue
            if e is not box and (e.tail or '').strip() and (state == 'before') == (axis == 'preceding'):
                return False
    return True


def _marked(a) -> bool:
    """链接带脚注标记：在 sup 里（或里面有 sup），或者自己、父元素标了 noteref。"""
    par = a.getparent()
    return ('noteref' in _types(a) or (par is not None and 'noteref' in _types(par))
            or any(_ln(x) == 'sup' for x in a.iterancestors()) or any(_ln(x) == 'sup' for x in a.iterdescendants()))


class _Refs:
    """判断一个元素是不是脚注引用（见设计 §2.2）。docs：书里所有 XHTML 文档的路径。"""

    def __init__(self, ep: Epub, docs: set[str]):
        self.ep = ep
        self.docs = docs
        self.order = {item.path: k for k, item in enumerate(ep.spine())}    # 文档在阅读顺序里的位置
        self._ids: dict[str, dict] = {}
        self._pos: dict[str, dict] = {}
        self._blk_ids: dict = {}                  # 块元素 → 块里的 id 集合
        self._blk_links: dict = {}                # (块元素, 文档) → 块里书内链接的索引（见 _links）

    def find(self, path: str, frag: str):
        if not frag or path not in self.docs:
            return None
        if path not in self._ids:
            self._ids[path] = {e.get('id'): e for e in self.ep.tree(path).iter()
                               if isinstance(e.tag, str) and e.get('id')}
        return self._ids[path].get(frag)

    def _line_ids(self, blk) -> set[str]:
        """块里所有元素的 id（按块缓存）。"""
        if blk not in self._blk_ids:
            self._blk_ids[blk] = {d.get('id') for d in blk.iter() if isinstance(d.tag, str) and d.get('id')}
        return self._blk_ids[blk]

    def _links(self, blk, path: str) -> dict:
        """块里的书内链接（按块缓存）：'to'：(目标路径, 片段) → [链接]；'own'：链接自己的 id → [(链接, 目标路径, 片段)]。
        path：块所在的文档。"""
        if (blk, path) not in self._blk_links:
            to: dict[tuple[str, str], list] = {}
            own: dict[str, list] = {}
            for x in blk.iter():
                h = x.get('href') if _ln(x) == 'a' else None
                if not (h and '#' in h and not SCHEME.match(h)):
                    continue
                tp, f = self.ep.resolve(path, h), unquote(h.split('#', 1)[1])
                to.setdefault((tp, f), []).append(x)
                for i in _own_ids(x):
                    own.setdefault(i, []).append((x, tp, f))
            self._blk_links[blk, path] = {'to': to, 'own': own, 'n': sum(map(len, to.values()))}
        return self._blk_links[blk, path]

    def points_back(self, a, path: str, tpath: str, tfrag: str) -> bool:
        """目标锚点所在的那一行里，有没有链接指回 a 这个引用：一对链接里至少有一头要落在链接自己身上——
        要么 x 指向 a 自己的 id（正文引用一侧），要么 a 指向 x 自己的 id、x 指向 a 所在的这一行（注释开头的回链一侧）。
        两头都只落在整段的 id 上（段落互相引用、目录和章名互链）不算。查的都是按块缓存的索引，开销与块的大小无关。"""
        t = self.find(tpath, tfrag)
        if t is None:
            return False
        own, ids = _own_ids(a), self._line_ids(_block_of(a))
        links = self._links(_block_of(t), tpath)
        if any(x is not a for f in own for x in links['to'].get((path, f), ())):
            return True
        return any(x is not a and tp == path and (f in own or f in ids) for x, tp, f in links['own'].get(tfrag, ()))

    def earlier(self, a, path: str, t, tpath: str) -> bool:
        """目标 t 在阅读顺序上是否在 a 所在的块之前（前面的文档，或同一文档里更靠前的块）。"""
        if tpath != path:
            return self.order.get(tpath, -1) < self.order.get(path, -1)
        if path not in self._pos:
            self._pos[path] = {e: k for k, e in enumerate(self.ep.tree(path).iter())}
        pos = self._pos[path]
        return pos.get(t, -1) < pos.get(_block_of(a), -1) and not any(x is t for x in a.iterancestors())

    def ref_to_line(self, a, path: str, t, tpath: str) -> bool:
        """t 那一行里有没有带脚注标记的引用指向 a 所在的这一行（引用自己没有 id、注释只能链回整段的情形）。
        从 a 这一行的 id 和 t 那一行的链接里挑少的一边去查索引。"""
        own, ids = _own_ids(a), self._line_ids(_block_of(a))
        links = self._links(_block_of(t), tpath)
        if len(own) + len(ids) <= links['n']:
            cands = (x for f in (*own, *ids) for x in links['to'].get((path, f), ()))
        else:
            cands = (x for (tp, f), xs in links['to'].items() if tp == path and (f in own or f in ids) for x in xs)
        return any(x is not a and _marked(x) for x in cands)

    def check(self, el, path: str, glyph_ok: bool = True) -> dict | None:
        """el 是脚注引用时返回 {'label', 'target': (路径, 片段), 'back': ...}，否则 None。
        back：el 若在段首，就是注释开头的回链——目标那一行链回来（或链回 el 这一行的带标记引用、el 在段首），
        且目标在阅读顺序上更靠前；目标在后面的是段首的脚注引用。
        注释末尾只有 ↩ ↑ ^ back return 的链接、指向一个脚注引用时，也当回链，另加 'tail': True。
        glyph_ok=False：校验回链指向的那个引用时用，不再走回链符号这一支（两个回链符号互指时不会无限递归）。"""
        typed = 'noteref' in _types(el)
        if _ln(el) != 'a':
            if not typed:                                   # <sup epub:type="noteref"><a>1</a></sup>
                return None
            el = next((d for d in el.iterdescendants() if _ln(d) == 'a'), None)
            if el is None:
                return None
        href = el.get('href')
        if not href or SCHEME.match(href):
            return None
        par = el.getparent()
        typed = typed or 'noteref' in _types(el) or (par is not None and 'noteref' in _types(par))
        label = ''.join(''.join(el.itertext()).split())
        tpath = self.ep.resolve(path, href)
        tfrag = unquote(href.split('#', 1)[1]) if '#' in href else ''
        if glyph_ok and label and not typed and BACK_GLYPH.fullmatch(label):
            t = self.find(tpath, tfrag)
            if (t is not None and _alone(el, 'following')
                    and any(_ln(y) == 'a' and tfrag in _own_ids(y) and self.check(y, tpath, glyph_ok=False) is not None
                            for y in _block_of(t).iter())):
                return {'label': label, 'target': (tpath, tfrag), 'back': True, 'tail': True}
            return None
        if not label or (not typed and not LABEL_RE.fullmatch(label)):
            return None
        if not typed and (not tfrag or tpath not in self.docs):
            return None
        mutual = self.points_back(el, path, tpath, tfrag)
        t = self.find(tpath, tfrag)
        back = (t is not None and (mutual or (self.ref_to_line(el, path, t, tpath) and _alone(el, 'preceding')))
                and self.earlier(el, path, t, tpath))
        if typed or mutual or back or _marked(el):
            return {'label': label, 'target': (tpath, tfrag), 'back': back}
        return None


def _looks_like_ref(a) -> bool:
    """链接看起来像脚注引用：标了 noteref（自己或外层），或 href 带片段且文字是脚注编号（1~3 个数字或 * † ‡ §）。"""
    par = a.getparent()
    if 'noteref' in _types(a) or (par is not None and 'noteref' in _types(par)):
        return True
    return '#' in a.get('href', '') and bool(LABEL_RE.fullmatch(''.join(''.join(a.itertext()).split())))


def _finish(raw: str, found: list[dict]) -> tuple[str, list[tuple[int, dict]], dict | None]:
    """去掉占位符得到正文，算出每个脚注引用在正文里的位置（偏移按最终的 en 算）。
    段首的脚注链接如果是回链（见 _Refs.check 的 back），就是注释开头的「编号 + 回链」：连同后面的「.」一起去掉，单独返回；
    注释末尾的 ↩ 回链也去掉，没有开头回链时把它当回链返回。"""
    s = re.sub(r'\s+', ' ', raw)
    pieces = s.split(SENT)
    if len(pieces) != len(found) + 1:                   # 原文里本来就有这个私用区字符：这段不记脚注
        return re.sub(r'\s+', ' ', s.replace(SENT, '')).strip(), [], None
    text, marks = pieces[0], []
    for r, nxt in zip(found, pieces[1:]):
        if text.endswith(' ') and (not nxt or nxt[0] in ' .,;:!?)]’”'):
            text = text[:-1]                            # 「Okhtyrka ¹ was」→「Okhtyrka was」
        marks.append((len(text), r))
        text += nxt
    lead = len(text) - len(text.lstrip())
    text = text.strip()
    marks = [(min(max(p - lead, 0), len(text)), r) for p, r in marks]
    tails = [r for _, r in marks if r.get('tail')]
    marks = [(p, r) for p, r in marks if not r.get('tail')]
    text = text.rstrip()                                # 末尾的 ↩ 去掉后不留空格
    marks = [(min(p, len(text)), r) for p, r in marks]
    back = None
    if marks and marks[0][0] == 0 and marks[0][1]['back']:
        back = marks.pop(0)[1]
        cut = BACK_PUNCT.match(text).end()
        text = text[cut:]
        marks = [(max(p - cut, 0), r) for p, r in marks]
    return text, marks, back or (tails[0] if tails else None)


def _is_leaf(el) -> bool:
    return _ln(el) in TEXT_BLOCKS and not any(_ln(d) in CONTAINERS for d in el.iterdescendants())


def _cap_letter(e) -> str:
    """花体首字母图片的替代文字：<img> 的 alt 是单个英文字母，前面可以带一个开引号（《傲慢与偏见》章首的
    <img alt="N">、<img alt="“I">）；不是就返回空串。"""
    alt = (e.get('alt') or '').strip() if isinstance(e.tag, str) and _ln(e) == 'img' else ''
    return alt if CAP_ALT.fullmatch(alt) else ''


def _text(el, refs: _Refs | None = None, path: str = '', found: list | None = None,
          caps: list | None = None) -> str:
    """块的文字（空白规范化）。给了 refs 和 found 时，脚注引用换成占位符 SENT，引用信息按顺序追加到 found。
    给了 caps 时，块里第一张替代文字是单个字母的图片换成占位符 CAP，图片追加到 caps（由调用方决定是不是花体首字母）。"""
    out: list[str] = []

    def rec(e, top: bool = False) -> None:
        r = refs.check(e, path) if found is not None and isinstance(e.tag, str) else None
        if r is not None:
            found.append(r)
            out.append(SENT)
        elif caps is not None and not caps and _cap_letter(e):
            caps.append(e)
            out.append(CAP)
        elif top or not _skipped(e):
            if _ln(e) == 'br':
                out.append(' ')
            if isinstance(e.tag, str) and e.text:
                out.append(e.text)
            for c in e:
                rec(c)
        if not top and e.tail:
            out.append(e.tail)

    rec(el, top=True)
    return re.sub(r'\s+', ' ', ''.join(out)).strip()


DOC_SKIP_TYPES = SKIP_TYPES | {'seriespage'}
NAME_KEYWORDS = ('copyright', 'imprint', 'colophon', 'also by', 'about the publisher', 'other books', 'newsletter')
E_PREFIXED = {'copyright', 'imprint'}                      # eCopyright、eImprint
NAME_EXACT = {'ad', 'ads', 'bm'}                           # 只用于文件名，且要整段相等
MAX_BOILERPLATE_WORDS = 400


def _has_seq(words: list[str], seq: list[str]) -> bool:
    return any(words[i:i + len(seq)] == seq for i in range(len(words) - len(seq) + 1))


def _label_hit(label: str) -> str:
    """目录标签按整词匹配：关键词的词必须连续出现（Imprinting、Mother Books 不算）。ad/ads/bm 不用于标签。"""
    words = re.findall(r'[a-z]+', label.lower())
    return next((''.join(k.split()) for k in NAME_KEYWORDS if _has_seq(words, k.split())), '')


def _stem_hit(stem: str, exact: bool = True) -> str:
    """文件名：按非字母和驼峰拆词后整词匹配（02_eCopyright → e、copyright）；ad/ads/bm 去掉数字和符号后整段相等才算。
    exact=False：不用 ad/ads/bm 这条（文件在目录里时）。"""
    words = re.findall(r'[a-z]+', re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', stem).lower())
    for k in NAME_KEYWORDS:
        seq = k.split()
        if _has_seq(words, seq) or ''.join(seq) in words or (k in E_PREFIXED and 'e' + k in words):
            return ''.join(seq)
    bare = re.sub(r'[\d\W_]+', '', stem.lower())
    return bare if exact and bare in NAME_EXACT else ''


STRONG_SIGNALS = ('All rights reserved', 'ISBN')
_PUBLISHER = re.compile(r'\b(Publishing|Publishers)\b(\s+(Plc|Ltd|Limited|Group|House|Inc))?|\b[A-Z][a-z]+ (Press|Books)\b')


def _content_signals(text: str) -> tuple[list[str], list[str]]:
    """返回 (强信号, 弱信号)。"""
    strong, weak = [], []
    if re.search(r'all rights reserved', text, re.I):
        strong.append('All rights reserved')
    if re.search(r'\bISBN\b', text):
        strong.append('ISBN')
    if text.count('©') >= 2:
        strong.append(f'©×{text.count("©")}')
    if re.search(r'www\.|https?:', text, re.I):
        weak.append('网址')
    if _PUBLISHER.search(text):
        weak.append('出版社')
    return strong, weak


def _visible_text(body) -> str:
    """文档里看得见的文字（不含 script/style 等），空白规范化。"""
    out: list[str] = []
    for e in body.iter():
        if isinstance(e.tag, str) and _ln(e) not in SKIP_TAGS:
            out.append(e.text or '')
        out.append(e.tail or '')
    return ' '.join(' '.join(out).split())


def doc_skip_reason(path: str, body, labels: list[str], in_toc: bool = False, linked: bool = False) -> str:
    """整个文档是版权页、广告、出版社信息这类杂项时返回原因（「标记（…）」「名称（…）」「内容特征（…）」），否则返回空串。
    labels：目录里指向整个文件（无片段）的标签；带片段的目录项不算。
    in_toc：有目录项指向这个文件（带不带片段都算），这时文件名不用 ad/ads/bm 整段相等那条；
    linked：别的（不跳过的）文档有书内链接指向它（如尾注），这时不按内容特征跳过。"""
    tops = [body]
    kids = [c for c in body if isinstance(c.tag, str)]
    if len(kids) == 1 and _ln(kids[0]) == 'section':          # 最外层 section
        tops.append(kids[0])
    marks = set().union(*(_types(t) for t in tops)) & DOC_SKIP_TYPES
    if marks:
        return f'标记（{"、".join(sorted(marks))}）'
    stem = posixpath.splitext(posixpath.basename(path))[0]
    hit = _stem_hit(stem, exact=not in_toc) or next((h for h in map(_label_hit, labels) if h), '')
    if hit:
        return f'名称（{hit}）'
    text = _visible_text(body)
    strong, weak = _content_signals(text)
    sig = strong + weak
    if not linked and len(text.split()) <= MAX_BOILERPLATE_WORDS and len(sig) >= 2 and strong:
        return f'内容特征（{"、".join(sig)}）'
    return ''


def _image_src(el) -> str | None:
    return el.get('src') or el.get(XLINK_HREF) or el.get('href')


def _drop_cap(raw: str, caps: list) -> str:
    """处理 _text 留下的占位符 CAP：图片在块的最前面、后面还有正文时是花体首字母，把字母拼回正文
    （「<img alt="N">OT all that」→「NOT all that」），caps 里留着这张图（不再当插图）；否则去掉占位符、清空 caps，
    图片照旧当插图。"""
    if not caps:
        return raw
    before, _, after = raw.partition(CAP)
    if before.strip() in OPEN_QUOTES and HAS_LETTER.search(after):      # 图片前面最多只有一个开引号（“<img alt="M">）
        return before.strip() + _cap_letter(caps[0]) + after
    caps.clear()
    return before + after


def _walk(el, path: str, ep: Epub, blocks: list[dict], anchors: dict, skipped_anchors: set, refs: _Refs) -> None:
    if not isinstance(el.tag, str):
        return
    if _skipped(el):
        for d in el.iter():
            if isinstance(d.tag, str) and d.get('id'):
                skipped_anchors.add((path, d.get('id')))
        return
    if el.get('id'):
        anchors.setdefault((path, el.get('id')), len(blocks))
    tag = _ln(el)
    if tag in ('img', 'image'):
        src = _image_src(el)
        if src:
            blocks.append({'kind': 'image', 'path': ep.resolve(path, src)})
        return
    if _is_leaf(el):
        found: list[dict] = []
        caps: list = []
        raw = _drop_cap(_text(el, refs, path, found, caps), caps)
        for d in el.iterdescendants():
            if not isinstance(d.tag, str):
                continue
            if d.get('id'):
                anchors.setdefault((path, d.get('id')), len(blocks))
            if _ln(d) in ('img', 'image') and _image_src(d) and not any(d is c for c in caps):
                blocks.append({'kind': 'image', 'path': ep.resolve(path, _image_src(d))})
        text, marks, back = _finish(raw, found)
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'heading' if tag in HEADINGS else 'text', 'text': text, 'styled': _all_styled(el),
                           'refs': marks, 'back': back})
        elif text and tag in HEADINGS:                  # 没有字母的标题（诗的编号 712）：只用来判断章首有标题，不进正文
            blocks.append({'kind': 'heading', 'text': text, 'bare': True})
        return
    buf = [el.text or '']
    found = []
    start = len(blocks)

    def flush() -> None:
        text, marks, back = _finish(''.join(buf), found)
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'text', 'text': text, 'refs': marks, 'back': back})
        elif (back and back.get('tail') and len(blocks) > start and blocks[-1]['kind'] == 'text'
              and not blocks[-1].get('back')):
            blocks[-1]['back'] = back                   # <aside><p>注释</p><a>↩</a></aside>：回链归给前面那段
        buf.clear()
        found.clear()

    for c in el:
        if not isinstance(c.tag, str):
            buf.append(c.tail or '')
            continue
        r = refs.check(c, path) if _skipped(c) else None
        if (_ln(c) in CONTAINERS or _ln(c) in ('img', 'image') or (_skipped(c) and r is None)
                or any(_ln(d) in CONTAINERS or _ln(d) in ('img', 'image') for d in c.iterdescendants())):
            flush()
            _walk(c, path, ep, blocks, anchors, skipped_anchors, refs)
            buf.append(c.tail or '')
        else:
            for d in c.iter():
                if isinstance(d.tag, str) and d.get('id'):
                    anchors.setdefault((path, d.get('id')), len(blocks))
            if r is not None:                               # 带 noteref 标记的子元素：已经查过，不再查一遍
                found.append(r)
                buf.append(SENT + (c.tail or ''))
            else:
                buf.append(_text(c, refs, path, found) + (c.tail or ''))
    flush()


def _is_image(path: str, media_types: dict[str, str]) -> bool:
    """扩展名是常见图片格式，manifest 里写了类型的还得是 image/*（别的文件拷进阅读页会被当网页打开）。"""
    ext = posixpath.splitext(path)[1].lower().lstrip('.')
    mt = media_types.get(path, '')
    return ext in IMAGE_EXTS and (not mt or mt.lower().startswith('image/'))


def extract(ep: Epub) -> tuple[Book, dict[str, bytes]]:
    blocks: list[dict] = []
    anchors: dict[tuple[str, str], int] = {}
    skipped_anchors: set[tuple[str, str]] = set()
    doc_start: dict[str, int] = {}
    doc_end: dict[str, int] = {}                      # 文档的块范围 [doc_start, doc_end)
    empty_docs: set[str] = set()
    toc = ep.toc()
    labels: dict[str, list[str]] = {}
    for label, path, frag in toc:
        if not frag:                                          # 只认指向整个文件的目录项
            labels.setdefault(path, []).append(label)
    in_toc = {path for _, path, _ in toc}
    skipped_docs: list[tuple[str, str]] = []
    refs = _Refs(ep, {i.path for i in ep.spine() if i.media_type in XHTML_TYPES})
    bodies: dict[str, object] = {}
    linked_from: dict[str, set[str]] = {}             # 文档 → 有脚注式链接指向它的其他文档（目录页的整文件链接不算）
    for item in ep.spine():
        if not item.linear or item.media_type not in XHTML_TYPES or 'nav' in item.properties:
            continue
        root = ep.tree(item.path)
        body = next((e for e in root.iter() if _ln(e) == 'body'), None)
        if body is None:
            continue
        bodies[item.path] = body
        for e in body.iter():
            h = e.get('href') if _ln(e) == 'a' else None
            if h and not SCHEME.match(h) and not h.startswith('#') and _looks_like_ref(e):
                t = ep.resolve(item.path, h)
                if t != item.path:
                    linked_from.setdefault(t, set()).add(item.path)
    reasons = {path: doc_skip_reason(path, body, labels.get(path, []), path in in_toc) for path, body in bodies.items()}
    for path, body in bodies.items():                 # 被不跳过的文档链接到的（尾注等）：不按内容特征跳过
        if reasons[path] and any(not reasons[s] for s in linked_from.get(path, ())):
            reasons[path] = doc_skip_reason(path, body, labels.get(path, []), path in in_toc, linked=True)
    for path, body in bodies.items():
        if reasons[path]:
            skipped_docs.append((posixpath.basename(path), reasons[path]))
            continue
        doc_start[path] = len(blocks)
        _walk(body, path, ep, blocks, anchors, skipped_anchors, refs)
        doc_end[path] = len(blocks)
        if all(b.get('bare') for b in blocks[doc_start[path]:]):     # 只有没字母的标题也算空文档
            empty_docs.add(path)

    starts: dict[int, str] = {}
    for label, path, frag in toc:
        if (path, frag) in skipped_anchors or (not frag and path in empty_docs):
            continue
        if frag and (path, frag) not in anchors and path in empty_docs:
            continue
        idx = anchors.get((path, frag), doc_start.get(path)) if frag else doc_start.get(path)
        if idx is None or idx >= len(blocks):
            continue
        starts[idx] = _clean_title(label) or starts.get(idx, '')      # 同一位置有多个目录项（部 + 章）时取后者
    if not starts:
        for idx in doc_start.values():
            if idx < len(blocks):
                starts.setdefault(idx, '')

    for i, b in enumerate(blocks):
        b['i'] = i
    book = Book(title=ep.title or '未命名', author=ep.author, skipped_docs=skipped_docs)
    para_of: dict[int, str] = {}             # 块序号 → 段落 id（只记文字段）
    linked: list[tuple[Para, dict]] = []     # 带脚注引用或回链的段落，全书切完后再解析目标
    images: dict[str, bytes] = {}
    names: dict[str, str] = {}               # 包内路径 → 输出相对路径
    media_types = {i.path: i.media_type for i in ep.manifest()}
    bounds = sorted(starts)
    for i, s in enumerate(bounds):
        e = bounds[i + 1] if i + 1 < len(bounds) else len(blocks)
        chunk = blocks[s:e]
        title = starts[s]
        had_text = any(b['kind'] != 'image' and not b.get('bare') for b in chunk)     # 只剩章名的分部页（BEFORE）也保留，一章一页
        lead = 0                                            # 章首的图片/标题串：标题不进正文，图片保留
        while lead < len(chunk) and chunk[lead]['kind'] != 'text':
            lead += 1
        heads = [b for b in chunk[:lead] if b['kind'] == 'heading']
        if heads:
            title = title or next((b['text'] for b in heads if not b.get('bare')), '')
        kept = [b for b in chunk[:lead] if b['kind'] != 'heading']
        sub_at = len(kept) if heads and chunk[lead - 1]['kind'] == 'heading' else None   # 紧跟章名的位置
        chunk = kept + [b for b in chunk[lead:] if not b.get('bare')]
        first = next((k for k, b in enumerate(chunk) if b['kind'] == 'text'), None)
        if (first is not None and _compact(title) and _compact(chunk[first]['text']) == _compact(title)
                and (not heads or _title_like(chunk[first]))):
            chunk = chunk[:first] + chunk[first + 1:]           # 章名写成了普通段落（已有标题块时要像章名：诗的首行常作题）
            sub_at = first
        subtitle = ''
        if (sub_at is not None and sub_at < len(chunk) and chunk[sub_at]['kind'] == 'text'
                and not chunk[sub_at].get('refs') and _is_subtitle(chunk[sub_at])
                and any(b['kind'] == 'text' for b in chunk[sub_at + 1:])):
            if _compact(chunk[sub_at]['text']) != _compact(title):  # 和章名相同的不当副标题，直接去掉
                subtitle = chunk[sub_at]['text']                # 副标题必须紧跟章名（中间不隔图片），后面还要有正文，不带脚注
            chunk = chunk[:sub_at] + chunk[sub_at + 1:]
        if not had_text:
            continue
        n = len(book.chapters) + 1
        ch = Chapter(id=f'c{n}', title=title or f'Part {n}', subtitle=subtitle)
        for b in chunk:
            pid = f'c{n}-p{len(ch.paras) + 1}'
            if b['kind'] == 'image':
                data = ep.files.get(b['path'])
                if data is None or not _is_image(b['path'], media_types):
                    continue
                if b['path'] not in names:
                    base = posixpath.basename(b['path'])
                    name = f'images/{base}'
                    if name in images:
                        name = f'images/{len(images)}-{base}'
                    names[b['path']] = name
                    images[name] = data
                ch.paras.append(Para(id=pid, kind='image', src=names[b['path']]))
            else:
                ch.paras.append(Para(id=pid, en=b['text']))
                para_of[b['i']] = pid
                if b.get('refs') or b.get('back'):
                    linked.append((ch.paras[-1], b))
        book.chapters.append(ch)

    def target_pid(t: tuple[str, str]) -> str:
        """锚点所在段落的 id；锚点落在丢掉的块上（指向本文档之后）时不越到下一个文档，留空。
        锚点在没有字母的标题上时，往后找（和这种标题不建块时一样）。"""
        idx = anchors.get(t) if t not in skipped_anchors else None
        while idx is not None and idx < len(blocks) and blocks[idx].get('bare'):
            idx += 1
        if idx is None or not doc_start.get(t[0], 0) <= idx < doc_end.get(t[0], 0):
            return ''
        return para_of.get(idx, '')

    for para, b in linked:
        para.refs = [NoteRef(start=s, label=r['label'], target=target_pid(r['target'])) for s, r in b.get('refs', [])]
        if b.get('back'):
            para.backref = target_pid(b['back']['target'])
    return book, images
