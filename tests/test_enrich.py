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
