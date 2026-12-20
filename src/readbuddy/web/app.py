"""网页后端（FastAPI）：JSON 接口、阅读页静态文件。启动：python -m readbuddy serve（默认 127.0.0.1:8781）。

没有登录，只靠「只监听本机」保护，另外加两道便宜的防线：
- Host 头只认本机名（防 DNS 重绑定），其他名字要写进 READBUDDY_ALLOWED_HOSTS（逗号分隔）；
- 会改东西的请求（POST/DELETE）必须带 X-Requested-With: readbuddy（别的网站的页面发不出这个头，防跨站请求）。
"""
from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from ..ecdict import Dictionary
from ..epub import Epub, EpubError
from ..extract import extract
from ..llm import LLMError, LLMSettings, make_llm
from ..pipeline import ping
from .jobs import JobQueue
from .store import BUSY, Store

MAX_UPLOAD = 200 * 1024 * 1024
CHUNK = 1024 * 1024
CSRF_HEADER = 'x-requested-with'
CSRF_VALUE = 'readbuddy'
LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1', '[::1]'}


class TranslateIn(BaseModel):
    chapters: list[str]


def allowed_hosts() -> set[str]:
    extra = os.environ.get('READBUDDY_ALLOWED_HOSTS', '')
    return LOCAL_HOSTS | {h.strip().lower() for h in extra.split(',') if h.strip()}


def _hostname(host: str) -> str:
    host = host.strip().lower()
    if host.startswith('['):
        return host[:host.find(']') + 1]
    return host.rsplit(':', 1)[0] if host.count(':') == 1 else host


def create_app(data_dir, *, start_worker: bool = True, llm_factory=make_llm,
               settings_factory=LLMSettings.from_env) -> FastAPI:
    """start_worker=False：不起后台线程（测试里用 app.state.jobs.run_pending() 同步执行任务）。"""
    data = Path(data_dir)
    store = Store(data)
    store.mark_interrupted()                     # 上次没跑完的任务改成 interrupted，等用户点「继续」
    jobs = JobQueue(store, data, llm_factory=llm_factory, settings_factory=settings_factory, start=False)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_worker:
            jobs.start()
        yield
        jobs.close()

    app = FastAPI(title='书搭子', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.jobs, app.state.data = store, jobs, data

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

    def status_of(bid: str, meta: dict) -> dict:
        return {'status': meta['status'], 'kind': meta.get('kind', ''), 'message': meta.get('message', ''),
                'progress': meta.get('progress') or {}, 'stopping': jobs.stopping(bid), 'position': jobs.position(bid),
                'done': len(meta.get('done', {})), 'total': meta.get('total', 0),
                'readable': (store.site_dir(bid) / 'index.html').is_file(), 'usage': meta.get('usage', {})}

    def chapter_rows(meta: dict, pv: dict | None) -> list[dict]:
        done = meta.get('done', {})
        return [{**c, 'state': 'done' if c['id'] in done else 'new', 'pending': done.get(c['id'], 0)}
                for c in (pv or {}).get('chapters', [])]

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
    def upload(request: Request, file: UploadFile):
        if int(request.headers.get('content-length') or 0) > MAX_UPLOAD + CHUNK:
            raise HTTPException(413, f'文件超过 {MAX_UPLOAD // CHUNK} MB')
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
        pv = store.read_preview(bid)
        return {'meta': meta, 'preview': pv, 'chapters': chapter_rows(meta, pv), 'status': status_of(bid, meta)}

    @app.get('/api/books/{bid}/status')
    def book_status(bid: str):
        return status_of(bid, meta_or_404(bid))

    @app.post('/api/books/{bid}/translate', status_code=202)
    def translate(bid: str, body: TranslateIn):
        meta = meta_or_404(bid)
        pv = store.read_preview(bid)
        if pv is None or meta['status'] == 'preparing':
            raise HTTPException(409, '这本书还在分析，请稍等')
        if jobs.busy(bid):
            raise HTTPException(409, '这本书已经在翻译或排队了')
        wanted = set(body.chapters)
        chosen = [c['id'] for c in pv['chapters'] if c['id'] in wanted]
        if not chosen or len(chosen) != len(wanted):
            raise HTTPException(400, '请至少选一章（章节编号要在本书的章节清单里）')
        if not jobs.submit_translate(bid, chosen):
            raise HTTPException(409, '这本书已经在排队或翻译中')
        return status_of(bid, store.read_meta(bid))

    @app.post('/api/books/{bid}/pause')
    def pause(bid: str):
        meta_or_404(bid)
        if jobs.pause(bid) == 'idle':
            raise HTTPException(409, '这本书没有进行中的任务')
        return status_of(bid, store.read_meta(bid))

    @app.post('/api/books/{bid}/resume', status_code=202)
    def resume(bid: str):
        meta_or_404(bid)
        if jobs.stopping(bid):
            raise HTTPException(409, '正在暂停（等这一批翻完），稍后再点「继续」')
        if not jobs.resume(bid):
            raise HTTPException(409, '这本书没有可以继续的任务')
        return status_of(bid, store.read_meta(bid))

    @app.delete('/api/books/{bid}', status_code=204)
    def delete(bid: str):
        meta = meta_or_404(bid)
        if jobs.busy(bid) or meta.get('status') in BUSY:
            raise HTTPException(409, '这本书正在翻译或排队，请先暂停再删除')
        try:
            store.delete(bid)
        except KeyError:
            raise HTTPException(404, '找不到这本书') from None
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
        p = store.cover(bid)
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
        root = site.resolve()
        target = (site / (path or 'index.html')).resolve()
        if target.is_dir():
            target = target / 'index.html'
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(404, '没有这个文件')
        return FileResponse(target)

    # ---------- 设置 ----------

    @app.get('/api/settings')
    def get_settings():
        db = data / 'ecdict.db'
        legacy = False
        if db.exists():
            dic = Dictionary(db)
            legacy = dic.legacy
            dic.close()
        out = {'dict': {'ecdict': db.exists(), 'legacy': legacy, 'phrase_list': (data / 'phrase-list.tsv').exists()},
               'rebuild': dict(jobs.dict_status)}
        try:
            s = settings_factory()
        except LLMError as e:
            return {**out, 'error': str(e)}
        return {**out, 'provider': s.provider, 'model_heavy': s.model_heavy, 'model_light': s.model_light,
                'host': urlparse(s.effective_base_url).hostname or '', 'has_credentials': s.has_credentials}

    @app.post('/api/settings/test')
    def test_connection():
        try:
            ok, message = ping(settings_factory(), llm_factory)
        except LLMError as e:
            ok, message = False, str(e)
        return {'ok': ok, 'message': message}

    @app.post('/api/settings/rebuild-dict', status_code=202)
    def rebuild_dict():
        if not jobs.submit_rebuild_dict():
            raise HTTPException(409, '词库正在重建')
        return dict(jobs.dict_status)

    return app
