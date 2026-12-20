import pytest
from helpers import IDS, FakeLLM

from readbuddy.llm import ContentBlocked, LLMError
from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Para
from readbuddy.translate import (BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt, candidate_words,
                                 is_suspect, make_batches, make_note, translate_book)

EN1 = ('It is a truth universally acknowledged, that a single man in possession of a good fortune, '
       'must be in want of a wife.')
ZH_OK = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'


def para(pid, en, **kw):
    return Para(id=pid, en=en, sents=[(0, len(en))], **kw)


def batch_out(ids, notes=None):
    return BatchOut(paras=[ParaOut(id=i, zh=ZH_OK, notes=notes or []) for i in ids])


def test_make_batches():
    short = [para(f'c1-p{i}', 'Short.') for i in range(7)]
    assert [len(b) for b in make_batches(short)] == [5, 2]
    long = [para('c1-p1', 'a' * 2000), para('c1-p2', 'b')]
    assert [len(b) for b in make_batches(long)] == [1, 1]


def test_candidate_words(dic):
    words = candidate_words(para('c1-p1', EN1), dic)
    assert ('universally', 'universally', 4) in words
    assert ('acknowledged', 'acknowledge', 2) in words
    keys = [k for _, k, _ in words]
    assert 'truth' not in keys and 'fortune' not in keys     # 基础词、高考词不进候选


def test_candidate_words_skip_names(dic):
    p = para('c1-p1', 'Universally Chaise said.', names=[NameRef(text='Chaise', start=12, ref='Chaise')])
    assert [k for _, k, _ in candidate_words(p, dic)] == ['universally']


def test_build_prompt(dic):
    gl = {'Mr. Bennet': GlossEntry(zh='班纳特先生'), 'London': GlossEntry(zh='伦敦')}
    ctx = [para('c1-p1', 'Mr. Bennet spoke.', zh='班纳特先生说话了。')]
    s = build_prompt([para('c1-p2', EN1)], ctx, gl, dic)
    assert 'Mr. Bennet = 班纳特先生' in s and 'London' not in s
    assert '【上文' in s and '（译文）班纳特先生说话了。' in s
    assert '[c1-p2]' in s and 'universally（考研）' in s


def test_make_note_word_uses_dictionary_level(dic):
    p = para('c1-p1', EN1)
    n = make_note(p, NoteOut(text='universally', lemma='universally', kind='word', gloss='普遍地', level=2), [], dic)
    assert n.start == EN1.index('universally') and n.level == 4 and n.lemma == 'universally'


def test_make_note_drops_easy_missing_and_taken(dic):
    p = para('c1-p1', EN1)
    assert make_note(p, NoteOut(text='truth', lemma='truth', kind='word', gloss='真理'), [], dic) is None
    assert make_note(p, NoteOut(text='not here', lemma='x', kind='phrase', gloss='x'), [], dic) is None
    s = EN1.index('universally')
    assert make_note(p, NoteOut(text='universally', lemma='universally', kind='word', gloss='x'),
                     [(s, s + 11)], dic) is None


def test_make_note_phrase_key_and_downgrade(dic):
    p = para('c1-p1', EN1)
    n = make_note(p, NoteOut(text='be in want of', lemma='be in want of', kind='phrase', gloss='需要', level=5,
                             key=True, usage='u', example_en='e', example_zh='z'), [], dic)
    assert n.level == 5 and n.key and n.usage == 'u'
    n2 = make_note(p, NoteOut(text='in possession of', lemma='in possession of', kind='phrase', gloss='拥有',
                              level=0, key=True), [], dic)
    assert n2.level == 3 and not n2.key                        # 没给等级按六级；缺用法降为普通词条


def test_make_note_rejects_cross_sentence(dic):
    en = 'Aaaa bbbb. Cccc dddd.'
    p = Para(id='c1-p1', en=en, sents=[(0, 10), (11, 21)])
    assert make_note(p, NoteOut(text='bbbb. Cccc', lemma='x', kind='phrase', gloss='x', level=4), [], dic) is None


def test_is_suspect():
    assert not is_suspect(EN1, '凡是有钱的单身汉，总想娶位太太，这已经是一条举世公认的真理。')
    assert is_suspect(EN1, '好')
    assert not is_suspect('Short.', '')


def test_translate_chapter_batches_and_context(dic):
    ch = Chapter(id='c1', title='I', paras=[para(f'c1-p{i}', EN1) for i in range(1, 8)])
    llm = FakeLLM(lambda tier, content, schema, uc: batch_out(IDS.findall(content)))
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert all(p.status == 'ok' and p.zh == ZH_OK for p in ch.paras)
    assert len(llm.calls) == 2 and llm.calls[0][0] == 'heavy'
    assert '【上文' not in llm.calls[0][1] and '【上文' in llm.calls[1][1]


def test_retry_without_cache_then_ok(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])

    def resp(tier, content, schema, use_cache):
        return None if use_cache else batch_out(['c1-p1'])
    llm = FakeLLM(resp)
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert ch.paras[0].status == 'ok' and [c[3] for c in llm.calls] == [True, False]


def test_bad_batch_splits_then_pending(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])

    def resp(tier, content, schema, use_cache):
        ids = IDS.findall(content)
        if len(ids) > 1:
            return batch_out(ids[:1])                  # 少返回一段 → 不合规
        if ids == ['c1-p2']:
            return None                                # 单段也失败
        return batch_out(ids)
    rep = Report()
    Translator(FakeLLM(resp), dic, {}, rep).translate_chapter(ch)
    assert [p.status for p in ch.paras] == ['ok', 'pending']
    assert rep.pending == ['c1-p2'] and rep.blocked == []


def test_blocked_becomes_pending(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    rep = Report()
    Translator(FakeLLM(lambda *a: ContentBlocked('x')), dic, {}, rep).translate_chapter(ch)
    assert ch.paras[0].status == 'pending' and rep.pending == ['c1-p1'] and rep.blocked == ['c1-p1']


def test_suspect_reported(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    rep = Report()
    Translator(FakeLLM(lambda *a: BatchOut(paras=[ParaOut(id='c1-p1', zh='好')])), dic, {}, rep).translate_chapter(ch)
    assert ch.paras[0].status == 'suspect' and rep.suspect == ['c1-p1']


def test_translate_book_parallel_and_errors(dic):
    book = Book(title='T', chapters=[Chapter(id=f'c{n}', title='x', paras=[para(f'c{n}-p1', EN1)]) for n in (1, 2)])
    rep = translate_book(book, FakeLLM(lambda t, c, s, u: batch_out(IDS.findall(c))), dic, workers=2)
    assert rep.pending == [] and all(ch.paras[0].status == 'ok' for ch in book.chapters)
    with pytest.raises(LLMError):
        translate_book(book, FakeLLM(lambda *a: LLMError('401')), dic, workers=2)
