"""发布到 Cloudflare Pages：项目名、哈希、分桶、离线版站点（不带书架链接、跳过超大音频、不带 m4b）、
上传流程（建项目、只传缺的、JWT 失效重换、5xx 重试、报错原因）、命令行。假的 Cloudflare 接口见 FakeCF。"""
import base64
import json
import time

import httpx
import pytest
from test_audio import FakeTTS, make_book

import readbuddy.publish as pub
from readbuddy.audio import build_audio
from readbuddy.cli import main
from readbuddy.publish import (CFSettings, PublishError, buckets, check_project, collect, default_project, file_hash,
                               plan, publish, stage)
from readbuddy.render import render_book

CF = CFSettings('tok-123', 'acct-1')


def _jwt(n: int, exp: float | None = None) -> str:
    claims = {'n': n, 'exp': exp if exp is not None else time.time() + 3600}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
    return f'h.{body}.sig'


class FakeCF:
    """假的 Pages 接口。taken：已被别人占用的名字（建项目时 subdomain 加后缀）；
    expire_upload：前几次上传回「JWT 失效」；fail_5xx：前几次请求回 503；bad_token：API 令牌不对。"""

    def __init__(self, taken=(), expire_upload=0, fail_5xx=0, bad_token=False):
        self.projects, self.stored, self.uploads, self.deployments = {}, set(), [], []
        self.jwts, self.taken = [], set(taken)
        self.expire_upload, self.fail_5xx, self.bad_token = expire_upload, fail_5xx, bad_token
        self.log = []

    @staticmethod
    def ok(result):
        return httpx.Response(200, json={'success': True, 'errors': [], 'result': result})

    @staticmethod
    def err(status, code, message):
        return httpx.Response(status, json={'success': False, 'errors': [{'code': code, 'message': message}], 'result': None})

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path, auth = req.url.path.removeprefix('/client/v4'), req.headers.get('authorization', '')
        self.log.append((req.method, path))
        if self.fail_5xx:
            self.fail_5xx -= 1
            return httpx.Response(503, text='busy')
        if path.startswith('/pages/assets/'):
            if auth != f'Bearer {self.jwts[-1] if self.jwts else ""}':
                return self.err(401, 8000013, 'bad jwt')
            body = json.loads(req.content)
            if path.endswith('/check-missing'):
                return self.ok([h for h in body['hashes'] if h not in self.stored])
            if path.endswith('/upload'):
                if self.expire_upload:
                    self.expire_upload -= 1
                    return self.err(401, 8000013, 'jwt expired')
                for item in body:
                    assert item['base64'] is True and item['metadata']['contentType']
                    self.stored.add(item['key'])
                self.uploads.append(body)
                return self.ok(None)
            if path.endswith('/upsert-hashes'):
                return self.ok(None)
        if auth != 'Bearer tok-123' or self.bad_token:
            return self.err(403, 10000, 'Authentication error')
        prefix = '/accounts/acct-1/pages/projects'
        assert path.startswith(prefix), path
        rest = path.removeprefix(prefix).strip('/')
        if req.method == 'GET' and not rest:
            return self.ok(list(self.projects.values()))
        if req.method == 'POST' and not rest:
            body = json.loads(req.content)
            assert body['production_branch'] == 'main'
            name = body['name']
            sub = f'{name}-x7k.pages.dev' if name in self.taken else f'{name}.pages.dev'
            self.projects[name] = {'name': name, 'subdomain': sub}
            return self.ok(self.projects[name])
        name, _, action = rest.partition('/')
        if name not in self.projects:
            return self.err(404, 8000007, 'Project not found')
        if req.method == 'GET' and not action:
            return self.ok(self.projects[name])
        if action == 'upload-token':
            self.jwts.append(_jwt(len(self.jwts)))
            return self.ok({'jwt': self.jwts[-1]})
        if action == 'deployments':
            ctype = req.headers['content-type']
            assert ctype.startswith('multipart/form-data')
            form = _multipart(req.content, ctype)
            manifest = json.loads(form['manifest'])
            assert form['branch'] == 'main'
            assert all(h in self.stored for h in manifest.values())
            self.deployments.append(manifest)
            return self.ok({'id': 'd1', 'url': f'https://abc123.{name}.pages.dev'})
        raise AssertionError(f'unexpected {req.method} {path}')


def _multipart(content: bytes, ctype: str) -> dict:
    """解析 multipart：只收普通字段（没有 filename 的），有文件字段就报错（manifest 不能当文件传）。"""
    boundary = ctype.split('boundary=')[1].encode()
    out = {}
    for part in content.split(b'--' + boundary)[1:-1]:
        head, _, body = part.strip(b'\r\n').partition(b'\r\n\r\n')
        assert b'filename=' not in head, head
        name = head.split(b'name="')[1].split(b'"')[0].decode()
        out[name] = body.decode()
    return out


def site_with_audio(tmp_path, *, m4b=True):
    """test_audio 的书：两章都有音频、有一张图、有 m4b；阅读页按网页模式（带书架链接）生成。"""
    book = make_book()
    site = tmp_path / 'site'
    (site / 'images').mkdir(parents=True)
    (site / 'images' / 'x.png').write_bytes(b'\x89PNG fake')
    build_audio(book, site, tmp_path / 'cache', engine=FakeTTS(), voice='en-US-AndrewNeural')
    if m4b:
        (site / 'audio' / 'book.m4b').write_bytes(b'm4b')
    render_book(book, site, 'test', shelf='../../../')
    return book, site


def run_publish(book, site, fake, name='test-book', **kw):
    return publish(book, site, name, CF, slug='test', transport=httpx.MockTransport(fake), sleep=lambda s: None, **kw)


# ---------- 项目名、哈希、分桶 ----------

def test_default_project_and_check():
    assert default_project('you-don-t-know-what-war-is') == 'you-don-t-know-what-war-is'
    assert default_project('Pride & Prejudice__') == 'pride-prejudice'
    long = default_project('a' * 57 + '-bcd')
    assert long == 'a' * 57 and len(long) <= 58
    assert default_project('---') == 'readbuddy-book'
    assert check_project('pride-2') == 'pride-2'
    for bad in ('Pride', '-pride', 'pride-', 'pr_ide', '', 'a' * 59):
        with pytest.raises(PublishError):
            check_project(bad)


def test_file_hash_matches_wrangler():
    # 期望值用 wrangler 的算法（blake3-wasm：hash(base64(内容) + 'txt')）算出来
    assert file_hash(b'hi', 'a.txt') == '36d0c5876a2fdcdc9e50d9f33383cabc'
    assert file_hash(b'hi', 'a.txt') != file_hash(b'hi', 'a.js')       # 扩展名算进哈希


def test_buckets_respect_size_and_count(tmp_path, monkeypatch):
    monkeypatch.setattr(pub, 'BUCKET_BYTES', 100)
    monkeypatch.setattr(pub, 'BUCKET_FILES', 3)
    assets = [pub.Asset(f'/{i}', tmp_path, size, f'h{i}') for i, size in enumerate([90, 60, 40, 10, 5, 5, 5, 5])]
    bs = buckets(assets)
    assert all(sum(a.size for a in b) <= 100 and len(b) <= 3 for b in bs)
    assert sorted(a.hash for b in bs for a in b) == sorted(a.hash for a in assets)
    assert bs[0][0].size == 90                                           # 大的先装


# ---------- 离线版站点 ----------

def test_stage_offline_site_with_audio_and_images(tmp_path):
    book, site = site_with_audio(tmp_path)
    assert '← 返回书架' in (site / 'c1.html').read_text()
    out = tmp_path / 'stage'
    p = stage(book, site, out, 'test')
    files = sorted(a.path for a in collect(out))
    assert files == ['/assets/dict.js', '/assets/reader.css', '/assets/reader.js', '/audio/c1.js', '/audio/c1.mp3',
                     '/audio/c2.js', '/audio/c2.mp3', '/c1.html', '/c2.html', '/images/x.png', '/index.html']
    c1 = (out / 'c1.html').read_text()
    assert '返回书架' not in c1 and '<script src="audio/c1.js"></script>' in c1
    assert p.chapters == 2 and p.audio == ['c1', 'c2'] and not p.skipped
    assert p.size == sum((site / f).stat().st_size for f in ('images/x.png', 'audio/c1.mp3', 'audio/c1.js',
                                                              'audio/c2.mp3', 'audio/c2.js'))


def test_stage_skips_big_audio(tmp_path, monkeypatch):
    book, site = site_with_audio(tmp_path)
    c1, c2 = site / 'audio' / 'c1.mp3', site / 'audio' / 'c2.mp3'
    c2.write_bytes(c2.read_bytes() + bytes(c1.stat().st_size + 1000))      # c2 比 c1 大
    monkeypatch.setattr(pub, 'MAX_FILE', c1.stat().st_size + 500)
    assert pub.big_audio(site) == {'c2'}
    out = tmp_path / 'stage'
    p = stage(book, site, out, 'test')
    assert [s['id'] for s in p.skipped] == ['c2'] and p.skipped[0]['size'] == c2.stat().st_size and p.audio == ['c1']
    assert not (out / 'audio' / 'c2.mp3').exists() and not (out / 'audio' / 'c2.js').exists()
    assert 'audio/c2.js' not in (out / 'c2.html').read_text()             # 这一章没有「朗读」
    assert 'audio/c1.js' in (out / 'c1.html').read_text()


def test_collect_refuses_oversized_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pub, 'MAX_FILE', 3)
    (tmp_path / 'a.html').write_text('hello')
    with pytest.raises(PublishError, match='25 MB'):
        collect(tmp_path)


# ---------- 上传流程 ----------

def test_publish_creates_project_uploads_and_deploys(tmp_path):
    book, site = site_with_audio(tmp_path)
    fake = FakeCF(taken={'test-book'})
    events = []
    res = run_publish(book, site, fake, progress=events.append)
    assert fake.projects['test-book']['subdomain'] == 'test-book-x7k.pages.dev'
    assert res.url == 'https://test-book-x7k.pages.dev'                  # 以接口给的 subdomain 为准
    assert res.deployment_url == 'https://abc123.test-book.pages.dev'
    assert res.files == 11 and res.uploaded == 11
    manifest = fake.deployments[0]
    assert set(manifest) == {a for a in manifest if a.startswith('/')} and '/audio/c1.mp3' in manifest
    assert '/audio/book.m4b' not in manifest and '/audio/manifest.json' not in manifest
    assert events[0] == {'stage': 'stage'} and events[-1]['stage'] == 'deploy'
    up = [e for e in events if e['stage'] == 'upload']
    assert up[-1]['done_files'] == up[-1]['files'] == 11

    # 第二次：只传改过的文件
    (site / 'audio' / 'c2.mp3').write_bytes((site / 'audio' / 'c2.mp3').read_bytes() + b'\x00')
    res2 = run_publish(book, site, fake)
    assert res2.uploaded == 1 and len(fake.deployments) == 2
    assert [i['key'] for i in fake.uploads[-1]] == [fake.deployments[1]['/audio/c2.mp3']]
    assert sum(1 for m, p in fake.log if m == 'POST' and p.endswith('/projects')) == 1      # 项目只建一次


def test_publish_refreshes_expired_jwt(tmp_path):
    book, site = site_with_audio(tmp_path, m4b=False)
    fake = FakeCF(expire_upload=1)
    res = run_publish(book, site, fake)
    assert res.uploaded == 11 and len(fake.jwts) == 2                     # 失效后换了一个新的


def test_publish_skips_locally_expired_jwt(tmp_path, monkeypatch):
    book, site = site_with_audio(tmp_path, m4b=False)
    fake = FakeCF()
    orig = fake.__call__

    def handler(req):
        r = orig(req)
        if req.url.path.endswith('/upload-token') and len(fake.jwts) == 1:
            fake.jwts[-1] = _jwt(0, exp=time.time() - 10)                 # 第一个凭证一拿到就已过期
            return fake.ok({'jwt': fake.jwts[-1]})
        return r
    publish(book, site, 'p', CF, slug='test', transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert len(fake.jwts) >= 2


def test_publish_retries_5xx(tmp_path):
    book, site = site_with_audio(tmp_path, m4b=False)
    sleeps = []
    fake = FakeCF(fail_5xx=2)
    publish(book, site, 'p', CF, slug='test', transport=httpx.MockTransport(fake), sleep=sleeps.append)
    assert sleeps == [2, 4]


def test_publish_errors(tmp_path):
    book, site = site_with_audio(tmp_path, m4b=False)
    with pytest.raises(PublishError, match='Authentication error'):
        run_publish(book, site, FakeCF(bad_token=True))
    with pytest.raises(PublishError, match='重试 5 次'):
        run_publish(book, site, FakeCF(fail_5xx=99))
    with pytest.raises(PublishError, match='CLOUDFLARE_ACCOUNT_ID'):
        publish(book, site, 'p', CFSettings('tok', ''), slug='test')
    with pytest.raises(PublishError, match='小写字母'):
        run_publish(book, site, FakeCF(), name='Bad Name')


def test_plan_without_audio(tmp_path):
    book = make_book()
    site = tmp_path / 'site'
    render_book(book, site, 'test')
    p = plan(book, site)
    assert p.audio == [] and p.images == [] and p.size == 0                # 图片文件不在：不算


def test_local_mtime(tmp_path):
    book, site = site_with_audio(tmp_path)
    bj = tmp_path / 'book.json'
    bj.write_text('{}')
    t = pub.local_mtime(bj, site)
    m4b = site / 'audio' / 'book.m4b'
    import os
    os.utime(m4b, (t + 100, t + 100))                                   # m4b 不算
    assert pub.local_mtime(bj, site) == t
    os.utime(site / 'audio' / 'c1.mp3', (t + 50, t + 50))
    assert pub.local_mtime(bj, site) == t + 50


# ---------- 命令行 ----------

def _cli_book(tmp_path):
    book, site = site_with_audio(tmp_path)
    book.save(site / 'book.json')
    return site


def test_cli_publish(tmp_path, monkeypatch, capsys):
    out = _cli_book(tmp_path)
    fake = FakeCF()
    real = pub.publish
    monkeypatch.setattr(pub, 'publish', lambda *a, **kw: real(*a, transport=httpx.MockTransport(fake),
                                                              sleep=lambda s: None, **kw))
    monkeypatch.delenv('CLOUDFLARE_API_TOKEN', raising=False)
    monkeypatch.delenv('CLOUDFLARE_ACCOUNT_ID', raising=False)
    assert main(['publish', str(out), '--yes']) == 1
    assert 'CLOUDFLARE_API_TOKEN' in capsys.readouterr().err
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 'tok-123')
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'acct-1')
    monkeypatch.setattr('builtins.input', lambda *a: 'n')
    assert main(['publish', str(out)]) == 0 and not fake.deployments           # 第一次先确认，答 n 取消
    capsys.readouterr()
    assert main(['publish', str(out), '--project', 'my-test', '--yes']) == 0
    err = capsys.readouterr().err
    assert '网址：https://my-test.pages.dev' in err and 'Access' in err
    state = json.loads((out / 'publish.json').read_text())
    assert state['project'] == 'my-test' and state['at'] > 0
    assert '/publish.json' not in fake.deployments[0] and '/book.json' not in fake.deployments[0]
    monkeypatch.setattr('builtins.input', lambda *a: pytest.fail('以后发布不再询问'))
    assert main(['publish', str(out)]) == 0 and len(fake.deployments) == 2
    assert main(['publish', str(out), '--project', 'other']) == 1
    assert '不能再改' in capsys.readouterr().err


def test_cli_publish_refuses_web_book(tmp_path, capsys):
    out = _cli_book(tmp_path)
    (out / 'meta.json').write_text('{}')
    assert main(['publish', str(out), '--yes']) == 1
    assert '网页' in capsys.readouterr().err


def test_first_publish_refuses_existing_project(tmp_path):
    book, site = site_with_audio(tmp_path, m4b=False)
    fake = FakeCF()
    fake.projects['guanlu'] = {'name': 'guanlu', 'subdomain': 'guanlu.pages.dev'}       # 账号里别的站
    with pytest.raises(PublishError, match='已经有叫 guanlu'):
        run_publish(book, site, fake, name='guanlu', new=True)
    assert not fake.deployments
    run_publish(book, site, fake, name='guanlu', new=True, owned='guanlu')           # 是这本书自己上次建的：放行
    run_publish(book, site, fake, name='guanlu')                                       # 以后的发布（new=False）照常
    assert len(fake.deployments) == 2
    made = []
    run_publish(book, site, fake, name='fresh', new=True, on_created=made.append)
    assert made == ['fresh']
