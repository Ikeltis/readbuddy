import re

from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Note, Para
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
    assert '（待翻译）' in c1 and '<img src="images/a.png"' in c1
    assert 'href="c2.html"' in c1
    assert '"Mr. Bennet": ["班纳特先生", "父亲"]' in c1
    assert len(re.findall(r'<tr data-lv=', c1)) == 2                 # 词汇表按词头去重
    dict_js = (tmp_path / 'assets/dict.js').read_text('utf-8')
    assert dict_js.startswith('window.RB_DICT={"put":["/put/","vt. 放"]')
    assert (tmp_path / 'assets/reader.js').exists() and (tmp_path / 'assets/reader.css').exists()
    idx = (tmp_path / 'index.html').read_text('utf-8')
    assert 'href="c1.html"' in idx and '第一章' in idx and 'id="resume"' in idx
