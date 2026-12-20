from readbuddy.model import Book, Chapter, Para
from readbuddy.nlp import analyze


def make(*texts):
    paras = [Para(id=f'c1-p{i}', en=t) for i, t in enumerate(texts, 1)]
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=paras + [Para(id='c1-px', kind='image', src='a')])])


def test_sentences():
    book = make('Mr. Bennet replied that he had not. She left.')
    analyze(book)
    p = book.chapters[0].paras[0]
    assert [p.en[a:b] for a, b in p.sents] == ['Mr. Bennet replied that he had not.', 'She left.']


def test_lemmas():
    en = 'She was putting down roots.'
    book = make(en)
    analyze(book)
    lem = dict(book.chapters[0].paras[0].lem)
    assert lem[en.index('putting')] == 'put'
    assert lem[en.index('was')] == 'be'
    assert lem[en.index('roots')] == 'root'
    assert en.index('She') not in lem          # 原形和小写相同的不记


def test_name_candidates():
    book = make('Mr. Bennet went to London with Elizabeth Bennet on Monday.', 'Mr. Bennet laughed.')
    cands = analyze(book)
    assert 'London' in cands
    assert any(t.endswith('Bennet') for t in cands)
    bennet = cands.get('Mr. Bennet')
    if bennet is not None:                     # 小模型偶尔认不出，存在时次数和例句要对
        assert bennet.count >= 1 and 'Bennet' in bennet.example
    assert 'Monday' not in cands               # DATE 不算专名


def test_tokpos_records_pos_by_word_start():
    en = 'I can go at 7 a.m. You cannot.'
    book = make(en)
    analyze(book)
    p = book.chapters[0].paras[0]
    tp = dict(p.tokpos)
    assert tp[en.index('can')] == 'AUX' and tp[en.index('go')] == 'VERB'
    assert en.index('a.m.') in tp and en.index('7') not in tp          # 缩写整体一个词；数字、标点不记
    assert tp[en.index('cannot')] == 'AUX'                             # spaCy 拆成 can + not，按起始偏移对上
    assert 'tokpos' not in p.model_dump_json()                         # 只在构建时用，不写进 book.json
