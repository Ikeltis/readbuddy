"""网页的长难句：翻译时勾选「同时解析长难句」、补做长难句（kind=long，可暂停和继续）、章节表状态、设置页的 Jev。"""
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import LONG_BODY, FakeLLM, make_epub, web_responder

from readbuddy.jev import JevSettings
from readbuddy.llm import LLMError, LLMSettings
from readbuddy.longsent import LongOut
from readbuddy.model import Book
from readbuddy.web.app import create_app

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}
TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]
JEV = JevSettings('https://jev.example.com/v1/systemone', 'SECRET-JEV-KEY', 'jev-latest')


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith(('ANTHROPIC_', 'READBUDDY_')):
            monkeypatch.delenv(k)


def client(tmp_path, dic_path, jev=JevSettings(), transport=None):
    data = tmp_path / 'data'
    data.mkdir(exist_ok=True)
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    state = {'responder': web_responder}
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(state['responder']),
                     settings_factory=lambda: SETTINGS, jev_factory=lambda: jev, jev_transport=transport)
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    c.state, c.jobs, c.data = state, app.state.jobs, data
    epub = make_epub(tmp_path / 'Long.epub', {'text.xhtml': LONG_BODY}, TOC, title='Long Book')
    r = c.post('/api/books', files={'file': ('Long.epub', epub.read_bytes(), 'application/epub+zip')})
    c.bid = r.json()['id']
    c.jobs.run_pending()
    return c


@pytest.fixture
def web(tmp_path, dic_path):
    return client(tmp_path, dic_path)


def meta(web):
    return web.get(f'/api/books/{web.bid}').json()['meta']


def test_preview_and_detail_page_show_long(web):
    d = web.get(f'/api/books/{web.bid}').json()
    assert [(c['long'], c['long_done']) for c in d['chapters']] == [(1, None), (0, None), (1, None)]
    html = web.get(f'/book/{web.bid}').text
    assert '<input type="checkbox" checked id="withLong">同时解析长难句' in html and 'id="longSum"' in html
    assert html.index('id="withLong"') < html.index('id="start"')               # 勾选项在「开始翻译」上方
    assert 'data-lc="1" data-lcost="0.' in html and 'id="longBtn"' not in html     # 还没翻译：没有补做按钮


def test_translate_with_long_by_default(web):
    assert web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c2']}).status_code == 202
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'done' and m['long_counts'] == {'c1': 1, 'c2': 0} and m['with_long'] is True
    html = web.get(f'/book/{web.bid}').text
    assert '<span class="st ok">已译</span><span class="st ls">长难句 1</span>' in html
    assert '<span class="st ls">长难句 0</span>' in html
    assert 'class="ls"' in web.get(f'/book/{web.bid}/read/c1.html').text


def test_translate_without_long_then_supplement(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()
    assert meta(web).get('long_counts', {}) == {}
    html = web.get(f'/book/{web.bid}').text
    assert re.search(r'<button type="button" class="btn" id="longBtn">补做长难句解析（2 章，约 \$[\d.]+～\$[\d.]+）</button>', html)
    assert '候选句 2 句' in html and '<span class="st ls">' not in html            # 还没做过：章节表不显示「长难句 N」
    r = web.post(f'/api/books/{web.bid}/long')
    assert r.status_code == 202 and r.json()['status'] == 'queued' and r.json()['kind'] == 'long'
    assert meta(web)['chapters'] == ['c1', 'c3']
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'done' and m['kind'] == 'long' and m['long_counts'] == {'c1': 1, 'c3': 1} and m['chapters'] == []
    assert m['progress']['stage'] == 'render'
    assert web.post(f'/api/books/{web.bid}/long').status_code == 409                # 都做过了
    html = web.get(f'/book/{web.bid}').text
    assert 'id="longBtn" disabled>补做长难句解析</button>' in html and '已翻译的章节都做过长难句解析' in html
    b = Book.load(web.data / 'books' / web.bid / 'book.json')
    assert [c.id for c in b.chapters] == ['c1', 'c3'] and all(c.long_done for c in b.chapters)


def test_long_job_validation(web):
    assert web.post(f'/api/books/{web.bid}/long').status_code == 409              # 还没有翻译过的章节
    assert web.post('/api/books/nope/long').status_code == 404
    assert TestClient(web.app, base_url='http://127.0.0.1:8781').post(f'/api/books/{web.bid}/long').status_code == 403


def test_long_job_pause_and_resume(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()

    def pausing(tier, content, schema, use_cache):
        if schema is LongOut:
            assert web.post(f'/api/books/{web.bid}/pause').json()['stopping'] is True
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = pausing
    web.post(f'/api/books/{web.bid}/long')
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'paused' and m['kind'] == 'long' and m['chapters'] == ['c3'] and m['long_counts'] == {'c1': 1}
    web.state['responder'] = web_responder
    assert web.post(f'/api/books/{web.bid}/resume').status_code == 202
    assert web.jobs._lanes['main'].queue[0].kind == 'long'
    web.jobs.run_pending()
    assert meta(web)['long_counts'] == {'c1': 1, 'c3': 1} and meta(web)['status'] == 'done'


def test_paused_translate_resumes_with_long_flag(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1'], 'long': False})
    web.post(f'/api/books/{web.bid}/pause')                                       # 还在排队：直接暂停
    assert meta(web)['status'] == 'paused'
    web.post(f'/api/books/{web.bid}/resume')
    job = web.jobs._lanes['main'].queue[0]
    assert job.kind == 'translate' and job.long is False


def test_llm_error_in_long_job_records_progress(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()
    seen = []

    def fail_second(tier, content, schema, use_cache):
        if schema is LongOut:
            seen.append(1)
            if len(seen) == 2:
                return LLMError('429 额度用完')
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = fail_second
    web.post(f'/api/books/{web.bid}/long')
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'error' and '429' in m['message'] and m['long_counts'] == {'c1': 1}
    web.state['responder'] = web_responder
    web.post(f'/api/books/{web.bid}/resume')
    web.jobs.run_pending()
    assert meta(web)['long_counts'] == {'c1': 1, 'c3': 1}


def test_settings_show_jev_without_key(tmp_path, dic_path):
    def handler(req):
        return httpx.Response(200, json={'answers': {'worth': {'noul': 0.6}, 'level': {'score': 3.0}},
                                         'usage': {'input_tokens': 420}})
    web = client(tmp_path, dic_path, jev=JEV, transport=httpx.MockTransport(handler))
    s = web.get('/api/settings').json()
    assert s['jev'] == {'enabled': True, 'model': 'jev-latest', 'host': 'jev.example.com'}
    html = web.get('/settings').text
    assert '长难句判定' in html and 'jev-latest' in html and 'jev.example.com' in html
    assert 'SECRET-JEV-KEY' not in html and '/v1/systemone' not in html
    from readbuddy.pipeline import _Pong
    web.state['responder'] = lambda *a: _Pong(ok=True)
    r = web.post('/api/settings/test').json()
    assert r['ok'] and r['message'].startswith('连接正常') and '；Jev 连接正常：jev-latest @ jev.example.com' in r['message']
    assert 'SECRET-JEV-KEY' not in json.dumps(r)
    pv = web.get(f'/api/books/{web.bid}').json()['preview']
    assert pv['jev'] is True


def test_settings_without_jev(web):
    assert web.get('/api/settings').json()['jev'] == {'enabled': False, 'model': '', 'host': ''}
    html = web.get('/settings').text
    assert '没有配置 Jev，由翻译模型判定' in html and '（正文翻译、长难句解析）' in html and '讲解' not in html
    from readbuddy.pipeline import _Pong
    web.state['responder'] = lambda *a: _Pong(ok=True)
    assert 'Jev' not in web.post('/api/settings/test').json()['message']


def test_web_js_handles_long():
    from importlib import resources
    js = resources.files('readbuddy').joinpath('web', 'assets', 'web.js').read_text('utf-8')
    assert "`${base}/long`" in js and "long: withLong ? withLong.checked : true" in js
    assert "p.stage === 'long'" in js and 'p.notice' in js and "'章' : '批'" in js and 'innerHTML' not in js
    assert '长难句：候选句 ${n} 句' in js and '长难句候选' not in js                 # 用词见 GLOSSARY.md


def test_long_job_reports_chapter_that_no_longer_matches(web):
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3'], 'long': False})
    web.jobs.run_pending()
    bj = web.data / 'books' / web.bid / 'book.json'
    raw = json.loads(bj.read_text('utf-8'))
    for p in raw['chapters'][1]['paras']:                                     # c3 的段落编号整体后移一位
        p['id'] = 'c3-p' + str(int(p['id'].rsplit('-p', 1)[1]) + 1)
    bj.write_text(json.dumps(raw), encoding='utf-8')
    web.post(f'/api/books/{web.bid}/long')
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'done' and m['long_counts'] == {'c1': 1}
    assert m['message'] == m['progress']['notice'] == '第 3 章原文和已译版本对不上，跳过；请重新翻译这一章'
    assert Book.load(bj).chapters[1].paras[0].id == 'c3-p2'                   # 原样保留


def test_pause_during_long_phase_of_translate_resumes_long(web):
    def pausing(tier, content, schema, use_cache):
        if schema is LongOut:
            assert web.post(f'/api/books/{web.bid}/pause').json()['stopping'] is True
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = pausing
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1', 'c3']})
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'paused' and set(m['done']) == {'c1', 'c3'} and m['long_counts'] == {'c1': 1}
    assert m['kind'] == 'long' and m['chapters'] == ['c3']                        # 翻译做完了，剩下的是长难句
    web.state['responder'] = web_responder
    assert web.post(f'/api/books/{web.bid}/resume').status_code == 202
    assert web.jobs._lanes['main'].queue[0].kind == 'long'
    web.jobs.run_pending()
    m = meta(web)
    assert m['status'] == 'done' and m['long_counts'] == {'c1': 1, 'c3': 1}


def test_jobs_close_jev_client(tmp_path, dic_path, monkeypatch):
    import readbuddy.web.jobs as jobs
    from readbuddy.jev import JevJudge
    made = []

    def fake_make_judge(settings, cache_dir):
        ok = {'answers': {'worth': {'noul': 0.9}, 'level': {'score': 3.0}}, 'usage': {'input_tokens': 400}}
        made.append(JevJudge(settings, None, transport=httpx.MockTransport(lambda req: httpx.Response(200, json=ok))))
        return made[-1]
    monkeypatch.setattr(jobs, 'make_judge', fake_make_judge)
    web = client(tmp_path, dic_path, jev=JEV)
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1']})
    web.jobs.run_pending()
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c3'], 'long': False})
    web.jobs.run_pending()
    web.post(f'/api/books/{web.bid}/long')
    web.jobs.run_pending()
    assert meta(web)['long_counts'] == {'c1': 1, 'c3': 1}
    assert len(made) == 2 and all(j.http.is_closed for j in made)
