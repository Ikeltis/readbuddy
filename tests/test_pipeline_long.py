"""pipeline 的长难句：翻译时顺带做、补做（只做已翻译且没做过的章节）、合并、暂停、出错、预览、Jev 用量。"""
import json
import threading

import httpx
import pytest
from helpers import LONG_BODY, WEB_ZH, FakeLLM, make_epub, web_responder

from readbuddy.epub import EpubError
from readbuddy.glossary import NamesOut, TitlesOut
from readbuddy.jev import JevJudge, JevSettings
from readbuddy.llm import LLMError, LLMSettings
from readbuddy.longsent import LongOut
from readbuddy.model import Book
from readbuddy.pipeline import prepare, preview, run, run_long
from readbuddy.translate import BatchOut

TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]


@pytest.fixture
def setup(tmp_path, dic):
    data = tmp_path / 'data'
    data.mkdir()
    epub = make_epub(tmp_path / 'b.epub', {'text.xhtml': LONG_BODY}, TOC)
    return tmp_path, data, epub, dic


def _run(setup, ids, llm, **kw):
    tmp_path, data, epub, dic = setup
    return run(prepare(epub, data, dic), tmp_path / 'bk' / 'site', tmp_path / 'bk' / 'book.json', ids, llm, dic,
               slug='b', workers=1, merge=True, web=True, **kw)


def _long(setup, ids, llm, **kw):
    tmp_path, data, epub, dic = setup
    return run_long(prepare(epub, data, dic), tmp_path / 'bk' / 'site', tmp_path / 'bk' / 'book.json', ids, llm, dic,
                    slug='b', workers=1, web=True, **kw)


def _book(setup) -> Book:
    return Book.load(setup[0] / 'bk' / 'book.json')


def counts(book: Book) -> dict[str, int]:
    return {ch.id: sum(len(p.analyses) for p in ch.paras) for ch in book.chapters if ch.long_done}


def test_translate_with_long(setup):
    events = []
    llm = FakeLLM(web_responder)
    r = _run(setup, ['c1', 'c2', 'c3'], llm, long=True, progress=events.append)
    assert r.done == ['c1', 'c2', 'c3']
    b = _book(setup)
    assert counts(b) == {'c1': 1, 'c2': 0, 'c3': 1}                     # 没有长难句的章也记为做过
    a = b.chapters[2].paras[0].analyses[0]
    assert a.sent == 1 and a.level == 4 and a.chunks[0].role == 'main'
    assert sum(1 for c in llm.calls if c[2] == 'LongOut') == 2
    longs = [e for e in events if e['stage'] == 'long']
    assert [(e['done'], e['total']) for e in longs] == [(0, 3), (1, 3), (2, 3), (3, 3)] and 'cost' in longs[-1]['usage']
    assert events[-1]['stage'] == 'render'
    c1 = (setup[0] / 'bk' / 'site' / 'c1.html').read_text('utf-8')
    assert c1.count('class="ls"') == 1 and '本章长难句' in c1
    assert '本章长难句' not in (setup[0] / 'bk' / 'site' / 'c2.html').read_text('utf-8')


def test_translate_without_long(setup):
    llm = FakeLLM(web_responder)
    _run(setup, ['c1'], llm)
    assert all(c[2] != 'LongOut' for c in llm.calls)
    assert counts(_book(setup)) == {} and not _book(setup).chapters[0].long_done


def test_supplement_only_translated_chapters_without_long(setup):
    _run(setup, ['c1', 'c2'], FakeLLM(web_responder))
    before = _book(setup)
    llm = FakeLLM(web_responder)
    r = _long(setup, None, llm)
    assert r.done == ['c1', 'c2'] and not r.stopped
    assert {c[2] for c in llm.calls} == {'LongOut'}                     # 不重翻、不重建术语表和标题
    b = _book(setup)
    assert [c.id for c in b.chapters] == ['c1', 'c2'] and counts(b) == {'c1': 1, 'c2': 0}
    assert b.glossary == before.glossary and [c.title_zh for c in b.chapters] == [c.title_zh for c in before.chapters]
    assert b.chapters[0].paras[1].zh == WEB_ZH and b.chapters[0].paras[0].notes         # 译文、词条照搬
    again = FakeLLM(web_responder)
    r2 = _long(setup, None, again)                                       # 都做过了：什么都不做、不写
    assert r2.done == [] and r2.book is None and again.calls == []


def test_supplement_chapter_filter_and_later_translation_keeps_analyses(setup):
    _run(setup, ['c1', 'c3'], FakeLLM(web_responder))
    r = _long(setup, ['c3', 'c2'], FakeLLM(web_responder))              # c2 还没翻译：不做
    assert r.done == ['c3'] and counts(_book(setup)) == {'c3': 1}
    _run(setup, ['c2'], FakeLLM(web_responder))                         # 之后补翻别的章：已有的解析照样保留
    b = _book(setup)
    assert counts(b) == {'c3': 1} and [c.id for c in b.chapters] == ['c1', 'c2', 'c3']
    assert 'class="ls"' in (setup[0] / 'bk' / 'site' / 'c3.html').read_text('utf-8')


def test_old_book_json_without_analyses_can_be_supplemented(setup):
    _run(setup, ['c1'], FakeLLM(web_responder))
    bj = setup[0] / 'bk' / 'book.json'
    raw = json.loads(bj.read_text('utf-8'))
    for ch in raw['chapters']:
        ch.pop('long_done', None)
        for p in ch['paras']:
            p.pop('analyses', None)
    bj.write_text(json.dumps(raw), encoding='utf-8')
    assert _long(setup, None, FakeLLM(web_responder)).done == ['c1'] and counts(_book(setup)) == {'c1': 1}


def test_supplement_relevels_words(setup):
    _run(setup, ['c1'], FakeLLM(web_responder))
    bj = setup[0] / 'bk' / 'book.json'

    def word(b: Book):
        return next(n for p in b.chapters[0].paras for n in p.notes if n.kind == 'word')
    b = Book.load(bj)
    right = word(b).level
    word(b).level = 7                                                   # 按旧规则定的等级
    b.save(bj)
    assert _long(setup, None, FakeLLM(web_responder)).done == ['c1']
    assert word(_book(setup)).level == right == 4                       # 补做长难句时全书单词按现在的规则重算


def test_supplement_needs_book_json(setup):
    with pytest.raises(EpubError, match='还没有翻译过的章节'):
        _long(setup, None, FakeLLM(web_responder))


def test_supplement_stop_keeps_finished_chapters(setup):
    _run(setup, ['c1', 'c2', 'c3'], FakeLLM(web_responder))
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is LongOut:
            stop.set()                                                  # 第一章这一批做完就停
        return web_responder(tier, content, schema, use_cache)
    r = _long(setup, None, FakeLLM(resp), stop=stop)
    assert r.stopped and r.done == ['c1'] and counts(_book(setup)) == {'c1': 1}


def test_long_error_keeps_translation_then_raises(setup):
    def resp(tier, content, schema, use_cache):
        if schema is LongOut:
            return LLMError('429 额度用完')
        return web_responder(tier, content, schema, use_cache)
    with pytest.raises(LLMError, match='429'):
        _run(setup, ['c1'], FakeLLM(resp), long=True)
    b = _book(setup)
    assert [c.id for c in b.chapters] == ['c1'] and b.chapters[0].paras[0].zh == WEB_ZH and not b.chapters[0].long_done


def test_stop_during_translation_skips_long(setup):
    stop = threading.Event()

    def resp(tier, content, schema, use_cache):
        if schema is BatchOut:
            stop.set()
        return web_responder(tier, content, schema, use_cache)
    llm = FakeLLM(resp)
    _run(setup, ['c1', 'c2'], llm, long=True, stop=stop)
    assert all(c[2] != 'LongOut' for c in llm.calls) and counts(_book(setup)) == {}


def test_preview_counts_long_candidates(setup):
    tmp_path, data, epub, dic = setup
    s = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5')
    pv = preview(prepare(epub, data, dic), s)
    assert [c['long'] for c in pv['chapters']] == [1, 0, 1] and pv['jev'] is False
    assert pv['chapters'][0]['long_cost'] > 0 and pv['chapters'][1]['long_cost'] == 0
    pj = preview(prepare(epub, data, dic), s, jev=True)
    assert pj['jev'] and pj['chapters'][0]['long_cost'] < pv['chapters'][0]['long_cost']


def test_jev_usage_counted_in_progress(setup):
    def handler(req):
        return httpx.Response(200, json={'answers': {'worth': {'noul': 0.2}, 'level': {'score': 1.0}},
                                         'usage': {'input_tokens': 450}})
    judge = JevJudge(JevSettings('https://jev.example.com/v1/systemone', 'k', 'jev-latest'), None,
                     transport=httpx.MockTransport(handler))
    events = []
    llm = FakeLLM(web_responder)
    _run(setup, ['c1', 'c3'], llm, long=True, judge=judge, progress=events.append)
    assert all(c[2] != 'LongOut' for c in llm.calls)                     # Jev 判为不值得：不问主模型
    assert counts(_book(setup)) == {'c1': 0, 'c3': 0}
    u = [e for e in events if e['stage'] == 'long'][-1]['usage']
    assert u['input_tokens'] == 900 and u['calls'] == 2          # Jev 的用量算进进度里的用量


def test_names_and_titles_not_rebuilt_by_supplement(setup):
    _run(setup, ['c1'], FakeLLM(web_responder))
    llm = FakeLLM(web_responder)
    _long(setup, None, llm)
    assert not any(c[2] in (NamesOut.__name__, TitlesOut.__name__) for c in llm.calls)


def _shift_ids(raw: dict, cid: str) -> None:
    """把 book.json 里一章的段落编号整体后移一位（模拟提取规则变了、段落编号对不上）。"""
    ch = next(c for c in raw['chapters'] if c['id'] == cid)
    for p in ch['paras']:
        n = int(p['id'].rsplit('-p', 1)[1])
        p['id'] = f'{cid}-p{n + 1}'


def test_supplement_keeps_untouched_chapters_as_stored(setup):
    _run(setup, ['c1', 'c2', 'c3'], FakeLLM(web_responder))
    bj = setup[0] / 'bk' / 'book.json'
    raw = json.loads(bj.read_text('utf-8'))
    _shift_ids(raw, 'c2')
    next(c for c in raw['chapters'] if c['id'] == 'c2')['long_done'] = True          # 做过长难句：这次不处理
    bj.write_text(json.dumps(raw), encoding='utf-8')
    r = _long(setup, None, FakeLLM(web_responder))
    assert r.done == ['c1', 'c3'] and r.skipped == []
    c2 = _book(setup).chapters[1]
    assert [(p.id, p.zh) for p in c2.paras] == [('c2-p2', WEB_ZH)]                   # 原样保留，译文没丢
    assert c2.long_done and c2.paras[0].status == 'ok'


def test_supplement_skips_chapter_whose_text_no_longer_matches(setup):
    _run(setup, ['c1', 'c2', 'c3'], FakeLLM(web_responder))
    bj = setup[0] / 'bk' / 'book.json'
    raw = json.loads(bj.read_text('utf-8'))
    _shift_ids(raw, 'c3')
    bj.write_text(json.dumps(raw), encoding='utf-8')
    events, logs = [], []
    r = _long(setup, None, FakeLLM(web_responder), progress=events.append, log=logs.append)
    msg = '第 3 章原文和已译版本对不上，跳过；请重新翻译这一章'
    assert r.done == ['c1', 'c2'] and r.skipped == ['c3'] and r.notices == [msg]
    assert msg in logs and any(e.get('notice') == msg for e in events if e['stage'] == 'long')
    c3 = _book(setup).chapters[2]
    assert [(p.id, p.zh) for p in c3.paras] == [('c3-p2', WEB_ZH)] and not c3.long_done      # 不写这一章
    assert c3.paras[0].analyses == []

