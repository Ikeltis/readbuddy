"""pipeline：prepare / preview / run（分次翻译合并、术语表复用、暂停只写完成的章节）。"""
import re
import threading

import pytest
from helpers import IDS, FakeLLM, make_epub

from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
from readbuddy.llm import LLMSettings
from readbuddy.model import Book
from readbuddy.pipeline import SHELF_HREF, prepare, preview, run
from readbuddy.translate import BatchOut, NoteOut, ParaOut

ZH = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'
BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged, that Mr. Bennet went to London '
        'with a good fortune.</p><p><img src="img/a.png"/></p><p>She was putting down roots.</p>'
        '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>'
        '<h2 id="ch3">CHAPTER III.</h2><p>Mr. Bennet went home at last.</p>')
TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]


def responder(tier, content, schema, use_cache):
    if schema is NamesOut:
        return NamesOut(items=[NameOut(term=t, is_name=True, zh=f'名{len(t)}', note='')
                               for t in re.findall(r'^(.+?) ｜ \d+ ｜', content, re.M)])
    if schema is TitlesOut:
        return TitlesOut(items=[TitleOut(id=i, zh=f'第{i[1:]}章') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
    return BatchOut(paras=[ParaOut(id=i, zh=ZH, notes=[NoteOut(text='universally', lemma='universally', kind='word',
                                                               gloss='普遍地')])
                           for i in IDS.findall(content)])


@pytest.fixture
def setup(tmp_path, dic):
    data = tmp_path / 'data'
    data.mkdir()
    epub = make_epub(tmp_path / 'b.epub', {'text.xhtml': BODY}, TOC, images={'img/a.png': b'PNG'})
    return tmp_path, data, epub, dic


def _run(setup, ids, llm, **kw):
    tmp_path, data, epub, dic = setup
    prep = prepare(epub, data, dic)
    kw.setdefault('merge', True)
    kw.setdefault('web', True)
    return run(prep, tmp_path / 'bk' / 'site', tmp_path / 'bk' / 'book.json', ids, llm, dic, slug='b', workers=1, **kw)


def test_prepare_and_preview(setup):
    tmp_path, data, epub, dic = setup
    seen = []
    prep = prepare(epub, data, dic, on_parsed=lambda book, has_list: seen.append((len(book.chapters), has_list)))
    assert seen == [(3, False)] and not prep.has_phrase_list
    assert prep.book.chapters[0].paras[0].sents and 'London' in prep.cands
    pv = preview(prep, LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'))
    assert [(c['n'], c['id'], c['title'], c['paras']) for c in pv['chapters']] == [
        (1, 'c1', 'Chapter I', 2), (2, 'c2', 'Chapter II', 1), (3, 'c3', 'Chapter III', 1)]
    assert all(c['cost'] > 0 for c in pv['chapters']) and pv['light_cost'] > 0
    assert pv['estimate']['chapters'] == 3 and pv['spread'] == 0.3 and pv['names'] == len(prep.cands)
    assert pv['skipped'] == [] and pv['refs'] == 0 and pv['notes'] == 0


def test_two_runs_merge_and_reuse_glossary(setup):
    tmp_path, data, epub, dic = setup
    llm1 = FakeLLM(responder)
    r1 = _run(setup, ['c2'], llm1)
    assert r1.done == ['c2'] and not r1.stopped
    b1 = Book.load(tmp_path / 'bk' / 'book.json')
    assert [c.id for c in b1.chapters] == ['c2'] and b1.slug == 'b' and 'London' in b1.glossary
    site = tmp_path / 'bk' / 'site'
    assert (site / 'c2.html').exists() and not (site / 'c1.html').exists()
    assert not (site / 'images' / 'a.png').exists()                     # 图片只写已翻章节用到的

    def resp2(tier, content, schema, use_cache):
        if schema is NamesOut:
            raise AssertionError('补翻不该重建术语表')
        if schema is TitlesOut:                                         # 标题重翻也不能改掉已翻章节的译名
            return TitlesOut(items=[TitleOut(id=i, zh='新译名') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
        return responder(tier, content, schema, use_cache)
    llm2 = FakeLLM(resp2)
    r2 = _run(setup, ['c1'], llm2)
    assert r2.done == ['c1']
    b2 = Book.load(tmp_path / 'bk' / 'book.json')
    assert [c.id for c in b2.chapters] == ['c1', 'c2']                  # 按书中顺序合并
    assert b2.glossary == b1.glossary
    assert [c.title_zh for c in b2.chapters] == ['新译名', '第2章']       # 已翻章节保留原来的标题译名
    assert b2.chapters[1].paras[0].zh == ZH and b2.chapters[1].paras[0].names   # 旧章节的译文和专名都在
    assert {'universally', 'the'} <= set(b2.dictionary)                 # 小词典按全书已翻章节重新生成
    assert (site / 'c1.html').exists() and (site / 'c2.html').exists() and (site / 'images' / 'a.png').read_bytes() == b'PNG'
    idx = (site / 'index.html').read_text('utf-8')
    assert 'href="c1.html"' in idx and 'href="c2.html"' in idx and 'href="c3.html"' not in idx
    assert f'class="shelf" href="{SHELF_HREF}" hidden' in (site / 'c1.html').read_text('utf-8')


def test_regenerating_site_relevels_stored_words(setup):
    _run(setup, ['c1'], FakeLLM(responder))
    bj = setup[0] / 'bk' / 'book.json'
    book = Book.load(bj)
    note = book.chapters[0].paras[0].notes[0]
    assert (note.lemma, note.level) == ('universally', 4)
    note.level = 7                                                   # 按旧规则定的等级
    book.save(bj)
    llm = FakeLLM(responder)
    _run(setup, ['c2'], llm)                                         # 补翻别的章：全书单词按现在的规则重算
    assert Book.load(bj).chapters[0].paras[0].notes[0].level == 4
    assert all(c[2] != 'BatchOut' or '[c1-' not in c[1] for c in llm.calls)     # c1 没有重翻
    assert '"lv": 4' in (setup[0] / 'bk' / 'site' / 'c1.html').read_text('utf-8')


def test_stop_writes_only_finished_chapters(setup):
    tmp_path, data, epub, dic = setup
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is BatchOut:
            stop.set()                                                  # 第一批翻译中途按了「暂停」
        return responder(tier, content, schema, use_cache)
    events = []
    r = _run(setup, ['c1', 'c2', 'c3'], FakeLLM(resp), stop=stop, progress=events.append)
    assert r.stopped and r.done == ['c1']                               # 当前这一批翻完才停（workers=1：c1 只有一批）
    assert [c.id for c in Book.load(tmp_path / 'bk' / 'book.json').chapters] == ['c1']
    tr = [e for e in events if e['stage'] == 'translate']
    assert [(e['chapter'], e['batch'], e['batches'], e['done'], e['total']) for e in tr] == [('c1', 1, 1, 1, 3)]
    assert events[0]['stage'] == 'glossary' and events[-1]['stage'] == 'render' and 'cost' in tr[0]['usage']


def test_stop_before_anything_finished_writes_nothing(setup):
    tmp_path, *_ = setup
    stop = threading.Event()
    stop.set()
    r = _run(setup, ['c1'], FakeLLM(responder), stop=stop)
    assert r.stopped and r.done == [] and r.book is None
    assert not (tmp_path / 'bk' / 'book.json').exists() and not (tmp_path / 'bk' / 'site').exists()


def test_stopped_retranslation_keeps_old_version(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder))
    stop = threading.Event()
    stop.set()
    r = _run(setup, ['c1'], FakeLLM(responder), stop=stop)
    assert r.done == []
    b = Book.load(tmp_path / 'bk' / 'book.json')
    assert [c.id for c in b.chapters] == ['c1'] and b.chapters[0].paras[0].zh == ZH


def test_web_site_is_rebuilt_from_scratch(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder))
    stale = tmp_path / 'bk' / 'site' / 'stale.html'
    stale.write_text('x')
    _run(setup, ['c2'], FakeLLM(responder))
    assert not stale.exists() and (tmp_path / 'bk' / 'site' / 'c1.html').exists()
    assert not (tmp_path / 'bk' / 'site.new').exists() and not (tmp_path / 'bk' / 'site.old').exists()


def test_no_merge_writes_only_this_run(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder), merge=False, web=False)
    _run(setup, ['c2'], FakeLLM(responder), merge=False, web=False)
    assert [c.id for c in Book.load(tmp_path / 'bk' / 'book.json').chapters] == ['c2']
    assert 'class="shelf"' not in (tmp_path / 'bk' / 'site' / 'c2.html').read_text('utf-8')


def test_unknown_chapters_rejected(setup):
    from readbuddy.epub import EpubError
    with pytest.raises(EpubError, match='没有找到要翻译的正文章节'):
        _run(setup, ['c9'], FakeLLM(responder))


def test_corrupt_book_json_is_reported(setup):
    tmp_path, *_ = setup
    (tmp_path / 'bk').mkdir()
    (tmp_path / 'bk' / 'book.json').write_text('{not json')
    with pytest.raises(RuntimeError, match='book.json 无法读取'):
        _run(setup, ['c1'], FakeLLM(responder))


def test_ping():
    from readbuddy.pipeline import _Pong, ping
    ok, msg = ping(LLMSettings(model_light='m1'), lambda s, cache: FakeLLM(lambda *a: _Pong(ok=True)))
    assert ok and msg.startswith('连接正常：m1 @ ')
    ok, msg = ping(LLMSettings(), lambda s, cache: FakeLLM(lambda *a: None))
    assert not ok and '没有给出有效回答' in msg


def test_stop_during_glossary_skips_translation(setup):
    tmp_path, *_ = setup
    stop = threading.Event()
    calls = []

    def resp(tier, content, schema, use_cache):
        calls.append(schema)
        if schema is TitlesOut:
            stop.set()                                                  # 术语表/标题阶段按了「暂停」
        return responder(tier, content, schema, use_cache)
    r = _run(setup, ['c1'], FakeLLM(resp), stop=stop)
    assert BatchOut not in calls and r.stopped and r.done == [] and r.book is None
    assert not (tmp_path / 'bk' / 'book.json').exists()


def test_stop_set_during_last_batch_is_not_stopped(setup):
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is BatchOut:
            stop.set()
        return responder(tier, content, schema, use_cache)
    r = _run(setup, ['c1'], FakeLLM(resp), stop=stop)
    assert r.done == ['c1'] and not r.stopped


def test_progress_done_is_delivered_in_order(setup):
    events = []
    _run(setup, ['c1', 'c2', 'c3'], FakeLLM(responder), progress=events.append)
    tr = [e['done'] for e in events if e['stage'] == 'translate']
    assert tr == sorted(tr) == [1, 2, 3]


def test_changed_en_in_stored_chapter_stays_new(setup):
    tmp_path, *_ = setup
    _run(setup, ['c1'], FakeLLM(responder))
    bj = tmp_path / 'bk' / 'book.json'
    b = Book.load(bj)
    p = next(p for p in b.chapters[0].paras if p.kind == 'text')
    p.en += ' (edited)'
    b.save(bj)
    _run(setup, ['c2'], FakeLLM(responder))                             # c1 不重翻
    b2 = Book.load(bj)
    c1 = next(c for c in b2.chapters if c.id == 'c1')
    texts = [q for q in c1.paras if q.kind == 'text']
    assert texts[0].status == 'new' and texts[1].status != 'new'


def test_llm_error_saves_finished_chapters_then_raises(setup):
    from readbuddy.llm import LLMError
    tmp_path, *_ = setup
    seen = []

    def resp(tier, content, schema, use_cache):
        if schema is BatchOut:
            seen.append(1)
            if len(seen) == 2:
                return LLMError('502 网关错误')
        return responder(tier, content, schema, use_cache)
    with pytest.raises(LLMError, match='502'):
        _run(setup, ['c1', 'c2', 'c3'], FakeLLM(resp))
    assert [c.id for c in Book.load(tmp_path / 'bk' / 'book.json').chapters] == ['c1']
    assert (tmp_path / 'bk' / 'site' / 'c1.html').exists()
