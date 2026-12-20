from helpers import FakeLLM

from readbuddy.glossary import (NameOut, NamesOut, TitleOut, TitlesOut, build_glossary, find_names, locate_names,
                                translate_titles)
from readbuddy.llm import ContentBlocked
from readbuddy.model import Book, Chapter, GlossEntry, Para
from readbuddy.nlp import Candidate


def test_build_glossary_keeps_only_confirmed_requested_names():
    book = Book(title='P', author='A')
    cands = {'Mr. Bennet': Candidate('Mr. Bennet', 3, 'ex'), 'Monday': Candidate('Monday', 1, 'ex')}

    def resp(tier, content, schema, use_cache):
        assert tier == 'light' and 'Mr. Bennet ｜ 3 ｜ ex' in content
        return NamesOut(items=[NameOut(term='Mr. Bennet', is_name=True, zh='班纳特先生', note='父亲'),
                               NameOut(term='Monday', is_name=False),
                               NameOut(term='Ghost', is_name=True, zh='鬼')])
    gl = build_glossary(book, cands, FakeLLM(resp))
    assert gl == {'Mr. Bennet': GlossEntry(zh='班纳特先生', note='父亲')}


def test_blocked_chunk_is_skipped():
    gl = build_glossary(Book(title='P'), {'X': Candidate('X', 1, 'e')},
                        FakeLLM(lambda *a: ContentBlocked('x')))
    assert gl == {}


def test_translate_titles():
    book = Book(title='P', chapters=[Chapter(id='c1', title='Chapter I'), Chapter(id='c2', title='Chapter II')])
    translate_titles(book, FakeLLM(lambda *a: TitlesOut(items=[TitleOut(id='c1', zh='第一章'),
                                                                TitleOut(id='c2', zh='第二章')])))
    assert [c.title_zh for c in book.chapters] == ['第一章', '第二章']


def test_find_names_longest_first_no_overlap():
    refs = find_names('Mr. Bennet met Bennet and Bennetts.', ['Mr. Bennet', 'Bennet'])
    assert [(r.start, r.text) for r in refs] == [(0, 'Mr. Bennet'), (15, 'Bennet')]


def test_locate_names():
    p = Para(id='c1-p1', en='Then London.')
    book = Book(title='P', glossary={'London': GlossEntry(zh='伦敦')},
                chapters=[Chapter(id='c1', title='I', paras=[p, Para(id='c1-p2', kind='image', src='a')])])
    locate_names(book)
    assert [(r.start, r.ref) for r in p.names] == [(5, 'London')]


def test_locate_names_skips_cross_sentence_matches():
    en = 'He sat by the Hill. Then Hill. Street was quiet.'
    # 术语 "Hill. Street" 跨了句子边界（第二句末 → 第三句首），不该标；单独的 Hill 照标
    s1, s2 = en.index('Then'), en.index('Street')
    p = Para(id='c1-p1', en=en, sents=[(0, s1 - 1), (s1, s2 - 1), (s2, len(en))])
    q = Para(id='c1-p2', en='Hill. Street.')                    # 没有断句信息 → 照旧
    book = Book(title='P', glossary={'Hill. Street': GlossEntry(zh='希尔街'), 'Hill': GlossEntry(zh='希尔')},
                chapters=[Chapter(id='c1', title='I', paras=[p, q])])
    locate_names(book)
    assert [(r.start, r.ref) for r in p.names] == [(en.index('Hill'), 'Hill'), (en.index('Hill. S'), 'Hill')]
    assert [r.ref for r in q.names] == ['Hill. Street']
