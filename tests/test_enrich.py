from readbuddy.enrich import finalize
from readbuddy.model import Book, Chapter, Para


def test_finalize(dic):
    p = Para(id='c1-p1', en='Putting the truth acknowledged zzzz.', lem=[(0, 'put')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p, Para(id='c1-p2', kind='image', src='a')])])
    finalize(book, dic)
    assert dict(p.lem) == {0: 'put', 18: 'acknowledge'}
    assert book.dictionary['truth'] == ('/tru:θ/', 'n. 真理；事实')
    assert set(book.dictionary) == {'put', 'the', 'truth', 'acknowledge'}


def test_finalize_abbreviation_is_one_word(dic):
    p = Para(id='c1-p1', en='We left at 7 a.m. and the U.S. army came.')
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])
    finalize(book, dic)
    assert book.dictionary['a.m.'] == ('', '上午，午前') and 'm' not in book.dictionary
    assert book.dictionary['u.s.'] == ('', '美国')
    assert p.lem == []                                    # 词头就是原文小写，不用记


def test_finalize_multiline_defs_and_wpos(dic):
    en = 'I can open a can.'
    s1, s2 = en.index('can'), en.rindex('can')
    p = Para(id='c1-p1', en=en, tokpos=[(0, 'PRON'), (s1, 'AUX'), (en.index('open'), 'VERB'), (s2, 'NOUN')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])
    finalize(book, dic)
    assert book.dictionary['can'] == ('/kæn/', 'vt. 装罐\nn. 罐头，容器\naux. 能，可以')
    assert p.wpos == [(s1, 'AUX'), (s2, 'NOUN')]      # 第一行（vt.）本来就对得上的不记；没有词性的不记


def test_finalize_without_tokpos_records_nothing(dic):
    p = Para(id='c1-p1', en='I can go.')
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])])
    finalize(book, dic)
    assert p.wpos == []
