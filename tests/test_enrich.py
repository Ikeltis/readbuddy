from readbuddy.enrich import finalize
from readbuddy.model import Book, Chapter, Para


def test_finalize(dic):
    p = Para(id='c1-p1', en='Putting the truth acknowledged zzzz.', lem=[(0, 'put')])
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p, Para(id='c1-p2', kind='image', src='a')])])
    finalize(book, dic)
    assert dict(p.lem) == {0: 'put', 18: 'acknowledge'}
    assert book.dictionary['truth'] == ('/tru:θ/', 'n. 真理；事实')
    assert set(book.dictionary) == {'put', 'the', 'truth', 'acknowledge'}
