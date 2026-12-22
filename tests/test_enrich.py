from readbuddy.enrich import finalize, relevel
from readbuddy.model import Book, Chapter, Note, Para, Part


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


def test_relevel_words_and_parts(dic):
    en = 'Nadya comes in. The shelling began, so we took possession of it, longing for peace.'
    at = en.index
    notes = [
        Note(text='comes', start=at('comes'), lemma='comes', kind='word', level=7, gloss='来', key=True, usage='u',
             example_en='e', example_zh='例'),                                        # 旧数据：变形当成超纲
        Note(text='shelling', start=at('shelling'), lemma='shelling', kind='word', level=6, gloss='炮击'),
        Note(text='took possession of', start=at('took'), lemma='take possession of', kind='phrase', level=4, gloss='占有',
             parts=[Part(text='possession', start=at('possession'), lemma='possession', level=6, gloss='拥有')]),
        Note(text='longing', start=at('longing'), lemma='longing', kind='word', level=6, gloss='渴望', rare=True),
        Note(text='Nadya', start=0, lemma='nadya', kind='word', level=7, gloss='娜佳'),       # 词库里没有：不动
    ]
    p = Para(id='c1-p1', en=en, sents=[(0, len(en))], notes=notes,
             tokpos=[(at('comes'), 'AUX'), (at('shelling'), 'NOUN'), (at('longing'), 'NOUN')])
    relevel(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])]), dic)
    comes, shelling, phrase, longing, nadya = p.notes
    assert (comes.lemma, comes.level, comes.key, comes.usage) == ('come', 0, False, '')   # 换成原形；低于四级不再算重点
    assert (shelling.lemma, shelling.level) == ('shelling', 5)                          # 名词化的 -ing：按词频
    assert (phrase.level, phrase.parts[0].level) == (4, 2)                              # 短语不动，子条目重算
    assert (longing.level, longing.rare) == (6, True)                                   # 熟词僻义不动
    assert (nadya.lemma, nadya.level) == ('nadya', 7)


def test_finalize_relevels(dic):
    en = 'The shelling began.'
    p = Para(id='c1-p1', en=en, notes=[Note(text='shelling', start=4, lemma='shelling', kind='word', level=6, gloss='炮击')])
    finalize(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])]), dic)
    assert p.notes[0].level == 5


def test_finalize_keeps_stored_wpos_without_tokpos(dic):
    """照搬 book.json 的章节没有 tokpos（不写进 book.json）：保留原来记下的 wpos，不清空。"""
    en = 'I can open a can.'
    p = Para(id='c1-p1', en=en, wpos=[(2, 'AUX'), (13, 'NOUN')])
    finalize(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p])]), dic)
    assert p.wpos == [(2, 'AUX'), (13, 'NOUN')]


def test_relevel_never_turns_a_word_into_a_wrong_base(dic):
    """重算时换原形只限语境词性对得上变形种类的（comes 作动词 → come）；本身就是一个词的（longing、shelling 作名词，
    excited 作形容词，rose 作名词）不换；没有语境词性（照搬 book.json 的章节、render）时一律不换。"""
    en = 'She felt a longing as the shelling began; excited, she picked a rose. He comes. It rang.'
    at = en.index
    words = ['longing', 'shelling', 'excited', 'rose', 'comes', 'rang']
    tokpos = {'longing': 'NOUN', 'shelling': 'NOUN', 'excited': 'ADJ', 'rose': 'NOUN', 'comes': 'VERB', 'rang': 'VERB'}

    def para(with_pos: bool) -> Para:
        return Para(id='c1-p1', en=en, notes=[Note(text=w, start=at(w), lemma=w, kind='word', level=7, gloss='义')
                                              for w in words],
                    tokpos=[(at(w), tokpos[w]) for w in words] if with_pos else [])
    p, bare = para(True), para(False)
    relevel(Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[p, bare])]), dic)
    assert [n.lemma for n in p.notes] == ['longing', 'shelling', 'excited', 'rose', 'come', 'ring']
    assert [n.lemma for n in bare.notes] == words
    assert p.notes[0].level == 3                                                # longing 按自己的六级标签，不借 long 的
