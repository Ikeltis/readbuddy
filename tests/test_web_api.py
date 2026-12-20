"""网页接口：上传 → 分析 → 详情 → 翻译 → 进度 → 暂停 / 继续 → 阅读 → zip → 删除；校验和防护。"""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder

import readbuddy.web.app as webapp
from readbuddy.llm import LLMSettings
from readbuddy.translate import BatchOut
from readbuddy.web.app import create_app

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}


@pytest.fixture
def web(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    state = {'responder': web_responder}
    def factory(settings, cache_dir):
        llm = FakeLLM(state['responder'])
        llm.usage.calls, llm.usage.cost = 2, 0.125                       # 假装花了钱：看累计用量
        return llm
    app = create_app(data, start_worker=False, llm_factory=factory, settings_factory=lambda: SETTINGS)
    client = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    client.state, client.jobs, client.data = state, app.state.jobs, data
    epub = make_epub(tmp_path / 'War Diary.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title='A &lt;War&gt; Diary',
                     images={'img/c.jpg': b'JPG'}, cover='img/c.jpg')
    client.epub = epub.read_bytes()
    return client


def _upload(web, name='War Diary.epub', blob=None):
    return web.post('/api/books', files={'file': (name, blob if blob is not None else web.epub, 'application/epub+zip')})


def _ready(web):
    r = _upload(web)
    assert r.status_code == 201
    bid = r.json()['id']
    assert web.get(f'/api/books/{bid}/status').json()['status'] == 'preparing'
    web.jobs.run_pending()
    return bid


def test_full_flow(web):
    bid = _ready(web)
    assert bid == 'a-war-diary'
    shelf = web.get('/api/books').json()
    assert shelf == [{'id': bid, 'title': 'A <War> Diary', 'author': 'Jane Doe', 'status': 'ready',
                      'cover': f'/api/books/{bid}/cover', 'done': 0, 'total': 3, 'cost': 0.0}]
    assert web.get(f'/api/books/{bid}/cover').content == b'JPG'
    d = web.get(f'/api/books/{bid}').json()
    assert [(c['id'], c['state']) for c in d['chapters']] == [('c1', 'new'), ('c2', 'new'), ('c3', 'new')]
    assert d['preview']['light_cost'] > 0 and not d['status']['readable']
    assert web.get(f'/api/books/{bid}/download').status_code == 404

    r = web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2']})
    assert r.status_code == 202 and r.json()['status'] == 'queued'
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c3']}).status_code == 409   # 已在排队
    assert web.delete(f'/api/books/{bid}').status_code == 409                                     # 排队中不能删
    web.jobs.run_pending()
    st = web.get(f'/api/books/{bid}/status').json()
    assert st['status'] == 'done' and st['done'] == 2 and st['readable'] and st['usage']['cost'] == 0.125
    assert web.get('/api/books').json()[0]['cost'] == 0.125
    d = web.get(f'/api/books/{bid}').json()
    assert [(c['id'], c['state']) for c in d['chapters']] == [('c1', 'done'), ('c2', 'done'), ('c3', 'new')]

    page = web.get(f'/book/{bid}/read/c1.html')
    assert page.status_code == 200 and '← 返回书架' in page.text and page.headers['x-content-type-options'] == 'nosniff'
    assert web.get(f'/book/{bid}/read/').text.startswith('<!DOCTYPE html>')
    assert web.get(f'/book/{bid}/read', follow_redirects=False).headers['location'] == f'/book/{bid}/read/'
    assert web.get(f'/book/{bid}/read/assets/reader.js').status_code == 200
    z = zipfile.ZipFile(io.BytesIO(web.get(f'/api/books/{bid}/download').content))
    assert {f'{bid}/index.html', f'{bid}/c1.html', f'{bid}/c2.html', f'{bid}/assets/dict.js'} <= set(z.namelist())

    assert web.delete(f'/api/books/{bid}').status_code == 204
    assert web.get(f'/api/books/{bid}').status_code == 404 and web.get('/api/books').json() == []


def test_pause_and_resume(web):
    bid = _ready(web)

    def pausing(tier, content, schema, use_cache):
        if schema is BatchOut:
            assert web.post(f'/api/books/{bid}/pause').json()['stopping'] is True
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = pausing
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2', 'c3']})
    web.jobs.run_pending()
    st = web.get(f'/api/books/{bid}/status').json()
    assert st['status'] == 'paused' and st['done'] == 1
    assert web.post(f'/api/books/{bid}/pause').status_code == 409                # 已经停了
    web.state['responder'] = web_responder
    assert web.post(f'/api/books/{bid}/resume').status_code == 202
    web.jobs.run_pending()
    assert web.get(f'/api/books/{bid}/status').json()['done'] == 3
    assert web.post(f'/api/books/{bid}/resume').status_code == 409


def test_progress_visible_while_running(web):
    bid = _ready(web)
    seen = []

    def spy(tier, content, schema, use_cache):
        if schema is BatchOut:
            seen.append(web.get(f'/api/books/{bid}/status').json())
        return web_responder(tier, content, schema, use_cache)
    web.state['responder'] = spy
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2']})
    web.jobs.run_pending()
    assert [s['status'] for s in seen] == ['running', 'running']
    assert seen[1]['progress']['stage'] == 'translate' and seen[1]['progress']['done'] == 1
    assert seen[1]['progress']['total'] == 2 and seen[1]['progress']['chapter'] == 'c1'


@pytest.mark.parametrize('bid', ['UPPER', 'a_b', 'x' * 70, '..'])
def test_bad_ids_are_404(web, bid):
    for url in (f'/api/books/{bid}', f'/api/books/{bid}/status', f'/api/books/{bid}/download'):
        assert web.get(url).status_code == 404
    assert web.delete(f'/api/books/{bid}').status_code in (404, 405)


def test_read_path_traversal(web):
    bid = _ready(web)
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']})
    web.jobs.run_pending()
    (web.data / 'secret.txt').write_text('secret')
    for p in ('..%2Fbook.json', '%2E%2E/%2E%2E/meta.json', '..%2F..%2F..%2Fsecret.txt', 'nope.html'):
        assert web.get(f'/book/{bid}/read/{p}').status_code == 404


def test_upload_rejections(web, monkeypatch):
    assert _upload(web, 'x.txt').status_code == 400
    r = _upload(web, 'x.epub', b'hello')
    assert r.status_code == 400 and r.json()['detail'].startswith('无法读取这本书：')
    monkeypatch.setattr(webapp, 'MAX_UPLOAD', 100)
    assert _upload(web).status_code == 413
    assert list((web.data / 'books').iterdir()) == []                          # 临时文件都清掉了


def test_translate_validation(web):
    bid = _ready(web)
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': []}).status_code == 400
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c9']}).status_code == 400
    assert web.post('/api/books/nope/translate', json={'chapters': ['c1']}).status_code == 404


def test_guards(web):
    bid = _ready(web)
    assert web.post(f'/api/books/{bid}/pause', headers={'X-Requested-With': ''}).status_code == 403
    other = TestClient(web.app, base_url='http://evil.example:8781')
    assert other.get('/api/books').status_code == 403
    assert TestClient(web.app, base_url='http://localhost:9000').get('/api/books').status_code == 200


def test_settings(web, monkeypatch):
    import readbuddy.web.jobs as jobs
    monkeypatch.delenv('ANTHROPIC_BASE_URL', raising=False)          # 不受 .env 里的中转地址影响
    s = web.get('/api/settings').json()
    assert (s['model_heavy'], s['model_light'], s['host']) == ('claude-sonnet-5-5', 'claude-haiku-5-5', 'api.anthropic.com')
    assert s['dict'] == {'ecdict': True, 'legacy': False, 'phrase_list': False} and s['rebuild']['state'] == 'idle'
    from readbuddy.pipeline import _Pong
    web.state['responder'] = lambda *a: _Pong(ok=True)
    r = web.post('/api/settings/test').json()
    assert r['ok'] and r['message'].startswith('连接正常')
    monkeypatch.setattr(jobs, 'fetch', lambda d: None)
    monkeypatch.setattr(jobs, 'fetch_list', lambda d: None)
    assert web.post('/api/settings/rebuild-dict').status_code == 202
    assert web.post('/api/settings/rebuild-dict').status_code == 409
    web.jobs.run_pending()
    assert web.get('/api/settings').json()['rebuild']['state'] == 'done'


def test_startup_marks_interrupted(web, tmp_path):
    bid = _ready(web)
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']})          # 排队中，服务就重启了
    app2 = create_app(web.data, start_worker=False, llm_factory=lambda s, c: FakeLLM(web_responder),
                      settings_factory=lambda: SETTINGS)
    c2 = TestClient(app2, base_url='http://127.0.0.1:8781', headers=H)
    st = c2.get(f'/api/books/{bid}/status').json()
    assert st['status'] == 'interrupted' and '继续' in st['message']
    assert c2.post(f'/api/books/{bid}/resume').status_code == 202
    app2.state.jobs.run_pending()
    assert c2.get(f'/api/books/{bid}/status').json()['status'] == 'done'


def test_worker_thread_via_lifespan(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    app = create_app(data, llm_factory=lambda s, c: FakeLLM(web_responder), settings_factory=lambda: SETTINGS)
    with TestClient(app, base_url='http://127.0.0.1:8781', headers=H) as c:
        assert c.get('/api/health').json() == {'ok': True}
        assert app.state.jobs._thread is not None
    assert app.state.jobs._thread is None                                       # 关闭时工作线程停下


def test_serve_command(tmp_path, monkeypatch):
    import uvicorn

    import readbuddy.cli as cli
    seen = {}
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'd'))
    monkeypatch.setattr(uvicorn, 'run', lambda app, host, port, log_level: seen.update(app=app, host=host, port=port))
    assert cli.main(['serve']) == 0
    assert (seen['host'], seen['port']) == ('127.0.0.1', 8781) and seen['app'].title == '书搭子'
    assert (tmp_path / 'd' / 'books').is_dir()
