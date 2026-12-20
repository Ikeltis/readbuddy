from readbuddy.model import WORD_RE, Book, Chapter, GlossEntry, NameRef, Note, Para


def test_roundtrip(tmp_path):
    b = Book(
        title='T', author='A',
        glossary={'Mr. Bennet': GlossEntry(zh='班纳特先生', note='父亲')},
        chapters=[Chapter(id='c1', title='I', paras=[
            Para(id='c1-p1', en='Hello there.', zh='你好。', sents=[(0, 12)], lem=[(0, 'hello')],
                 names=[NameRef(text='Hello', start=0, ref='Hello')],
                 notes=[Note(text='Hello', start=0, lemma='hello', kind='word', level=2, gloss='你好')],
                 status='ok'),
            Para(id='c1-p2', kind='image', src='images/a.png'),
        ])],
        dictionary={'hello': ('/həˈləʊ/', 'int. 你好')},
    )
    b.save(tmp_path / 'book.json')
    assert Book.load(tmp_path / 'book.json') == b


def test_defaults():
    p = Para(id='c1-p1', en='x')
    assert p.kind == 'text' and p.status == 'new' and p.notes == [] and p.sents == []


def test_word_re():
    words = [m.group() for m in WORD_RE.finditer("Don't stop—it's Mr. Bennet's post-90s.")]
    assert words == ["Don't", 'stop', "it's", 'Mr', "Bennet's", 'post', 's']


def test_word_re_curly_apostrophe():
    assert [m.group() for m in WORD_RE.finditer('Bennet’s don’t')] == ['Bennet’s', 'don’t']
