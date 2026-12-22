"""⑤ book.json → 静态网页（index.html + 每章一页 + assets/）。可直接用 file:// 打开。"""
from __future__ import annotations

import html
import json
import re
from collections.abc import Container, Mapping
from importlib import resources
from pathlib import Path

from .audio import has_audio
from .ecdict import LEVEL_NAMES, best_sense
from .model import WORD_RE, Analysis, Book, Chapter, Chunk, Note, NoteRef, Para, Part

LEVEL_OPTIONS = [(2, '四级及以上'), (3, '六级及以上'), (4, '考研及以上'), (5, '雅思/托福及以上'), (6, 'GRE 及以上')]
DEFAULT_LEVEL = 3


def esc(s: str) -> str:
    return html.escape(s or '', quote=True)


_JS_ESC = (('<', '\\u003c'), ('>', '\\u003e'), ('&', '\\u0026'), ('\u2028', '\\u2028'), ('\u2029', '\\u2029'))


def _js_json(obj, **kw) -> str:
    """JSON 嵌入内联 <script>/.js：转义 < > & 与 U+2028/2029，浏览器解析后数据不变。"""
    s = json.dumps(obj, ensure_ascii=False, **kw)
    for a, b in _JS_ESC:
        s = s.replace(a, b)
    return s


def _words(en: str, a: int, b: int, lem: dict[int, str], after_mark: bool = False,
           sense: dict[int, int] | None = None) -> str:
    """把 [a, b) 里的词包成可点的 .w。after_mark：紧跟在专名/词条后面，开头的 ’s 是所有格，不单独成词。
    sense：单词起始偏移 → 弹窗里先显示第几行释义（data-s，没有就按原来的行序）。"""
    out, pos = [], a
    for m in WORD_RE.finditer(en, a, b):
        if after_mark and m.start() == a + 1 and en[a] in "'’" and m.group() == 's':
            continue
        out.append(esc(en[pos:m.start()]))
        k = lem.get(m.start())
        dl = f' data-l="{esc(k)}"' if k else ''
        si = (sense or {}).get(m.start())
        ds = f' data-s="{si}"' if si else ''
        out.append(f'<span class="w"{dl}{ds}>{m.group()}</span>')
        pos = m.end()
    out.append(esc(en[pos:b]))
    return ''.join(out)


def sense_marks(p: Para, dictionary: Mapping[str, tuple[str, str]]) -> dict[int, int]:
    """按 p.wpos（单词的 spaCy 词性）算出弹窗先显示第几行释义；词头的找法和 reader.js 的 wordHtml 一致。"""
    lem, out = dict(p.lem), {}
    for s, upos in p.wpos:
        m = WORD_RE.match(p.en, s)
        if m is None:
            continue
        low = m.group().lower()
        key = lem.get(s) or (low if low in dictionary else re.sub(r"['’]s$", '', low))
        if key in dictionary:
            i = best_sense(dictionary[key][1].split('\n'), upos)
            if i:
                out[s] = i
    return out


def ref_html(fid: str, r: NoteRef) -> str:
    """正文里的脚注上标。fid 为空：找不到注释（或注释所在章没生成），只显示编号、点了没反应。"""
    if fid:
        return f'<sup class="fn" data-f="{fid}" aria-label="脚注 {esc(r.label)}">{esc(r.label)}</sup>'
    return f'<sup class="fn dead">{esc(r.label)}</sup>'


def analyses_of(p: Para) -> dict[int, Analysis]:
    """句子下标 → 解析；下标超出断句范围的丢掉（没有断句时整段算一句）。"""
    n = len(p.sents) or 1
    return {a.sent: a for a in p.analyses if 0 <= a.sent < n}


def ls_button(pid: str, a: Analysis) -> str:
    """句末的「析」按钮：data-lv 给难度筛选用，aria-controls 指向下面的解析面板。"""
    return (f'<button type="button" class="ls" data-lv="{a.level}" aria-expanded="false" '
            f'aria-controls="{pid}-a{a.sent}" title="长难句解析">析</button>')


def _chunks_html(chunks: list[Chunk]) -> str:
    """原句分块着色：块之间补一个空格，以标点开头的块紧贴前一块。"""
    out = []
    for i, c in enumerate(chunks):
        sep = '' if i == 0 or re.match(r'[,.;:!?’”)\]…—]', c.text) else ' '
        out.append(f'{sep}<span class="ck {c.role}">{esc(c.text)}</span>')
    return ''.join(out)


LEGEND = ('<div class="legend"><span><i class="main"></i>主干</span><span><i class="sub"></i>从句</span>'
          '<span><i class="mod"></i>修饰成分</span><span><i class="ins"></i>插入语</span></div>')


def analysis_html(pid: str, a: Analysis) -> str:
    """长难句解析面板（默认隐藏，点句末的「析」展开）。所有文字都转义；空的小节不出现。"""
    tags = ''.join(f'<span class="tag">{esc(t)}</span>' for t in a.tags)
    h = (f'<section class="panel" id="{pid}-a{a.sent}" hidden aria-label="长难句解析">'
         f'<div class="ph"><span class="t">长难句</span><span class="tag k">{LEVEL_NAMES[a.level]}</span>{tags}'
         f'<span class="tag">{a.words} 词</span></div>'
         f'<div class="sec"><div class="h">结构</div><div class="struct" lang="en">{_chunks_html(a.chunks)}</div>'
         f'{LEGEND}</div>')
    if a.trunk_en or a.trunk_zh:
        h += (f'<div class="sec"><div class="h">主干</div><div class="trunk"><span class="sv" lang="en">'
              f'{esc(a.trunk_en)}</span>　→　{esc(a.trunk_zh)}</div></div>')
    if a.layers:                # 每层：第一行英文片段，第二行「作用」小标签（没有就不显示）加中文意思，不用分隔符
        items = ''.join(f'<li><span class="en" lang="en">{esc(x.en)}</span><span class="cn">'
                        + (f'<span class="tag">{esc(x.role)}</span>' if x.role else '') + f'{esc(x.zh)}</span></li>'
                        for x in a.layers)
        h += f'<div class="sec"><div class="h">逐层意思</div><ol class="layers">{items}</ol></div>'
    if a.point:
        h += f'<div class="sec point"><div class="h">难点</div>{esc(a.point)}</div>'
    if a.how:
        h += f'<div class="sec how"><div class="h">怎么读懂</div>{esc(a.how)}</div>'
    return h + '</section>'


def sentence_start(text: str, words: int = 8) -> str:
    """章末列表里显示的句子开头：前 words 个词，后面还有就加省略号。"""
    parts = text.split()
    return ' '.join(parts[:words]) + (' …' if len(parts) > words else '')


def render_en(p: Para, targets: Container[str] | None = None,
              dictionary: Mapping[str, tuple[str, str]] | None = None) -> str:
    """targets：网页里有的段落 id（脚注弹窗要从那里取注释）；None 表示不检查。
    dictionary：本书小词典（按词性挑弹窗第一行释义用）；None 表示不挑。"""
    en, lem = p.en, dict(p.lem)
    sense = sense_marks(p, dictionary) if dictionary else {}
    ls = analyses_of(p)
    marks = ([(n.start, n.start + len(n.text), 'n', i, n) for i, n in enumerate(p.notes)]
             + [(r.start, r.start + len(r.text), 'p', 0, r) for r in p.names]
             + [(r.start, r.start, 'r', i, r) for i, r in enumerate(p.refs)])
    marks.sort(key=lambda m: (m[0], m[1]))         # 同一位置的脚注（零宽）排在从这里开始的词条前面
    out, pos, done = [], 0, set()

    def fn(i: int, r: NoteRef) -> str:
        done.add(i)
        live = r.target and (targets is None or r.target in targets)
        return ref_html(f'{p.id}-f{i}' if live else '', r)

    for k, (ss, se) in enumerate(p.sents or [(0, len(en))]):
        ss = max(ss, pos)
        se = max(se, ss)
        out.append(esc(en[pos:ss]))
        out.append(f'<span class="s" id="{p.id}-s{k}">')
        cur = ss
        for s, e, kind, i, obj in marks:
            if kind == 'r':                            # 脚注：落在词条/专名里面的，放到它后面
                if i not in done and s <= se:
                    out.append(_words(en, cur, max(s, cur), lem, after_mark=cur != ss, sense=sense))
                    out.append(fn(i, obj))
                    cur = max(s, cur)
                continue
            if s < cur or e > se:
                continue
            out.append(_words(en, cur, s, lem, after_mark=cur != ss, sense=sense))
            if kind == 'n':
                cls = 'v key' if obj.key else 'v'
                out.append(f'<span class="{cls}" data-n="{p.id}-n{i}" data-lv="{obj.max_level()}">{esc(en[s:e])}</span>')
            else:
                out.append(f'<span class="pn" data-p="{esc(obj.ref)}">{esc(en[s:e])}</span>')
            cur = e
        out.append(_words(en, cur, se, lem, after_mark=cur != ss, sense=sense))
        out.append('</span>')
        if k in ls:
            out.append(ls_button(p.id, ls[k]))
        pos = max(pos, se)
    out.append(esc(en[pos:]))
    out += [fn(i, r) for i, r in enumerate(p.refs) if i not in done]     # 断句没覆盖到的位置：放在段末
    return ''.join(out)


def part_html(x: Part) -> str:
    """短语下面缩进的子条目：词、词性、释义、级别标签；按自己的级别单独显示或隐藏。"""
    pos = f'<span class="pos">{esc(x.pos)}</span>' if x.pos else ''
    return (f'<div class="part" data-lv="{x.level}"><span class="hw" lang="en">{esc(x.lemma)}</span>{pos}'
            f'<span class="gl">{esc(x.gloss)}</span><span class="tag">{LEVEL_NAMES[x.level]}</span></div>')


def note_html(nid: str, n: Note) -> str:
    tags = (('<span class="tag k">重点</span>' if n.key else '')
            + ('<span class="tag">熟词僻义</span>' if n.rare else '')
            + f'<span class="tag">{LEVEL_NAMES[n.level]}</span>')
    pos = f'<span class="pos">{esc(n.pos)}</span>' if n.pos else ''
    cls = 'note key' if n.key else 'note'
    h = (f'<div class="{cls}" data-n="{nid}" data-lv="{n.max_level()}"><div class="hw" lang="en">{esc(n.lemma)}{tags}</div>'
         f'<div class="gl">{pos}{esc(n.gloss)}</div>' + ''.join(part_html(x) for x in n.parts))
    if n.key:
        h += (f'<div class="us">{esc(n.usage)}</div><details><summary>例句</summary>'
              f'<div class="ex-en" lang="en">{esc(n.example_en)}</div><div lang="zh-CN">{esc(n.example_zh)}</div>'
              f'</details>')
    return h + '</div>'


def long_list_html(longs: list[tuple[str, Analysis, str]]) -> str:
    """章末「本章长难句」：（段落 id, 解析, 句子原文）→ 句子开头和等级，点了跳回原文并展开解析。"""
    items = ''.join(
        f'<li data-lv="{a.level}"><a class="lsjump" href="#{pid}-s{a.sent}" data-a="{pid}-a{a.sent}" lang="en">'
        f'{esc(sentence_start(text))}</a><span class="tag">{LEVEL_NAMES[a.level]}</span></li>'
        for pid, a, text in longs)
    return f'<h2><span aria-hidden="true">■</span>本章长难句</h2><ol class="lslist">{items}</ol>'


def review_html(keys: list[tuple[str, Note]], vocab: dict[str, tuple[str, Note]],
                longs: list[tuple[str, Analysis, str]] | None = None) -> str:
    if not vocab and not longs:
        return ''
    h = '<section class="review" id="review">'
    if keys:
        cards = ''.join(
            f'<div class="card"><a class="back" href="#{pid}">↩ 回到原文</a><div class="hw" lang="en">{esc(n.lemma)}</div>'
            f'<div class="gl">{esc(n.gloss)}</div><div class="us">{esc(n.usage)}</div>'
            f'<div class="ex-en" lang="en">{esc(n.example_en)}</div><div class="ex-zh">{esc(n.example_zh)}</div></div>'
            for pid, n in keys)
        h += f'<h2><span aria-hidden="true">■</span>本章重点表达</h2><div class="cards">{cards}</div>'
    if longs:
        h += long_list_html(longs)
    if not vocab:
        return h + '</section>'
    rows = ''.join(
        f'<tr data-lv="{n.max_level()}"><td lang="en">{esc(n.lemma)}</td>'
        f'<td class="gl">{"<i>" + esc(n.pos) + "</i> " if n.pos else ""}{esc(n.gloss)}</td>'
        f'<td><span class="tag">{LEVEL_NAMES[n.level]}</span></td>'
        f'<td><a class="back" href="#{pid}" aria-label="回到原文">↩</a></td></tr>'
        for pid, n in vocab.values())
    h += f'<h2><span aria-hidden="true">■</span>本章词汇 <small id="vcount"></small></h2><table class="vocab">{rows}</table></section>'
    return h


def chap_head(ch) -> str:
    """章首：英文章名、英文副标题、中文章名、中文副标题。"""
    h = f'<div class="chap-head"><h1 lang="en">{esc(ch.title)}</h1>'
    if ch.subtitle:
        h += f'<p class="subtitle" lang="en">{esc(ch.subtitle)}</p>'
    h += f'<div class="zh-title">{esc(ch.title_zh)}</div>'
    if ch.subtitle_zh:
        h += f'<div class="zh-subtitle">{esc(ch.subtitle_zh)}</div>'
    return h + '</div>'


def _head(title: str, slug: str) -> str:
    return ('<!DOCTYPE html>\n'
            f'<html lang="zh-CN" data-theme="paper" data-zh="on" data-book="{esc(slug)}">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{esc(title)}</title>\n<link rel="stylesheet" href="assets/reader.css">\n</head>\n')


def para_index(book: Book) -> dict[str, tuple[Chapter, Para]]:
    """全书文字段落 id → (所在章, 段落)：脚注弹窗取注释内容、注释段首 ↩ 链回正文都靠它。"""
    return {p.id: (ch, p) for ch in book.chapters for p in ch.paras if p.kind == 'text'}


def _para_href(cur: Chapter, ch: Chapter, pid: str) -> str:
    return f'#{pid}' if ch.id == cur.id else f'{ch.id}.html#{pid}'


def shelf_link(shelf: str) -> str:
    """网页模式的「返回书架」链接：先隐藏，reader.js 在 http(s) 下才显示（用 file:// 打开下载的 zip 时不显示）。"""
    return f'<a class="shelf" href="{esc(shelf)}" hidden>← 返回书架</a>' if shelf else ''


def chapter_html(book: Book, i: int, slug: str, paras: dict[str, tuple[Chapter, Para]] | None = None,
                 shelf: str = '', audio: bool = False) -> str:
    """audio：这一章有朗读音频（audio/<章>.js），页面先加载它，reader.js 据此显示「朗读」。"""
    ch = book.chapters[i]
    paras = para_index(book) if paras is None else paras
    rows: list[str] = []
    notes_data: dict[str, dict] = {}
    fns_data: dict[str, dict] = {}
    names_data: dict[str, list[str]] = {}
    seen_aside: set[str] = set()
    vocab: dict[str, tuple[str, Note]] = {}
    keys: list[tuple[str, Note]] = []
    longs: list[tuple[str, Analysis, str]] = []
    for p in ch.paras:
        if p.kind == 'image':
            rows.append(f'<div class="row img" id="{p.id}"><figure><img src="{esc(p.src)}" alt="插图" loading="lazy">'
                        f'</figure></div>')
            continue
        aside = []
        for j, n in enumerate(p.notes):
            nid = f'{p.id}-n{j}'
            notes_data[nid] = {'hw': n.lemma, 'lv': n.level, 'pos': n.pos, 'gl': n.gloss, 'key': n.key,
                               'rare': n.rare, 'us': n.usage, 'ex': [n.example_en, n.example_zh] if n.key else None,
                               'parts': [{'hw': x.lemma, 'lv': x.level, 'pos': x.pos, 'gl': x.gloss} for x in n.parts]}
            k = n.lemma.lower()
            if k not in seen_aside:
                seen_aside.add(k)
                aside.append(note_html(nid, n))
            vocab.setdefault(k, (p.id, n))
            for x in n.parts:                      # 章末词汇表里短语和子词各占一行
                vocab.setdefault(x.lemma.lower(), (p.id, Note(text=x.text, start=x.start, lemma=x.lemma, kind='word',
                                                              level=x.level, gloss=x.gloss, pos=x.pos)))
            if n.key and all(x[1].lemma.lower() != k for x in keys):
                keys.append((p.id, n))
        for r in p.names:
            g = book.glossary.get(r.ref)
            if g:
                names_data[r.ref] = [g.zh, g.note]
        for j, r in enumerate(p.refs):                # 弹窗里的注释：从目标段落取（可能在别的章）
            if r.target in paras:
                tch, tp = paras[r.target]
                fns_data[f'{p.id}-f{j}'] = {'label': r.label, 'en': tp.en, 'zh': tp.zh,
                                            'href': _para_href(ch, tch, tp.id)}
        back = ''
        if p.backref in paras:                        # 注释段首的 ↩：链回引用它的正文段落
            bch, bp = paras[p.backref]
            label = next((r.label for r in bp.refs if r.target == p.id), '')
            back = (f'<a class="fnback" href="{esc(_para_href(ch, bch, bp.id))}" aria-label="回到正文">↩'
                    f'{" " + esc(label) if label else ""}</a>')
        zh = (f'<p class="zh" lang="zh-CN">{esc(p.zh)}</p>' if p.zh
              else '<p class="zh pending" lang="zh-CN">（待翻译）</p>')
        ls = analyses_of(p)
        spans = p.sents or [(0, len(p.en))]
        for k in sorted(ls):
            longs.append((p.id, ls[k], p.en[spans[k][0]:spans[k][1]]))
        panels = ''.join(analysis_html(p.id, ls[k]) for k in sorted(ls))
        rows.append(f'<div class="row" id="{p.id}"><div class="pair"><p class="en" lang="en">{back}{render_en(p, paras, book.dictionary)}</p>{zh}</div>'
                    f'<aside class="notes">{"".join(aside)}</aside>{panels}</div>')

    opts = ''.join(f'<option value="{v}"{" selected" if v == DEFAULT_LEVEL else ""}>{t}</option>'
                   for v, t in LEVEL_OPTIONS)
    toc_links = []
    for c in book.chapters:
        cur = ' class="cur"' if c.id == ch.id else ''
        toc_links.append(f'<a href="{c.id}.html"{cur}>{esc(c.title_zh or c.title)}</a>')
    prev_link = (f'<a href="{book.chapters[i - 1].id}.html">← {esc(book.chapters[i - 1].title_zh or book.chapters[i - 1].title)}</a>'
                 if i > 0 else '<a href="index.html">← 目录</a>')
    next_link = (f'<a href="{book.chapters[i + 1].id}.html">{esc(book.chapters[i + 1].title_zh or book.chapters[i + 1].title)} →</a>'
                 if i + 1 < len(book.chapters) else '<a href="index.html">目录 →</a>')
    data = _js_json({'book': slug, 'chapter': ch.id, 'notes': notes_data, 'names': names_data, 'fns': fns_data})
    ch_title = ch.title_zh or ch.title
    return (_head(f'{ch_title} · {book.title}', slug)
            + '<body>\n'
            f'<nav class="toc" id="toc" aria-label="目录">{shelf_link(shelf)}<h2>目 录</h2><a href="index.html">书名页</a>'
            f'{"".join(toc_links)}</nav>\n'
            '<header class="bar">\n'
            '  <button class="iconbtn" id="tocBtn" title="目录" aria-label="目录" aria-controls="toc" aria-expanded="false">☰</button>\n'
            f'  <div class="title" lang="en">{esc(book.title)}<small lang="zh-CN">{esc(ch_title)}</small></div>\n'
            '  <div class="sp"></div>\n'
            f'  <label class="ctl">难度 <select id="level">{opts}</select></label>\n'
            '  <div class="ctl">中文 <span class="seg" data-group="zh" role="group" aria-label="中文"><button data-v="on">显示</button>'
            '<button data-v="blur">模糊</button><button data-v="off">隐藏</button></span></div>\n'
            '  <div class="ctl">底色 <span class="seg" data-group="theme" role="group" aria-label="底色"><button data-v="paper">纸</button>'
            '<button data-v="white">白</button><button data-v="night">夜</button></span></div>\n'
            '  <div class="ctl"><span class="seg" role="group" aria-label="字号"><button id="fsDown" aria-label="缩小字号">A−</button>'
            '<button id="fsUp" aria-label="放大字号">A+</button></span></div>\n'
            '</header>\n<main>\n'
            + chap_head(ch) + '\n'
            + '\n'.join(rows) + '\n'
            + review_html(keys, vocab, longs) + '\n'
            f'<nav class="chapnav">{prev_link}{next_link}</nav>\n</main>\n'
            '<div class="pop" id="pop" aria-live="polite"></div>\n'
            f'<script>window.RB_CH={data};</script>\n'
            + (f'<script src="audio/{ch.id}.js"></script>\n' if audio else '')
            + '<script src="assets/dict.js"></script>\n<script src="assets/reader.js"></script>\n</body>\n</html>\n')


def index_html(book: Book, slug: str, shelf: str = '') -> str:
    items = ''.join(f'<li><a href="{c.id}.html"><span class="en-t" lang="en">{esc(c.title)}</span>'
                    f'<span class="zh-t">{esc(c.title_zh)}</span></a></li>' for c in book.chapters)
    return (_head(book.title, slug)
            + f'<body>\n<main class="index">\n{shelf_link(shelf)}'
            f'<h1 lang="en">{esc(book.title)}</h1><div class="author" lang="en">{esc(book.author)}</div>\n'
            '<a id="resume" href="#" hidden>▶ 继续阅读</a>\n'
            f'<ol>{items}</ol>\n</main>\n<script src="assets/reader.js"></script>\n</body>\n</html>\n')


def render_book(book: Book, out_dir, slug: str, shelf: str = '') -> Path:
    """shelf：阅读页回书架的相对链接（网页模式）；空 = 离线模式，不加这个链接。"""
    out = Path(out_dir)
    (out / 'assets').mkdir(parents=True, exist_ok=True)
    for name in ('reader.css', 'reader.js'):
        text = resources.files('readbuddy').joinpath('assets', name).read_text(encoding='utf-8')
        (out / 'assets' / name).write_text(text, encoding='utf-8')
    dict_json = _js_json(book.dictionary, separators=(',', ':'))
    (out / 'assets' / 'dict.js').write_text(f'window.RB_DICT={dict_json};\n', encoding='utf-8')
    paras = para_index(book)
    for i, ch in enumerate(book.chapters):
        (out / f'{ch.id}.html').write_text(chapter_html(book, i, slug, paras, shelf, audio=has_audio(out, ch.id)),
                                           encoding='utf-8')
    (out / 'index.html').write_text(index_html(book, slug, shelf), encoding='utf-8')
    return out
