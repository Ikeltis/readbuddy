"""网页界面的页面：书架、详情（章节表、费用、进度面板）、设置；转义；静态文件。"""
import json
import re

import pytest
from fastapi.testclient import TestClient
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder

from readbuddy.llm import LLMSettings
from readbuddy.web.app import create_app
from readbuddy.web.pages import cost_range

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)
H = {'X-Requested-With': 'readbuddy'}
EVIL = '&lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;'          # OPF 里转义过，解析出来是 </script><img …>


@pytest.fixture
def web(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    app = create_app(data, start_worker=False, llm_factory=lambda s, c: FakeLLM(web_responder),
                     settings_factory=lambda: SETTINGS)
    c = TestClient(app, base_url='http://127.0.0.1:8781', headers=H)
    c.jobs, c.app = app.state.jobs, app
    toc = [(WEB_TOC[0][0] + ' &lt;b&gt;bold&lt;/b&gt;', WEB_TOC[0][1])] + WEB_TOC[1:]    # 章名来自目录
    epub = make_epub(tmp_path / 'x.epub', {'text.xhtml': WEB_BODY}, toc, title=f'Evil {EVIL}', author=EVIL)
    r = c.post('/api/books', files={'file': ('x.epub', epub.read_bytes(), 'application/epub+zip')})
    c.bid = r.json()['id']
    return c


def _init_data(html):
    m = re.search(r'<script>window\.RB_WEB=(.*?);</script>', html, re.S)
    assert m and '<' not in m.group(1)
    return json.loads(m.group(1))


def test_shelf_page_escapes_and_links(web):
    html = web.get('/').text
    assert '<img src=x' not in html and '</script><img' not in html
    assert 'Evil &lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;' in html
    assert f'href="/book/{web.bid}"' in html and 'class="cover titlecard"' in html      # 没有封面：书名卡片
    assert '分析中' in html and 'id="drop"' in html and 'accept=".epub,application/epub+zip"' in html
    assert html.count('</script>') == 2                                         # 初始数据 + web.js
    assert _init_data(html)['labels']['running'] == '翻译中'


def test_empty_shelf(tmp_path, dic_path):
    app = create_app(tmp_path / 'd', start_worker=False, settings_factory=lambda: SETTINGS)
    html = TestClient(app, base_url='http://127.0.0.1:8781').get('/').text
    assert '书架还是空的' in html


def test_book_page_while_analyzing_then_ready(web):
    html = web.get(f'/book/{web.bid}').text
    assert '正在分析' in html and 'id="rows"' not in html
    web.jobs.run_pending()
    html = web.get(f'/book/{web.bid}').text
    assert '<b>bold</b>' not in html and '&lt;b&gt;bold&lt;/b&gt;' in html and '</script><img' not in html
    assert len(re.findall(r'<tr data-id="c\d" data-cost="\d+\.\d{6}">', html)) == 3
    assert html.count(' checked>') == 3                                         # 默认勾选所有未译章节
    assert html.count('未译') == 3 and 'aria-disabled="true"' in html          # 还不能阅读、下载
    data = _init_data(html)
    assert data['id'] == web.bid and data['light'] > 0 and data['spread'] == 0.3 and data['status']['status'] == 'ready'
    assert '第一次翻译会先统一全书的专名译名' in html and '<summary>解析信息</summary>' in html


def test_book_page_after_translation(web):
    web.jobs.run_pending()
    web.post(f'/api/books/{web.bid}/translate', json={'chapters': ['c1']})
    web.jobs.run_pending()
    html = web.get(f'/book/{web.bid}').text
    assert f'href="/book/{web.bid}/read/"' in html and f'href="/api/books/{web.bid}/download" download' in html
    assert html.split('id="rows"')[1].count(' checked>') == 2 and html.count('<span class="st ok">已译</span>') == 1
    assert _init_data(html)['light'] == 0                                       # 术语表已经建好，补翻不再算
    assert '第一次翻译会先统一' not in html


def test_book_page_404(web):
    assert web.get('/book/nope').status_code == 404
    assert '找不到这本书' in web.get('/book/BAD_ID').text


def test_settings_page(web, monkeypatch):
    monkeypatch.delenv('ANTHROPIC_BASE_URL', raising=False)      # 开发容器的 .env 可能配了中转
    html = web.get('/settings').text
    assert 'claude-sonnet-5-5' in html and 'api.anthropic.com' in html and '测试连接' in html and '重建词库' in html
    assert '<dt>CEFR-J 词表</dt><dd>没有（单词等级只按考试标签和词频定）</dd>' in html
    assert _init_data(html)['rebuild'] == {'state': 'idle', 'message': ''}


def test_static_files(web):
    js = web.get('/static/web.js')
    assert js.status_code == 200 and js.headers['content-type'].startswith('text/javascript')
    assert "'X-Requested-With': 'readbuddy'" in js.text and 'innerHTML' not in js.text
    assert web.get('/static/web.css').headers['content-type'].startswith('text/css')
    assert web.get('/static/app.py').status_code == 404 and web.get('/static/..%2Fapp.py').status_code == 404


def test_cost_range():
    assert cost_range(0.1, 0.3) == '$0.07～$0.13' and cost_range(None, 0.3) == ''


def test_css_hidden_attribute_wins(web):
    assert '[hidden] { display: none !important; }' in web.get('/static/web.css').text


def test_book_page_analysis_failed_not_stuck(web):
    web.jobs.store.update(web.bid, status='error', kind='analyze', message='解析失败：坏文件')
    html = web.get(f'/book/{web.bid}').text
    assert '分析失败' in html and '解析失败：坏文件' in html and 'id="resumeBtn"' in html
    assert 'id="analyzing" hidden' in html and 'id="failed" hidden' not in html
    web.jobs.store.update(web.bid, status='preparing')
    html = web.get(f'/book/{web.bid}').text
    assert 'id="failed" hidden' in html and 'id="analyzing" hidden' not in html


def test_book_page_unreadable_preview_is_not_404(web, monkeypatch):
    def boom(bid):
        raise OSError('坏了')
    monkeypatch.setattr(web.app.state.store, 'read_preview', boom)
    r = web.get(f'/book/{web.bid}')
    assert r.status_code == 200 and '分析失败' in r.text


def test_empty_chapter_not_checked_and_no_cost():
    from readbuddy.web.pages import book_page
    ch = [{'id': 'c1', 'n': 1, 'title': 'BEFORE', 'subtitle': '', 'paras': 0, 'cost': 0.0, 'state': 'new', 'pending': 0},
          {'id': 'c2', 'n': 2, 'title': 'Day 1', 'subtitle': '', 'paras': 5, 'cost': 0.1, 'state': 'new', 'pending': 0}]
    d = {'meta': {'id': 'b', 'title': 'T', 'author': 'A', 'status': 'ready'},
         'preview': {'spread': 0.3, 'chapters': ch, 'model': 'm'},
         'status': {'status': 'ready', 'readable': False, 'done': 0, 'total': 2}, 'chapters': ch}
    html = book_page(d)
    row1 = re.search(r'<tr data-id="c1".*?</tr>', html).group(0)
    assert ' checked>' not in row1 and '$0.00' not in row1 and '无正文' in row1   # 没有正文的章节：不勾、费用显示「—」
    assert 'data-cost="0.000000"' in row1                                       # 手动勾上也照常汇总
    assert html.count(' checked>') == 1
