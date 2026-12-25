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


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """./dev 会载入 .env：清掉 ANTHROPIC_* / READBUDDY_*，测试不受本机配置影响。"""
    import os
    for k in list(os.environ):
        if k.startswith(('ANTHROPIC_', 'READBUDDY_')):
            monkeypatch.delenv(k)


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
    assert TestClient(web.app, base_url='http://[::1]:8781').get('/api/books').status_code == 200
    assert TestClient(web.app, base_url='http://[::1]').get('/api/books').status_code == 200


def test_guards_allowed_hosts_env(web, monkeypatch):
    lan = TestClient(web.app, base_url='http://reader.lan:8781')
    assert lan.get('/api/books').status_code == 403
    monkeypatch.setenv('READBUDDY_ALLOWED_HOSTS', ' Reader.LAN , other.lan')
    assert lan.get('/api/books').status_code == 200
    assert TestClient(web.app, base_url='http://other.lan').get('/api/books').status_code == 200
    assert TestClient(web.app, base_url='http://evil.example').get('/api/books').status_code == 403


def test_guards_need_header_on_upload_and_delete(web):
    bid = _ready(web)
    bare = TestClient(web.app, base_url='http://127.0.0.1:8781')
    r = bare.post('/api/books', files={'file': ('Other.epub', web.epub, 'application/epub+zip')})
    assert r.status_code == 403
    assert bare.delete(f'/api/books/{bid}').status_code == 403
    assert [b['id'] for b in web.get('/api/books').json()] == [bid]


def test_settings(web, monkeypatch):
    import readbuddy.web.jobs as jobs
    s = web.get('/api/settings').json()
    assert (s['model_heavy'], s['model_light'], s['host']) == ('claude-sonnet-5-5', 'claude-haiku-5-5', 'api.anthropic.com')
    assert s['dict'] == {'ecdict': True, 'legacy': False, 'needs_rebuild': False, 'phrase_list': False,
                         'cefrj': False} and s['rebuild']['state'] == 'idle'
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
        assert all(ln.thread is not None for ln in app.state.jobs._lanes.values())
    assert all(ln.thread is None for ln in app.state.jobs._lanes.values())                                     # 关闭时工作线程停下


def test_serve_command(tmp_path, monkeypatch):
    import uvicorn

    import readbuddy.cli as cli
    seen = {}
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'd'))
    monkeypatch.setattr(uvicorn, 'run', lambda app, host, port, log_level: seen.update(app=app, host=host, port=port))
    assert cli.main(['serve']) == 0
    assert (seen['host'], seen['port']) == ('127.0.0.1', 8781) and seen['app'].title == '书搭子'
    assert (tmp_path / 'd' / 'books').is_dir()


# ---------- 上传大小：读请求体之前 / 读的同时就拦住 ----------

def _asgi_post(app, headers, chunks):
    """直接调 ASGI 应用：记录 receive 被调了几次，返回 (状态码, receive 次数)。"""
    import asyncio
    calls, sent = [], []
    msgs = [{'type': 'http.request', 'body': c, 'more_body': i < len(chunks) - 1} for i, c in enumerate(chunks)]

    async def receive():
        calls.append(1)
        return msgs.pop(0) if msgs else {'type': 'http.disconnect'}

    async def send(msg):
        sent.append(msg)
    scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST', 'scheme': 'http',
             'path': '/api/books', 'raw_path': b'/api/books', 'root_path': '', 'query_string': b'',
             'headers': [(b'host', b'127.0.0.1:8781'), (b'x-requested-with', b'readbuddy'), *headers],
             'client': ('127.0.0.1', 1234), 'server': ('127.0.0.1', 8781)}
    asyncio.run(app(scope, receive, send))
    return next(m['status'] for m in sent if m['type'] == 'http.response.start'), len(calls)


def test_upload_content_length_too_big_rejected_before_body(web, monkeypatch):
    ran = []
    monkeypatch.setattr(webapp, 'MAX_UPLOAD', 100)
    monkeypatch.setattr(webapp, 'extract', lambda *a: ran.append(1))
    status, received = _asgi_post(web.app, [(b'content-type', b'multipart/form-data; boundary=x'),
                                            (b'content-length', str(10 * 1024 * 1024).encode())], [b'x' * 10])
    assert status == 413 and received == 0 and not ran
    assert list((web.data / 'books').iterdir()) == []


def test_upload_streamed_body_too_big_rejected(web, monkeypatch):
    ran = []
    monkeypatch.setattr(webapp, 'MAX_UPLOAD', 100)
    monkeypatch.setattr(webapp, 'extract', lambda *a: ran.append(1))
    head = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.epub"\r\n\r\n'
    status, received = _asgi_post(web.app, [(b'content-type', b'multipart/form-data; boundary=x'),
                                            (b'transfer-encoding', b'chunked')],
                                  [head] + [b'z' * 65536] * 50 + [b'\r\n--x--\r\n'])
    assert status == 413 and received < 10 and not ran                      # 没把 3 MB 读完就停了
    assert list((web.data / 'books').iterdir()) == []

    def gen():
        yield head
        for _ in range(10):
            yield b'z' * 65536
        yield b'\r\n--x--\r\n'
    r = web.post('/api/books', content=gen(), headers={'Content-Type': 'multipart/form-data; boundary=x'})
    assert r.status_code == 413 and not ran


def test_upload_parse_crash_is_400(web, monkeypatch):
    def boom(*a):
        raise IndexError('list index out of range')
    monkeypatch.setattr(webapp, 'extract', boom)
    r = _upload(web)
    assert r.status_code == 400 and r.json()['detail'] == '无法读取这本书：文件可能已损坏'
    assert list((web.data / 'books').iterdir()) == []


def test_upload_epub_error_has_no_temp_path(web):
    r = _upload(web, 'x.epub', b'hello')
    assert r.status_code == 400 and str(web.data) not in r.json()['detail'] and '.part' not in r.json()['detail']


def test_upload_queue_closed_is_503(web, monkeypatch):
    monkeypatch.setattr(web.jobs, 'submit_analyze', lambda bid: False)
    r = _upload(web)
    assert r.status_code == 503 and r.json()['detail'] == '服务正在关闭，请稍后再上传'
    assert web.get('/api/books').json() == [] and list((web.data / 'books').iterdir()) == []


# ---------- 阅读页：路径与资源头 ----------

def _translated(web):
    bid = _ready(web)
    web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']})
    web.jobs.run_pending()
    return bid, web.app.state.store.site_dir(bid)


def test_read_nul_and_symlinked_index(web):
    bid, site = _translated(web)
    assert web.get(f'/book/{bid}/read/c1.html%00.png').status_code == 404
    (web.data / 'outside.html').write_text('secret')
    (site / 'sub').mkdir()
    (site / 'sub' / 'index.html').symlink_to(web.data / 'outside.html')
    assert web.get(f'/book/{bid}/read/sub/').status_code == 404
    assert web.get(f'/book/{bid}/read/sub').status_code == 404


def test_read_non_page_files_are_sandboxed(web):
    bid, site = _translated(web)
    (site / 'img').mkdir(exist_ok=True)
    (site / 'img' / 'x.png').write_bytes(b'\x89PNG')
    (site / 'img' / 'x.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    for name in ('img/x.png', 'img/x.svg'):
        r = web.get(f'/book/{bid}/read/{name}')
        assert r.status_code == 200 and r.headers['content-security-policy'] == 'sandbox'
        assert r.headers['x-content-type-options'] == 'nosniff'
    page = web.get(f'/book/{bid}/read/c1.html')
    assert page.status_code == 200 and 'content-security-policy' not in page.headers


def test_cover_content_type(web):
    bid = _ready(web)
    r = web.get(f'/api/books/{bid}/cover')
    assert r.headers['content-type'] == 'image/jpeg' and r.headers['x-content-type-options'] == 'nosniff'


# ---------- 并发删除：不再 500 ----------

def test_concurrent_delete_is_404(web, monkeypatch):
    store = web.app.state.store
    bid = _ready(web)

    def deleting(result):
        def f(b, *a):
            store.delete(b)
            return result
        return f
    monkeypatch.setattr(web.jobs, 'submit_translate', deleting(True))
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']}).status_code == 404
    bid = _ready(web)
    monkeypatch.setattr(web.jobs, 'pause', deleting('stopping'))
    assert web.post(f'/api/books/{bid}/pause').status_code == 404
    bid = _ready(web)
    monkeypatch.setattr(web.jobs, 'resume', deleting(True))
    assert web.post(f'/api/books/{bid}/resume').status_code == 404

    bid = _ready(web)
    real = store.read_meta
    def once(b):                              # 第一次读到，之后这本书就被删了
        monkeypatch.setattr(store, 'read_meta', lambda b: (_ for _ in ()).throw(KeyError(b)))
        return real(b)
    monkeypatch.setattr(store, 'read_meta', once)
    assert web.get(f'/api/books/{bid}/cover').status_code == 404
    monkeypatch.setattr(store, 'read_meta', real)
    monkeypatch.setattr(store, 'read_preview', lambda b: (_ for _ in ()).throw(KeyError(b)))
    assert web.get(f'/api/books/{bid}').status_code == 404


def test_settings_broken_dictionary(web):
    (web.data / 'ecdict.db').write_bytes(b'this is not a sqlite database' * 100)
    r = web.get('/api/settings')
    assert r.status_code == 200
    assert r.json()['dict']['ecdict'] is False and r.json()['dict']['needs_rebuild'] is True


# ---------- 合并前修补 ----------

def test_read_only_site_pages_and_assets_run_as_pages(web):
    bid, site = _translated(web)
    (site / 'images' / 'x.html').write_text('<script>alert(1)</script>')
    (site / 'sub').mkdir()
    (site / 'sub' / 'c1.html').write_text('<script>alert(1)</script>')
    (site / 'evil.js').write_text('alert(1)')
    for name in ('images/x.html', 'sub/c1.html', 'evil.js', 'images/'):
        r = web.get(f'/book/{bid}/read/{name}')
        if r.status_code == 404:
            continue
        assert r.headers['content-security-policy'] == 'sandbox', name
        assert r.headers['x-content-type-options'] == 'nosniff'
    assert web.get(f'/book/{bid}/read/images/x.html').status_code == 200
    for name in ('', 'index.html', 'c1.html', 'assets/reader.css', 'assets/reader.js'):
        r = web.get(f'/book/{bid}/read/{name}')
        assert r.status_code == 200 and 'content-security-policy' not in r.headers, name


def test_connection_message_shows_only_host(web):
    from readbuddy.llm import LLMError
    from readbuddy.pipeline import _Pong
    url = 'https://user:pw@relay.example.com:8443/secret/v1'
    import dataclasses
    settings = dataclasses.replace(SETTINGS, base_url=url)
    import readbuddy.web.app as appmod
    app = appmod.create_app(web.data, start_worker=False, settings_factory=lambda: settings,
                            llm_factory=lambda s, c: FakeLLM(lambda *a: _Pong(ok=True)))
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    r = c.post('/api/settings/test').json()
    assert r['ok'] and 'relay.example.com' in r['message'] and '/secret' not in r['message'] and 'pw' not in r['message']
    app = appmod.create_app(web.data, start_worker=False, settings_factory=lambda: settings,
                            llm_factory=lambda s, c: FakeLLM(lambda *a: LLMError(f'连不上 {url}，请检查网络或接口地址')))
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    r = c.post('/api/settings/test').json()
    assert not r['ok'] and 'relay.example.com' in r['message'] and '/secret' not in r['message'] and 'pw' not in r['message']


def test_translate_after_failed_analysis_is_409(web):
    r = _upload(web)
    bid = r.json()['id']
    web.app.state.store.update(bid, status='error', message='分析失败')
    r = web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1']})
    assert r.status_code == 409 and r.json()['detail'] == '分析失败了，请先点「重新分析」'


def test_delete_checks_busy_under_queue_lock(web, monkeypatch):
    bid = _ready(web)
    store = web.app.state.store
    real = store.delete
    owned = []

    def spy(b):
        owned.append(web.jobs._cv._is_owned())
        real(b)
    monkeypatch.setattr(store, 'delete', spy)
    assert web.delete(f'/api/books/{bid}').status_code == 204
    assert owned == [True] and not store.exists(bid)
