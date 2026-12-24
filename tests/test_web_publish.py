"""网页：发布到 Cloudflare Pages（没配置、第一次确认项目名、发布、项目名固定、有更新提示、和别的任务互斥、
重启中断、设置页测试连接、章节表标出超大音频）。"""
import os
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder
from test_audio import FakeTTS
from test_publish import FakeCF

import readbuddy.publish as pub
from readbuddy.llm import LLMSettings
from readbuddy.publish import CFSettings
from readbuddy.web.app import create_app
from readbuddy.web.store import Store

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith(('ANTHROPIC_', 'READBUDDY_', 'CLOUDFLARE_')):
            monkeypatch.delenv(k)


@pytest.fixture
def web(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    cf = {'settings': CFSettings('tok-123', 'acct-1'), 'fake': FakeCF()}
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(web_responder),
                     settings_factory=lambda: SETTINGS, tts_factory=FakeTTS, cf_factory=lambda: cf['settings'],
                     cf_transport=httpx.MockTransport(lambda req: cf['fake'](req)), cf_sleep=lambda s: None)
    client = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    client.jobs, client.data, client.cf = app.state.jobs, data, cf
    epub = make_epub(tmp_path / 'War Diary.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title='War Diary')
    r = client.post('/api/books', files={'file': ('War Diary.epub', epub.read_bytes(), 'application/epub+zip')})
    client.bid = r.json()['id']
    client.jobs.run_pending()
    return client


def _translate_and_audio(web):
    bid = web.bid
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c1', 'c2'], 'long': False}).status_code == 202
    web.jobs.run_pending()
    assert web.post(f'/api/books/{bid}/audio', json={}).status_code == 202
    web.jobs.run_pending()


def test_publish_flow(web):
    bid, fake = web.bid, web.cf['fake']
    assert web.post(f'/api/books/{bid}/publish', json={'project': 'war-diary'}).status_code == 409    # 还没翻译
    assert 'pubPanel' not in web.get(f'/book/{bid}').text
    _translate_and_audio(web)
    page = web.get(f'/book/{bid}').text
    assert 'id="pubPanel"' in page and '还没有发布' in page and 'id="pubDialog"' in page and 'data-first="1"' in page

    plan = web.get(f'/api/books/{bid}/publish/plan').json()
    assert plan['project'] == bid == 'war-diary' and plan['fixed'] is False and plan['enabled'] is True
    assert plan['chapters'] == 2 and plan['audio'] == 2 and plan['skipped'] == [] and plan['max_name'] == 58

    assert web.post(f'/api/books/{bid}/publish', json={}).status_code == 400                       # 第一次要确认项目名
    assert web.post(f'/api/books/{bid}/publish', json={'project': 'War Diary'}).status_code == 400
    r = web.post(f'/api/books/{bid}/publish', json={'project': 'war-diary'})
    assert r.status_code == 202 and r.json()['publishing'] is True and r.json()['publish']['state'] == 'running'
    assert web.post(f'/api/books/{bid}/publish', json={'project': 'war-diary'}).status_code == 409  # 正在发布
    assert web.post(f'/api/books/{bid}/translate', json={'chapters': ['c3']}).status_code == 409    # 发布中不能开新任务
    assert web.delete(f'/api/books/{bid}').status_code == 409
    web.jobs.run_pending()

    st = web.get(f'/api/books/{bid}/status').json()
    p = st['publish']
    assert st['publishing'] is False and p['state'] == 'done' and p['url'] == 'https://war-diary.pages.dev'
    assert p['project'] == 'war-diary' and p['at'] > 0 and p['uploaded'] == p['files'] > 0 and p['skipped'] == []
    assert st['publish_stale'] is False
    manifest = fake.deployments[0]
    assert '/audio/c1.mp3' in manifest and not any('book.json' in k or 'm4b' in k for k in manifest)
    page = web.get(f'/book/{bid}').text
    assert 'war-diary.pages.dev' in page and '重新发布' in page and 'id="pubDialog"' not in page

    # 项目名固定了；不传就用记下的
    assert web.post(f'/api/books/{bid}/publish', json={'project': 'other'}).status_code == 400
    assert web.get(f'/api/books/{bid}/publish/plan').json()['fixed'] is True

    # 本地有新的音频：提示有更新；再发布只传改了的
    mp3 = web.data / 'books' / bid / 'site' / 'audio' / 'c1.mp3'
    mp3.write_bytes(mp3.read_bytes() + b'\x00')
    later = p['at'] + 10
    os.utime(mp3, (later, later))
    assert web.get(f'/api/books/{bid}/status').json()['publish_stale'] is True
    assert web.post(f'/api/books/{bid}/publish', json={}).status_code == 202
    web.jobs.run_pending()
    p2 = web.get(f'/api/books/{bid}/status').json()['publish']
    assert p2['uploaded'] == 1 and p2['at'] >= p['at'] and '这次上传 1 个' in p2['message']


def test_publish_not_configured(web):
    _translate_and_audio(web)
    web.cf['settings'] = CFSettings('', '')
    r = web.post(f'/api/books/{web.bid}/publish', json={'project': 'war-diary'})
    assert r.status_code == 409 and 'CLOUDFLARE_API_TOKEN' in r.json()['detail']
    page = web.get(f'/book/{web.bid}').text
    assert '没有配置 Cloudflare' in page and 'id="pubBtn" disabled' in page


def test_publish_blocked_while_job_queued(web):
    _translate_and_audio(web)
    assert web.post(f'/api/books/{web.bid}/audio', json={}).status_code == 202        # 排着队
    r = web.post(f'/api/books/{web.bid}/publish', json={'project': 'war-diary'})
    assert r.status_code == 409 and '等它做完' in r.json()['detail']


def test_publish_error_is_recorded(web):
    _translate_and_audio(web)
    web.cf['fake'] = FakeCF(bad_token=True)
    assert web.post(f'/api/books/{web.bid}/publish', json={'project': 'war-diary'}).status_code == 202
    web.jobs.run_pending()
    st = web.get(f'/api/books/{web.bid}/status').json()
    assert st['publish']['state'] == 'error' and 'Authentication error' in st['publish']['message']
    assert not st['publish'].get('at')
    # 没成功过：还能换项目名
    web.cf['fake'] = FakeCF()
    assert web.post(f'/api/books/{web.bid}/publish', json={'project': 'another'}).status_code == 202
    web.jobs.run_pending()
    assert web.get(f'/api/books/{web.bid}/status').json()['publish']['url'] == 'https://another.pages.dev'


def test_big_audio_marked_and_skipped(web, monkeypatch):
    _translate_and_audio(web)
    audio = web.data / 'books' / web.bid / 'site' / 'audio'
    c1 = audio / 'c1.mp3'
    c1.write_bytes(c1.read_bytes() + bytes(2 * 1024 * 1024))         # 比别的文件（网页、c2 的音频）都大得多
    monkeypatch.setattr(pub, 'MAX_FILE', 1024 * 1024)
    assert '音频超过 25 MB，发布时不带' in web.get(f'/book/{web.bid}').text
    plan = web.get(f'/api/books/{web.bid}/publish/plan').json()
    assert [x['id'] for x in plan['skipped']] == ['c1'] and plan['audio'] == 1
    web.post(f'/api/books/{web.bid}/publish', json={'project': 'war-diary'})
    web.jobs.run_pending()
    p = web.get(f'/api/books/{web.bid}/status').json()['publish']
    assert p['skipped'] == ['c1'] and '没有带上（c1）' in p['message']


def test_restart_marks_running_publish_as_error(web):
    _translate_and_audio(web)
    web.jobs.set_publish(web.bid, state='running', progress={'stage': 'upload'})
    Store(web.data).mark_interrupted()
    p = Store(web.data).read_meta(web.bid)['publish']
    assert p['state'] == 'error' and '服务重启' in p['message']


def test_settings_cloudflare(web):
    page = web.get('/settings').text
    assert '发布（Cloudflare Pages）' in page and '已配置' in page and 'tok-123' not in page and 'acct-1' not in page
    assert web.get('/api/settings').json()['cloudflare'] == {'enabled': True, 'missing': []}
    r = web.post('/api/settings/test-cloudflare').json()
    assert r == {'ok': True, 'message': '连接正常：账号下有 0 个 Pages 项目'}
    web.cf['fake'] = FakeCF(bad_token=True)
    r = web.post('/api/settings/test-cloudflare').json()
    assert r['ok'] is False and 'Authentication error' in r['message']
    web.cf['settings'] = CFSettings('tok', '')
    r = web.post('/api/settings/test-cloudflare').json()
    assert r['ok'] is False and 'CLOUDFLARE_ACCOUNT_ID' in r['message']
    assert 'id="cfTestBtn" disabled' in web.get('/settings').text


def test_first_publish_wont_overwrite_other_project(web):
    _translate_and_audio(web)
    fake = web.cf['fake']
    fake.projects['guanlu'] = {'name': 'guanlu', 'subdomain': 'guanlu.pages.dev'}
    web.post(f'/api/books/{web.bid}/publish', json={'project': 'guanlu'})
    web.jobs.run_pending()
    p = web.get(f'/api/books/{web.bid}/status').json()['publish']
    assert p['state'] == 'error' and '为了不覆盖它' in p['message'] and not fake.deployments


def test_retry_after_failure_reuses_created_project(web):
    _translate_and_audio(web)
    fake = web.cf['fake']
    fake.fail_upload = True
    orig = fake.__call__

    def flaky(req):
        if req.url.path.endswith('/pages/assets/upload') and fake.fail_upload:
            return fake.err(400, 1, 'upload broke')
        return orig(req)
    web.cf['fake'] = flaky
    web.post(f'/api/books/{web.bid}/publish', json={'project': 'war-diary'})
    web.jobs.run_pending()
    p = web.get(f'/api/books/{web.bid}/status').json()['publish']
    assert p['state'] == 'error' and p['created'] == 'war-diary' and 'war-diary' in fake.projects
    fake.fail_upload = False
    web.post(f'/api/books/{web.bid}/publish', json={'project': 'war-diary'})          # 项目是自己建的：可以重试
    web.jobs.run_pending()
    assert web.get(f'/api/books/{web.bid}/status').json()['publish']['state'] == 'done'
