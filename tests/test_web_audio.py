"""网页：生成朗读任务（入队、进度、停止、出错、重启中断）、阅读页挂播放器、m4b 下载、zip 不带音频。"""
import io
import shutil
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
    tts, llm = {'engine': FakeTTS()}, {'responder': web_responder}

    def llm_factory(settings, cache_dir):
        fake = FakeLLM(lambda *a: llm['responder'](*a))
        fake.usage.cost = 0.004
        llm['last'] = fake
        return fake
    app = create_app(data, start_worker=False, llm_factory=llm_factory,
                     settings_factory=lambda: SETTINGS, tts_factory=lambda: tts['engine'])
    client = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    client.jobs, client.data, client.tts, client.llm = app.state.jobs, data, tts, llm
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
    r = web.post(f'/api/books/{bid}/audio', json={'voice': 'en-GB-OliverNeural'})
    assert r.status_code == 202 and r.json()['audio']['state'] == 'queued' and r.json()['status'] == 'done'
    assert web.post(f'/api/books/{bid}/audio', json={}).status_code == 409           # 已在排队
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c3']}).status_code == 409
    web.jobs.run_pending()
    st = web.get(f'/api/books/{bid}/status').json()
    a = st['audio']
    assert a['state'] == 'done' and a['voice'] == 'en-GB-OliverNeural' and a['chapters'] == 2 and a['dur'] > 0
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
    assert a['voice'] == 'en-GB-OliverNeural' and a['chapters'] == 3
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
    r = web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'en-GB-HollieNeural'})
    assert r.status_code == 200 and r.headers['content-type'] == 'audio/mpeg' and r.content
    assert len(web.tts['engine'].calls) == 1
    web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'en-GB-HollieNeural'})
    assert len(web.tts['engine'].calls) == 1                                               # 第二次走缓存
    assert web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'xx-bad'}).status_code == 400
    web.tts['engine'] = FakeTTS(fail=99)
    r = web.get(f'/api/books/{bid}/audio/preview', params={'voice': 'en-US-AvaNeural'})
    assert r.status_code == 502 and '试听失败' in r.json()['detail']
    assert web.get('/api/books/nope/audio/preview').status_code == 404


def test_voice_list_grouped_and_old_voice_kept(web):
    bid = web.bid
    _translate(web)
    page = web.get(f'/book/{bid}').text
    assert '<optgroup label="适合读小说（微软标注：新闻、小说）">' in page and '<optgroup label="英式">' in page
    assert 'Christopher · 美式男声 · 可靠、有权威感' in page and 'RyanNeural' not in page
    assert web.post(f'/api/books/{bid}/audio', json={'voice': 'en-GB-RyanNeural'}).status_code == 400   # 已下架的旧预设
    web.jobs.set_audio(bid, voice='en-GB-RyanNeural', state='done')        # 以前用旧预设生成过：照样能接着用
    page = web.get(f'/book/{bid}').text
    assert '<optgroup label="其他"><option value="en-GB-RyanNeural" selected>' in page
    assert web.post(f'/api/books/{bid}/audio', json={'voice': 'en-GB-RyanNeural'}).status_code == 202


def test_ai_suggest(web):
    from readbuddy.voicepick import VoicePick
    bid = web.bid
    assert web.post(f'/api/books/{bid}/audio/suggest').status_code == 409                # 还没翻译
    _translate(web)
    assert 'id="voiceAi"' in web.get(f'/book/{bid}').text
    seen = {}

    def responder(tier, content, schema, use_cache):
        if schema is VoicePick:
            seen['tier'], seen['content'] = tier, content
            return VoicePick(voice='en-US-AriaNeural', reason='第一人称日记，叙述者是少女。')
        return web_responder(tier, content, schema, use_cache)
    web.llm['responder'] = responder
    cost0 = web.get(f'/api/books/{bid}/status').json()['usage']['cost']
    r = web.post(f'/api/books/{bid}/audio/suggest')
    assert r.status_code == 200 and r.json()['voice'] == 'en-US-AriaNeural' and r.json()['cost'] == 0.004
    assert seen['tier'] == 'light' and '"en-GB-HollieNeural"' in seen['content'] and 'War Diary' in seen['content']
    assert web.get(f'/api/books/{bid}/status').json()['usage']['cost'] == pytest.approx(cost0 + 0.004)
    page = web.get(f'/book/{bid}').text
    assert '<option value="en-US-AriaNeural" selected>Aria · 美式女声 · 积极、自信（AI 推荐）</option>' in page
    assert 'AI 推荐 Aria：第一人称日记，叙述者是少女。' in page and 'id="voiceAi"' not in page
    web.post(f'/api/books/{bid}/audio', json={})                                           # 不指定：用推荐的
    web.jobs.run_pending()
    assert web.get(f'/api/books/{bid}/status').json()['audio']['voice'] == 'en-US-AriaNeural'

    web.llm['responder'] = lambda *a: VoicePick(voice='en-XX-MadeUpNeural', reason='x') if a[2] is VoicePick else None
    assert web.post(f'/api/books/{bid}/audio/suggest').status_code == 502                # 列表外的音色不收


def test_selected_chapters_only(web):
    bid = web.bid
    _translate(web)
    assert web.post(f'/api/books/{bid}/audio', json={'chapters': ['c3']}).status_code == 400      # 没翻译的章
    assert web.post(f'/api/books/{bid}/audio', json={'chapters': []}).status_code == 400
    assert web.post(f'/api/books/{bid}/audio', json={'chapters': ['c2', 'c3']}).status_code == 400
    assert web.post(f'/api/books/{bid}/audio', json={'chapters': ['c2']}).status_code == 202
    web.jobs.run_pending()
    a = web.get(f'/api/books/{bid}/status').json()['audio']
    assert a['have'] == ['c2'] and a['chapters'] == 1
    page = web.get(f'/book/{bid}').text
    assert 'id="audioSel"' in page and '已生成 1 / 2 章' in page
    rows = {r.split('"')[0]: r for r in page.split('<tr data-id="')[1:]}
    assert '有声' in rows['c2'] and '有声' not in rows['c1']
    assert 'audio/c2.js' in web.get(f'/book/{bid}/read/c2.html').text
    assert 'audio/' not in web.get(f'/book/{bid}/read/c1.html').text
    assert f'href="/api/books/{bid}/download?audio=1"' in page                           # 离线包（含朗读）
    plain = web.get(f'/api/books/{bid}/download')
    assert 'filename="' + bid + '.zip"' in plain.headers['content-disposition']
    assert not any('/audio/' in n for n in zipfile.ZipFile(io.BytesIO(plain.content)).namelist())
    r = web.get(f'/api/books/{bid}/download?audio=1')
    assert 'filename="' + bid + '-audio.zip"' in r.headers['content-disposition']
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(n for n in z.namelist() if '/audio/' in n) == [f'{bid}/audio/c2.js', f'{bid}/audio/c2.mp3']
    assert z.getinfo(f'{bid}/audio/c2.mp3').compress_type == zipfile.ZIP_STORED


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='没有 ffmpeg')
def test_m4b_job(web):
    bid = web.bid
    _translate(web)
    assert web.post(f'/api/books/{bid}/audio/m4b').status_code == 409                    # 还没有音频
    web.post(f'/api/books/{bid}/audio', json={})
    web.jobs.run_pending()
    page = web.get(f'/book/{bid}').text
    assert 'id="m4bMake"' in page and 'id="m4bBtn"' not in page                         # 生成朗读不顺带做 m4b
    r = web.post(f'/api/books/{bid}/audio/m4b')
    assert r.status_code == 202 and r.json()['audio']['m4b_state'] == 'queued'
    assert web.post(f'/api/books/{bid}/audio/m4b').status_code == 409                    # 已在排队
    assert '正在合成 m4b…' in web.get(f'/book/{bid}').text
    web.jobs.run_pending()
    a = web.get(f'/api/books/{bid}/status').json()['audio']
    assert a['m4b'] is True and a['m4b_state'] == '' and '2 章' in a['m4b_message']
    assert web.get(f'/api/books/{bid}/audio.m4b').content[4:8] == b'ftyp'
    assert 'id="m4bBtn"' in web.get(f'/book/{bid}').text
    web.post(f'/api/books/{bid}/audio', json={'chapters': ['c1'], 'voice': 'en-US-EricNeural'})
    web.jobs.run_pending()                                                               # 重做一章：m4b 作废
    a = web.get(f'/api/books/{bid}/status').json()['audio']
    assert a['m4b'] is False and a['m4b_message'] == '' and 'id="m4bMake"' in web.get(f'/book/{bid}').text
    assert web.get(f'/api/books/{bid}/audio.m4b').status_code == 404


def test_m4b_job_interrupted(web):
    store = Store(web.data)
    store.update(web.bid, audio={'chapters': 1, 'm4b_state': 'running'})
    assert web.bid in store.mark_interrupted()
    a = store.read_meta(web.bid)['audio']
    assert a['m4b_state'] == 'error' and '再点一次' in a['m4b_message']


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
