import re

from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Note, Para, Part
from readbuddy.render import render_book, render_en

EN = 'Mr. Bennet had a good fortune. He was putting down roots.'


def sample_book():
    s2 = EN.index('He')
    p = Para(id='c1-p1', en=EN, zh='班纳特先生很有钱。他在扎根。', sents=[(0, s2 - 1), (s2, len(EN))],
             lem=[(EN.index('putting'), 'put')], names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')],
             notes=[Note(text='fortune', start=EN.index('fortune'), lemma='fortune', kind='word', level=2,
                         gloss='财产', pos='n.'),
                    Note(text='putting down roots', start=EN.index('putting'), lemma='put down roots', kind='phrase',
                         level=5, gloss='扎根', key=True, usage='比喻安定下来', example_en='She put down roots here.',
                         example_zh='她在这里扎了根。')],
             status='ok')
    p2 = Para(id='c1-p2', en='Another fortune.', zh='又一笔财产。', sents=[(0, 16)],
              notes=[Note(text='fortune', start=8, lemma='fortune', kind='word', level=2, gloss='财产')], status='ok')
    img = Para(id='c1-p3', kind='image', src='images/a.png')
    pend = Para(id='c1-p4', en='Untranslated <b> text.', status='pending', sents=[(0, 22)])
    return Book(title='Pride & Prejudice', author='Austen',
                glossary={'Mr. Bennet': GlossEntry(zh='班纳特先生', note='父亲')},
                chapters=[Chapter(id='c1', title='Chapter I', title_zh='第一章', paras=[p, p2, img, pend]),
                          Chapter(id='c2', title='Chapter II', paras=[Para(id='c2-p1', en='End.', zh='完。',
                                                                          sents=[(0, 4)])])],
                dictionary={'put': ('/put/', 'vt. 放'), 'good': ('', 'adj. 好的')})


def test_render_en_marks():
    h = render_en(sample_book().chapters[0].paras[0])
    assert h.startswith('<span class="s" id="c1-p1-s0"><span class="pn" data-p="Mr. Bennet">Mr. Bennet</span>')
    assert '<span class="v" data-n="c1-p1-n0" data-lv="2">fortune</span>' in h
    assert '<span class="v key" data-n="c1-p1-n1" data-lv="5">putting down roots</span>' in h
    assert '<span class="w">good</span>' in h and 'id="c1-p1-s1"' in h


def test_render_en_escapes():
    h = render_en(sample_book().chapters[0].paras[3])
    assert '&lt;' in h and '<b>' not in h


def test_render_book(tmp_path):
    render_book(sample_book(), tmp_path, 'pride')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert 'data-book="pride"' in c1 and 'Pride &amp; Prejudice' in c1
    assert '<option value="3" selected>' in c1
    assert len(re.findall(r'class="note( key)?"', c1)) == 2          # fortune 第二次出现不再进边注
    assert c1.count('data-n="c1-p2-n0"') == 1                        # 但正文里仍然高亮
    assert '例句' in c1 and '本章重点表达' in c1 and 'put down roots' in c1
    assert '（待翻译）' in c1 and '<img src="images/a.png" alt="插图"' in c1
    assert 'aria-controls="toc" aria-expanded="false"' in c1         # 目录按钮报告开合状态
    assert '<div class="pop" id="pop" aria-live="polite">' in c1     # 键盘查词后读屏能读到释义
    assert c1.count('role="group"') == 3
    assert 'href="c2.html"' in c1
    assert '"Mr. Bennet": ["班纳特先生", "父亲"]' in c1
    assert len(re.findall(r'<tr data-lv=', c1)) == 2                 # 词汇表按词头去重
    dict_js = (tmp_path / 'assets/dict.js').read_text('utf-8')
    assert dict_js.startswith('window.RB_DICT={"put":["/put/","vt. 放"]')
    assert (tmp_path / 'assets/reader.js').exists() and (tmp_path / 'assets/reader.css').exists()
    idx = (tmp_path / 'index.html').read_text('utf-8')
    assert 'href="c1.html"' in idx and '第一章' in idx and 'id="resume"' in idx


def test_render_en_non_monotonic_sents_no_duplicate():
    en = 'abcdefghij klm'
    h = render_en(Para(id='x', en=en, sents=[(0, 10), (5, 8)]))
    assert re.sub(r'<[^>]+>', '', h) == en


def _evil_book():
    en = 'Evil word here.'
    p = Para(id='c1-p1', en=en, zh='x', sents=[(0, len(en))],
             names=[NameRef(text='Evil', start=0, ref='A "q" <!--<script>')],
             notes=[Note(text='word', start=5, lemma='word', kind='word', level=2,
                         gloss='</script><img src=x onerror=alert(1)>', pos='n.')], status='ok')
    return Book(title='T', author='A', glossary={'A "q" <!--<script>': GlossEntry(zh='甲', note='<!--<script>')},
                chapters=[Chapter(id='c1', title='C', paras=[p])], dictionary={'a</script>': ('', 'x<!--')})


def test_inline_json_fully_escaped(tmp_path):
    import json
    out = render_book(_evil_book(), tmp_path, 'b')
    c1 = (out / 'c1.html').read_text(encoding='utf-8')
    m = re.search(r'<script>window\.RB_CH=(.*?);</script>', c1, re.S)
    assert m and '</script><img' not in m.group(1) and '<!--<script>' not in m.group(1)
    assert '<' not in m.group(1)
    assert c1.count('</script>') == 3
    data = json.loads(m.group(1))
    assert 'A "q" <!--<script>' in data['names']
    assert 'data-p="A &quot;q&quot; &lt;!--&lt;script&gt;"' in c1
    d = (out / 'assets' / 'dict.js').read_text(encoding='utf-8')
    assert '<' not in d and json.loads(d[len('window.RB_DICT='):].rstrip(';\n'))['a</script>']


def test_possessive_s_after_mark_not_clickable():
    for apos in ('’', "'"):
        en = f'Mr. Bennet{apos}s fortune{apos}s end.'
        p = Para(id='x', en=en, sents=[(0, len(en))], names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')],
                 notes=[Note(text='fortune', start=en.index('fortune'), lemma='fortune', kind='word', level=2,
                             gloss='财产')])
        h = render_en(p)
        assert '<span class="w">s</span>' not in h
        assert f'Mr. Bennet</span>{apos}s ' in h.replace('&#x27;', "'")
        assert '<span class="w">end</span>' in h


def test_no_positional_chapter_badge(tmp_path):
    render_book(sample_book(), tmp_path, 'pride')
    h = (tmp_path / 'c2.html').read_text('utf-8')
    assert 'class="no"' not in h and '>02<' not in h


EN_P = 'He was in want of a wife.'


def parts_book():
    s = EN_P.index('in want')
    w = EN_P.index('want')
    ph = Note(text='in want of', start=s, lemma='in want of', kind='phrase', level=3, gloss='需要',
              parts=[Part(text='want', start=w, lemma='want', level=6, gloss='缺少', pos='n.')])
    p = Para(id='c1-p1', en=EN_P, zh='他需要一位太太。', sents=[(0, len(EN_P))], notes=[ph], status='ok')
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])


def test_render_en_phrase_with_parts():
    h = render_en(parts_book().chapters[0].paras[0])
    assert '<span class="v" data-n="c1-p1-n0" data-lv="6">in want of</span>' in h     # 取短语和子词里较大的级别
    assert '<span class="w">want</span>' not in h                                    # 子词不单独划线、不单独可点


def test_render_parts_in_margin_popup_and_vocab(tmp_path):
    import json
    render_book(parts_book(), tmp_path, 'b')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert '<div class="note" data-n="c1-p1-n0" data-lv="6">' in c1
    assert ('<div class="part" data-lv="6"><span class="hw" lang="en">want</span><span class="pos">n.</span>'
            '<span class="gl">缺少</span><span class="tag">GRE</span></div>') in c1
    assert '<span class="tag">六级</span>' in c1                                      # 短语标签仍是它自己的级别
    data = json.loads(re.search(r'<script>window\.RB_CH=(.*?);</script>', c1, re.S).group(1))
    assert data['notes']['c1-p1-n0']['parts'] == [{'hw': 'want', 'lv': 6, 'pos': 'n.', 'gl': '缺少'}]
    rows = re.findall(r'<tr data-lv="(\d)"><td lang="en">([^<]+)</td>', c1)
    assert rows == [('6', 'in want of'), ('6', 'want')]                               # 短语和子词各占一行


def test_reader_assets_handle_parts():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    css = resources.files('readbuddy').joinpath('assets', 'reader.css').read_text('utf-8')
    assert '.part[data-lv]' in js and 'n.parts' in js and "0: '基础'" in js
    assert '.part.off { display: none; }' in css


def test_chapter_subtitle_rendered(tmp_path):
    book = sample_book()
    book.chapters[0].subtitle = 'A Dream • <News>'
    book.chapters[0].subtitle_zh = '美梦 • 消息'
    render_book(book, tmp_path, 'pride')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert ('<div class="chap-head"><h1 lang="en">Chapter I</h1><p class="subtitle" lang="en">A Dream • &lt;News&gt;</p>'
            '<div class="zh-title">第一章</div><div class="zh-subtitle">美梦 • 消息</div></div>') in c1
    c2 = (tmp_path / 'c2.html').read_text('utf-8')
    assert 'class="subtitle"' not in c2 and 'zh-subtitle' not in c2


def fn_book():
    from readbuddy.model import NoteRef
    en = 'Okhtyrka was hit by a vacuum bomb'
    p = Para(id='c1-p1', en=en, zh='奥赫特尔卡被真空弹击中', sents=[(0, len(en))], status='ok',
             names=[NameRef(text='Okhtyrka', start=0, ref='Okhtyrka')],
             notes=[Note(text='vacuum bomb', start=en.index('vacuum'), lemma='vacuum bomb', kind='phrase', level=4,
                         gloss='真空弹')],
             refs=[NoteRef(start=8, label='19', target='c2-p1'), NoteRef(start=len(en), label='20', target='c2-p2'),
                   NoteRef(start=12, label='<b>', target='')])
    n1 = Para(id='c2-p1', en='Okhtyrka is a <Hero> City.', zh='奥赫特尔卡是“英雄城市”。', sents=[(0, 26)],
              backref='c1-p1', status='ok')
    n2 = Para(id='c2-p2', en='A vacuum bomb.', sents=[(0, 14)], backref='c1-p1')
    return Book(title='T', glossary={'Okhtyrka': GlossEntry(zh='奥赫特尔卡')},
                chapters=[Chapter(id='c1', title='Day 6', paras=[p]), Chapter(id='c2', title='Notes', paras=[n1, n2])])


def test_render_en_footnote_superscripts():
    p = fn_book().chapters[0].paras[0]
    h = render_en(p)
    assert ('<span class="pn" data-p="Okhtyrka">Okhtyrka</span><sup class="fn" data-f="c1-p1-f0" aria-label="脚注 19">19</sup>'
            ' <span class="w">was</span>') in h
    assert '<sup class="fn dead">&lt;b&gt;</sup>' in h                      # 没有目标：只显示编号，照样转义
    from readbuddy.model import NoteRef
    from readbuddy.render import ref_html
    assert ref_html('f', NoteRef(start=0, label='<b>', target='x')) == (
        '<sup class="fn" data-f="f" aria-label="脚注 &lt;b&gt;">&lt;b&gt;</sup>')   # aria-label 也转义
    assert h.endswith('vacuum bomb</span><sup class="fn" data-f="c1-p1-f1" aria-label="脚注 20">20</sup></span>')
    assert re.sub(r'<sup[^>]*>[^<]*</sup>', '', re.sub(r'<(?!/?sup)[^>]+>', '', h)) == p.en  # 去掉上标就是原文
    assert 'data-f' not in render_en(p, targets=set())                    # 注释所在章没生成：不弹窗


def test_render_en_footnote_inside_note_moves_after_it():
    from readbuddy.model import NoteRef
    en = 'tanks and APCs are here'
    p = Para(id='x', en=en, sents=[(0, len(en))], refs=[NoteRef(start=14, label='5', target='y')],
             notes=[Note(text='APCs are', start=10, lemma='x', kind='phrase', level=3, gloss='g')])
    h = render_en(p)
    assert '<span class="v" data-n="x-n0" data-lv="3">APCs are</span><sup class="fn" data-f="x-f0" aria-label="脚注 5">5</sup>' in h


def test_render_footnote_popup_data_and_backlinks(tmp_path):
    import json
    render_book(fn_book(), tmp_path, 'war')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    m = re.search(r'<script>window\.RB_CH=(.*?);</script>', c1, re.S)
    assert '<' not in m.group(1)                                          # 注释原文里的 <Hero> 已转义
    fns = json.loads(m.group(1))['fns']
    assert fns == {'c1-p1-f0': {'label': '19', 'en': 'Okhtyrka is a <Hero> City.', 'zh': '奥赫特尔卡是“英雄城市”。',
                                'href': 'c2.html#c2-p1'},
                   'c1-p1-f1': {'label': '20', 'en': 'A vacuum bomb.', 'zh': '', 'href': 'c2.html#c2-p2'}}
    c2 = (tmp_path / 'c2.html').read_text('utf-8')
    assert '<p class="en" lang="en"><a class="fnback" href="c1.html#c1-p1" aria-label="回到正文">↩ 19</a>' in c2
    assert '<a class="fnback" href="c1.html#c1-p1" aria-label="回到正文">↩ 20</a>' in c2
    assert '"fns": {}' in c2


def test_backref_to_missing_chapter_no_link(tmp_path):
    book = fn_book()
    book.chapters = book.chapters[1:]                       # 只生成注释那一章（--chapters 没选正文章）
    render_book(book, tmp_path, 'war')
    assert 'fnback' not in (tmp_path / 'c2.html').read_text('utf-8')


def test_reader_assets_handle_footnotes():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    css = resources.files('readbuddy').joinpath('assets', 'reader.css').read_text('utf-8')
    assert "closest('.fn[data-f]')" in js and 'has(D.fns, fn.dataset.f)' in js and '跳到注释' in js
    assert 'esc(f.en)' in js and 'esc(f.zh)' in js and 'esc(f.href)' in js
    assert 'sup.fn {' in css and 'sup.fn.dead' in css and '.fnback' in css


def test_render_en_abbreviation_one_word():
    en = 'We left at 7 a.m. It ended at 6 a.m.'
    h = render_en(Para(id='c1-p1', en=en, sents=[(0, 17), (18, len(en))]))
    assert h.count('<span class="w">a.m.</span>') == 2 and '>m<' not in h


def _can_book(wpos):
    en = 'I can open a can.'
    p = Para(id='c1-p1', en=en, zh='我能打开一个罐头。', sents=[(0, len(en))], wpos=wpos, status='ok')
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])],
                dictionary={'can': ('/kæn/', 'vt. 装罐\nn. 罐头，容器\naux. 能，可以'), 'open': ('', 'vt. 打开')}), en


def test_render_word_sense_index(tmp_path):
    book, en = _can_book([(2, 'AUX'), (13, 'NOUN')])
    h = render_en(book.chapters[0].paras[0], None, book.dictionary)
    assert '<span class="w" data-s="2">can</span>' in h and '<span class="w" data-s="1">can</span>' in h
    assert '<span class="w">open</span>' in h
    assert 'data-s' not in render_en(book.chapters[0].paras[0])                  # 不给词典就不挑行
    render_book(book, tmp_path, 't')
    assert 'data-s="2"' in (tmp_path / 'c1.html').read_text('utf-8')
    dict_js = (tmp_path / 'assets/dict.js').read_text('utf-8')
    assert '"can":["/kæn/","vt. 装罐\\nn. 罐头，容器\\naux. 能，可以"]' in dict_js        # 换行在 JSON 里转义，file:// 照常加载


def test_old_book_json_without_wpos_renders_as_before(tmp_path):
    old = ('{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "I can go.", '
           '"sents": [[0, 9]]}]}], "dictionary": {"can": ["/kæn/", "vt. 装罐；n. 罐头，容器"]}}')
    (tmp_path / 'book.json').write_text(old, encoding='utf-8')
    book = Book.load(tmp_path / 'book.json')
    assert book.chapters[0].paras[0].wpos == []
    render_book(book, tmp_path, 't')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert '<span class="w">can</span>' in c1 and 'data-s' not in c1


def test_reader_word_popup_orders_senses():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    assert "split('\\n')" in js and 'w.dataset.s' in js and 'lines.slice(0, 3)' in js and 'esc(x)' in js


def test_shelf_link_only_in_web_mode(tmp_path):
    render_book(sample_book(), tmp_path / 'off', 'pride')
    assert 'class="shelf"' not in (tmp_path / 'off' / 'c1.html').read_text('utf-8')
    render_book(sample_book(), tmp_path / 'web', 'pride', shelf='../../../')
    for name in ('c1.html', 'index.html'):
        assert '<a class="shelf" href="../../../" hidden>← 返回书架</a>' in (tmp_path / 'web' / name).read_text('utf-8')
    js = (tmp_path / 'web' / 'assets' / 'reader.js').read_text('utf-8')
    assert "location.protocol === 'http:'" in js


def long_book():
    from readbuddy.model import Analysis, Chunk, Layer
    s1 = 'A <b>bold</b> start, it goes on.'
    en = 'Short one. ' + s1
    a = Analysis(sent=1, level=4, tags=['让步倒装', '<i>x</i>'], words=7,
                 chunks=[Chunk(text='A <b>bold</b> start', role='sub'), Chunk(text=', it goes on.', role='main')],
                 trunk_en='it goes on', trunk_zh='它继续',
                 layers=[Layer(en='A … start', zh='开头<script>', role='让<b>步'), Layer(en='it goes on', zh='它继续')],
                 point='难点 <b>', how='先找主干')
    bad = a.model_copy(update={'sent': 5})                          # 下标超出断句范围：不显示
    p = Para(id='c1-p1', en=en, zh='短的。', sents=[(0, 10), (11, len(en))], analyses=[a, bad], status='ok')
    p2 = Para(id='c1-p2', en='Plain.', zh='平。', sents=[(0, 6)], status='ok')
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p, p2]),
                                     Chapter(id='c2', title='II', paras=[Para(id='c2-p1', en='End.', zh='完。',
                                                                            sents=[(0, 4)], status='ok')])])


def test_render_long_button_after_sentence():
    h = render_en(long_book().chapters[0].paras[0])
    btn = ('<button type="button" class="ls" data-lv="4" aria-expanded="false" aria-controls="c1-p1-a1" '
           'title="长难句解析">析</button>')
    assert h.count('class="ls"') == 1 and h.endswith(f'<span class="w">on</span>.</span>{btn}')   # 紧跟在第二句的 .s 后面
    assert h.index('id="c1-p1-s0"') < h.index('id="c1-p1-s1"') < h.index(btn)


def test_render_long_panel_and_review(tmp_path):
    render_book(long_book(), tmp_path, 'b')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    panel = re.search(r'<section class="panel" id="c1-p1-a1" hidden aria-label="长难句解析">.*?</section>', c1).group(0)
    assert '<span class="tag k">考研</span><span class="tag">让步倒装</span>' in panel and '7 词' in panel
    assert '<span class="ck sub">A &lt;b&gt;bold&lt;/b&gt; start</span><span class="ck main">, it goes on.</span>' in panel
    assert '<b>' not in panel and '<script>' not in panel and '&lt;i&gt;x&lt;/i&gt;' in panel     # 所有文字都转义
    assert '<i class="main"></i>主干' in panel and '<i class="ins"></i>插入语' in panel
    assert '<span class="sv" lang="en">it goes on</span>　→　它继续' in panel
    assert ('<ol class="layers"><li><span class="en" lang="en">A … start</span><span class="cn">'
            '<span class="tag">让&lt;b&gt;步</span>开头&lt;script&gt;</span></li>'
            '<li><span class="en" lang="en">it goes on</span><span class="cn">它继续</span></li></ol>') in panel   # 没有作用就没有标签
    assert not any(c in panel for c in '—|•')                         # 不用破折号、竖线之类的分隔符
    assert '<div class="sec point"><div class="h">难点</div>难点 &lt;b&gt;</div>' in panel
    assert '<div class="sec how"><div class="h">怎么读懂</div>先找主干</div>' in panel
    assert c1.count('class="panel"') == 1                            # 超出范围的那条不显示
    row = re.search(r'<div class="row" id="c1-p1">.*?</section></div>', c1).group(0)
    assert row.index('<aside class="notes">') < row.index('<section class="panel"')     # 面板在段落那一行里、边注之后
    review = c1[c1.index('<section class="review"'):]
    assert '本章长难句' in review and '本章词汇' not in review            # 没有词条也出现长难句小节
    assert ('<li data-lv="4"><a class="lsjump" href="#c1-p1-s1" data-a="c1-p1-a1" lang="en">'
            'A &lt;b&gt;bold&lt;/b&gt; start, it goes on.</a><span class="tag">考研</span></li>') in review
    c2 = (tmp_path / 'c2.html').read_text('utf-8')
    assert '本章长难句' not in c2 and 'class="ls"' not in c2 and 'class="review"' not in c2


def test_long_section_after_key_cards_before_vocab(tmp_path):
    from readbuddy.model import Analysis, Chunk
    book = sample_book()
    p = book.chapters[0].paras[0]
    p.analyses = [Analysis(sent=0, level=3, words=6, chunks=[Chunk(text=p.en[:30], role='main')], trunk_en='',
                           trunk_zh='', layers=[], point='', how='')]
    render_book(book, tmp_path, 'pride')
    c1 = (tmp_path / 'c1.html').read_text('utf-8')
    assert c1.index('本章重点表达') < c1.index('本章长难句') < c1.index('本章词汇')
    panel = re.search(r'<section class="panel".*?</section>', c1).group(0)
    assert '主干' in panel and 'class="trunk"' not in panel and '逐层意思' not in panel and '难点' not in panel


def test_sentence_start():
    from readbuddy.render import sentence_start
    assert sentence_start('one two three') == 'one two three'
    assert sentence_start('a b c d e f g h i j') == 'a b c d e f g h …'


def test_reader_assets_handle_long_sentences():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('assets', 'reader.js').read_text('utf-8')
    css = resources.files('readbuddy').joinpath('assets', 'reader.css').read_text('utf-8')
    assert '.ls[data-lv]' in js and '.lslist li[data-lv]' in js and 'function setLs' in js and '.lsjump' in js
    assert "aria-expanded" in js and 'panel.hidden = !open' in js
    assert '--c-sub: #2F5D8A' in css and '--c-mod: #3F7A4A' in css and '--c-ins: #8A6A2F' in css
    assert '[data-theme="night"] { --c-main: var(--ink); --c-sub: #8DB4DE' in css
    assert '.panel { grid-column: 1 / -1;' in css and '.ck.ins {' in css and 'border-bottom-style: dashed' in css
    assert '.ls.off, .lslist li.off { display: none; }' in css and 'ol.layers .cn .tag {' in css
