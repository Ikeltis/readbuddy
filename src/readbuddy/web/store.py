"""书架存储：每本书一个目录 data/books/<编号>/。

    source.epub     原书（上传后不再改动）
    meta.json       书名、作者、封面文件名、上传时间、累计用量、各章翻译情况、最近一次任务的状态和进度
    preview.json    全书分析的结果（章节清单、单章预估费用、解析信息），pipeline.preview 生成
    book.json       已翻译的章节（pipeline.run 写）
    site/           阅读页（pipeline.run 整个重新生成）；site/audio/ 是朗读（重新生成时带过去；打包 zip 时默认不带，选「含朗读」才带）
    cover.<扩展名>   封面图（能找到才有）
    （发布到 Cloudflare Pages 的状态在 meta.json 的 publish 里，见 web/jobs.py）

编号只允许 [a-z0-9-]（由书名或文件名生成，不直接用用户给的文件名当路径），所有路径都先校验编号。
meta.json 的读改写都在锁里做，写入用「临时文件 + 替换」，后台任务线程和请求线程可以同时用。
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

from ..cli import slugify
from ..epub import NS, Epub

ID_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$')
MAX_ID = 60
COVER_TYPES = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'image/webp': 'webp'}   # 不收 SVG（可带脚本）
BUSY = ('queued', 'preparing', 'running')         # 后台任务还没结束（重启后改成 interrupted）


def find_cover(ep: Epub) -> tuple[str, bytes] | None:
    """封面：先找 OPF 里 properties 含 cover-image 的图片，再找 EPUB 2 的 <meta name="cover">；都没有返回 None。"""
    items = [i for i in ep.manifest() if i.media_type in COVER_TYPES and i.path in ep.files]
    hit = next((i for i in items if 'cover-image' in i.properties), None)
    if hit is None:
        meta = ep.opf.find("opf:metadata/opf:meta[@name='cover']", NS)
        cid = meta.get('content') if meta is not None else None
        hit = next((i for i in items if cid and i.id == cid), None)
    return (COVER_TYPES[hit.media_type], ep.files[hit.path]) if hit is not None else None


def new_meta(bid: str, title: str, author: str, filename: str, cover: str) -> dict:
    return {'id': bid, 'title': title, 'author': author, 'filename': filename, 'cover': cover,
            'created': time.time(), 'status': 'preparing', 'kind': 'analyze', 'message': '',
            'chapters': [],               # 最近一次翻译任务还没翻完的章节 id（继续时用）
            'progress': {},               # 最近一次任务的进度（pipeline.run 的 progress 事件）
            'done': {},                   # 已翻译的章节：章 id → 待补段落数
            'total': 0,                   # 全书章节数（分析完填）
            'usage': {'calls': 0, 'input_tokens': 0, 'output_tokens': 0, 'cost': 0.0}}


class Store:
    def __init__(self, data_dir):
        self.root = Path(data_dir) / 'books'
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # ---------- 路径 ----------

    def path(self, bid: str, name: str = '') -> Path:
        """书目录（或其中的文件）。编号不合法时抛 KeyError；name 只由程序给出，不接受用户输入。"""
        if not isinstance(bid, str) or not ID_RE.fullmatch(bid):
            raise KeyError(bid)
        return self.root / bid / name if name else self.root / bid

    def exists(self, bid: str) -> bool:
        try:
            return self.path(bid, 'meta.json').exists()
        except KeyError:
            return False

    def new_id(self, title: str, filename: str) -> str:
        """书名的 slug（书名全是中文等时用文件名，再不行用 book），截到 60 字符；重名加 -2、-3……
        建好空目录占住编号（调用方要在同一把锁里写 meta）。"""
        base = ''
        for name in (title, Path(filename or '').stem):
            s = slugify(name)
            if s != 'book':
                base = s
                break
        base = (base or 'book')[:MAX_ID].strip('-') or 'book'
        with self._lock:
            bid, n = base, 1
            while (self.root / bid).exists():
                n += 1
                bid = f'{base}-{n}'
            (self.root / bid).mkdir()
            return bid

    # ---------- 新书 ----------

    def create(self, tmp_epub: Path, filename: str) -> dict:
        """tmp_epub：已经存到 books/ 下的临时文件（调用方已用 Epub.load 和 extract 校验过）。
        移成 source.epub、抽出封面、写 meta.json，返回 meta。"""
        ep = Epub.load(tmp_epub)
        with self._lock:
            bid = self.new_id(ep.title, filename)
            try:
                os.replace(tmp_epub, self.path(bid, 'source.epub'))
                cover = ''
                found = find_cover(ep)
                if found:
                    cover = f'cover.{found[0]}'
                    self.path(bid, cover).write_bytes(found[1])
                clean = re.sub(r'[\x00-\x1f/\\]', '_', os.path.basename(filename or 'book.epub'))[:200]
                meta = new_meta(bid, ep.title or Path(clean).stem, ep.author, clean, cover)
                self.write_meta(bid, meta)
                return meta
            except BaseException:
                shutil.rmtree(self.path(bid), ignore_errors=True)
                Path(tmp_epub).unlink(missing_ok=True)
                raise

    # ---------- meta.json / JSON 文件 ----------

    def _write_json(self, path: Path, obj) -> None:
        tmp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)

    def read_meta(self, bid: str) -> dict:
        """读 meta.json；书不存在时抛 KeyError。"""
        p = self.path(bid, 'meta.json')
        with self._lock:
            try:
                return json.loads(p.read_text(encoding='utf-8'))
            except FileNotFoundError:
                raise KeyError(bid) from None

    def write_meta(self, bid: str, meta: dict) -> None:
        with self._lock:
            self._write_json(self.path(bid, 'meta.json'), meta)

    def update(self, bid: str, **kw) -> dict:
        """在锁里读、改、写 meta.json，返回改后的 meta。"""
        with self._lock:
            meta = self.read_meta(bid)
            meta.update(kw)
            self.write_meta(bid, meta)
            return meta

    def add_usage(self, bid: str, usage: dict) -> dict:
        """把一次任务的用量累加进 meta.json。"""
        with self._lock:
            meta = self.read_meta(bid)
            u = meta.setdefault('usage', {})
            for k in ('calls', 'input_tokens', 'output_tokens', 'cost'):
                u[k] = round(u.get(k, 0) + usage.get(k, 0), 6)
            self.write_meta(bid, meta)
            return meta

    def read_preview(self, bid: str) -> dict | None:
        p = self.path(bid, 'preview.json')
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            return None

    def write_preview(self, bid: str, preview: dict) -> None:
        with self._lock:
            self._write_json(self.path(bid, 'preview.json'), preview)

    def list(self) -> list[dict]:
        """所有书的 meta，新上传的在前。读不了的目录跳过。"""
        out = []
        for d in self.root.iterdir():
            if d.is_dir() and ID_RE.fullmatch(d.name):
                try:
                    out.append(self.read_meta(d.name))
                except (KeyError, ValueError, OSError):
                    continue
        return sorted(out, key=lambda m: m.get('created', 0), reverse=True)

    def mark_interrupted(self) -> list[str]:
        """服务启动时调用：状态还是「排队 / 分析 / 翻译中」的书都改成 interrupted，返回这些编号。"""
        hit = []
        for m in self.list():
            if m.get('status') in BUSY:
                self.update(m['id'], status='interrupted', message='服务重启时任务还没完成，点「继续」接着做')
                hit.append(m['id'])
            a = dict(m.get('audio') or {})
            if a.get('state') in ('queued', 'running'):
                a.update(state='interrupted', message='服务重启时朗读还没生成完，再点「生成」会接着做')
            if a.get('m4b_state') in ('queued', 'running'):
                a.update(m4b_state='error', m4b_message='服务重启时 m4b 还没合成完，再点一次「合成整本 m4b」')
            if a != (m.get('audio') or {}):
                self.update(m['id'], audio=a)
                hit.append(m['id'])
            pub = m.get('publish') or {}
            if pub.get('state') == 'running':
                self.update(m['id'], publish={**pub, 'state': 'error', 'progress': {},
                                              'message': '服务重启时发布还没完成，再点一次「发布」'})
                hit.append(m['id'])
        return hit

    # ---------- 删除、封面、打包 ----------

    def delete(self, bid: str) -> None:
        with self._lock:
            d = self.path(bid)
            if d.is_symlink() or not d.is_dir():
                raise KeyError(bid)
            shutil.rmtree(d)

    def cover(self, bid: str) -> Path | None:
        name = self.read_meta(bid).get('cover', '')
        if not re.fullmatch(r'cover\.(jpg|png|gif|webp)', name or ''):
            return None
        p = self.path(bid, name)
        return p if p.is_file() and not p.is_symlink() else None

    def site_dir(self, bid: str) -> Path:
        return self.path(bid, 'site')

    def zip_site(self, bid: str, audio: bool = False) -> bytes | None:
        """write_site_zip 的内存版（测试用）；还没有阅读页时返回 None。"""
        buf = io.BytesIO()
        return buf.getvalue() if self.write_site_zip(bid, buf, audio) else None

    def write_site_zip(self, bid: str, fp, audio: bool = False) -> bool:
        """site/ 打包成 zip 写进 fp（包里的顶层目录是编号），不跟随软链接；还没有阅读页时什么都不写、返回 False。
        audio=False 不带朗读（audio/）；audio=True 带上每章成对的 <章>.js 和 <章>.mp3（mp3 不再压缩），
        不带整本 book.m4b 和写到一半的临时文件。解开后用 file:// 打开，有音频的章节照常能「朗读」。"""
        site = self.site_dir(bid)
        if self.path(bid).is_symlink() or site.is_symlink() or not (site / 'index.html').is_file():
            return False
        with zipfile.ZipFile(fp, 'w', zipfile.ZIP_DEFLATED) as z:
            def put(full: str, compress: int = zipfile.ZIP_DEFLATED):
                if os.path.islink(full) or not os.path.isfile(full):
                    return
                try:
                    z.write(full, f'{bid}/{os.path.relpath(full, site)}', compress_type=compress)
                except FileNotFoundError:
                    pass

            for dirpath, dirnames, filenames in os.walk(site, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))
                                     and not (dirpath == str(site) and d == 'audio'))
                for f in sorted(filenames):
                    put(os.path.join(dirpath, f))
            adir = site / 'audio'
            if audio and adir.is_dir() and not adir.is_symlink():
                for js in sorted(adir.glob('*.js')):
                    mp3 = js.with_suffix('.mp3')
                    if js.is_file() and mp3.is_file():          # 只带成对的，和 audio.has_audio 一致
                        put(str(js))
                        put(str(mp3), zipfile.ZIP_STORED)
        return True
