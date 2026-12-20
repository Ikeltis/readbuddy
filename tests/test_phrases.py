import pytest
from helpers import make_phrase_doc

import readbuddy.phrases as phrases
from readbuddy.model import Book, Chapter, NameRef, Note, Para, PhraseCand
from readbuddy.nlp import analyze, get_nlp
from readbuddy.phrases import (PhraseIndex, build_list, find_phrases, load_list, normalize, parse_doc, save_list,
                               select_phrases, split_words, unify_phrase_levels)

ROWS = [('107', 'HAVE TO', '83092'), ('165', 'THERE IS/ARE', '59833'), ('892', 'USED TO (PAST)', '14411'),
        ('1920', "A GOOD/GREAT DEAL ('MUCH')", '5126'), ('2752', 'USED TO (ACCUSTOMED)', '2831'),
        ('3733', 'DO(ING) SO', '1647'), ('3947', "I'M AFRAID", '1495'), ('5504', 'COME ABOUT', '787')]


def test_parse_doc():
    rows = parse_doc(make_phrase_doc(ROWS))
    assert len(rows) == 8
    assert rows[0] == (107, 'HAVE TO', 83092)
    assert rows[3] == (1920, "A GOOD/GREAT DEAL ('MUCH')", 5126)
    assert rows[-1] == (5504, 'COME ABOUT', 787)


def test_normalize():
    assert normalize('UP TO (MAXIMUM)') == ['up to']
    assert normalize('THERE IS/ARE') == ['there is', 'there are']
    assert normalize("A GOOD/GREAT DEAL ('MUCH')") == ['a good deal', 'a great deal']
    assert normalize('DO(ING) SO') == ['do so']
    assert normalize('SUCH A(N)') == ['such a']
    assert normalize("I'M AFRAID") == ["i'm afraid"]
    assert normalize('TO COME (FUTURE)') == ['to come']


def test_build_list_merges_and_keeps_best_rank():
    rows = build_list(make_phrase_doc(ROWS))
    d = {ph: r for r, ph, _ in rows}
    assert len(rows) == 9                      # 8 行：两处斜杠各多一条，USED TO 两个义项合并
    assert d['used to'] == 892 and d['there is'] == d['there are'] == 165 and d['a great deal'] == 1920
    assert [r for r, _, _ in rows] == sorted(r for r, _, _ in rows)


def test_save_and_load(tmp_path):
    rows = build_list(make_phrase_doc(ROWS))
    save_list(rows, tmp_path / 'p.tsv')
    assert (tmp_path / 'p.tsv').read_text('utf-8').splitlines()[0] == '107\thave to\t83092'
    assert load_list(tmp_path / 'p.tsv') == {ph: r for r, ph, _ in rows}
    assert load_list(tmp_path / 'none.tsv') == {}


def test_fetch_list_downloads_once(tmp_path, monkeypatch):
    calls = []

    def fake(url, path):
        calls.append(url)
        with open(path, 'wb') as f:
            f.write(make_phrase_doc(ROWS))
    monkeypatch.setattr(phrases.urllib.request, 'urlretrieve', fake)
    tsv = phrases.fetch_list(tmp_path / 'd')
    assert tsv == tmp_path / 'd' / 'phrase-list.tsv' and load_list(tsv)['come about'] == 5504
    phrases.fetch_list(tmp_path / 'd')
    assert calls == [phrases.PHRASE_LIST_URL]               # .doc 已在就不再下载，只重新解析
    assert not list((tmp_path / 'd').glob('*.part'))


def test_fetch_list_errors_are_friendly(tmp_path, monkeypatch):
    import urllib.error

    def boom(url, path):
        with open(path, 'wb') as f:
            f.write(b'half')
        raise urllib.error.URLError('no route')
    monkeypatch.setattr(phrases.urllib.request, 'urlretrieve', boom)
    with pytest.raises(RuntimeError, match='下载 PHRASE List 失败'):
        phrases.fetch_list(tmp_path / 'd1')
    assert not list((tmp_path / 'd1').iterdir())
    (tmp_path / 'd2').mkdir()
    (tmp_path / 'd2' / 'phrase-list.doc').write_bytes(b'\x00garbage\x00')
    with pytest.raises(RuntimeError, match='解析不出短语'):
        phrases.fetch_list(tmp_path / 'd2')


def hits(text, idx):
    doc = get_nlp()(text)
    return [(text[c.start:c.end], c.lemma, c.src) for s in doc.sents for c in find_phrases(s, idx)]


def test_split_words():
    assert split_words("I'm afraid") == ('i', "'m", 'afraid')
    assert split_words('that’s it') == ('that', "'s", 'it')
    assert split_words("don't care") == ('do', "n't", 'care')


def test_multiword_filters(dic):
    assert dic.multiword('take') == ('take part in', 'take possession of')   # take 5 有数字、well-earned 有连字符
    assert dic.multiword('Put') == ('put down',)                             # 第二行才有 [法]，不算专业术语
    assert dic.multiword('single') == ()                                      # 第一条释义以 [法] 开头
    assert dic.multiword('i') == ()                                           # I dare say 不是全小写
    assert dic.multiword('zzzz') == ()


def test_match_inflection_and_be(dic):
    idx = PhraseIndex({}, dic)
    assert ('took possession of', 'take possession of', 'ecdict') in hits('He took possession of the house.', idx)
    assert ('was fond of', 'be fond of', 'ecdict') in hits('She was fond of him.', idx)


def test_match_verb_gap_and_particle(dic):
    idx = PhraseIndex({}, dic)
    h = hits('She put it down and gave over the attempt.', idx)
    assert ('put it down', 'put down', 'ecdict') in h
    assert ('gave over', 'give over', 'prt') in h
    assert not [x for x in hits('She put the old red book down.', idx) if x[1] == 'put down']   # 隔了 4 个词


def test_match_phrase_list_and_contraction():
    idx = PhraseIndex({'there are': 3165, "i'm afraid": 3947, 'at last': 3173})
    h = hits("I'm afraid there are many men. At last he left.", idx)
    assert ("I'm afraid", "i'm afraid", 'list') in h and ('there are', 'there are', 'list') in h
    assert ('At last', 'at last', 'list') in h
    doc = get_nlp()('At last he left.')
    assert [c.rank for s in doc.sents for c in find_phrases(s, idx)] == [3173]
    assert idx.rank('There are') == 3165 and idx.rank("I’m afraid") == 3947 and idx.rank('in want of') == 0


def test_analyze_fills_phrases(dic):
    en = 'It is a truth that a single man in possession of a good fortune must be in want of a wife.'
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en=en)])])
    analyze(book, PhraseIndex({}, dic))
    p = book.chapters[0].paras[0]
    assert {(en[c.start:c.end], c.src) for c in p.phrases} >= {('in possession of', 'ecdict'), ('in want of', 'ecdict')}
    assert 'phrases' not in p.model_dump()                     # 候选短语不写进 book.json
    book2 = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en=en)])])
    analyze(book2)
    assert book2.chapters[0].paras[0].phrases == []


def _cand(en, text, lemma, src, rank=0):
    s = en.index(text)
    return PhraseCand(start=s, end=s + len(text), lemma=lemma, src=src, rank=rank)


def test_select_phrases_overlap_and_names():
    en = 'Mr. Bennet took possession of it, and was in want of a wife.'
    p = Para(id='c1-p1', en=en, names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')], phrases=[
        _cand(en, 'Bennet took', 'bennet take', 'ecdict'),               # 和专名重叠 → 丢
        _cand(en, 'possession of', 'possession of', 'list', 900),        # 被更长的包住 → 丢
        _cand(en, 'took possession of', 'take possession of', 'ecdict'),
        _cand(en, 'in want', 'in want', 'ecdict'),                       # 和 want of 一样长，ECDICT 让给 PHRASE List
        _cand(en, 'want of', 'want of', 'list', 5000),
        _cand(en, 'was in', 'be in', 'prt'),
    ])
    assert [(en[c.start:c.end], c.lemma) for c in select_phrases(p)] == [
        ('took possession of', 'take possession of'), ('was in', 'be in'), ('want of', 'want of')]


def test_select_phrases_dedup_and_limit():
    en = 'at last aa bb cc dd ee ff gg hh ii jj kk ll at last'
    p = Para(id='c1-p1', en=en, phrases=[
        PhraseCand(start=0, end=7, lemma='at last', src='list', rank=2173),
        PhraseCand(start=len(en) - 7, end=len(en), lemma='at last', src='list', rank=2173),   # 同一原形只留第一个
        *[_cand(en, w, w, 'ecdict') for w in ('aa bb', 'cc dd', 'ee ff', 'ii jj', 'kk ll')],
        _cand(en, 'gg hh', 'gg hh', 'prt'),                                                  # 超过 6 个，句法来源先让
    ])
    got = select_phrases(p)
    assert [(c.lemma, c.start) for c in got] == [('at last', 0), ('aa bb', 8), ('cc dd', 14), ('ee ff', 20),
                                                ('ii jj', 32), ('kk ll', 38)]


def test_ecdict_function_word_filter(dic):
    idx = PhraseIndex({'such a': 4000}, dic)
    kept = ['have no objection to', 'be delighted with', 'at last', 'as soon as', 'in want of']
    for ph in kept:
        ws = split_words(ph)
        assert (ws, ph, 'ecdict') in idx.entries(ws[0], ws[1])
    for ph in ('have been', 'he is', 'to be'):                 # 全是虚词，或助动词/代词开头的两词条
        ws = split_words(ph)
        assert idx.entries(ws[0], ws[1]) == []
    assert idx.entries('such', 'a') == [(('such', 'a'), 'such a', 'list')]   # 只过滤 ECDICT，PHRASE List 不动


def test_verb_gap_only_for_object_particle(dic):
    idx = PhraseIndex({'have to': 4107}, dic)
    h = hits('I have no objection to it.', idx)
    assert not [x for x in h if x[1] == 'have to']
    assert ('have no objection to', 'have no objection to', 'ecdict') in h
    doc = get_nlp()('I have no objection to it.')
    p = Para(id='c1-p1', en=doc.text, phrases=[c for s in doc.sents for c in find_phrases(s, idx)])
    assert [c.lemma for c in select_phrases(p)] == ['have no objection to']
    assert not [x for x in hits('Pray give over thinking of it.', idx) if x[1] == 'give of']
    assert ('put it down', 'put down', 'ecdict') in hits('He put it down.', idx)


def test_verb_gap_needs_true_particle(dic):
    idx = PhraseIndex({'have to': 4107, 'take as': 4000, 'ask for': 4001}, dic)
    for text, bad in [('He was taking beauty as a gift.', 'take as'), ('She asked her for money.', 'ask for'),
                      ('I have no horses to ride.', 'have to')]:
        assert not [x for x in hits(text, idx) if x[1] == bad], text
    assert ('put it down', 'put down', 'ecdict') in hits('He put it down.', idx)


def test_basic_level_list_phrases_not_candidates():
    idx = PhraseIndex({'at last': 3000, 'at all': 3001})
    assert [x[1] for x in hits('At last he left, not at all sad.', idx)] == ['at all']
    assert idx.rank('at last') == 3000                           # 名次仍可查


def test_select_phrases_ranks_by_word_count():
    en = 'aa bb cc dddddddddddddddd'
    p = Para(id='c1-p1', en=en, phrases=[
        _cand(en, 'cc dddddddddddddddd', 'cc dddddddddddddddd', 'list', 10),   # 字符更长但只有 2 个词
        _cand(en, 'aa bb cc', 'aa bb cc', 'ecdict'),                            # 3 个词 → 赢
    ])
    assert [c.lemma for c in select_phrases(p)] == ['aa bb cc']


def test_select_phrases_tie_breaks_on_lemma():
    en = 'She was fond of him.'
    a, b = _cand(en, 'was fond of', 'be fond of', 'ecdict'), _cand(en, 'was fond of', 'was fond of', 'ecdict')
    for order in ([a, b], [b, a]):
        assert [c.lemma for c in select_phrases(Para(id='c1-p1', en=en, phrases=order))] == ['be fond of']


def test_matching_independent_of_hash_seed(dic_path):
    import os
    import subprocess
    import sys
    code = ('import sys\n'
            'from readbuddy.ecdict import Dictionary\n'
            'from readbuddy.model import Para\n'
            'from readbuddy.nlp import get_nlp\n'
            'from readbuddy.phrases import PhraseIndex, find_phrases, select_phrases\n'
            "ranks = {'there are': 3165, 'there be': 3009, 'at last': 3173, 'have to': 4107}\n"   # are 的写法和原形都命中
            'dic = Dictionary(sys.argv[1])\n'
            'idx = PhraseIndex(ranks, dic)\n'
            "doc = get_nlp()('At last she was fond of him, took possession of it and put it down; there are men.')\n"
            'cs = [c for s in doc.sents for c in find_phrases(s, idx)]\n'
            'print([(c.start, c.end, c.lemma, c.src) for c in cs])\n'
            "print([(c.start, c.lemma) for c in select_phrases(Para(id='p', en=doc.text, phrases=cs))])\n"
            'dic.close()\n')
    outs = [subprocess.run([sys.executable, '-c', code, str(dic_path)], capture_output=True, text=True, check=True,
                           env={**os.environ, 'PYTHONHASHSEED': seed}).stdout for seed in ('1', '2')]
    assert outs[0] == outs[1] and 'be fond of' in outs[0]


def _phrase(en, text, lemma, level):
    return Note(text=text, start=en.index(text), lemma=lemma, kind='phrase', level=level, gloss='释义')


def test_unify_phrase_levels():
    en1 = 'At last he was in want of a wife, and took part in it.'
    en2 = 'At last she was in want of money.'
    en3 = 'He did so at once.'
    p1 = Para(id='c1-p1', en=en1, notes=[_phrase(en1, 'At last', 'at last', 5),
                                         _phrase(en1, 'in want of', 'in want of', 4),
                                         _phrase(en1, 'took part in', 'took part in', 6)],   # AI 原形写错，靠位置认出
              phrases=[PhraseCand(start=en1.index('took'), end=en1.index('took') + 12, lemma='take part in',
                                  src='list', rank=3044)])
    p2 = Para(id='c2-p1', en=en2, notes=[_phrase(en2, 'At last', 'At  last', 2),
                                         _phrase(en2, 'in want of', 'in want of', 6)])
    p3 = Para(id='c2-p2', en=en3, notes=[Note(text='once', start=en3.index('once'), lemma='once', kind='word',
                                              level=2, gloss='一次')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p1]), Chapter(id='c2', title='II', paras=[p2, p3])])
    unify_phrase_levels(book, PhraseIndex({'at last': 2173, 'take part in': 3044}))
    assert [n.level for n in p1.notes] == [0, 4, 3]       # 词表：2173 → 基础；不在词表：AI 的 4；靠位置查到 3044 → 六级
    assert [n.level for n in p2.notes] == [0, 4]          # 同一原形全书沿用第一次的级别
    assert p3.notes[0].level == 2                         # 单词不动
    unify_phrase_levels(book, None)                       # 没有词表时只做全书统一
    assert [n.level for n in p2.notes] == [0, 4]


def test_unify_two_pass_rank_from_later_occurrence():
    en1 = 'He took part in it.'
    en2 = 'She took part in it too.'
    p1 = Para(id='c1-p1', en=en1, notes=[_phrase(en1, 'took part in', 'took part in', 5)])      # 原形查不到、也没候选
    p2 = Para(id='c1-p2', en=en2, notes=[_phrase(en2, 'took part in', 'took part in', 6)],
              phrases=[PhraseCand(start=en2.index('took'), end=en2.index('took') + 12, lemma='take part in',
                                  src='list', rank=3044)])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p1, p2])])
    unify_phrase_levels(book, PhraseIndex({}))
    assert [n.level for n in p1.notes + p2.notes] == [3, 3]


def test_unify_clears_key_of_hidden_phrase():
    en = 'At last he came.'
    n = _phrase(en, 'At last', 'at last', 5)
    n.key, n.usage, n.example_en, n.example_zh = True, '用法', 'At last.', '终于。'
    keep = _phrase(en, 'he came', 'he came', 4)
    keep.key, keep.usage, keep.example_en, keep.example_zh = True, '用法', 'He came.', '他来了。'
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='p', en=en, notes=[n, keep])])])
    unify_phrase_levels(book, PhraseIndex({'at last': 2173}))
    assert (n.level, n.key, n.usage, n.example_en, n.example_zh) == (0, False, '', '', '')
    assert keep.key and keep.usage == '用法'
