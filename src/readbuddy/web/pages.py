"""网页界面的 HTML（书架、书的详情、设置），由 Python 生成；交互在 assets/web.js。

所有来自 EPUB 的文字（书名、作者、章名、文件名）都用 esc() 转义；给 web.js 的初始数据用 _js_json() 内联。
"""
from __future__ import annotations

from ..render import _js_json, esc

STATUS_LABELS = {'preparing': '分析中', 'ready': '未开始', 'queued': '排队中', 'running': '翻译中', 'paused': '已暂停',
                 'done': '已完成', 'error': '出错', 'interrupted': '已中断'}
BUSY = ('preparing', 'queued', 'running')


def money(x) -> str:
    return '—' if x is None else f'${x:.2f}'


def cost_range(cost, spread: float) -> str:
    """单个中间值 → 「$a～$b」；没有价目时返回空串。"""
    if cost is None:
        return ''
    return f'${cost * (1 - spread):.2f}～${cost * (1 + spread):.2f}'


def badge(status: str) -> str:
    return f'<span class="badge s-{esc(status)}">{esc(STATUS_LABELS.get(status, status))}</span>'


def layout(title: str, page: str, body: str, data: dict | None = None) -> str:
    init = f'<script>window.RB_WEB={_js_json(data or {})};</script>\n'
    return ('<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<meta name="color-scheme" content="light dark">\n'
            '<meta name="theme-color" content="#F7F3EA" media="(prefers-color-scheme: light)">\n'
            '<meta name="theme-color" content="#1A1917" media="(prefers-color-scheme: dark)">\n'
            f'<title>{esc(title)}</title>\n<link rel="stylesheet" href="/static/web.css">\n</head>\n'
            f'<body data-page="{esc(page)}">\n'
            '<a class="skip" href="#main">跳到正文</a>\n'
            '<header class="top"><a class="brand" href="/" translate="no">书搭子</a><span class="tagline">英文书 · 中英对照</span>'
            '<nav aria-label="主导航"><a href="/"' + (' aria-current="page"' if page == 'shelf' else '') + '>书架</a>'
            '<a href="/settings"' + (' aria-current="page"' if page == 'settings' else '') + '>设置</a></nav></header>\n'
            f'<main id="main">\n{body}\n</main>\n'
            '<p class="toast" id="toast" role="status" aria-live="polite"></p>\n'
            f'{init}<script src="/static/web.js" defer></script>\n</body>\n</html>\n')


def cover_html(b: dict, cls: str = 'cover') -> str:
    if b.get('cover'):
        return f'<div class="{cls}"><img src="{esc(b["cover"])}" alt="" loading="lazy" width="160" height="240"></div>'
    return (f'<div class="{cls} titlecard" aria-hidden="true"><span lang="en">{esc(b["title"])}</span>'
            f'<small lang="en">{esc(b.get("author", ""))}</small></div>')


def shelf_page(books: list[dict]) -> str:
    cards = ''.join(
        f'<li class="card" data-id="{esc(b["id"])}"><a href="/book/{esc(b["id"])}">{cover_html(b)}'
        f'<div class="info"><h2 lang="en">{esc(b["title"])}</h2><p class="author" lang="en">{esc(b["author"])}</p>'
        f'<p class="stat"><span class="js-done">已译 {b["done"]} / {b["total"]} 章</span> · '
        f'<span class="js-cost">{money(b["cost"])}</span></p>'
        f'<p class="js-badge">{badge(b["status"])}</p></div></a></li>'
        for b in books)
    shelf = (f'<ul class="books" id="books">{cards}</ul>' if books
             else '<p class="empty">书架还是空的。上传一本英文 EPUB，就能开始翻译。</p>')
    body = ('<section class="drop" id="drop" aria-labelledby="dropTitle">'
            '<h1 id="dropTitle" class="drop-title">上传英文书</h1>'
            '<p>把 EPUB 文件拖到这里，或者 <button type="button" class="btn primary" id="pick">选择文件…</button></p>'
            '<input type="file" id="file" accept=".epub,application/epub+zip" hidden>'
            '<p class="hint">只接受 .epub，最大 200 MB。上传后自动分析章节和费用，不会马上花钱。</p>'
            '<p class="msg" id="uploadMsg" role="status" aria-live="polite"></p></section>\n'
            f'<section aria-label="书架">{shelf}</section>')
    return layout('书搭子 · 书架', 'shelf', body, {'labels': STATUS_LABELS, 'busy': list(BUSY)})


def chapter_state(c: dict) -> str:
    if c['state'] == 'new' and not c['paras']:
        return '<span class="st new">无正文</span>'
    if c['state'] == 'new':
        return '<span class="st new">未译</span>'
    ls = '' if c.get('long_done') is None else f'<span class="st ls">长难句 {c["long_done"]}</span>'
    if c.get('audio'):
        ls += '<span class="st au">有声</span>'
    if c['pending']:
        return f'<span class="st warn">已译 · 有 {c["pending"]} 段待补</span>{ls}'
    return f'<span class="st ok">已译</span>{ls}'


def long_fix(d: dict, pv: dict, spread: float) -> str:
    """「补做长难句解析」：有已翻译的章节才出现；都做过了就灰掉。费用按要补做的章节的 long_cost 相加。"""
    if not d['meta'].get('done'):
        return ''
    todo = set(d.get('long_todo') or [])
    if not todo:
        return ('<div class="longfix"><button type="button" class="btn" id="longBtn" disabled>补做长难句解析</button>'
                '<p class="hint">已翻译的章节都做过长难句解析。</p></div>')
    costs = [c.get('long_cost') for c in pv['chapters'] if c['id'] in todo]
    cands = sum(c.get('long') or 0 for c in pv['chapters'] if c['id'] in todo)
    rng = cost_range(sum(costs), spread) if costs and all(x is not None for x in costs) else ''
    label = f'补做长难句解析（{len(todo)} 章，约 {rng}）' if rng else f'补做长难句解析（{len(todo)} 章）'
    return (f'<div class="longfix"><button type="button" class="btn" id="longBtn">{label}</button>'
            f'<p class="hint">只处理已翻译、还没做过长难句的章节（候选句 {cands} 句），不会重新翻译。</p></div>')


AUDIO_LABELS = {'queued': '排队中…', 'running': '正在生成', 'done': '已生成', 'stopped': '已停止',
                'error': '出错', 'interrupted': '已中断'}


def fmt_dur(s) -> str:
    s = int(round(s or 0))
    return f'{s // 3600} 小时 {s // 60 % 60} 分' if s >= 3600 else f'{s // 60} 分 {s % 60} 秒'


def audio_panel(d: dict) -> str:
    """「有声 · 英文朗读」：选音色、生成或停止、进度、下载 m4b。有翻好的章节才出现。"""
    meta, st = d['meta'], d['status']
    if not st['readable'] or not meta.get('done'):
        return ''
    bid = meta['id']
    a = meta.get('audio') or {}
    sug = a.get('suggest') or {}
    cur = a.get('voice') or sug.get('voice') or d.get('default_voice', '')   # 用过的 → AI 推荐的 → 默认
    voices = list(d.get('voices') or [])
    ids = {v.id for v in voices}

    def opt(vid: str, label: str) -> str:
        mark = '（AI 推荐）' if vid == sug.get('voice') else ''
        return f'<option value="{esc(vid)}"{" selected" if vid == cur else ""}>{esc(label + mark)}</option>'

    groups: dict[str, list[str]] = {}
    for v in voices:
        groups.setdefault(v.group, []).append(opt(v.id, v.label))
    opts = ''.join(f'<optgroup label="{esc(g)}">{"".join(o)}</optgroup>' for g, o in groups.items())
    extra = [x for x in dict.fromkeys((a.get('voice'), d.get('default_voice'))) if x and x not in ids]
    if extra:                                     # 以前用过、现在不在列表里的音色（如旧的英式预设）
        opts = f'<optgroup label="其他">{"".join(opt(x, x) for x in extra)}</optgroup>' + opts
    reason = (f'AI 推荐 {esc(sug["voice"].split("-")[2].removesuffix("Neural"))}：{esc(sug.get("reason", ""))}'
              if sug.get('voice') else '')
    n, total = a.get('chapters', 0), len(meta.get('done', {}))
    summary = (f'已生成 {n} / {total} 章 · 共 {fmt_dur(a.get("dur"))}' if n else f'还没有生成（已翻译 {total} 章）')
    m4b_busy = a.get('m4b_state') in ('queued', 'running')
    if a.get('m4b') and not m4b_busy:
        m4b = f'<a class="btn" id="m4bBtn" href="/api/books/{esc(bid)}/audio.m4b" download>下载有声书 m4b</a>'
    elif n:
        m4b = (f'<button type="button" class="btn" id="m4bMake"{" disabled" if m4b_busy else ""} '
               f'title="把已有音频的 {n} 章合成一个带章节的 m4b，几分钟">'
               f'{"正在合成 m4b…" if m4b_busy else "合成整本 m4b"}</button>')
    else:
        m4b = ''
    m4b_msg = a.get('m4b_message') or ''
    label = '更新朗读' if n else '生成朗读'
    return ('<section class="panel" id="audioPanel" aria-labelledby="aTitle">'
            '<h2 id="aTitle">有声 · 英文朗读</h2>'
            f'<p class="pmeta" id="aSummary">{esc(summary)}</p>'
            '<p class="ptext" id="aText" hidden></p>'
            '<div class="pbar" id="aBar" role="progressbar" aria-labelledby="aTitle" aria-valuemin="0" aria-valuemax="100" '
            'aria-valuenow="0" hidden><span></span></div>'
            '<p class="pmsg" id="aMsg" role="status" aria-live="polite"></p>'
            f'<div class="actions"><label class="voice">音色 <select id="voice">{opts}</select></label>'
            '<button type="button" class="btn" id="voiceTry" title="用这个音色读正文里的一句">试听</button>'
            + ('' if reason else '<button type="button" class="btn" id="voiceAi" title="让 AI 根据书的内容挑音色（轻量模型一次调用，约 $0.01）">'
               'AI 推荐</button>') +
            f'<button type="button" class="btn primary" id="audioBtn">{label}</button>'
            '<button type="button" class="btn" id="audioStop" hidden>停止</button>'
            f'{m4b}</div>'
            '<p class="opt"><label><input type="checkbox" id="audioSel">只生成勾选的章节</label>'
            '<span class="hint">（勾选下面章节表里已翻译的章节；不勾就做全部已译章节）</span></p>'
            f'<p class="pmsg" id="m4bMsg" role="status" aria-live="polite">{esc(m4b_msg)}</p>'
            f'<p class="hint" id="aiReason"{"" if reason else " hidden"}>{reason}</p>'
            '<p class="hint">免费（微软 Edge 朗读，非官方接口，偶尔会限流）。只读英文原文，一章几分钟。'
            '已合成的段落有缓存：停下、出错或新翻译了章节，再点一次只补没做的。'
            '听：阅读页顶栏点「朗读」，点任意一句从那里开始。</p></section>')


def book_page(d: dict) -> str:
    meta, pv, st = d['meta'], d['preview'], d['status']
    bid = meta['id']
    spread = (pv or {}).get('spread', 0.3)
    readable = st['readable']
    read_btn = (f'<a class="btn primary" href="/book/{esc(bid)}/read/">阅读</a>' if readable
                else '<a class="btn primary" aria-disabled="true" title="至少翻译一章后才能阅读">阅读</a>')
    zip_btn = (f'<a class="btn" href="/api/books/{esc(bid)}/download" download>下载阅读页 zip</a>' if readable
               else '<a class="btn" aria-disabled="true" title="至少翻译一章后才能下载">下载阅读页 zip</a>')
    usage = meta.get('usage', {})
    cover = {**meta, 'cover': f'/api/books/{bid}/cover' if meta.get('cover') else ''}
    head = (f'<section class="head">{cover_html(cover, "cover big")}'
            f'<div class="meta"><h1 lang="en">{esc(meta["title"])}</h1><p class="author" lang="en">{esc(meta["author"])}</p>'
            f'<p class="facts"><span id="statusBadge">{badge(meta["status"])}</span>'
            f' 已译 <b id="doneCount">{st["done"]}</b> / {st["total"]} 章 · 累计花费 {money(usage.get("cost", 0.0))}'
            f'（调用 {usage.get("calls", 0)} 次）</p>'
            f'<div class="actions">{read_btn}{zip_btn}'
            '<button type="button" class="btn danger" id="del">删除…</button></div></div></section>')
    progress = ('<section class="panel" id="progress" hidden aria-labelledby="pTitle">'
                '<h2 id="pTitle" class="sr">翻译进度</h2>'
                '<p class="ptext" id="pText"></p>'
                '<div class="pbar" role="progressbar" aria-labelledby="pTitle" aria-valuemin="0" aria-valuemax="100" '
                'aria-valuenow="0" id="pBar"><span></span></div>'
                '<p class="pmeta" id="pMeta"></p>'
                '<p class="pmsg" id="pMsg" role="status" aria-live="polite"></p>'
                '<div class="actions"><button type="button" class="btn" id="pauseBtn" hidden>暂停</button>'
                '<button type="button" class="btn primary" id="resumeBtn" hidden>继续</button></div></section>')
    if pv is None:
        busy = st['status'] in BUSY
        msg = esc(st.get('message') or '') or '没有留下原因'
        body = head + progress + (
            f'<section class="analyzing" id="analyzing"{"" if busy else " hidden"}><p>正在分析……（解析全书、断句、找专名，'
            '一般 20 秒左右）。页面会自动刷新。</p></section>'
            f'<section class="panel" id="failed"{" hidden" if busy else ""}><h2>分析失败</h2>'
            f'<p class="msg err">{msg}</p><p class="hint">点下面的「重新分析」再试一次。</p></section>')
        return layout(f'{meta["title"]} · 书搭子', 'book', body, {'id': bid, 'status': st, 'labels': STATUS_LABELS,
                                                                 'busy': list(BUSY), 'spread': spread, 'light': 0})
    rows = []
    for c in d['chapters']:
        sub = f'<small lang="en">{esc(c["subtitle"])}</small>' if c['subtitle'] else ''
        empty = not c['paras']                    # 没有正文的分节页（如「BEFORE」）：默认不勾，费用显示「—」
        checked = ' checked' if c['state'] == 'new' and not empty else ''
        cost = '' if c['cost'] is None else f'{c["cost"]:.6f}'
        lcost = '' if c.get('long_cost') is None else f'{c["long_cost"]:.6f}'
        cls = ' class="is-done"' if c['state'] != 'new' else (' class="is-empty"' if empty else '')
        rows.append(f'<tr data-id="{esc(c["id"])}" data-cost="{cost}"{cls}>'
                    f'<td class="sel"><label class="hit"><input type="checkbox" id="ck-{esc(c["id"])}" data-lc="{c.get("long") or 0}" '
                    f'data-lcost="{lcost}"{checked}></label></td>'
                    f'<td class="num">{c["n"]}</td>'
                    f'<td class="name"><label for="ck-{esc(c["id"])}" lang="en">{esc(c["title"])}</label>{sub}</td>'
                    f'<td class="num paras">{c["paras"]}</td>'
                    f'<td class="num">{"—" if empty else (cost_range(c["cost"], spread) or "—")}</td>'
                    f'<td>{chapter_state(c)}</td></tr>')
    first = not meta.get('done')
    light = (pv.get('light_cost') or 0) if first else 0
    table = ('<section class="chapters" aria-labelledby="chTitle"><div class="tablehead">'
             '<h2 id="chTitle">章节</h2><div class="tools">'
             '<button type="button" class="btn small" id="selAll">全选</button>'
             '<button type="button" class="btn small" id="selNone">全不选</button></div></div>'
             '<div class="tablewrap"><table><thead><tr><th scope="col"><span class="sr">选择</span></th>'
             '<th scope="col" class="num">#</th><th scope="col">章名</th><th scope="col" class="num paras">段落</th>'
             '<th scope="col" class="num">预估费用</th><th scope="col">状态</th></tr></thead>'
             f'<tbody id="rows">{"".join(rows)}</tbody></table></div>'
             '<div class="sum"><p class="opt"><label><input type="checkbox" checked id="withLong">同时解析长难句</label>'
             '<span class="hint" id="longSum" aria-live="polite"></span></p><p id="selSum" aria-live="polite"></p>'
             '<button type="button" class="btn primary" id="start">开始翻译</button></div>'
             + long_fix(d, pv, spread)
             + ('<p class="hint">第一次翻译会先统一全书的专名译名、翻译章节标题（已算进上面的费用）。</p>' if first else '')
             + f'<p class="hint">费用是粗估（±{round(spread * 100)}%），模型 {esc(pv.get("model", ""))}；走中转时以中转计费为准。</p>'
             '</section>')
    skipped = ''.join(f'<li><code>{esc(name)}</code>：{esc(reason)}</li>' for name, reason in pv.get('skipped', []))
    parse = ('<details class="parse"><summary>解析信息</summary>'
             f'<p>全书 {len(pv["chapters"])} 章；专名候选 {pv.get("names", 0)} 个；'
             f'脚注引用 {pv.get("refs", 0)} 处（其中 {pv.get("dead_refs", 0)} 处找不到注释）、注释 {pv.get("notes", 0)} 条。</p>'
             + (f'<p>跳过的文档：</p><ul>{skipped}</ul>' if skipped else '<p>没有跳过任何文档。</p>')
             + ('' if pv.get('has_phrase_list') else '<p>没有短语表：候选短语只用 ECDICT 和句法分析。可在「设置」里重建词库。</p>')
             + '</details>')
    data = {'id': bid, 'status': st, 'labels': STATUS_LABELS, 'busy': list(BUSY), 'spread': spread, 'light': light,
            'audioLabels': AUDIO_LABELS}
    return layout(f'{meta["title"]} · 书搭子', 'book', head + progress + audio_panel(d) + table + parse, data)


def settings_page(s: dict) -> str:
    d = s['dict']
    j = s.get('jev') or {}
    if j.get('enabled'):
        jev = (f'<dt>长难句判定</dt><dd>Jev · <code translate="no">{esc(j["model"])}</code> @ '
               f'<code translate="no">{esc(j["host"])}</code></dd>')
    else:
        jev = '<dt>长难句判定</dt><dd>没有配置 Jev，由翻译模型判定</dd>'
    if 'error' in s:
        model = f'<p class="msg err">{esc(s["error"])}</p><dl class="kv">{jev}</dl>'
    else:
        model = ('<dl class="kv">'
                 f'<dt>翻译模型</dt><dd><code translate="no">{esc(s["model_heavy"])}</code>（正文翻译、长难句解析）</dd>'
                 f'<dt>轻量模型</dt><dd><code translate="no">{esc(s["model_light"])}</code>（专名译名、章节标题）</dd>'
                 f'<dt>接口</dt><dd>{esc(s["provider"])} · <code translate="no">{esc(s["host"])}</code></dd>'
                 f'<dt>凭据</dt><dd>{"已配置" if s["has_credentials"] else "<b>没有配置</b>"}</dd>{jev}</dl>')
    if not d['ecdict']:
        dict_state = '<b>需要重建</b>：没有词库或词库文件已损坏，翻译前必须先建'
    elif d['legacy']:
        dict_state = '<b>需要重建</b>：旧版（缺牛津 3000 和柯林斯星级）'
    else:
        dict_state = '正常'
    body = ('<h1>设置</h1>'
            '<section class="panel"><h2>大模型</h2>' + model +
            '<p class="hint">模型和凭据从环境变量和 <code>.env</code> 读取，网页上不能修改；改了要重启服务。</p>'
            '<div class="actions"><button type="button" class="btn" id="testBtn">测试连接</button></div>'
            '<p class="msg" id="testMsg" role="status" aria-live="polite"></p></section>'
            '<section class="panel"><h2>词库</h2><dl class="kv">'
            f'<dt>ECDICT</dt><dd>{dict_state}</dd>'
            f'<dt>短语表</dt><dd>{"有" if d["phrase_list"] else "没有"}</dd>'
            f'<dt>CEFR-J 词表</dt><dd>{"有" if d.get("cefrj") else "没有（单词等级只按考试标签和词频定）"}</dd></dl>'
            '<p class="hint">重建会下载 ECDICT（约 63 MB）、PHRASE List 和 CEFR-J 词表（已下载的不会重新下载），'
            '排在翻译任务后面做。</p>'
            '<div class="actions"><button type="button" class="btn' + (' primary' if d.get('needs_rebuild') else '') + '" id="dictBtn">重建词库</button></div>'
            '<p class="msg" id="dictMsg" role="status" aria-live="polite"></p></section>')
    return layout('设置 · 书搭子', 'settings', body, {'rebuild': s['rebuild']})


def not_found_page() -> str:
    return layout('找不到 · 书搭子', 'missing', '<h1>找不到这本书</h1><p><a href="/">回到书架</a></p>')
