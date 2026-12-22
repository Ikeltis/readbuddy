import pytest
from helpers import IDS, FakeLLM

from readbuddy.llm import ContentBlocked, LLMError
from readbuddy.model import Book, Chapter, GlossEntry, NameRef, Para, PhraseCand
from readbuddy.translate import (RARE_STOP, SYSTEM, BatchOut, NoteOut, ParaOut, Report, Translator, build_prompt,
                                 candidate_words, is_suspect, make_batches, make_note, place_notes, rare_candidates,
                                 translate_book)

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


def test_make_note_lemmatizes_inflections_before_leveling(dic):
    en = 'Nadya comes in. The shelling began, so we rang them, excited.'
    tokpos = [(en.index(w), u) for w, u in (('comes', 'AUX'), ('shelling', 'NOUN'), ('rang', 'NOUN'), ('excited', 'ADJ'))]
    p = para('c1-p1', en, tokpos=tokpos)
    note = lambda w: make_note(p, NoteOut(text=w, lemma=w, kind='word', gloss='义'), [], dic)   # noqa: E731
    assert note('comes') is None and note('rang') is None        # spaCy 没还原的变形：按原形 come、ring（基础）定级，不出词条
    n = note('shelling')
    assert (n.lemma, n.level) == ('shelling', 5)                 # 名词化的 -ing：不借 shell 的标签，按词频
    assert note('excited').level == 2                            # 没有标签（测试词库没有 CEFR-J）：按词频，四级
    assert [k for _, k, _ in candidate_words(p, dic)] == ['shelling', 'excited']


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


def test_cache_key_ignores_context(dic):
    zh_runs = iter(['第一次的译文，足够长足够长足够长足够长足够长足够长足够长足够长足够长。',
                    '第二次的译文，不一样不一样不一样不一样不一样不一样不一样不一样不一样。'])
    calls = []
    for _ in range(2):
        zh = next(zh_runs)
        ch = Chapter(id='c1', title='I', paras=[para(f'c1-p{i}', EN1) for i in range(1, 8)])
        llm = FakeLLM(lambda tier, content, schema, uc, zh=zh: BatchOut(
            paras=[ParaOut(id=i, zh=zh) for i in IDS.findall(content)]))
        Translator(llm, dic, {}, Report()).translate_chapter(ch)
        calls.append(llm.calls)
    assert len(calls[0]) == len(calls[1]) == 2
    assert calls[0][1][1] != calls[1][1][1]                    # 提示词里带了上一批不同的译文
    assert calls[0][1][4] == calls[1][1][4] and calls[0][1][4] is not None
    assert '【上文' not in calls[0][1][4] and '[c1-p6]' in calls[0][1][4]


def test_cache_key_on_retry(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    llm = FakeLLM(lambda tier, content, schema, uc: None if uc else batch_out(['c1-p1']))
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert [c[4] for c in llm.calls] == [build_prompt([ch.paras[0]], [], {}, dic)] * 2


def test_make_note_tolerates_quotes(dic):
    en = 'I don’t care a straw.'
    p = para('c1-p1', en)
    n = make_note(p, NoteOut(text="don't care a straw", lemma="not care a straw", kind='phrase', gloss='毫不在乎',
                             level=4), [], dic)
    assert n is not None and n.text == 'don’t care a straw' and n.start == 2


def test_make_note_tolerates_whitespace(dic):
    en = 'He was taken  aback by it.'
    p = para('c1-p1', en)
    n = make_note(p, NoteOut(text='taken aback', lemma='take aback', kind='phrase', gloss='吃惊', level=4), [], dic)
    assert n is not None and n.text == 'taken  aback' and n.start == en.index('taken')


def test_translate_book_stops_early_on_error(dic):
    chapters = [Chapter(id=f'c{n}', title='x', paras=[para(f'c{n}-p{i}', 'a' * 1000) for i in range(1, 5)])
                for n in (1, 2)]
    book = Book(title='T', chapters=chapters)

    def resp(tier, content, schema, uc):
        ids = IDS.findall(content)
        if ids[0] == 'c1-p2':
            return LLMError('429')
        return batch_out(ids)
    llm = FakeLLM(resp)
    with pytest.raises(LLMError):
        translate_book(book, llm, dic, workers=1)
    assert len(llm.calls) == 2                                 # c1 两批即停，c2 一批都不跑


def test_ids_with_brackets_accepted(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])
    llm = FakeLLM(lambda tier, content, schema, uc: batch_out([f'[{i}] ' for i in IDS.findall(content)]))
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert [p.status for p in ch.paras] == ['ok', 'ok'] and len(llm.calls) == 1


def test_make_note_unknown_word_dropped(dic):
    p = para('c1-p1', EN1)
    assert make_note(p, NoteOut(text='wife', lemma='wife', kind='word', gloss='妻子'), [], dic) is None


def test_build_prompt_glossary_whole_word(dic):
    gl = {'Ann': GlossEntry(zh='安'), 'Anne': GlossEntry(zh='安妮')}
    s = build_prompt([para('c1-p1', 'Anne spoke.')], [], gl, dic)
    assert 'Anne = 安妮' in s and 'Ann = 安' not in s


class _DropOneLLM:
    """真的 BaseLLM 子类（走真缓存）：整批回复总是少一段，单段回复正常。"""

    @staticmethod
    def make(cache_dir):
        from readbuddy.llm import BaseLLM, LLMSettings

        class L(BaseLLM):
            n = 0

            def _call(self, model, effort, system, content, schema, max_tokens):
                self.n += 1
                ids = IDS.findall(content)
                return BatchOut(paras=[ParaOut(id=i, zh=f'{ZH_OK}{i}') for i in ids[:1]]), False
        return L(LLMSettings.from_env({}), cache_dir)


def test_resume_does_not_repay_split_batches(dic, tmp_path):
    def chapter():
        return Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1 + ' Again.')])
    ch1 = chapter()
    llm1 = _DropOneLLM.make(tmp_path / 'cache')
    Translator(llm1, dic, {}, Report()).translate_chapter(ch1)
    assert [p.status for p in ch1.paras] == ['ok', 'ok'] and llm1.n == 4    # 整批、整批重问、两段各一次
    ch2 = chapter()
    llm2 = _DropOneLLM.make(tmp_path / 'cache')
    Translator(llm2, dic, {}, Report()).translate_chapter(ch2)
    assert llm2.n == 0
    assert [p.status for p in ch2.paras] == ['ok', 'ok']
    assert [p.zh for p in ch2.paras] == [p.zh for p in ch1.paras]


def test_fake_llm_cache_hit_skips_fresh_retry(dic):
    from helpers import Cached
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])

    def resp(tier, content, schema, use_cache):
        ids = IDS.findall(content)
        if len(ids) > 1:
            return Cached(batch_out(ids[:1]))           # 缓存里的整批回复不合规
        return Cached(batch_out(ids))
    llm = FakeLLM(resp)
    Translator(llm, dic, {}, Report()).translate_chapter(ch)
    assert [p.status for p in ch.paras] == ['ok', 'ok']
    assert [c[3] for c in llm.calls] == [True, True, True]


def test_split_loop_checks_stop(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])
    t = None

    def resp(tier, content, schema, use_cache):
        ids = IDS.findall(content)
        if len(ids) > 1:
            return batch_out(ids[:1])
        t._stop.set()                                  # 拆开后第一段时别的章出错了
        return batch_out(ids)
    llm = FakeLLM(resp)
    t = Translator(llm, dic, {}, Report())
    t.translate_chapter(ch)
    assert len(llm.calls) == 3 and ch.paras[1].status != 'ok'


def test_system_prompt_has_level_rubric():
    for s in ('候选短语', '2=四级：字面就能理解', '7=超纲：历史专有表达（chaise and four）', '固定搭配优先', '括号补一句'):
        assert s in SYSTEM


def test_build_prompt_lists_candidate_phrases(dic):
    en = 'He took possession of it, and was in want of a wife.'
    s1, s2 = en.index('took'), en.index('in want')
    p = para('c1-p1', en, phrases=[PhraseCand(start=s2, end=s2 + 10, lemma='in want of', src='ecdict'),
                                   PhraseCand(start=s1, end=s1 + 18, lemma='take possession of', src='ecdict')])
    s = build_prompt([p], [], {}, dic)
    assert '候选难词：possession（四级）' in s
    assert '候选短语：took possession of（take possession of），in want of' in s
    assert '候选短语' not in build_prompt([para('c1-p2', en)], [], {}, dic)


def note_out(text, kind='word', **kw):
    kw.setdefault('lemma', text)
    kw.setdefault('gloss', '释义')
    return NoteOut(text=text, kind=kind, **kw)


def test_place_notes_word_becomes_part(dic):
    notes = place_notes(para('c1-p1', EN1), [note_out('possession', pos='n.', gloss='拥有'),      # 单词先给也不抢位置
                                            note_out('in possession of', 'phrase', level=3),
                                            note_out('universally')], dic)
    assert [(n.lemma, n.kind) for n in notes] == [('universally', 'word'), ('in possession of', 'phrase')]
    ph = notes[1]
    assert [(x.text, x.lemma, x.level, x.pos, x.gloss, x.start) for x in ph.parts] == [
        ('possession', 'possession', 2, 'n.', '拥有', EN1.index('possession'))]
    assert ph.level == 3 and ph.max_level() == 3


def test_place_notes_longer_phrase_wins_and_takes_words(dic):
    notes = place_notes(para('c1-p1', EN1), [note_out('in possession of', 'phrase', level=3),
                                            note_out('possession', gloss='拥有'),
                                            note_out('possession of a good fortune', 'phrase', level=4)], dic)
    assert [n.text for n in notes] == ['possession of a good fortune']
    assert [x.lemma for x in notes[0].parts] == ['possession']


def test_place_notes_names_win_and_words_dont_overlap(dic):
    en = 'Mr. Bennet was universally in want of a wife.'
    p = para('c1-p1', en, names=[NameRef(text='Mr. Bennet', start=0, ref='Mr. Bennet')])
    notes = place_notes(p, [note_out('Mr. Bennet was', 'phrase', level=4), note_out('in want of', 'phrase', level=4),
                            note_out('universally'), note_out('universally', gloss='又一次')], dic)
    assert [(n.text, n.gloss) for n in notes] == [('universally', '释义'), ('in want of', '释义')]


def test_translate_attaches_parts(dic):
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1)])
    outs = [note_out('possession', gloss='拥有'), note_out('in possession of', 'phrase', level=4, gloss='拥有')]
    Translator(FakeLLM(lambda t, c, s, u: batch_out(IDS.findall(c), outs)), dic, {}, Report()).translate_chapter(ch)
    n, = ch.paras[0].notes
    assert n.kind == 'phrase' and [x.lemma for x in n.parts] == ['possession']


def test_place_notes_word_key_moves_to_host_phrase(dic):
    kw = dict(key=True, usage='用法', example_en='An example.', example_zh='例句。')
    notes = place_notes(para('c1-p1', EN1), [note_out('possession', gloss='拥有', **kw),
                                            note_out('in possession of', 'phrase', level=3)], dic)
    ph, = notes
    assert (ph.key, ph.usage, ph.example_en, ph.example_zh) == (True, '用法', 'An example.', '例句。')
    assert [x.lemma for x in ph.parts] == ['possession']


def test_place_notes_host_key_kept_over_word_key(dic):
    kw = dict(key=True, usage='用法', example_en='An example.', example_zh='例句。')
    notes = place_notes(para('c1-p1', EN1), [note_out('possession', gloss='拥有', **kw),
                                            note_out('in possession of', 'phrase', level=3, key=True, usage='短语用法',
                                                     example_en='Phrase ex.', example_zh='短语例。')], dic)
    assert (notes[0].usage, notes[0].example_en) == ('短语用法', 'Phrase ex.')


def test_candidate_words_skip_single_letters(dic):
    en = 'At 7 a.m. the m was gone.'
    assert [w for w, _, _ in candidate_words(para('c1-p1', en), dic)] == []      # m 的词频档是六级，但单字母不算
    assert '候选难词' not in build_prompt([para('c1-p1', en)], [], {}, dic)       # a.m. 是基础词（柯林斯 2 星）


def test_make_note_drops_single_letter_word(dic):
    p = para('c1-p1', 'We left at 7 a.m. and came back.')
    assert make_note(p, NoteOut(text='m', lemma='m', kind='word', gloss='上午', level=3), [], dic) is None
    assert make_note(p, NoteOut(text='m', lemma='m', kind='word', gloss='上午', rare=True, level=3), [], dic) is None


RARE_EN = 'He addressed her quickly in the universal house, and said so.'


def rare_para(**kw):
    en = RARE_EN
    pos = [('He', 'PRON'), ('addressed', 'VERB'), ('her', 'PRON'), ('quickly', 'ADV'), ('in', 'ADP'), ('the', 'DET'),
           ('universal', 'ADJ'), ('house', 'NOUN'), ('and', 'CCONJ'), ('said', 'VERB'), ('so', 'ADV')]
    return para('c1-p1', en, lem=[(en.index('addressed'), 'address'), (en.index('said'), 'say')],
                tokpos=[(en.index(w), u) for w, u in pos], **kw)


def test_rare_candidates_selection_and_order(dic):
    got = rare_candidates(rare_para(), dic)
    assert [(w, k) for w, k, _ in got] == [('addressed', 'address'), ('house', 'house'),
                                           ('universal', 'universal')]       # 动词 → 名词 → 形容词；quickly 只有一个义项
    assert got[0][2] == 'vt. 发表(演说或讲话)，对付，写地址'   # 词性对得上的那一行，只给一行
    assert [w for w, _, _ in rare_candidates(rare_para(), dic, limit=2)] == ['addressed', 'house']
    assert rare_candidates(para('c1-p1', RARE_EN), dic) == []                # 没有词性信息 → 不列


def test_rare_candidates_skip_stoplist_by_lemma(dic):
    en = 'They have gone and addressed her.'
    p = para('c1-p1', en, lem=[(en.index('have'), 'have'), (en.index('gone'), 'go'), (en.index('addressed'), 'address')],
             tokpos=[(en.index('have'), 'VERB'), (en.index('gone'), 'VERB'), (en.index('addressed'), 'VERB')])
    assert [w for w, _, _ in rare_candidates(p, dic)] == ['addressed']
    assert {'have', 'go', 'be', 'say'} <= RARE_STOP


def test_common_def_one_line_truncated(dic):
    assert dic.common_def('address', 'NOUN', max_len=20, one_line=True) == 'n. 住址，演说，举止，灵巧'
    d = dic.common_def('universal', 'ADJ', max_len=10, one_line=True)
    assert len(d) == 10 and d.endswith('…')


def test_rare_candidates_exclusions(dic):
    en = RARE_EN
    p = rare_para(names=[NameRef(text='house', start=en.index('house'), ref='house')],
                  phrases=[PhraseCand(start=en.index('said'), end=en.index('said') + 7, lemma='say so', src='ecdict')])
    assert [w for w, _, _ in rare_candidates(p, dic)] == ['addressed', 'universal']   # 专名、候选短语里的词不算
    en2 = 'The house and the house, a can.'
    p2 = para('c1-p1', en2, tokpos=[(en2.index('house'), 'NOUN'), (en2.rindex('house'), 'NOUN'),
                                    (en2.index('can'), 'NOUN')])
    assert [w for w, _, _ in rare_candidates(p2, dic)] == ['house', 'can']        # 按词头去重


def test_build_prompt_lists_rare_candidates(dic):
    s = build_prompt([rare_para()], [], {}, dic)
    assert ('熟词僻义候选：addressed（常用：vt. 发表(演说或讲话)，对付，写地址），'
            'house（常用：n. 房子，住宅，家庭，议院），'
            'universal（常用：a. 宇宙的，全世界的，普遍的，一般的）') in s
    assert s == build_prompt([rare_para()], [], {}, dic)                         # 确定性：缓存键稳定
    assert '熟词僻义候选' not in build_prompt([para('c1-p1', RARE_EN)], [], {}, dic)


def test_system_prompt_explains_rare_candidates():
    assert '熟词僻义候选' in SYSTEM and 'rare=true' in SYSTEM and '四部分' in SYSTEM
    assert '是常用义的，什么都不用输出' in SYSTEM
    assert 'pos 同第 1 条' in SYSTEM


def test_rare_note_from_candidate_kept(dic):
    p = rare_para()
    n = make_note(p, NoteOut(text='addressed', lemma='address', kind='word', gloss='对…说话', rare=True, level=4),
                  [], dic)
    assert n.rare and n.level == 4 and n.lemma == 'address'


def _verb_para(en, word, lemma):
    return para('c1-p1', en, lem=[(en.index(word), lemma)], tokpos=[(en.index(word), 'VERB')])


def test_rare_common_def_verb_gives_vt_and_vi_lines(dic):
    got = rare_candidates(_verb_para('The town grew fast.', 'grew', 'grow'), dic)
    assert got == [('grew', 'grow', 'vt. 种植，使生长，发展；vi. 生长，成长，增长')]   # 及物、不及物各一行
    d = rare_candidates(_verb_para('She considered it.', 'considered', 'consider'), dic)[0][2]
    assert d.startswith('vt. 考虑，认为，照顾，体谅；vi. 考虑') and len(d) == 28 and d.endswith('…')   # 两行合计 ≤28
    assert rare_candidates(_verb_para('They sailed away.', 'sailed', 'sail'), dic)[0][2] == 'v. 航行，启航，驾驶'  # v. 一行就够
    en = 'A grow light.'
    p = para('c1-p1', en, tokpos=[(en.index('grow'), 'NOUN')])
    assert rare_candidates(p, dic)[0][2] == 'n. 生长期'                                   # 其他词性仍只给一行


def test_system_prompt_says_dictionary_lines_incomplete():
    assert '括号里只是词典的一两行，不全；请按一般英语常识判断，常见用法即使括号里没列出，也不算熟词僻义。' in SYSTEM


def test_candidate_words_skip_abbreviations(dic):
    en = 'U.S. troops landed at 7 p.m. quickly.'
    assert [w for w, _, _ in candidate_words(para('c1-p1', en), dic)] == []
    assert '候选难词' not in build_prompt([para('c1-p1', en)], [], {}, dic)


def test_make_note_drops_word_notes_with_dots(dic):
    p = para('c1-p1', 'U.S. troops landed at 7 p.m. that day.')
    for text, rare in (('U.S.', False), ('U.S.', True), ('p.m.', True)):
        assert make_note(p, NoteOut(text=text, lemma=text, kind='word', gloss='美国', rare=rare, level=3), [], dic) is None
    n = make_note(p, NoteOut(text='at 7 p.m.', lemma='at 7 p.m.', kind='phrase', gloss='晚上七点', level=2), [], dic)
    assert n is not None and n.kind == 'phrase'


def test_translate_book_stop_and_progress(dic):
    import threading
    book = Book(title='T', chapters=[Chapter(id=f'c{n}', title='x', paras=[para(f'c{n}-p1', EN1)]) for n in (1, 2)])
    stop = threading.Event()
    seen = []

    def resp(t, c, s, u):
        stop.set()                                     # 第一批翻译过程中按了暂停
        return batch_out(IDS.findall(c))
    translate_book(book, FakeLLM(resp), dic, workers=1, stop=stop, progress=lambda ch, i, n: seen.append((ch.id, i, n)))
    assert [p.status for ch in book.chapters for p in ch.paras] == ['ok', 'new']   # 当前这一批翻完才停
    assert seen == [('c1', 1, 1)]


def test_translator_stop_skips_split_retries(dic):
    import threading
    stop = threading.Event()
    ch = Chapter(id='c1', title='I', paras=[para('c1-p1', EN1), para('c1-p2', EN1)])

    def resp(t, c, s, u):
        stop.set()
        return None                                    # 整批不合格 → 本来要拆开逐段重问
    Translator(FakeLLM(resp), dic, {}, Report(), stop=stop).translate_chapter(ch)
    assert [p.status for p in ch.paras] == ['new', 'new']


def test_make_note_keeps_word_that_is_also_an_inflection(dic):
    """rose 本身也是一个词（有自己的复数 roses）：作名词时不换成 rise；rang 这类纯变形词性标错也照样还原。"""
    assert dic.lemma('rose', 'NOUN') == 'rose'
    assert dic.lemma('rose', 'VERB') == 'rise'
    assert dic.lemma('rang', 'NOUN') == 'ring'
    assert dic.lemma('rose') == 'rose'          # 没有语境词性：独立的词不换
