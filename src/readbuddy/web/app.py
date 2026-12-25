"""网页后端（FastAPI）：JSON 接口、阅读页静态文件。启动：python -m readbuddy serve（默认 127.0.0.1:8781）。

没有登录，只靠「只监听本机」保护，另外加两道便宜的防线：
- Host 头只认本机名（防 DNS 重绑定），其他名字要写进 READBUDDY_ALLOWED_HOSTS（逗号分隔）；
- 会改东西的请求（POST/DELETE）必须带 X-Requested-With: readbuddy（别的网站的页面发不出这个头，防跨站请求）。
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from ..audio import EdgeTTS, KokoroTTS, TTSError, default_voice, engine_for, has_ffmpeg, is_kokoro, voice_name, voices
from ..audio import preview as audio_preview
from ..ecdict import Dictionary
from ..epub import Epub, EpubError
from ..extract import extract
from ..jev import JevSettings, jev_ping
from ..llm import LLMError, LLMSettings, make_llm
from ..model import Book
from ..model import long_todo as todo_of
from ..pipeline import ping
from ..publish import MAX_NAME, CFSettings, Pages, PublishError, big_audio, check_project, default_project, fmt_size, \
    local_mtime
from ..publish import plan as publish_plan
from ..voicepick import suggest_voice
from . import pages
from .jobs import JobQueue
from .store import Store

MAX_UPLOAD = 200 * 1024 * 1024
MULTIPART_SLACK = 64 * 1024                      # multipart 分隔线、表单头等额外字节
CHUNK = 1024 * 1024
CSRF_HEADER = 'x-requested-with'
CSRF_VALUE = 'readbuddy'
LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1', '[::1]'}
STATIC = {'web.js': 'text/javascript; charset=utf-8', 'web.css': 'text/css; charset=utf-8'}
PAGE_NAME = re.compile(r'(index|c\d+)\.html')    # 阅读页自己的文件：根目录的这些页面和 assets/ 下的；其余一律按沙箱发
log = logging.getLogger(__name__)


class AudioIn(BaseModel):
    voice: str = ''
    chapters: list[str] | None = None   # None：全部已译章节；给了就只做这些（要是已译章节）


class PublishIn(BaseModel):
    project: str = ''               # 第一次发布时用户确认过的项目名；以后不传（用记下的）


class TranslateIn(BaseModel):
    chapters: list[str]
    long: bool = True               # 翻完顺带做长难句（详情页的「同时解析长难句」）


def allowed_hosts() -> set[str]:
    extra = os.environ.get('READBUDDY_ALLOWED_HOSTS', '')
    return LOCAL_HOSTS | {h.strip().lower() for h in extra.split(',') if h.strip()}


def _hostname(host: str) -> str:
    host = host.strip().lower()
    if host.startswith('['):
        return host[:host.find(']') + 1]
    return host.rsplit(':', 1)[0] if host.count(':') == 1 else host


def _too_big() -> JSONResponse:
    return JSONResponse({'detail': f'文件超过 {MAX_UPLOAD // CHUNK} MB'}, status_code=413)


class _BodyTooLarge(Exception):
    pass


class UploadLimit:
    """POST /api/books 的请求体大小：Content-Length 超限直接 413（不读请求体）；
    没有 Content-Length（分块传输）时边收边数，超限立刻停下回 413。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] != 'POST' or scope['path'] != '/api/books':
            return await self.app(scope, receive, send)
        limit = MAX_UPLOAD + MULTIPART_SLACK
        length = dict(scope['headers']).get(b'content-length')
        if length is not None and (not length.isdigit() or int(length) > limit):
            return await _too_big()(scope, receive, send)
        seen, over, started = 0, False, False

        async def counting_receive():
            nonlocal seen, over
            msg = await receive()
            if msg['type'] == 'http.request':
                seen += len(msg.get('body', b''))
                if seen > limit:
                    over = True
                    raise _BodyTooLarge
            return msg

        async def guarded_send(msg):
            nonlocal started
            if over:                                 # 应用把读失败当成别的错误回了：丢掉，改回 413
                return
            started = started or msg['type'] == 'http.response.start'
            await send(msg)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except _BodyTooLarge:
            pass
        if over and not started:
            await _too_big()(scope, receive, send)


def create_app(data_dir, *, start_worker: bool = True, llm_factory=make_llm,
               settings_factory=LLMSettings.from_env, jev_factory=JevSettings.from_env, jev_transport=None,
               tts_factory=EdgeTTS, kokoro_factory=KokoroTTS.from_env, cf_factory=CFSettings.from_env, cf_transport=None,
               cf_sleep=time.sleep) -> FastAPI:
    """start_worker=False：不起后台线程（测试里用 app.state.jobs.run_pending() 同步执行任务）。
    kokoro_factory：返回 Kokoro 引擎，没配置 READBUDDY_KOKORO_URL 时返回 None（网页上就不出现 Kokoro 音色）。
    jev_transport / cf_transport：测试连接、发布时 Jev 和 Cloudflare 用的 httpx 传输层（测试里换成假的）。"""
    data = Path(data_dir)
    store = Store(data)
    store.mark_interrupted()                     # 上次没跑完的任务改成 interrupted，等用户点「继续」
    jobs = JobQueue(store, data, llm_factory=llm_factory, settings_factory=settings_factory, jev_factory=jev_factory,
                    tts_factory=tts_factory, kokoro_factory=kokoro_factory, cf_factory=cf_factory, cf_transport=cf_transport, cf_sleep=cf_sleep,
                    start=False)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_worker:
            jobs.start()
        yield
        jobs.close()

    app = FastAPI(title='书搭子', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.jobs, app.state.data = store, jobs, data
    app.add_middleware(UploadLimit)                # 先加的在里层：guard（Host / 请求头）先检查

    @app.middleware('http')
    async def guard(request: Request, call_next):
        if _hostname(request.headers.get('host', '')) not in allowed_hosts():
            return JSONResponse({'detail': '不认识的 Host（只允许本机访问，见 READBUDDY_ALLOWED_HOSTS）'}, status_code=403)
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return JSONResponse({'detail': '缺少请求头 X-Requested-With: readbuddy'}, status_code=403)
        resp = await call_next(request)
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('Referrer-Policy', 'no-referrer')
        return resp

    def meta_or_404(bid: str) -> dict:
        try:
            return store.read_meta(bid)
        except KeyError:
            raise HTTPException(404, '找不到这本书') from None

    def or_404(fn, bid: str):
        """书可能在处理请求的中途被删掉（KeyError）：回 404 而不是 500。"""
        try:
            return fn(bid)
        except KeyError:
            raise HTTPException(404, '找不到这本书') from None

    def status_of(bid: str, meta: dict) -> dict:
        return {'status': meta['status'], 'kind': meta.get('kind', ''), 'message': meta.get('message', ''),
                'progress': meta.get('progress') or {}, 'stopping': jobs.stopping(bid), 'position': jobs.position(bid),
                'done': len(meta.get('done', {})), 'total': meta.get('total', 0),
                'readable': (store.site_dir(bid) / 'index.html').is_file(), 'usage': meta.get('usage', {}),
                'audio': meta.get('audio') or {}, 'audio_stopping': jobs.stopping(bid, audio=True),
                'publish': meta.get('publish') or {}, 'publishing': jobs.publishing(bid),
                'publish_stale': publish_stale(bid, meta)}

    def publish_stale(bid: str, meta: dict) -> bool:
        """发布过、而且之后本地又有了新的译文或音频（book.json、site/audio/ 比上次发布新）。"""
        at = (meta.get('publish') or {}).get('at')
        return bool(at) and local_mtime(store.path(bid, 'book.json'), store.site_dir(bid)) > at

    def chapter_rows(meta: dict, pv: dict | None) -> list[dict]:
        """preview 的章节加 state（done/new）、pending（待补段落数）、long_done（标出的长难句句数，没做过为 None）。"""
        done, counts = meta.get('done', {}), meta.get('long_counts', {})
        have = set((meta.get('audio') or {}).get('have') or [])
        big = big_audio(store.site_dir(meta['id'])) if have else set()
        return [{**c, 'state': 'done' if c['id'] in done else 'new', 'pending': done.get(c['id'], 0),
                 'long_done': counts.get(c['id']), 'audio': c['id'] in have, 'audio_big': c['id'] in big}
                for c in (pv or {}).get('chapters', [])]

    def long_todo(meta: dict, pv: dict | None) -> list[str]:
        """可以补做长难句的章节（按书中顺序）：已翻译、还没做过长难句。"""
        return todo_of([c['id'] for c in (pv or {}).get('chapters', [])], meta.get('done', {}), meta.get('long_counts', {}))

    # ---------- 书架 ----------

    @app.get('/api/health')
    def health():
        return {'ok': True}

    @app.get('/api/books')
    def list_books():
        return [{'id': m['id'], 'title': m['title'], 'author': m['author'], 'status': m['status'],
                 'cover': f'/api/books/{m["id"]}/cover' if m.get('cover') else '', 'done': len(m.get('done', {})),
                 'total': m.get('total', 0), 'cost': m.get('usage', {}).get('cost', 0.0)} for m in store.list()]

    @app.post('/api/books', status_code=201)
    def upload(file: UploadFile):
        name = file.filename or ''
        if not name.lower().endswith('.epub'):
            raise HTTPException(400, '只接受 .epub 文件')
        tmp = store.root / f'.upload-{secrets.token_hex(8)}.part'
        try:
            size = 0
            with open(tmp, 'wb') as f:
                while chunk := file.file.read(CHUNK):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, f'文件超过 {MAX_UPLOAD // CHUNK} MB')
                    f.write(chunk)
            try:
                book, _ = extract(Epub.load(tmp))
            except EpubError as e:
                raise HTTPException(400, f'无法读取这本书：{e}') from None
            except Exception:
                log.exception('解析上传的 EPUB 出错：%s', name)
                raise HTTPException(400, '无法读取这本书：文件可能已损坏') from None
            if not book.chapters:
                raise HTTPException(400, '这本书里没有找到正文章节')
            meta = store.create(tmp, name)
        finally:
            tmp.unlink(missing_ok=True)
        if not jobs.submit_analyze(meta['id']):         # 队列已关闭（服务正在退出）
            store.delete(meta['id'])
            raise HTTPException(503, '服务正在关闭，请稍后再上传')
        return {'id': meta['id']}

    @app.get('/api/books/{bid}')
    def book_detail(bid: str):
        meta = meta_or_404(bid)
        pv = or_404(store.read_preview, bid)
        return {'meta': meta, 'preview': pv, 'chapters': chapter_rows(meta, pv), 'status': status_of(bid, meta)}

    @app.get('/api/books/{bid}/status')
    def book_status(bid: str):
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/translate', status_code=202)
    def translate(bid: str, body: TranslateIn):
        meta = meta_or_404(bid)
        pv = or_404(store.read_preview, bid)
        if pv is None and meta['status'] == 'error':
            raise HTTPException(409, '分析失败了，请先点「重新分析」')
        if pv is None or meta['status'] == 'preparing':
            raise HTTPException(409, '这本书还在分析，请稍等')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书已经在翻译或排队了')
        wanted = set(body.chapters)
        chosen = [c['id'] for c in pv['chapters'] if c['id'] in wanted]
        if not chosen or len(chosen) != len(wanted):
            raise HTTPException(400, '请至少选一章（章节编号要在本书的章节清单里）')
        if not jobs.submit_translate(bid, chosen, body.long):
            raise HTTPException(409, '这本书已经在排队或翻译中')
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/long', status_code=202)
    def long_job(bid: str):
        meta = meta_or_404(bid)
        pv = or_404(store.read_preview, bid)
        if pv is None or meta['status'] == 'preparing':
            raise HTTPException(409, '这本书还在分析，请稍等')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书已经在翻译或排队了')
        todo = long_todo(meta, pv)
        if not todo:
            raise HTTPException(409, '没有要补做的章节：已翻译的章节都做过长难句解析')
        if not jobs.submit_long(bid, todo):
            raise HTTPException(409, '这本书已经在排队或翻译中')
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/pause')
    def pause(bid: str):
        meta_or_404(bid)
        if jobs.pause(bid) == 'idle':
            raise HTTPException(409, '这本书没有进行中的任务')
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/resume', status_code=202)
    def resume(bid: str):
        meta_or_404(bid)
        if jobs.stopping(bid):
            raise HTTPException(409, '正在暂停（等这一批翻完），稍后再点「继续」')
        if not jobs.resume(bid):
            raise HTTPException(409, '这本书没有可以继续的任务')
        return status_of(bid, meta_or_404(bid))

    def book_voice(meta: dict) -> str:
        """没指定音色时用哪个：这本书用过的 → AI 推荐的 → 默认（和详情页下拉框默认选中的一致）。"""
        a = meta.get('audio') or {}
        return a.get('voice') or (a.get('suggest') or {}).get('voice') or default_voice()

    def kokoro_on() -> bool:
        return kokoro_factory() is not None

    def known_voice(voice: str, meta: dict) -> str:
        """网页只收列表里的音色、默认音色和这本书以前用过的音色（旧预设下架了也能接着用）。
        Kokoro 的音色要配置了 READBUDDY_KOKORO_URL 才收（以前用过也一样：没有服务合成不了）。"""
        if is_kokoro(voice) and not kokoro_on():
            raise HTTPException(400, f'{voice} 是 Kokoro 的音色，但没有配置 Kokoro 服务（READBUDDY_KOKORO_URL）')
        known = {v.id for v in voices(kokoro_on())}
        if voice not in known and voice not in (default_voice(), (meta.get('audio') or {}).get('voice')):
            raise HTTPException(400, '不认识的音色')
        return voice

    def load_book(bid: str, what: str) -> Book:
        path = or_404(lambda b: store.path(b, 'book.json'), bid)
        try:
            return Book.load(path)
        except (OSError, ValueError):
            raise HTTPException(409, f'至少翻译一章后才能{what}') from None

    @app.post('/api/books/{bid}/audio/suggest')
    def audio_suggest(bid: str):
        """AI 推荐音色（轻量模型一次调用，走缓存），结果记进 meta.audio.suggest，用量记进这本书的累计花费。"""
        meta_or_404(bid)
        book = load_book(bid, '推荐音色')
        try:
            llm = llm_factory(settings_factory(), data / 'llm-cache')
        except LLMError as e:
            raise HTTPException(502, f'大模型配置有问题：{e}') from None
        try:
            pick = suggest_voice(book, llm, kokoro=kokoro_on())
        except LLMError as e:
            raise HTTPException(502, f'大模型调用失败：{e}') from None
        finally:
            try:
                store.add_usage(bid, llm.usage.to_dict())
            except (KeyError, FileNotFoundError):
                pass                                # 书在请求中途被删了
        if pick is None:
            raise HTTPException(502, 'AI 没有给出可用的推荐，可以再试一次或自己试听挑选')
        jobs.set_audio(bid, suggest={'voice': pick[0], 'reason': pick[1]})
        return {'voice': pick[0], 'name': voice_name(pick[0]), 'reason': pick[1], 'cost': llm.usage.cost}

    @app.get('/api/books/{bid}/audio/preview')
    def audio_preview_route(bid: str, voice: str = ''):
        """试听：用这个音色读正文里的一句（几秒钟），返回 mp3。不进任务队列，翻译或生成朗读时也能试。"""
        meta = meta_or_404(bid)
        voice = known_voice(voice or book_voice(meta), meta)
        book = load_book(bid, '试听')
        try:
            blob = audio_preview(book, voice, data / 'tts-cache', engine=engine_for(voice, tts_factory, kokoro_factory))
        except TTSError as e:
            raise HTTPException(502, f'试听失败：{e}') from None
        return Response(blob, media_type='audio/mpeg', headers={'Cache-Control': 'no-store'})

    @app.post('/api/books/{bid}/audio', status_code=202)
    def audio_job(bid: str, body: AudioIn):
        meta = meta_or_404(bid)
        if not or_404(lambda b: (store.site_dir(b) / 'index.html').is_file() and store.path(b, 'book.json').is_file(), bid):
            raise HTTPException(409, '至少翻译一章后才能生成朗读')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书有任务在排队或进行中，等它做完再生成朗读')
        voice = known_voice(body.voice or book_voice(meta), meta)
        chapters = None
        if body.chapters is not None:
            done = meta.get('done', {})
            chapters = [c for c in dict.fromkeys(body.chapters) if c in done]
            if not chapters or len(chapters) != len(set(body.chapters)):
                raise HTTPException(400, '请在章节表里勾选至少一个已翻译的章节（未翻译的章节不能生成朗读）')
        try:
            ok = jobs.submit_audio(bid, voice, chapters)
        except TTSError as e:
            raise HTTPException(400, str(e)) from None
        if not ok:
            raise HTTPException(409, '这本书有任务在排队或进行中')
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/audio/stop')
    def audio_stop(bid: str):
        meta_or_404(bid)
        if jobs.stop_audio(bid) == 'idle':
            raise HTTPException(409, '没有正在生成的朗读')
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/audio/m4b', status_code=202)
    def audio_m4b_job(bid: str):
        meta = meta_or_404(bid)
        if not (meta.get('audio') or {}).get('chapters'):
            raise HTTPException(409, '还没有任何章节的音频，先生成朗读')
        if not has_ffmpeg():
            raise HTTPException(409, '服务器上没有 ffmpeg，合成不了 m4b')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书有任务在排队或进行中，等它做完再合成')
        if not jobs.submit_m4b(bid):
            raise HTTPException(409, '这本书有任务在排队或进行中')
        return status_of(bid, meta_or_404(bid))

    @app.get('/api/books/{bid}/audio.m4b')
    def audio_m4b(bid: str):
        meta_or_404(bid)
        p = or_404(lambda b: store.site_dir(b) / 'audio' / 'book.m4b', bid)
        if not p.is_file() or p.is_symlink():
            raise HTTPException(404, '还没有生成有声书')
        return FileResponse(p, media_type='audio/mp4', filename=f'{bid}.m4b')

    # ---------- 发布到 Cloudflare Pages ----------

    def fixed_project(meta: dict) -> str:
        """发布成功过的项目名（之后不能再改）；没发布成功过返回空串。"""
        pub = meta.get('publish') or {}
        return pub.get('project', '') if pub.get('at') else ''

    @app.get('/api/books/{bid}/publish/plan')
    def publish_plan_route(bid: str):
        """发布前的摘要（第一次发布的确认框用）：默认项目名、章数、带音频的章、跳过的音频、大小。"""
        meta = meta_or_404(bid)
        book = load_book(bid, '发布')
        p = publish_plan(book, or_404(store.site_dir, bid))
        fixed = fixed_project(meta)
        return {**p.to_dict(), 'size_text': fmt_size(p.size), 'project': fixed or default_project(bid),
                'fixed': bool(fixed), 'enabled': cf_factory().enabled, 'max_name': MAX_NAME,
                'skipped': [{**x, 'size_text': fmt_size(x['size'])} for x in p.skipped]}

    @app.post('/api/books/{bid}/publish', status_code=202)
    def publish_job(bid: str, body: PublishIn):
        meta = meta_or_404(bid)
        if not or_404(lambda b: (store.site_dir(b) / 'index.html').is_file() and store.path(b, 'book.json').is_file(), bid):
            raise HTTPException(409, '至少翻译一章后才能发布')
        cf = cf_factory()
        if not cf.enabled:
            raise HTTPException(409, f'没有配置 Cloudflare：请在 .env 里填 {"、".join(cf.missing)}，再重启服务')
        fixed = fixed_project(meta)
        name = body.project.strip() or fixed
        if fixed and name != fixed:
            raise HTTPException(400, f'这本书已经发布到项目 {fixed}，项目名不能再改')
        if not name:
            raise HTTPException(400, '第一次发布要先确认项目名')
        try:
            check_project(name)
        except PublishError as e:
            raise HTTPException(400, str(e)) from None
        if jobs.publishing(bid):
            raise HTTPException(409, '正在发布，请稍等')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书有任务在排队或进行中，等它做完再发布')
        if not jobs.submit_publish(bid, name):
            raise HTTPException(409, '这本书有任务在排队或进行中')
        return status_of(bid, meta_or_404(bid))

    @app.delete('/api/books/{bid}', status_code=204)
    def delete(bid: str):
        meta_or_404(bid)
        try:
            deleted = jobs.delete_if_idle(bid, store)      # 查忙不忙和删除在队列的同一把锁里
        except KeyError:
            raise HTTPException(404, '找不到这本书') from None
        if not deleted:
            if jobs.publishing(bid):
                raise HTTPException(409, '这本书正在发布，等发布完再删除')
            raise HTTPException(409, '这本书正在翻译或排队，请先暂停再删除')
        return Response(status_code=204)

    @app.get('/api/books/{bid}/download')
    def download(bid: str):
        meta_or_404(bid)
        blob = store.zip_site(bid)
        if blob is None:
            raise HTTPException(404, '还没有翻译好的章节')
        return Response(blob, media_type='application/zip',
                        headers={'Content-Disposition': f'attachment; filename="{bid}.zip"'})

    @app.get('/api/books/{bid}/cover')
    def cover(bid: str):
        meta_or_404(bid)
        p = or_404(store.cover, bid)
        if p is None:
            raise HTTPException(404, '没有封面')
        mime = {'.jpg': 'image/jpeg', '.png': 'image/png', '.gif': 'image/gif', '.webp': 'image/webp'}[p.suffix]
        return FileResponse(p, media_type=mime,
                            headers={'Cache-Control': 'max-age=86400', 'X-Content-Type-Options': 'nosniff'})

    # ---------- 阅读页（site/ 下的静态文件）----------

    @app.get('/book/{bid}/read')
    def read_root(bid: str):
        meta_or_404(bid)
        return RedirectResponse(f'/book/{bid}/read/', status_code=307)

    @app.get('/book/{bid}/read/{path:path}')
    def read(bid: str, path: str = ''):
        meta_or_404(bid)
        site = store.site_dir(bid)
        if not site.is_dir():
            raise HTTPException(404, '还没有翻译好的章节')
        if '\x00' in path:
            raise HTTPException(404, '没有这个文件')
        try:
            root = site.resolve()
            target = (site / (path or 'index.html')).resolve()
            if target.is_dir():
                target = (target / 'index.html').resolve()   # index.html 本身也可能是指向外面的软链接
        except (ValueError, OSError):
            raise HTTPException(404, '没有这个文件') from None
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(404, '没有这个文件')
        rel = target.relative_to(root).parts
        headers = {}
        if not ((len(rel) == 1 and PAGE_NAME.fullmatch(rel[0])) or (len(rel) == 2 and rel[0] in ('assets', 'audio'))):
            headers = {'Content-Security-Policy': 'sandbox', 'X-Content-Type-Options': 'nosniff'}   # 书里带的文件不当网页跑
        return FileResponse(target, headers=headers)

    # ---------- 页面 ----------

    @app.get('/', response_class=HTMLResponse)
    def shelf_page():
        return pages.shelf_page(list_books())

    @app.get('/book/{bid}', response_class=HTMLResponse)
    def book_page(bid: str):
        try:
            meta = meta_or_404(bid)
            try:
                pv = store.read_preview(bid)
            except KeyError:
                raise
            except Exception:            # 预览文件读不了：当作没有预览（页面显示分析失败，可重新分析）
                pv = None
            return pages.book_page({'meta': meta, 'preview': pv, 'chapters': chapter_rows(meta, pv),
                                    'status': status_of(bid, meta), 'long_todo': long_todo(meta, pv),
                                    'voices': voices(kokoro_on()), 'default_voice': default_voice(),
                                    'cloudflare': {'enabled': cf_factory().enabled, 'missing': cf_factory().missing}})
        except (HTTPException, KeyError):
            return HTMLResponse(pages.not_found_page(), status_code=404)

    @app.get('/settings', response_class=HTMLResponse)
    def settings_page():
        return pages.settings_page(get_settings())

    @app.get('/static/{name}')
    def static(name: str):
        if name not in STATIC:
            raise HTTPException(404, '没有这个文件')
        text = resources.files('readbuddy').joinpath('web', 'assets', name).read_text(encoding='utf-8')
        return Response(text, media_type=STATIC[name], headers={'Cache-Control': 'no-cache'})

    # ---------- 设置 ----------

    @app.get('/api/settings')
    def get_settings():
        db = data / 'ecdict.db'
        ok, legacy = db.exists(), False
        if ok:
            try:
                dic = Dictionary(db)
                try:
                    legacy = dic.legacy
                finally:
                    dic.close()
            except Exception:                        # 词库文件坏了：当作没有，提示重建
                log.exception('打不开词库 %s', db)
                ok = False
        out = {'dict': {'ecdict': ok, 'legacy': legacy, 'needs_rebuild': legacy or not ok,
                        'phrase_list': (data / 'phrase-list.tsv').exists(), 'cefrj': (data / 'cefrj.csv').exists()},
               'rebuild': dict(jobs.dict_status)}
        cf = cf_factory()
        out['cloudflare'] = {'enabled': cf.enabled, 'missing': cf.missing}     # 不露令牌和账号 ID
        j = jev_factory()
        out['jev'] = {'enabled': j.enabled, 'model': j.model, 'host': j.host}    # 只露模型名和主机名
        try:
            s = settings_factory()
        except LLMError as e:
            return {**out, 'error': str(e)}
        return {**out, 'provider': s.provider, 'model_heavy': s.model_heavy, 'model_light': s.model_light,
                'host': urlparse(s.effective_base_url).hostname or '', 'has_credentials': s.has_credentials}

    @app.post('/api/settings/test')
    def test_connection():
        j = jev_factory()
        jev = jev_ping(j, jev_transport) if j.enabled else None       # 配置了 Jev 时一起测
        try:
            s = settings_factory()
        except LLMError as e:
            ok, message = False, str(e)
        else:
            try:
                ok, message = ping(s, llm_factory, host_only=True)
            except LLMError as e:
                ok, message = False, str(e)
            host = urlparse(s.effective_base_url).hostname or ''
            message = message.replace(s.effective_base_url, host)       # 地址只露主机名（同设置页）
        if jev is not None:
            ok, message = ok and jev[0], f'{message}；{jev[1]}'
        return {'ok': ok, 'message': message}

    @app.post('/api/settings/test-cloudflare')
    def test_cloudflare():
        cf = cf_factory()
        if not cf.enabled:
            return {'ok': False, 'message': f'没有配置：请在 .env 里填 {"、".join(cf.missing)}'}
        try:
            with Pages(cf, transport=cf_transport, retries=1) as api:
                n = api.verify()
        except PublishError as e:
            return {'ok': False, 'message': f'连接失败：{e}'}
        return {'ok': True, 'message': f'连接正常：账号下有 {n} 个 Pages 项目'}

    @app.post('/api/settings/rebuild-dict', status_code=202)
    def rebuild_dict():
        if not jobs.submit_rebuild_dict():
            raise HTTPException(409, '词库正在重建')
        return dict(jobs.dict_status)

    return app
