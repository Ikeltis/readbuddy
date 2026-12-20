"""① EPUB → Book：按目录锚点切章，章节内按阅读顺序取段落和插图。

- 先把所有 spine 文档展平成一串「块」（文字段落、标题、图片），同时记下每个 id 落在第几块；
- 目录（nav/NCX）的每一项指向某个块，就是一章的起点；第一章之前的块（封面、扉页）丢弃；
- 每章开头的标题块不进正文（用作章名的后备）；没有目录时退回「一个文档一章」；
- 章名写成普通段落（和目录标签相同）的也不进正文，紧跟的强调短行作为副标题；
- 版权页、出版社广告这类书末杂项在切章之前按文档整个跳过（标记 / 名称 / 内容特征，见 doc_skip_reason）。
"""
from __future__ import annotations

import posixpath
import re

from lxml import etree

from .epub import NS, XHTML_TYPES, Epub
from .model import Book, Chapter, Para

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


def _is_leaf(el) -> bool:
    return _ln(el) in TEXT_BLOCKS and not any(_ln(d) in CONTAINERS for d in el.iterdescendants())


def _text(el) -> str:
    out: list[str] = []

    def rec(e, top: bool = False) -> None:
        if top or not _skipped(e):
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


def _stem_hit(stem: str) -> str:
    """文件名：按非字母和驼峰拆词后整词匹配（02_eCopyright → e、copyright）；ad/ads/bm 去掉数字和符号后整段相等才算。"""
    words = re.findall(r'[a-z]+', re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', stem).lower())
    for k in NAME_KEYWORDS:
        seq = k.split()
        if _has_seq(words, seq) or ''.join(seq) in words or (k in E_PREFIXED and 'e' + k in words):
            return ''.join(seq)
    bare = re.sub(r'[\d\W_]+', '', stem.lower())
    return bare if bare in NAME_EXACT else ''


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


def doc_skip_reason(path: str, body, labels: list[str]) -> str:
    """整个文档是版权页、广告、出版社信息这类杂项时返回原因（「标记（…）」「名称（…）」「内容特征（…）」），否则返回空串。
    labels：目录里指向整个文件（无片段）的标签；带片段的目录项不算。"""
    tops = [body]
    kids = [c for c in body if isinstance(c.tag, str)]
    if len(kids) == 1 and _ln(kids[0]) == 'section':          # 最外层 section
        tops.append(kids[0])
    marks = set().union(*(_types(t) for t in tops)) & DOC_SKIP_TYPES
    if marks:
        return f'标记（{"、".join(sorted(marks))}）'
    stem = posixpath.splitext(posixpath.basename(path))[0]
    hit = _stem_hit(stem) or next((h for h in map(_label_hit, labels) if h), '')
    if hit:
        return f'名称（{hit}）'
    text = _visible_text(body)
    strong, weak = _content_signals(text)
    sig = strong + weak
    if len(text.split()) <= MAX_BOILERPLATE_WORDS and len(sig) >= 2 and strong:
        return f'内容特征（{"、".join(sig)}）'
    return ''


def _image_src(el) -> str | None:
    return el.get('src') or el.get(XLINK_HREF) or el.get('href')


def _walk(el, path: str, ep: Epub, blocks: list[dict], anchors: dict, skipped_anchors: set) -> None:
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
        for d in el.iterdescendants():
            if not isinstance(d.tag, str):
                continue
            if d.get('id'):
                anchors.setdefault((path, d.get('id')), len(blocks))
            if _ln(d) in ('img', 'image') and _image_src(d):
                blocks.append({'kind': 'image', 'path': ep.resolve(path, _image_src(d))})
        text = _text(el)
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'heading' if tag in HEADINGS else 'text', 'text': text, 'styled': _all_styled(el)})
        return
    buf = [el.text or '']

    def flush() -> None:
        text = re.sub(r'\s+', ' ', ''.join(buf)).strip()
        if text and HAS_LETTER.search(text):
            blocks.append({'kind': 'text', 'text': text})
        buf.clear()

    for c in el:
        if not isinstance(c.tag, str):
            buf.append(c.tail or '')
            continue
        if (_ln(c) in CONTAINERS or _ln(c) in ('img', 'image') or _skipped(c)
                or any(_ln(d) in CONTAINERS or _ln(d) in ('img', 'image') for d in c.iterdescendants())):
            flush()
            _walk(c, path, ep, blocks, anchors, skipped_anchors)
            buf.append(c.tail or '')
        else:
            for d in c.iter():
                if isinstance(d.tag, str) and d.get('id'):
                    anchors.setdefault((path, d.get('id')), len(blocks))
            buf.append(_text(c) + (c.tail or ''))
    flush()


def extract(ep: Epub) -> tuple[Book, dict[str, bytes]]:
    blocks: list[dict] = []
    anchors: dict[tuple[str, str], int] = {}
    skipped_anchors: set[tuple[str, str]] = set()
    doc_start: dict[str, int] = {}
    empty_docs: set[str] = set()
    toc = ep.toc()
    labels: dict[str, list[str]] = {}
    for label, path, frag in toc:
        if not frag:                                          # 只认指向整个文件的目录项
            labels.setdefault(path, []).append(label)
    skipped_docs: list[tuple[str, str]] = []
    for item in ep.spine():
        if not item.linear or item.media_type not in XHTML_TYPES or 'nav' in item.properties:
            continue
        root = ep.tree(item.path)
        body = next((e for e in root.iter() if _ln(e) == 'body'), None)
        if body is None:
            continue
        reason = doc_skip_reason(item.path, body, labels.get(item.path, []))
        if reason:
            skipped_docs.append((posixpath.basename(item.path), reason))
            continue
        doc_start[item.path] = len(blocks)
        _walk(body, item.path, ep, blocks, anchors, skipped_anchors)
        if len(blocks) == doc_start[item.path]:
            empty_docs.add(item.path)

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

    book = Book(title=ep.title or '未命名', author=ep.author, skipped_docs=skipped_docs)
    images: dict[str, bytes] = {}
    names: dict[str, str] = {}               # 包内路径 → 输出相对路径
    bounds = sorted(starts)
    for i, s in enumerate(bounds):
        e = bounds[i + 1] if i + 1 < len(bounds) else len(blocks)
        chunk = blocks[s:e]
        title = starts[s]
        had_text = any(b['kind'] != 'image' for b in chunk)     # 只剩章名的分部页（BEFORE）也保留，一章一页
        lead = 0                                            # 章首的图片/标题串：标题不进正文，图片保留
        while lead < len(chunk) and chunk[lead]['kind'] != 'text':
            lead += 1
        heads = [b for b in chunk[:lead] if b['kind'] == 'heading']
        if heads:
            title = title or heads[0]['text']
        kept = [b for b in chunk[:lead] if b['kind'] != 'heading']
        sub_at = len(kept) if heads and chunk[lead - 1]['kind'] == 'heading' else None   # 紧跟章名的位置
        chunk = kept + chunk[lead:]
        first = next((k for k, b in enumerate(chunk) if b['kind'] == 'text'), None)
        if first is not None and _compact(title) and _compact(chunk[first]['text']) == _compact(title):
            chunk = chunk[:first] + chunk[first + 1:]           # 章名写成了普通段落
            sub_at = first
        subtitle = ''
        if (sub_at is not None and sub_at < len(chunk) and chunk[sub_at]['kind'] == 'text'
                and _is_subtitle(chunk[sub_at]) and any(b['kind'] == 'text' for b in chunk[sub_at + 1:])):
            subtitle = chunk[sub_at]['text']                    # 副标题必须紧跟章名（中间不隔图片），后面还要有正文
            chunk = chunk[:sub_at] + chunk[sub_at + 1:]
        if not had_text:
            continue
        n = len(book.chapters) + 1
        ch = Chapter(id=f'c{n}', title=title or f'Part {n}', subtitle=subtitle)
        for b in chunk:
            pid = f'c{n}-p{len(ch.paras) + 1}'
            if b['kind'] == 'image':
                data = ep.files.get(b['path'])
                if data is None:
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
        book.chapters.append(ch)
    return book, images
