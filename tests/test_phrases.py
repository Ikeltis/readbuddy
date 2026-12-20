import pytest
from helpers import make_phrase_doc

import readbuddy.phrases as phrases
from readbuddy.model import Book, Chapter, NameRef, Para, PhraseCand
from readbuddy.nlp import analyze, get_nlp
from readbuddy.phrases import (PhraseIndex, build_list, find_phrases, load_list, normalize, parse_doc, save_list,
                               select_phrases, split_words)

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
    idx = PhraseIndex({'there are': 165, "i'm afraid": 3947, 'at last': 2173})
    h = hits("I'm afraid there are many men. At last he left.", idx)
    assert ("I'm afraid", "i'm afraid", 'list') in h and ('there are', 'there are', 'list') in h
    assert ('At last', 'at last', 'list') in h
    doc = get_nlp()('At last he left.')
    assert [c.rank for s in doc.sents for c in find_phrases(s, idx)] == [2173]
    assert idx.rank('There are') == 165 and idx.rank("I’m afraid") == 3947 and idx.rank('in want of') == 0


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
