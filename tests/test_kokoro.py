"""Kokoro 本地朗读引擎：音色表、按音色选引擎、凑批和按批缓存、sidecar 客户端（假的 HTTP 服务，不装 PyTorch）、
网页（下拉框、校验、试听、有声任务单独排队）、AI 推荐、命令行；以及 sidecar 里切段的纯 numpy 逻辑（docker/kokoro/core.py）。"""
import base64
import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder
from test_audio import FRAME, WORD_T, FakeTTS, js_data, make_book

import readbuddy.audio as audio
from readbuddy.audio import (KOKORO_CATALOG, KOKORO_MODEL, KokoroTTS, TTSError, TTSRejected, batch_keys, batch_texts,
                             build_audio, check_voice, engine_for, is_kokoro, preview, read_manifest, voice_label,
                             voice_name, voices)
from readbuddy.cli import main
from readbuddy.llm import LLMSettings
from readbuddy.render import render_book
from readbuddy.web.app import create_app

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}
URL = 'http://kokoro.test:8000'


class FakeSidecar:
    """假的 sidecar：每个词 5 帧（0.12 秒），逐词时间相对本段开头。requests 记下每次请求的段落；
    status / body 改掉返回什么；gate：合成前等它（测并发和排队）。"""

    def __init__(self):
        self.requests, self.status, self.body, self.model = [], 200, None, KOKORO_MODEL
        self.gate: threading.Event | None = None
        self.started = threading.Event()
        self.active = self.peak = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.method == 'POST' and request.url.path == '/synth'
        body = json.loads(request.content)
        self.requests.append(body['paras'])
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.started.set()
        try:
            if self.gate is not None:
                self.gate.wait(10)
            if self.status != 200:
                return httpx.Response(self.status, json=self.body or {'detail': '不认识的音色：' + body['voice']})
            paras = []
            for p in body['paras']:
                ws = [w.strip('.,;!?“”"') for w in p.split()]
                paras.append({'audio': base64.b64encode(FRAME * (5 * len(ws))).decode(),
                              'words': [{'start': i * WORD_T, 'end': (i + 1) * WORD_T, 'text': w} for i, w in enumerate(ws)]})
            return httpx.Response(200, json=self.body or {'model': self.model, 'paras': paras})
        finally:
            self.active -= 1

    def engine(self) -> KokoroTTS:
        return KokoroTTS(URL, transport=httpx.MockTransport(self.handler))


# ---------- 音色表、选引擎 ----------

def test_kokoro_catalog():
    assert len(KOKORO_CATALOG) == 28
    ids = [v.id for v in KOKORO_CATALOG]
    assert ids[:4] == ['af_heart', 'af_bella', 'af_nicole', 'bf_emma']               # 按官方等级：A、A-、B-、B-
    assert sum(i.startswith('af_') for i in ids) == 11 and sum(i.startswith('am_') for i in ids) == 9
    assert sum(i.startswith('bf_') for i in ids) == 4 and sum(i.startswith('bm_') for i in ids) == 4
    assert voice_name('af_heart') == 'af_heart'
    assert voice_label('bf_emma') == 'bf_emma · 英式女声 · 等级 B- · 非官方描述：温暖、适合叙述（标准英音）'
    assert voice_label('af_nicole') == 'af_nicole · 美式女声 · 等级 B- · 非官方描述：自然、口语化（读得慢）'
    assert all(v.traits for v in KOKORO_CATALOG)                                     # 28 个都有描述
    assert len(voices(False)) == 19 and len(voices(True)) == 47
    sidecar = _load_core()
    assert sorted(sidecar.VOICES) == sorted(ids)                                     # 两边的音色表一致
    assert sidecar.MODEL == KOKORO_MODEL


def test_check_voice_and_engine_for(monkeypatch):
    assert check_voice('af_heart') == 'af_heart' and is_kokoro('bm_george') and not is_kokoro('en-US-AvaNeural')
    for bad in ('af-heart', 'zf_xiaobei', 'af_Heart', 'af_'):
        with pytest.raises(TTSError):
            check_voice(bad)
    monkeypatch.delenv('READBUDDY_KOKORO_URL', raising=False)
    with pytest.raises(TTSError, match='没有配置 Kokoro'):                           # 不悄悄换成 edge
        engine_for('af_heart')
    assert isinstance(engine_for('en-US-AvaNeural', edge_factory=FakeTTS), FakeTTS)
    monkeypatch.setenv('READBUDDY_KOKORO_URL', 'http://kokoro:8000/ ')
    eng = engine_for('af_heart')
    assert isinstance(eng, KokoroTTS) and eng.url == 'http://kokoro:8000' and eng.name == 'kokoro-v1.0'


# ---------- 凑批 ----------

def _w(n: int, tag: str = 'w') -> str:
    return ' '.join(f'{tag}{i}' for i in range(n))


def test_batch_texts():
    a, b, c, d = _w(7, 'a'), _w(40, 'b'), _w(45, 'c'), _w(60, 'd')
    assert batch_texts([a, b, c, d]) == [(a, b), (c,), (d,)]                        # 短段并进下一段；长段单独
    s1, s2, s3 = _w(5, 'x'), _w(6, 'y'), _w(12, 'z')
    assert batch_texts([s1, s2, s3, c]) == [(s1, s2, s3), (c,)]                     # 几个短段凑够 20 词
    assert batch_texts([b, a]) == [(b, a)]                                           # 章末的短段并进前一批
    assert batch_texts([c, a]) == [(c,), (a,)]                                       # 并进去会超过 50 词：单独
    assert batch_texts([d, a]) == [(d,), (a,)]                                       # 前一批太长并不进去：只好单独
    assert batch_texts([a, d]) == [(a,), (d,)]                                       # 后一段太长：短段单独
    assert batch_texts([]) == []
    assert batch_keys('k', 'v', ('x',)) == [audio.cache_key('k', 'v', 'x')]           # 单段的键和按段缓存一样
    k2 = batch_keys('k', 'v', ('x', 'y'))
    assert len(set(k2)) == 2 and k2 != batch_keys('k', 'v', ('x', 'z'))


# ---------- 客户端 ----------

def test_client_parses_and_reports_errors():
    import asyncio
    sc = FakeSidecar()
    eng = sc.engine()
    sps = asyncio.run(eng.synth_batch(['Then I realised.', 'Hello there.'], 'af_heart'))
    assert sc.requests == [['Then I realised.', 'Hello there.']]
    assert [w.text for w in sps[0].words] == ['Then', 'I', 'realised'] and audio.mp3_seconds(sps[1].audio) == pytest.approx(0.24)
    sc.status = 400
    with pytest.raises(TTSRejected, match='HTTP 400：不认识的音色'):
        asyncio.run(eng.synth('x', 'af_heart'))
    sc.status, sc.body = 500, {'detail': '合成失败：RuntimeError: boom'}
    with pytest.raises(TTSError, match='HTTP 500：合成失败') as e:
        asyncio.run(eng.synth('x', 'af_heart'))
    assert not isinstance(e.value, TTSRejected)
    sc.status, sc.body, sc.model = 200, None, 'kokoro-82m-v1.1'
    with pytest.raises(TTSRejected, match='两边要一起升级'):
        asyncio.run(eng.synth('x', 'af_heart'))
    sc.model, sc.body = KOKORO_MODEL, {'model': KOKORO_MODEL, 'paras': []}
    with pytest.raises(TTSError, match='返回了 0 段'):
        asyncio.run(eng.synth('x', 'af_heart'))

    def refuse(request):
        raise httpx.ConnectError('refused')
    down = KokoroTTS(URL, transport=httpx.MockTransport(refuse))
    with pytest.raises(TTSError, match='Kokoro 服务连不上'):
        asyncio.run(down.synth('x', 'af_heart'))


# ---------- 生成朗读 ----------

def kbook():
    """一章：标题 2 词 + 短段 3 词 + 30 词 + 55 词 + 短段 4 词。"""
    from readbuddy.model import Book, Chapter, Para

    def para(pid, en):
        return Para(id=pid, en=en, zh='译文', sents=[(0, len(en))], status='ok')
    texts = ['Then it exploded.', _w(30, 'm') + '.', _w(55, 'l') + '.', 'We waited in silence.']
    return Book(title='K', author='A', slug='k', chapters=[
        Chapter(id='c1', title='CHAPTER I.', title_zh='一', paras=[para(f'c1-p{i}', t) for i, t in enumerate(texts)])])


def test_build_audio_batches_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, 'silence', lambda s, d: FRAME * 10)
    sc, book = FakeSidecar(), kbook()
    res = build_audio(book, tmp_path / 'site', tmp_path / 'cache', engine=sc.engine(), voice='af_heart', workers=3,
                      backoff=0)
    p = [x.en for x in book.chapters[0].paras]
    # 标题(2) + 短段(3) + 30 词 → 一批 35 词；55 词单独；章末短段并不进 55 词那批（超过 50）只好单独
    assert sc.requests == [['CHAPTER I.', p[0], p[1]], [p[2]], [p[3]]]
    assert sc.peak == 1 and res.synthesized == 5                                     # Kokoro 一次只发一批
    m = read_manifest(tmp_path / 'site' / 'audio')
    assert m['engine'] == 'kokoro-v1.0' and m['chapters']['c1']['voice'] == 'af_heart'
    s = js_data(tmp_path / 'site' / 'audio' / 'c1.js')['s']
    assert [x[0] for x in s] == [f'c1-p{i}-s0' for i in range(4)]
    assert s[0][1] == pytest.approx(2 * WORD_T + 0.24)                               # 切回每段后照常拼接、对句子
    # 改一段：只有它所在的那批重新合成
    book.chapters[0].paras[2].en = _w(55, 'q') + '.'
    book.chapters[0].paras[2].sents = [(0, len(book.chapters[0].paras[2].en))]
    sc.requests.clear()
    build_audio(book, tmp_path / 'site', tmp_path / 'cache', engine=sc.engine(), voice='af_heart', backoff=0)
    assert sc.requests == [[book.chapters[0].paras[2].en]]


def test_build_audio_kokoro_errors_not_retried(tmp_path):
    sc = FakeSidecar()
    sc.status = 400
    with pytest.raises(TTSRejected):
        build_audio(kbook(), tmp_path / 'site', tmp_path / 'cache', engine=sc.engine(), voice='af_heart', backoff=0)
    assert len(sc.requests) == 1                                                     # 400 不重试
    sc.requests.clear()
    sc.status = 503
    with pytest.raises(TTSError, match=r'合成失败（已重试 2 次）：Kokoro 服务返回 HTTP 503'):
        build_audio(kbook(), tmp_path / 'site', tmp_path / 'cache', engine=sc.engine(), voice='af_heart', backoff=0,
                    retries=2)
    assert len(sc.requests) == 3


def test_preview_kokoro(tmp_path):
    sc = FakeSidecar()
    blob = preview(make_book(), 'bf_emma', tmp_path, engine=sc.engine())
    assert blob and len(sc.requests) == 1 and len(sc.requests[0]) == 1


# ---------- 网页 ----------

@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith(('ANTHROPIC_', 'READBUDDY_')):
            monkeypatch.delenv(k)


def _client(tmp_path, dic_path, kokoro):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    llm = {'responder': web_responder}
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(lambda *a: llm['responder'](*a)),
                     settings_factory=lambda: SETTINGS, tts_factory=FakeTTS, kokoro_factory=lambda: kokoro['engine'])
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    c.jobs, c.kokoro, c.llm, c.tmp = app.state.jobs, kokoro, llm, tmp_path
    return c


def _upload(c, name: str) -> str:
    epub = make_epub(c.tmp / f'{name}.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title=name)
    r = c.post('/api/books', files={'file': (f'{name}.epub', epub.read_bytes(), 'application/epub+zip')})
    return r.json()['id']


@pytest.fixture
def kweb(tmp_path, dic_path):
    sc = FakeSidecar()
    c = _client(tmp_path, dic_path, {'engine': sc.engine(), 'sidecar': sc})
    c.bid = _upload(c, 'War Diary')
    c.jobs.run_pending()
    assert c.post(f'/api/books/{c.bid}/translate', json={'chapters': ['c1', 'c2'], 'long': False}).status_code == 202
    c.jobs.run_pending()
    return c


def test_web_kokoro_dropdown_and_job(kweb):
    bid, sc = kweb.bid, kweb.kokoro['sidecar']
    page = kweb.get(f'/book/{bid}').text
    assert 'Kokoro 本地朗读' in page and 'value="af_heart"' in page and 'value="en-US-AndrewNeural"' in page
    r = kweb.post(f'/api/books/{bid}/audio', json={'voice': 'af_heart'})
    assert r.status_code == 202
    kweb.jobs.run_pending()
    a = kweb.get(f'/api/books/{bid}/status').json()['audio']
    assert a['state'] == 'done' and a['voice'] == 'af_heart' and a['chapters'] == 2 and sc.requests
    r = kweb.get(f'/api/books/{bid}/audio/preview', params={'voice': 'bm_george'})
    assert r.status_code == 200 and r.headers['content-type'] == 'audio/mpeg'
    assert kweb.post(f'/api/books/{bid}/audio', json={'voice': 'af_nobody'}).status_code == 400


def test_web_kokoro_unreachable_reports_error(kweb):
    def refuse(request):
        raise httpx.ConnectError('refused')
    kweb.kokoro['engine'] = KokoroTTS(URL, transport=httpx.MockTransport(refuse))
    r = kweb.get(f'/api/books/{kweb.bid}/audio/preview', params={'voice': 'af_heart'})
    assert r.status_code == 502 and 'Kokoro 服务连不上' in r.json()['detail']


def test_web_without_kokoro(tmp_path, dic_path):
    c = _client(tmp_path, dic_path, {'engine': None})
    bid = _upload(c, 'War Diary')
    c.jobs.run_pending()
    c.post(f'/api/books/{bid}/translate', json={'chapters': ['c1'], 'long': False})
    c.jobs.run_pending()
    page = c.get(f'/book/{bid}').text
    assert 'id="audioPanel"' in page and 'Kokoro' not in page and 'af_heart' not in page
    r = c.post(f'/api/books/{bid}/audio', json={'voice': 'af_heart'})
    assert r.status_code == 400 and 'READBUDDY_KOKORO_URL' in r.json()['detail']
    assert c.get(f'/api/books/{bid}/audio/preview', params={'voice': 'af_heart'}).status_code == 400


def test_web_ai_suggest_includes_kokoro(kweb):
    from readbuddy.voicepick import VoicePick
    kweb.llm['responder'] = lambda *a: VoicePick(voice='af_heart', reason='沉重的战争日记，选克制的音色。')
    r = kweb.post(f'/api/books/{kweb.bid}/audio/suggest')
    assert r.status_code == 200 and r.json()['voice'] == 'af_heart' and r.json()['name'] == 'af_heart'


def test_audio_lane_does_not_block_other_books(kweb):
    """有声任务在单独的队列和线程：一本书在生成朗读时，另一本书照样能分析（翻译同理）。"""
    sc = kweb.kokoro['sidecar']
    sc.gate = threading.Event()
    kweb.jobs.start()
    try:
        assert kweb.post(f'/api/books/{kweb.bid}/audio', json={'voice': 'af_heart'}).status_code == 202
        assert sc.started.wait(10)
        other = _upload(kweb, 'Other Book')                                         # 上传就排上分析任务
        for _ in range(200):
            if kweb.get(f'/api/books/{other}/status').json()['status'] == 'ready':
                break
            time.sleep(0.05)
        st = kweb.get(f'/api/books/{other}/status').json()
        assert st['status'] == 'ready'
        assert kweb.get(f'/api/books/{kweb.bid}/status').json()['audio']['state'] == 'running'
        assert kweb.post(f'/api/books/{kweb.bid}/translate', json={'chapters': ['c3']}).status_code == 409   # 同一本书仍互斥
    finally:
        sc.gate.set()
        kweb.jobs.close(timeout=10)
    assert kweb.get(f'/api/books/{kweb.bid}/status').json()['audio']['state'] in ('done', 'stopped')


# ---------- AI 推荐、命令行 ----------

def test_suggest_voice_kokoro_candidates():
    from readbuddy.voicepick import VoicePick, suggest_voice
    book = make_book()
    pick = lambda *a: VoicePick(voice='af_heart', reason='克制')                      # noqa: E731
    llm = FakeLLM(pick)
    assert suggest_voice(book, llm) is None                                          # Kokoro 不可用：不在候选里
    assert 'af_heart' not in llm.calls[0][1]
    llm = FakeLLM(pick)
    assert suggest_voice(book, llm, kokoro=True) == ('af_heart', '克制')
    sent = json.loads(llm.calls[0][1])
    k = [v for v in sent['voices'] if v.get('engine') == 'kokoro']
    assert len(k) == 28 and k[0] == {'id': 'af_heart', 'engine': 'kokoro', 'accent': '美式', 'gender': '女',
                                     'grade': 'A', 'traits_unofficial': '有感情、温暖', 'note': '官方唯一的 A 级'}


def test_cli_kokoro(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'data'))
    out = tmp_path / 'out'
    book = make_book()
    render_book(book, out, 'test')
    book.save(out / 'book.json')
    assert main(['audio', str(out), '--voice', 'af_heart']) == 1
    assert 'READBUDDY_KOKORO_URL' in capsys.readouterr().err
    sc = FakeSidecar()
    monkeypatch.setenv('READBUDDY_KOKORO_URL', URL)
    monkeypatch.setattr(audio.KokoroTTS, 'from_env', classmethod(lambda cls: sc.engine()))
    assert main(['audio', str(out), '--voice', 'af_heart']) == 0
    assert read_manifest(out / 'audio')['engine'] == 'kokoro-v1.0' and sc.requests


# ---------- sidecar 的切段逻辑（docker/kokoro/core.py，纯 numpy）----------

def _load_core():
    path = Path(__file__).resolve().parents[1] / 'docker' / 'kokoro' / 'core.py'
    spec = importlib.util.spec_from_file_location('kokoro_core', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_core_split_batch():
    core = _load_core()
    sr = core.SR
    paras = ['At 5:10 a.m. Granny’s flat shook.', 'Then I realised.']
    text, starts = core.join_paras(paras)
    assert text == 'At 5:10 a.m. Granny’s flat shook. Then I realised.' and starts == [0, len(paras[0]) + 1]
    # 合成结果：0.3 秒空白，第一段的词到 2.0 秒，停顿，第二段 2.6–3.4 秒，结尾 0.5 秒空白
    toks = [core.Tok(*t) for t in [(0.3, 0.5, 'At'), (0.5, 0.9, '5:10'), (0.9, 1.2, 'a.m.'), (1.2, 1.6, 'Granny’s'),
                                   (1.6, 1.8, 'flat'), (1.8, 2.0, 'shook'), (2.0, 2.0, '.'), (2.6, 2.8, 'Then'),
                                   (2.8, 2.9, 'I'), (2.9, 3.4, 'realised'), (3.4, 3.4, '.')]]
    total = 3.9
    wav = np.zeros(round(total * sr), dtype=np.float32)
    for lo, hi in ((0.3, 2.0), (2.6, 3.4)):
        wav[round(lo * sr):round(hi * sr)] = 0.5
    located = core.locate(text, toks)
    assert [t.text for _, t in located] == ['At', '5:10', 'a.m.', 'Granny’s', 'flat', 'shook', 'Then', 'I', 'realised']
    assert core.cut_points(starts, located, total) == pytest.approx([0.0, 2.3, total])   # 2.0 和 2.6 的中点
    (a1, w1), (a2, w2) = core.split_batch(wav, toks, paras, head_pad=0.05, tail_pad=0.3, word_shift=0.0)
    # 第一段：0.25–2.3（开头空白剪到 0.05 秒；结尾留 0.3 秒，但不越过切点）
    assert len(a1) / sr == pytest.approx(2.05, abs=0.011) and w1[0] == {'start': 0.05, 'end': 0.25, 'text': 'At'}
    assert [w['text'] for w in w1][-1] == 'shook'
    # 第二段：2.55–3.7
    assert len(a2) / sr == pytest.approx(1.15, abs=0.011) and w2[0]['start'] == pytest.approx(0.05, abs=0.011)
    assert [w['text'] for w in w2] == ['Then', 'I', 'realised']


def test_core_voiced_span_edge_cases():
    core = _load_core()
    assert core.voiced_span(np.zeros(0, dtype=np.float32), 0.05, 0.3) == (0, 0)
    quiet = np.zeros(4800, dtype=np.float32)
    assert core.voiced_span(quiet, 0.05, 0.3) == (0, 4800)                           # 全是静音：不剪
    assert core.cut_points([0, 10], [], 2.0) == [0.0, 2.0, 2.0]                      # 一个词都没对上：后一段为空
