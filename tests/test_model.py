from readbuddy.model import WORD_RE, Book, Chapter, GlossEntry, NameRef, Note, Para, Part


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


def test_note_parts_and_max_level(tmp_path):
    n = Note(text='in want of', start=0, lemma='in want of', kind='phrase', level=3, gloss='需要',
             parts=[Part(text='want', start=3, lemma='want', level=6, gloss='缺少', pos='n.')])
    assert n.max_level() == 6
    b = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='in want of', notes=[n])])])
    b.save(tmp_path / 'book.json')
    assert Book.load(tmp_path / 'book.json') == b


def test_old_book_json_without_parts(tmp_path):
    old = ('{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "x", "notes": '
           '[{"text": "x", "start": 0, "lemma": "x", "kind": "word", "level": 2, "gloss": "g"}]}]}]}')
    (tmp_path / 'book.json').write_text(old, encoding='utf-8')
    n = Book.load(tmp_path / 'book.json').chapters[0].paras[0].notes[0]
    assert n.parts == [] and n.max_level() == 2


def test_old_book_json_without_new_fields_loads(tmp_path):
    p = tmp_path / 'book.json'
    p.write_text('{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "Hi."}]}]}',
                 encoding='utf-8')
    b = Book.load(p)
    assert b.chapters[0].subtitle == '' and b.chapters[0].subtitle_zh == ''


def test_refs_and_backref_default_and_roundtrip(tmp_path):
    from readbuddy.model import NoteRef
    old = Para.model_validate({'id': 'c1-p1', 'en': 'Hi.'})
    assert old.refs == [] and old.backref == ''
    p = Para(id='c1-p1', en='Kharkiv has loads.', refs=[NoteRef(start=7, label='1', target='c9-p3')], backref='c2-p4')
    b = Book(title='T', chapters=[Chapter(id='c1', title='I', subtitle='A • B', paras=[p])])
    b.save(tmp_path / 'b.json')
    again = Book.load(tmp_path / 'b.json')
    assert again.chapters[0].paras[0].refs == p.refs and again.chapters[0].paras[0].backref == 'c2-p4'
    assert again.chapters[0].subtitle == 'A • B'
    assert 'skipped_docs' not in (tmp_path / 'b.json').read_text('utf-8')     # 只在 dry-run 用，不写进 book.json


def test_word_re_abbreviations():
    en = 'At 7 a.m., e.g. the U.S. army left; back by 5 p.m.'
    assert [m.group() for m in WORD_RE.finditer(en)] == ['At', 'a.m.', 'e.g.', 'the', 'U.S.', 'army', 'left',
                                                          'back', 'by', 'p.m.']
    assert [m.group() for m in WORD_RE.finditer('It ended at 6 a.m.')][-1] == 'a.m.'     # 句末的点也算进去
    assert [m.group() for m in WORD_RE.finditer('Mr. Bennet, Mr.Bennet, him.She, Ph.D., a.The')] == [
        'Mr', 'Bennet', 'Mr', 'Bennet', 'him', 'She', 'Ph', 'D', 'a', 'The']              # 只认单字母分段的缩写


def test_analyses_roundtrip_and_old_book_json(tmp_path):
    from readbuddy.model import Analysis, Chunk, Layer, LongCand
    a = Analysis(sent=0, level=4, tags=['让步倒装'], words=5, chunks=[Chunk(text='Hello there.', role='main')],
                 trunk_en='Hello', trunk_zh='你好', layers=[Layer(en='Hello', zh='你好', role='主干')], point='难点', how='读法')
    p = Para(id='c1-p1', en='Hello there.', sents=[(0, 12)], analyses=[a],
             lscand=[LongCand(sent=0, words=2, clauses=0, depth=0, subj=1, gap=0, coord=0.0)])
    b = Book(title='T', chapters=[Chapter(id='c1', title='I', long_done=True, paras=[p])])
    b.save(tmp_path / 'book.json')
    text = (tmp_path / 'book.json').read_text('utf-8')
    assert 'lscand' not in text and '"long_done": true' in text
    back = Book.load(tmp_path / 'book.json')
    assert back.chapters[0].long_done and back.chapters[0].paras[0].analyses == [a]
    old = '{"title": "T", "chapters": [{"id": "c1", "title": "I", "paras": [{"id": "c1-p1", "en": "x"}]}]}'
    (tmp_path / 'old.json').write_text(old, encoding='utf-8')
    ob = Book.load(tmp_path / 'old.json')                                  # 没有 analyses、long_done 的旧 book.json
    assert ob.chapters[0].long_done is False and ob.chapters[0].paras[0].analyses == []
    assert Layer.model_validate({'en': 'a', 'zh': '甲'}).role == ''         # 没有 role 的旧解析
