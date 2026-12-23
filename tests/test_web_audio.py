"""网页：生成朗读任务（入队、进度、停止、出错、重启中断）、阅读页挂播放器、m4b 下载、zip 不带音频。"""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder
from test_audio import FakeTTS

from readbuddy.llm import LLMSettings
from readbuddy.web.app import create_app
from readbuddy.web.store import Store

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith(('ANTHROPIC_', 'READBUDDY_')):
            monkeypatch.delenv(k)


@pytest.fixture
def web(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    tts = {'engine': FakeTTS()}
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(web_responder),
                     settings_factory=lambda: SETTINGS, tts_factory=lambda: tts['engine'])
    client = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    client.jobs, client.data, client.tts = app.state.jobs, data, tts
    epub = make_epub(tmp_path / 'War Diary.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title='War Diary')
    r = client.post('/api/books', files={'file': ('War Diary.epub', epub.read_bytes(), 'application/epub+zip')})
    client.bid = r.json()['id']
    client.jobs.run_pending()
    return client


def _translate(web, chapters=('c1', 'c2')):
    assert web.post(f'/api/books/{web.bid}/translate', json={'chapters': list(chapters), 'long': False}).status_code == 202
    web.jobs.run_pending()


def test_audio_job_flow(web):
    bid = web.bid
    assert web.post(f'/api/books/{bid}/audio', json={}).status_code == 409          # 还没翻译
    assert 'audioPanel' not in web.get(f'/book/{bid}').text
    _translate(web)
    page = web.get(f'/book/{bid}').text
    assert 'id="audioPanel"' in page and '还没有生成（已翻译 2 章）' in page and 'en-US-AndrewNeural' in page
    assert web.post(f'/api/books/{bid}/audio', json={'voice': 'xx-bad'}).status_code == 400
    r = web.post(f'/api/books/{bid}/audio', json={'voice': 'en-GB-RyanNeural'})
    assert r.status_code == 202 and r.json()['audio']['state'] == 'queued' and r.json()['status'] == 'done'
    assert web.post(f'/api/books/{bid}/audio', json={}).status_code == 409           # 已在排队
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c3']}).status_code == 409
    web.jobs.run_pending()
    st = web.get(f'/api/books/{bid}/status').json()
    a = st['audio']
    assert a['state'] == 'done' and a['voice'] == 'en-GB-RyanNeural' and a['chapters'] == 2 and a['dur'] > 0
    assert st['status'] == 'done'                                                        # 翻译状态不受影响
    c1 = web.get(f'/book/{bid}/read/c1.html').text
    assert '<script src="audio/c1.js"></script>' in c1 and '← 返回书架' in c1
    js = web.get(f'/book/{bid}/read/audio/c1.js')
    assert js.status_code == 200 and js.text.startswith('window.RB_AUDIO=') and 'content-security-policy' not in js.headers
    mp3 = web.get(f'/book/{bid}/read/audio/c1.mp3', headers={**H, 'Range': 'bytes=0-9'})
    assert mp3.status_code == 206 and len(mp3.content) == 10                             # 能拖进度条
    z = zipfile.ZipFile(io.BytesIO(web.get(f'/api/books/{bid}/download').content))
    assert not any('/audio/' in n for n in z.namelist())
    page = web.get(f'/book/{bid}').text
    assert '已生成 2 / 2 章' in page and '更新朗读' in page

    # 再翻一章：站点重建后旧音频还在；再点生成只合成新章
    _translate(web, ['c3'])
    assert 'audio/c1.js' in web.get(f'/book/{bid}/read/c1.html').text
    web.tts['engine'] = eng = FakeTTS()
    web.post(f'/api/books/{bid}/audio', json={})                                       # 沿用上次的音色
    web.jobs.run_pending()
    a = web.get(f'/api/books/{bid}/status').json()['audio']
    assert a['voice'] == 'en-GB-RyanNeural' and a['chapters'] == 3
    from readbuddy.audio import segments
    from readbuddy.model import Book
    book = Book.load(web.data / 'books' / bid / 'book.json')
    c3 = {s.text for s in segments(next(ch for ch in book.chapters if ch.id == 'c3'))}
    assert set(eng.calls) == c3                                          # 只做了新章的段落（c1、c2 全走缓存）


def test_preview(web):
    bid = web.bid
    assert web.get(f'/api/books/{bid}/audio/preview').status_code == 409                # 还没翻译
    _translate(web)
    assert 'id="voiceTry"' in web.get(f'/book/{bid}').text
    r = web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'en-GB-SoniaNeural'})
    assert r.status_code == 200 and r.headers['content-type'] == 'audio/mpeg' and r.content
    assert len(web.tts['engine'].calls) == 1
    web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'en-GB-SoniaNeural'})
    assert len(web.tts['engine'].calls) == 1                                               # 第二次走缓存
    assert web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'xx-bad'}).status_code == 400
    web.tts['engine'] = FakeTTS(fail=99)
    r = web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'en-US-AvaNeural'})
    assert r.status_code == 502 and '试听失败' in r.json()['detail']
    assert web.get('/api/books/nope/audio/preview').status_code == 404


def test_m4b_download(web):
    _translate(web)
    assert web.get(f'/api/books/{web.bid}/audio.m4b').status_code == 404
    m4b = web.data / 'books' / web.bid / 'site' / 'audio' / 'book.m4b'
    m4b.parent.mkdir(parents=True)
    m4b.write_bytes(b'M4B')
    r = web.get(f'/api/books/{web.bid}/audio.m4b')
    assert r.content == b'M4B' and 'attachment' in r.headers['content-disposition']


def test_stop_queued_and_running(web):
    bid = web.bid
    _translate(web)
    web.post(f'/api/books/{bid}/audio', json={})
    assert web.post(f'/api/books/{bid}/audio/stop').json()['audio']['state'] == 'stopped'
    assert web.post(f'/api/books/{bid}/audio/stop').status_code == 409
    assert web.post(f'/api/books/{bid}/pause').status_code == 409          # 「暂停」不管朗读任务

    def stopper(text):
        st = web.post(f'/api/books/{bid}/audio/stop').json()
        assert st['audio_stopping'] is True and st['stopping'] is False
    web.tts['engine'] = FakeTTS(on_call=stopper)
    web.post(f'/api/books/{bid}/audio', json={})
    web.jobs.run_pending()
    a = web.get(f'/api/books/{bid}/status').json()['audio']
    assert a['state'] == 'stopped' and a['chapters'] == 0


def test_error_and_interrupted(web, monkeypatch):
    import readbuddy.audio as audio
    monkeypatch.setattr(audio, 'build_audio', _boom)
    import readbuddy.web.jobs as jobs
    monkeypatch.setattr(jobs, 'build_audio', _boom)
    bid = web.bid
    _translate(web)
    web.post(f'/api/books/{bid}/audio', json={})
    web.jobs.run_pending()
    a = web.get(f'/api/books/{bid}/status').json()['audio']
    assert a['state'] == 'error' and '生成朗读失败：限流' in a['message']

    store = Store(web.data)
    store.update(bid, audio={'state': 'running'})
    assert bid in store.mark_interrupted()
    assert store.read_meta(bid)['audio']['state'] == 'interrupted' and store.read_meta(bid)['status'] == 'done'


def _boom(*a, **kw):
    raise audio_error('限流')


def audio_error(msg):
    from readbuddy.audio import TTSError
    return TTSError(msg)
