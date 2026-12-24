"""发布到 Cloudflare Pages（设计见 docs/superpowers/specs/2026-12-24-readbuddy-publish-design.md）。

不用 wrangler：直接调 Pages 的 Direct Upload 接口（和 `wrangler pages deploy` 发的请求一样，理由见
docs/adr/0002-pages-direct-upload-api.md）。流程：
    1. 在临时目录生成一份离线版阅读页（不带「返回书架」），复制图片和每章音频（跳过超过 25 MiB 的 mp3、不带 m4b）；
    2. 查项目（没有就建）→ 换上传用的 JWT → 问服务器缺哪些文件 → 只传缺的 → 用 {路径: 哈希} 清单建一次部署。
凭据只从环境变量读：CLOUDFLARE_API_TOKEN（权限 Account → Cloudflare Pages → Edit）、CLOUDFLARE_ACCOUNT_ID。
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .audio import has_audio
from .model import Book
from .render import render_book

API = 'https://api.cloudflare.com/client/v4'
MAX_FILE = 25 * 1024 * 1024             # Pages 单个文件上限
MAX_FILES = 20_000                      # 一次部署的文件数上限（JWT 里的 max_file_count_allowed 优先）
BUCKET_BYTES = 40 * 1024 * 1024         # 每次上传请求最多这么多原始字节（wrangler 的 MAX_BUCKET_SIZE）
BUCKET_FILES = 2000
MAX_NAME = 58                           # 项目名长度（Cloudflare 文档没写，第三方实测 58）
NAME_RE = re.compile(r'^[a-z0-9][a-z0-9-]*$')
BRANCH = 'main'
NOT_FOUND, BAD_JWT = 8000007, 8000013   # Pages 接口的错误码：项目不存在、上传 JWT 失效


class PublishError(RuntimeError):
    """发布失败（中文原因）。"""


class CFError(PublishError):
    """Cloudflare 接口回了错误（4xx、success=false）：status 是 HTTP 状态码，codes 是它给的错误码。"""

    def __init__(self, status: int, codes: list, message: str):
        super().__init__(message)
        self.status, self.codes = status, codes


@dataclass
class CFSettings:
    api_token: str = ''
    account_id: str = ''

    @classmethod
    def from_env(cls, env=None) -> 'CFSettings':
        env = os.environ if env is None else env
        return cls(env.get('CLOUDFLARE_API_TOKEN', '').strip(), env.get('CLOUDFLARE_ACCOUNT_ID', '').strip())

    @property
    def enabled(self) -> bool:
        return bool(self.api_token and self.account_id)

    @property
    def missing(self) -> list[str]:
        return [k for k, v in (('CLOUDFLARE_API_TOKEN', self.api_token), ('CLOUDFLARE_ACCOUNT_ID', self.account_id))
                if not v]


# ---------- 项目名 ----------

def default_project(slug: str) -> str:
    """书的编号 → 合规的项目名：小写，别的字符换成 -，截到 58 个字符，去掉两头的 -。"""
    s = re.sub(r'[^a-z0-9-]+', '-', (slug or '').lower()).strip('-')
    s = re.sub(r'-{2,}', '-', s)
    return s[:MAX_NAME].strip('-') or 'readbuddy-book'


def check_project(name: str) -> str:
    """不合规时抛 PublishError（中文原因）。"""
    if not NAME_RE.fullmatch(name or '') or name.endswith('-'):
        raise PublishError('项目名只能用小写字母、数字和连字符，以字母或数字开头和结尾')
    if len(name) > MAX_NAME:
        raise PublishError(f'项目名不能超过 {MAX_NAME} 个字符')
    return name


# ---------- 要传的文件 ----------

@dataclass
class Plan:
    chapters: int = 0                                   # 阅读页的章数
    audio: list[str] = field(default_factory=list)      # 带音频的章
    skipped: list[dict] = field(default_factory=list)   # 音频太大、不带的章：{id, title, size}
    images: list[str] = field(default_factory=list)     # 图片的相对路径（images/xxx）
    size: int = 0                                       # 图片 + 音频的字节数（网页本身另算，很小）

    def to_dict(self) -> dict:
        return {'chapters': self.chapters, 'audio': len(self.audio), 'skipped': self.skipped, 'size': self.size}


def plan(book: Book, site_dir) -> Plan:
    """看 site_dir（已有的阅读页）里有什么，决定发布时带哪些图片和音频。"""
    site = Path(site_dir)
    p = Plan(chapters=len(book.chapters))
    for ch in book.chapters:
        for para in ch.paras:
            src = para.src if para.kind == 'image' else ''
            f = site / src
            if src and src not in p.images and _inside(site, f) and f.is_file():
                p.images.append(src)
                p.size += f.stat().st_size
        if has_audio(site, ch.id):
            mp3, js = site / 'audio' / f'{ch.id}.mp3', site / 'audio' / f'{ch.id}.js'
            size = mp3.stat().st_size
            if size > MAX_FILE:
                p.skipped.append({'id': ch.id, 'title': ch.title, 'size': size})
            else:
                p.audio.append(ch.id)
                p.size += size + js.stat().st_size
    return p


def big_audio(site_dir) -> set[str]:
    """mp3 超过 25 MiB 的章（发布时不带音频），章节表上标出来。"""
    d = Path(site_dir) / 'audio'
    try:
        return {f.stem for f in d.glob('c*.mp3') if f.stat().st_size > MAX_FILE}
    except OSError:
        return set()


def _inside(root: Path, p: Path) -> bool:
    try:
        return p.resolve().is_relative_to(root.resolve()) and not p.is_symlink()
    except (OSError, ValueError):
        return False


def stage(book: Book, site_dir, out_dir, slug: str) -> Plan:
    """在 out_dir 生成要上传的站点：离线版阅读页（不带书架链接）+ 图片 + 不超限的音频。"""
    site, out = Path(site_dir), Path(out_dir)
    p = plan(book, site)
    for src in p.images:
        (out / src).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(site / src, out / src)
    if p.audio:
        (out / 'audio').mkdir(parents=True, exist_ok=True)
    for cid in p.audio:
        for ext in ('mp3', 'js'):
            shutil.copyfile(site / 'audio' / f'{cid}.{ext}', out / 'audio' / f'{cid}.{ext}')
    render_book(book, out, slug, shelf='')          # 先放好音频：render 按 audio/ 里有没有决定挂不挂播放器
    return p


def file_hash(data: bytes, name: str) -> str:
    """和 wrangler 一样：blake3(base64(内容) + 扩展名去掉点) 的十六进制前 32 位。"""
    from blake3 import blake3
    ext = Path(name).suffix[1:]
    return blake3((base64.b64encode(data).decode('ascii') + ext).encode()).hexdigest()[:32]


def content_type(name: str) -> str:
    return mimetypes.guess_type(name)[0] or 'application/octet-stream'


@dataclass
class Asset:
    path: str                   # 站点里的路径，以 / 开头
    file: Path
    size: int
    hash: str


def collect(root) -> list[Asset]:
    """root 下的所有文件（不跟随软链接），算好哈希。"""
    root = Path(root)
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for f in sorted(filenames):
            full = Path(dirpath) / f
            if full.is_symlink() or not full.is_file():
                continue
            rel = '/' + full.relative_to(root).as_posix()
            data = full.read_bytes()
            if len(data) > MAX_FILE:
                raise PublishError(f'{rel[1:]} 有 {len(data) / 1024 / 1024:.1f} MB，超过 Pages 单个文件 25 MB 的上限')
            out.append(Asset(rel, full, len(data), file_hash(data, f)))
    return out


def buckets(assets: list[Asset]) -> list[list[Asset]]:
    """按大小从大到小装桶：每桶原始字节 ≤ 40 MiB、≤ 2000 个文件（同 wrangler）。"""
    out: list[list[Asset]] = []
    sizes: list[int] = []
    for a in sorted(assets, key=lambda a: a.size, reverse=True):
        for i, b in enumerate(out):
            if sizes[i] + a.size <= BUCKET_BYTES and len(b) < BUCKET_FILES:
                b.append(a)
                sizes[i] += a.size
                break
        else:
            out.append([a])
            sizes.append(a.size)
    return out


# ---------- 接口 ----------

def _jwt_claims(token: str) -> dict:
    """不校验签名，只读 JWT 的载荷（exp、max_file_count_allowed）。"""
    try:
        part = token.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


class _Expired(Exception):
    """上传 JWT 失效，要重新换。"""


class Pages:
    """Cloudflare Pages 接口。transport / sleep 在测试里换成假的。"""

    def __init__(self, settings: CFSettings, *, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep, retries: int = 5, timeout: float = 120):
        if not settings.enabled:
            raise PublishError(f'没有配置 Cloudflare：请在 .env 里填 {"、".join(settings.missing)}')
        self.s, self.sleep, self.retries = settings, sleep, retries
        self.http = httpx.Client(base_url=API, transport=transport, timeout=timeout)
        self._jwt = ''
        self._project = ''

    def close(self) -> None:
        self.http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # 底层请求：返回 result；网络错误和 5xx 退避重试；Cloudflare 报错时抛 PublishError（带它给的原因）
    def _call(self, method: str, url: str, *, jwt: bool = False, retry: bool = True, **kw):
        headers = {'Authorization': f'Bearer {self._token() if jwt else self.s.api_token}'}
        last = ''
        for attempt in range(self.retries if retry else 1):
            if attempt:
                self.sleep(2 ** attempt)
            try:
                r = self.http.request(method, url, headers=headers, **kw)
            except httpx.HTTPError as e:
                last = f'网络错误：{type(e).__name__}'
                continue
            if r.status_code >= 500 or r.status_code == 429:
                last = f'Cloudflare 返回 {r.status_code}'
                continue
            try:
                body = r.json()
            except ValueError:
                body = {}
            codes = [e.get('code') for e in body.get('errors') or [] if isinstance(e, dict)]
            if jwt and (r.status_code == 401 or BAD_JWT in codes):
                raise _Expired
            if r.is_success and body.get('success', True):
                return body.get('result')
            raise CFError(r.status_code, codes, _errors(body) or f'Cloudflare 返回 {r.status_code}')
        raise PublishError(f'连不上 Cloudflare（重试 {self.retries} 次）：{last}')

    def _acct(self, path: str = '') -> str:
        return f'/accounts/{self.s.account_id}/pages/projects{path}'

    def verify(self) -> int:
        """测试连接：列出账号下的 Pages 项目，返回个数。"""
        return len(self._call('GET', self._acct(), retry=False) or [])

    def project(self, name: str) -> dict | None:
        try:
            return self._call('GET', self._acct(f'/{name}'))
        except CFError as e:
            if e.status == 404 or NOT_FOUND in e.codes:
                return None
            raise

    def create_project(self, name: str) -> dict:
        """建项目（生产分支 main）。"""
        return self._call('POST', self._acct(), json={'name': name, 'production_branch': BRANCH})

    def _token(self) -> str:
        if self._jwt and _jwt_claims(self._jwt).get('exp', float('inf')) > time.time() + 30:
            return self._jwt
        self._jwt = (self._call('GET', self._acct(f'/{self._project}/upload-token')) or {}).get('jwt', '')
        if not self._jwt:
            raise PublishError('Cloudflare 没有给上传凭证')
        return self._jwt

    def _with_jwt(self, method: str, url: str, **kw):
        """用上传 JWT 发请求；JWT 失效就换一个再试（最多 3 次）。"""
        for _ in range(3):
            try:
                return self._call(method, url, jwt=True, **kw)
            except _Expired:
                self._jwt = ''
        raise PublishError('上传凭证反复失效，请稍后再试')

    def deploy(self, name: str, assets: list[Asset], progress: Callable[[dict], None] | None = None) -> dict:
        """上传 assets 并部署到生产分支，返回部署信息（含 url）。只传服务器上没有的文件。"""
        self._project, self._jwt = name, ''
        limit = _jwt_claims(self._token()).get('max_file_count_allowed') or MAX_FILES
        if len(assets) > limit:
            raise PublishError(f'文件太多：{len(assets)} 个，Pages 一次部署最多 {limit} 个')
        emit = progress or (lambda ev: None)
        hashes = sorted({a.hash for a in assets})
        missing = set(self._with_jwt('POST', '/pages/assets/check-missing', json={'hashes': hashes}) or [])
        todo = list({a.hash: a for a in assets if a.hash in missing}.values())
        total, done = sum(a.size for a in todo), 0
        emit({'stage': 'upload', 'files': len(todo), 'done_files': 0, 'bytes': total, 'done_bytes': 0})
        sent = 0
        for b in buckets(todo):
            payload = [{'key': a.hash, 'value': base64.b64encode(a.file.read_bytes()).decode('ascii'),
                        'metadata': {'contentType': content_type(a.path)}, 'base64': True} for a in b]
            self._with_jwt('POST', '/pages/assets/upload', json=payload)
            sent += len(b)
            done += sum(a.size for a in b)
            emit({'stage': 'upload', 'files': len(todo), 'done_files': sent, 'bytes': total, 'done_bytes': done})
        try:
            self._with_jwt('POST', '/pages/assets/upsert-hashes', json={'hashes': hashes})
        except (PublishError, CFError):
            pass                                # wrangler 也只是警告：部署照样能成
        emit({'stage': 'deploy', 'files': len(todo), 'done_files': sent, 'bytes': total, 'done_bytes': done})
        manifest = json.dumps({a.path: a.hash for a in assets}, separators=(',', ':'))
        # multipart 的普通文本字段（filename 为 None 就不带 filename）：文档要求 manifest 不能当文件传
        form = {'manifest': (None, manifest.encode()), 'branch': (None, BRANCH.encode())}
        dep = self._call('POST', self._acct(f'/{name}/deployments'), files=form) or {}
        dep['uploaded'] = len(todo)
        return dep


def _errors(body: dict) -> str:
    out = []
    for e in body.get('errors') or []:
        if isinstance(e, dict) and e.get('message'):
            out.append(f'{e["message"]}（{e.get("code")}）' if e.get('code') else str(e['message']))
    return '；'.join(out)


def site_url(project: dict, name: str) -> str:
    sub = (project or {}).get('subdomain') or f'{name}.pages.dev'
    return sub if sub.startswith('http') else f'https://{sub}'


# ---------- 一次发布 ----------

@dataclass
class Result:
    project: str
    url: str                    # 生产网址（https://<subdomain>）
    deployment_url: str         # 这次部署的专属网址
    files: int
    uploaded: int               # 实际上传的文件数（其余服务器上已经有）
    plan: Plan
    seconds: float


def publish(book: Book, site_dir, project: str, settings: CFSettings, *, slug: str,
            transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep,
            progress: Callable[[dict], None] | None = None, new: bool = False, owned: str = '',
            on_created: Callable[[str], None] | None = None) -> Result:
    """把 site_dir 的阅读页（加音频）发布到 Pages 项目 project（没有就建，建好后调 on_created）。
    new：第一次发布这本书。这时账号里已经有同名项目（又不是 owned，即上次为这本书建好、但没发布成功的那个）就拒绝，
    免得把别的站覆盖掉。"""
    check_project(project)
    t0 = time.monotonic()
    emit = progress or (lambda ev: None)
    with tempfile.TemporaryDirectory(prefix='readbuddy-publish-') as td:
        emit({'stage': 'stage'})
        p = stage(book, site_dir, td, slug)
        assets = collect(td)
        with Pages(settings, transport=transport, sleep=sleep) as api:
            proj = api.project(project)
            if proj is None:
                proj = api.create_project(project)
                if on_created:
                    on_created(project)
            elif new and project != owned:
                raise PublishError(f'账号里已经有叫 {project} 的 Pages 项目（{site_url(proj, project)}），'
                                   '为了不覆盖它，请换一个项目名')
            dep = api.deploy(project, assets, progress)
    return Result(project, site_url(proj, project), dep.get('url', ''), len(assets), dep.get('uploaded', 0), p,
                  round(time.monotonic() - t0, 1))


def local_mtime(book_json, site_dir) -> float:
    """「本地比线上新」用：book.json 和 site/audio/ 下文件（不算 m4b）的最新修改时间。"""
    paths = [Path(book_json)]
    audio = Path(site_dir) / 'audio'
    if audio.is_dir():
        paths += [f for f in audio.iterdir() if f.suffix in ('.mp3', '.js')]
    best = 0.0
    for f in paths:
        try:
            best = max(best, f.stat().st_mtime)
        except OSError:
            continue
    return best


def fmt_size(n: int) -> str:
    return f'{n / 1024 / 1024:.1f} MB' if n >= 1024 * 1024 else f'{max(n, 0) // 1024} KB'
