"""后台任务队列：两条先进先出的队列，各一个工作线程——
- 主队列：分析、翻译、补做长难句、重建词库，同一时间只做一件；
- 有声队列：生成朗读、合成 m4b，同一时间只做一本（Kokoro 本地合成很慢，不能挡住别的书翻译）。
同一本书同一时间只能有一个任务（不管在哪条队列）：翻译和生成朗读都要重写阅读页，不能同时做。

书的状态（meta.json 的 status）：
- preparing：分析中（上传后的分析任务，或翻译任务开头重新跑一遍 prepare）；
- queued：翻译任务在排队；running：翻译中；
- ready：分析完、还没翻译；done：这次选的章节都翻完了；paused：已暂停；
- error：出错（message 是中文原因）；interrupted：服务重启时任务还没跑完。
kind 是最近一次任务的种类（analyze / translate / long），「继续」按它重新入队；翻译任务在长难句阶段被暂停时
kind 改成 long、chapters 是还没做长难句的章节，「继续」只补做长难句。
meta.json 的 long_counts 是做过长难句的章节：章 id → 标出的句数；with_long 是最近一次翻译任务要不要顺带做长难句。

进度（pipeline.run 的 progress 事件）写进 meta.json 的 progress，网页每 2 秒读一次。

生成朗读（kind=audio）不动上面的 status，单独记在 meta.json 的 audio 里：
state（queued / running / done / stopped / error / interrupted）、message、progress、voice、
chapters（有音频的章数）、have（有音频的章 id）、dur（总秒数）、m4b（有没有整本 m4b）。停下后再点「生成」接着做（按段缓存）。
合成整本 m4b（kind=m4b）是单独的任务，状态在 audio.m4b_state（queued / running / error）和 audio.m4b_message。
发布到 Cloudflare Pages（kind=publish）不进队列：单独起一个线程马上做（只读本地文件，几分钟内做完）；
这本书有任务在排队或进行中时不让发布，发布中这本书也不能开始别的任务、不能删除。
状态记在 meta.json 的 publish：project、url、deployment_url、at（上次成功发布的时间）、state（running / done / error）、
message、progress、skipped（音频太大没带的章）、files、uploaded、created（为这本书建的项目，第一次发布失败后重试时认它）。
测试里用 JobQueue(start=False) + run_pending() 在当前线程同步执行，不留线程（发布也一样）。
"""
from __future__ import annotations

import shutil
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..audio import EdgeTTS, KokoroTTS, TTSError, build_audio, check_voice, engine_for, make_m4b, read_manifest
from ..ecdict import Dictionary, fetch, fetch_cefrj
from ..epub import EpubError
from ..jev import JevSettings, make_judge
from ..llm import LLMError, LLMSettings, make_llm
from ..phrases import fetch_list
from ..pipeline import SHELF_HREF, prepare, preview, run, run_long, usage_of
from ..publish import CFSettings, PublishError, publish
from ..model import Book
from ..render import render_book
from .store import BUSY, Store

RESUMABLE = ('paused', 'interrupted', 'error')
AUDIO_BUSY = ('queued', 'running')
AUDIO_KINDS = ('audio', 'm4b')       # 朗读相关的任务：状态记在 meta.audio，「暂停 / 继续」不管它们；走有声队列
MAIN, AUDIO = 'main', 'audio'        # 两条队列
DICT_JOB = ''                       # 重建词库任务的 book_id
NO_DICT = '还没有词库：请在「设置」里点「重建词库」'


def done_map(book: Book) -> dict[str, int]:
    """已翻译的章节：章 id → 待补段落数。"""
    return {ch.id: sum(1 for p in ch.paras if p.status == 'pending') for ch in book.chapters}


class NoDictionary(Exception):
    """词库文件没有或打不开。"""


@dataclass
class Job:
    book_id: str                    # 重建词库时为 DICT_JOB
    kind: str                       # analyze / translate / long / audio / m4b / rebuild-dict
    chapters: list[str] = field(default_factory=list)
    long: bool = False              # translate：翻完顺带做长难句
    voice: str = ''                 # audio：音色
    subset: bool = False            # audio：只做 chapters 里的章（False = 全部已译章节）
    project: str = ''               # publish：Pages 项目名
    stop: threading.Event = field(default_factory=threading.Event)


def lane_of(job: Job) -> str:
    return AUDIO if job.kind in AUDIO_KINDS else MAIN


@dataclass
class Lane:
    """一条队列：排队的任务、正在做的任务、工作线程。"""
    name: str
    queue: deque[Job] = field(default_factory=deque)
    current: Job | None = None
    thread: threading.Thread | None = None


class JobQueue:
    def __init__(self, store: Store, data_dir, *, llm_factory: Callable = make_llm,
                 settings_factory: Callable[[], LLMSettings] = LLMSettings.from_env,
                 jev_factory: Callable[[], JevSettings] = JevSettings.from_env, tts_factory: Callable = EdgeTTS,
                 kokoro_factory: Callable = KokoroTTS.from_env,
                 cf_factory: Callable[[], CFSettings] = CFSettings.from_env, cf_transport=None,
                 cf_sleep: Callable[[float], None] = time.sleep, start: bool = True):
        self.store, self.data = store, Path(data_dir)
        self.llm_factory, self.settings_factory, self.jev_factory = llm_factory, settings_factory, jev_factory
        self.tts_factory, self.kokoro_factory = tts_factory, kokoro_factory     # edge / Kokoro（没配置时返回 None）
        self.cf_factory, self.cf_transport, self.cf_sleep = cf_factory, cf_transport, cf_sleep
        self._publishing: set[str] = set()          # 正在发布的书（不在队列里，单独的线程）
        self._side: deque[Job] = deque()            # 工作线程还没起时提交的发布（测试里 run_pending 做）
        self._cv = threading.Condition()
        self._lanes = {MAIN: Lane(MAIN), AUDIO: Lane(AUDIO)}
        self._closed = False
        self._started = False
        self.dict_status = {'state': 'idle', 'message': ''}      # 重建词库：idle / queued / running / done / error
        if start:
            self.start()

    # ---------- 线程 ----------

    def start(self) -> None:
        if self._closed:
            return
        for lane in self._lanes.values():
            if lane.thread is None:
                lane.thread = threading.Thread(target=self._loop, args=(lane,), name=f'readbuddy-{lane.name}',
                                               daemon=True)
                lane.thread.start()
        self._started = True
        with self._cv:
            while self._side:
                self._spawn_publish(self._side.popleft())

    def close(self, timeout: float = 30) -> None:
        """停下工作线程：正在翻译的任务按「暂停」处理（当前这一批翻完就停），正在生成的朗读按「停止」处理。"""
        with self._cv:
            self._closed = True
            for lane in self._lanes.values():
                if lane.current is not None:
                    lane.current.stop.set()
            self._cv.notify_all()
        deadline = time.monotonic() + timeout
        for lane in self._lanes.values():
            if lane.thread is not None:
                lane.thread.join(max(0.0, deadline - time.monotonic()))
                if not lane.thread.is_alive():
                    lane.thread = None      # 超时没停下就保留引用：不能再起第二个工作线程

    def _loop(self, lane: Lane) -> None:
        while True:
            with self._cv:
                while not lane.queue and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                job = lane.queue.popleft()
                lane.current = job
            self._run_job(lane, job)

    def _run_job(self, lane: Lane, job: Job) -> None:
        try:
            self._execute(job)
        except Exception as e:  # noqa: BLE001  工作线程不能死：记下来，能标错就标错
            traceback.print_exc()
            if job.book_id == DICT_JOB:
                with self._cv:
                    self.dict_status = {'state': 'error', 'message': str(e)}
            else:
                self._fail(job, f'处理失败：{type(e).__name__}: {e}')
        finally:
            with self._cv:
                lane.current = None

    def run_pending(self) -> None:
        """在当前线程里把两条队列里的任务（和待做的发布）做完：先发布，再主队列，再有声队列
        （测试用；不和工作线程同时用）。"""
        while True:
            with self._cv:
                pub = self._side.popleft() if self._side else None
                lane = job = None
                if pub is None:
                    lane = next((ln for ln in self._lanes.values() if ln.queue), None)
                    if lane is None:
                        return
                    job = lane.queue.popleft()
                    lane.current = job
            if pub is not None:
                self._run_publish(pub)
            else:
                self._run_job(lane, job)

    # ---------- 入队、暂停、继续 ----------

    def _push(self, job: Job) -> bool:
        """入队；已关闭时拒绝。调用方要在同一个 with self._cv 里先查 busy（Condition 的锁可重入）。"""
        with self._cv:
            if self._closed:
                return False
            self._lanes[lane_of(job)].queue.append(job)
            self._cv.notify_all()
            return True

    def _busy_locked(self, bid: str) -> bool:
        return bid in self._publishing or any(
            (ln.current is not None and ln.current.book_id == bid) or any(j.book_id == bid for j in ln.queue)
            for ln in self._lanes.values())

    def publishing(self, bid: str) -> bool:
        with self._cv:
            return bid in self._publishing

    def busy(self, bid: str) -> bool:
        """这本书有任务在排队或正在做。"""
        with self._cv:
            return self._busy_locked(bid)

    def position(self, bid: str, audio: bool = False) -> int:
        """在它那条队列里排第几个（0 = 正在做或不在队列里）。audio：看有声队列；否则看主队列。"""
        lane = self._lanes[AUDIO if audio else MAIN]
        with self._cv:
            for i, j in enumerate(lane.queue, 1):
                if j.book_id == bid:
                    return i + (lane.current is not None)
            return 0

    def stopping(self, bid: str, audio: bool = False) -> bool:
        """正在做的任务收到了停止信号还没停下。audio：只看朗读任务；否则只看其他任务。"""
        with self._cv:
            c = self._lanes[AUDIO if audio else MAIN].current
            return c is not None and c.book_id == bid and c.stop.is_set()

    def delete_if_idle(self, bid: str, store: Store) -> bool:
        """这本书没有任务、状态也不是进行中时删掉它，返回 True；忙时不删，返回 False。书不存在抛 KeyError。
        查忙和删除都在队列锁里：中间不会有任务插进来。"""
        with self._cv:
            if self._busy_locked(bid) or store.read_meta(bid).get('status') in BUSY:
                return False
            store.delete(bid)
            return True

    def submit_analyze(self, bid: str) -> bool:
        """分析入队；这本书已在排队/进行中或队列已关闭时返回 False（不改 meta）。"""
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self.store.update(bid, status='preparing', kind='analyze', message='', progress={})
            return self._push(Job(bid, 'analyze'))

    def submit_translate(self, bid: str, chapters: list[str], long: bool = True) -> bool:
        """翻译入队（long：翻完顺带做长难句）；返回值同 submit_analyze。"""
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self.store.update(bid, status='queued', kind='translate', chapters=list(chapters), with_long=long,
                              message='', progress={})
            return self._push(Job(bid, 'translate', list(chapters), long=long))

    def submit_long(self, bid: str, chapters: list[str]) -> bool:
        """补做长难句入队（chapters：已翻译、还没做过长难句的章节）；返回值同 submit_analyze。"""
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self.store.update(bid, status='queued', kind='long', chapters=list(chapters), message='', progress={})
            return self._push(Job(bid, 'long', list(chapters)))

    def submit_rebuild_dict(self) -> bool:
        """重建词库入队；已经在排队或正在做时返回 False。"""
        with self._cv:
            if self._closed or self.dict_status['state'] in ('queued', 'running'):
                return False
            self.dict_status = {'state': 'queued', 'message': ''}
            return self._push(Job(DICT_JOB, 'rebuild-dict'))

    def pause(self, bid: str) -> str:
        """排队中的任务直接取消（状态 paused）；正在做的任务设置停止标志，等当前这一批翻完再变成 paused。
        返回 'paused'、'stopping' 或 'idle'（没有任务）。
        分析任务不能暂停（一步做完，没有批次可停），正在做的分析也返回 'idle'。"""
        lane = self._lanes[MAIN]                                        # 朗读任务用 stop_audio
        with self._cv:
            for j in list(lane.queue):
                if j.book_id == bid:
                    lane.queue.remove(j)
                    self.store.update(bid, status='paused', message='')
                    return 'paused'
            c = lane.current
            if c is not None and c.book_id == bid and c.kind in ('translate', 'long'):
                c.stop.set()
                return 'stopping'
        return 'idle'

    def submit_audio(self, bid: str, voice: str, chapters: list[str] | None = None) -> bool:
        """生成朗读入队（chapters 为 None：全部已译章节）；这本书有任务在排队或进行中、队列已关闭时返回 False。"""
        check_voice(voice)
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self.set_audio(bid, state='queued', message='', progress={}, voice=voice)
            return self._push(Job(bid, 'audio', list(chapters or []), voice=voice, subset=chapters is not None))

    def submit_m4b(self, bid: str) -> bool:
        """合成整本 m4b 入队；返回值同 submit_audio。"""
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self.set_audio(bid, m4b_state='queued', m4b_message='')
            return self._push(Job(bid, 'm4b'))

    def stop_audio(self, bid: str) -> str:
        """排队中的朗读任务直接取消；正在做的设置停止标志（做完手上这几段就停）。返回 'stopped'、'stopping' 或 'idle'。"""
        lane = self._lanes[AUDIO]
        with self._cv:
            for j in list(lane.queue):
                if j.book_id == bid and j.kind == 'audio':
                    lane.queue.remove(j)
                    self.set_audio(bid, state='stopped', message='')
                    return 'stopped'
            c = lane.current
            if c is not None and c.book_id == bid and c.kind == 'audio':
                c.stop.set()
                return 'stopping'
        return 'idle'

    def set_audio(self, bid: str, **kw) -> None:
        """改 meta.json 的 audio 字段（只改给出的键）；书被删了就算了。"""
        try:
            with self.store._lock:
                a = dict(self.store.read_meta(bid).get('audio') or {})
                a.update(kw)
                self.store.update(bid, audio=a)
        except (KeyError, FileNotFoundError):
            pass

    def set_publish(self, bid: str, **kw) -> None:
        """改 meta.json 的 publish 字段（只改给出的键）；书被删了就算了。"""
        try:
            with self.store._lock:
                p = dict(self.store.read_meta(bid).get('publish') or {})
                p.update(kw)
                self.store.update(bid, publish=p)
        except (KeyError, FileNotFoundError):
            pass

    # ---------- 发布（不进队列，单独的线程）----------

    def submit_publish(self, bid: str, project: str) -> bool:
        """马上开始发布到 Pages 项目 project；这本书有任务在排队、进行中或正在发布、队列已关闭时返回 False。"""
        with self._cv:
            if self._closed or self._busy_locked(bid):
                return False
            self._publishing.add(bid)
            self.set_publish(bid, state='running', message='', progress={'stage': 'stage'}, project=project)
            job = Job(bid, 'publish', project=project)
            if self._started:
                self._spawn_publish(job)
            else:
                self._side.append(job)
            return True

    def _spawn_publish(self, job: Job) -> None:
        threading.Thread(target=self._run_publish, args=(job,), name=f'readbuddy-publish-{job.book_id}',
                         daemon=True).start()

    def _run_publish(self, job: Job) -> None:
        bid = job.book_id
        try:
            self._publish(job)
        except PublishError as e:
            self.set_publish(bid, state='error', message=f'发布失败：{e}', progress={})
        except Exception as e:  # noqa: BLE001  错误落到 meta.publish，网页才不会一直转圈
            traceback.print_exc()
            self.set_publish(bid, state='error', message=f'发布失败：{type(e).__name__}: {e}', progress={})
        finally:
            with self._cv:
                self._publishing.discard(bid)

    def _publish(self, job: Job) -> None:
        bid = job.book_id
        started = time.time()
        book = Book.load(self.store.path(bid, 'book.json'))
        prev = self.store.read_meta(bid).get('publish') or {}
        res = publish(book, self.store.site_dir(bid), job.project, self.cf_factory(), slug=bid,
                      transport=self.cf_transport, sleep=self.cf_sleep,
                      progress=lambda ev: self.set_publish(bid, progress=ev),
                      new=not prev.get('at'), owned=prev.get('created', ''),
                      on_created=lambda name: self.set_publish(bid, created=name))
        skipped = [s['id'] for s in res.plan.skipped]
        msg = f'已发布：{res.files} 个文件，这次上传 {res.uploaded} 个（其余线上已有）'
        if skipped:
            msg += f'；{len(skipped)} 章的音频超过 25 MB，没有带上（{"、".join(skipped)}）'
        self.set_publish(bid, state='done', message=msg, progress={}, project=res.project, url=res.url,
                         deployment_url=res.deployment_url, at=started, files=res.files, uploaded=res.uploaded,
                         skipped=skipped)

    def resume(self, bid: str) -> bool:
        """暂停、中断、出错的书重新入队：翻译、补做长难句用还没做完的已选章节，分析任务重新分析。"""
        # 出错后继续会把所有已选章节重跑一遍（翻译有缓存，已翻的很快过）
        with self._cv:                  # 查 busy 和入队在同一把锁里，连点两次只会入一个任务
            meta = self.store.read_meta(bid)
            if self._busy_locked(bid) or meta.get('status') not in RESUMABLE:
                return False
            if meta.get('kind') == 'translate' and meta.get('chapters'):
                return self.submit_translate(bid, meta['chapters'], meta.get('with_long', True))
            if meta.get('kind') == 'long' and meta.get('chapters'):
                return self.submit_long(bid, meta['chapters'])
            return self.submit_analyze(bid)

    # ---------- 执行 ----------

    def _execute(self, job: Job) -> None:
        if job.kind == 'rebuild-dict':
            self._rebuild_dict()
            return
        if job.kind == 'm4b':
            try:
                self._m4b(job)
            except Exception as e:  # noqa: BLE001
                if self.store.exists(job.book_id):
                    if not isinstance(e, TTSError):
                        traceback.print_exc()
                    msg = str(e) if isinstance(e, TTSError) else f'{type(e).__name__}: {e}'
                    self.set_audio(job.book_id, m4b_state='error', m4b_message=f'合成 m4b 失败：{msg}')
            finally:
                self._cleanup_deleted(job)
            return
        if job.kind == 'audio':
            try:
                self._audio(job)
            except Exception as e:  # noqa: BLE001  错误落到 meta.audio，网页才不会一直转圈
                if self.store.exists(job.book_id):
                    if not isinstance(e, TTSError):
                        traceback.print_exc()
                    msg = str(e) if isinstance(e, TTSError) else f'{type(e).__name__}: {e}'
                    self.set_audio(job.book_id, state='error', message=f'生成朗读失败：{msg}。已做完的章节可以先听，'
                                                                       '再点「生成」会接着做')
            finally:
                self._cleanup_deleted(job)
            return
        try:
            self._dispatch(job)
        finally:
            self._cleanup_deleted(job)

    def _cleanup_deleted(self, job: Job) -> None:
        """任务进行中书被删了：pipeline 可能把 site/ 等目录又建了出来，清掉。"""
        if not self.store.exists(job.book_id):
            try:
                shutil.rmtree(self.store.path(job.book_id), ignore_errors=True)
            except KeyError:
                pass

    def _dispatch(self, job: Job) -> None:
        try:
            if job.kind == 'analyze':
                self._analyze(job)
            elif job.kind == 'long':
                self._long(job)
            else:
                self._translate(job)
        except NoDictionary:
            self._fail(job, NO_DICT)
        except LLMError as e:
            self._fail(job, f'大模型调用失败：{e}')
        except EpubError as e:
            self._fail(job, f'无法读取这本书：{e}')
        except Exception as e:  # noqa: BLE001  后台任务的错误必须落到状态里，否则网页会一直转圈
            if not self.store.exists(job.book_id):
                return                  # 书在任务进行中被删了：悄悄结束
            traceback.print_exc()
            if isinstance(e, FileNotFoundError):
                self._fail(job, f'找不到这本书的文件：{e}')
            else:
                self._fail(job, f'处理失败：{type(e).__name__}: {e}')

    def _fail(self, job: Job, message: str) -> None:
        try:
            self.store.update(job.book_id, status='error', message=message)
        except (KeyError, FileNotFoundError):
            pass                        # 书在任务进行中被删了

    def _open_dict(self) -> Dictionary:
        try:
            return Dictionary(self.data / 'ecdict.db')
        except Exception as e:  # noqa: BLE001  没有词库或文件坏了
            raise NoDictionary(str(e)) from e

    def _record_done(self, bid: str) -> None:
        """出错前已写进 book.json 的章节记进 meta 的 done（网页上显示为已翻）和 long_counts（做过长难句的章节）。"""
        try:
            book = Book.load(self.store.path(bid, 'book.json'))
            self.store.update(bid, done=done_map(book), long_counts=book.long_counts())
        except (KeyError, ValueError, OSError):
            pass

    def _analyze(self, job: Job) -> None:
        bid = job.book_id
        self.store.update(bid, status='preparing', kind='analyze', message='')
        dic = self._open_dict()
        try:
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)
            pv = preview(prep, self.settings_factory(), self.jev_factory().enabled)
        finally:
            dic.close()
        self.store.write_preview(bid, pv)
        self.store.update(bid, status='ready', total=len(pv['chapters']), progress={})

    def _translate(self, job: Job) -> None:
        bid = job.book_id
        self.store.update(bid, status='preparing', kind='translate', message='', progress={'stage': 'prepare'})
        settings = self.settings_factory()
        dic = self._open_dict()
        try:
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)     # spaCy 模型在这个线程里加载
            if job.stop.is_set():
                self.store.update(bid, status='paused', chapters=job.chapters, progress={})
                return
            llm = self.llm_factory(settings, self.data / 'llm-cache')               # 每个任务一个新的客户端
            judge = make_judge(self.jev_factory(), self.data / 'llm-cache') if job.long else None
            self.store.update(bid, status='running')

            def on_progress(event: dict) -> None:
                self.store.update(bid, progress=event)

            try:
                res = run(prep, self.store.site_dir(bid), self.store.path(bid, 'book.json'), job.chapters, llm, dic,
                          slug=bid, workers=settings.max_workers, merge=True, web=True, progress=on_progress,
                          stop=job.stop, long=job.long, judge=judge)
            except LLMError:
                self._record_done(bid)
                raise
            finally:
                self._add_usage(bid, llm, judge)
                if judge is not None:
                    judge.close()
        finally:
            dic.close()
        meta = self.store.read_meta(bid)
        done, counts = meta.get('done', {}), meta.get('long_counts', {})     # 什么都没写（第一批还没翻完就暂停了）：保持原样
        if res.book is not None:
            done, counts = done_map(res.book), res.book.long_counts()
        left = [c for c in job.chapters if c not in res.done]
        last = dict(meta.get('progress') or {})
        last['usage'] = usage_of(llm, judge).to_dict()
        # 翻完了、但长难句阶段被暂停：剩下的章节转成补做长难句任务（kind=long），「继续」只做长难句
        long_left = [c for c in job.chapters if c in done and c not in counts] if job.long and job.stop.is_set() else []
        if res.stopped and left:
            self.store.update(bid, status='paused', chapters=left, done=done, long_counts=counts, progress=last, message='')
        elif long_left:
            self.store.update(bid, status='paused', kind='long', chapters=long_left, done=done, long_counts=counts,
                              progress=last, message='')
        else:
            pending = sum(done.get(c, 0) for c in job.chapters)
            self.store.update(bid, status='done', chapters=[], done=done, long_counts=counts, progress=last,
                              message=f'有 {pending} 段没翻成功，重新勾选这些章节再翻一次会补上' if pending else '')

    def _add_usage(self, bid: str, llm, judge) -> None:
        try:
            self.store.add_usage(bid, usage_of(llm, judge).to_dict())
        except (KeyError, FileNotFoundError):
            pass                        # 书在任务进行中被删了；别盖住原来的错误

    def _long(self, job: Job) -> None:
        bid = job.book_id
        self.store.update(bid, status='preparing', kind='long', message='', progress={'stage': 'prepare'})
        settings = self.settings_factory()
        dic = self._open_dict()
        try:
            prep = prepare(self.store.path(bid, 'source.epub'), self.data, dic)
            if job.stop.is_set():
                self.store.update(bid, status='paused', chapters=job.chapters, progress={})
                return
            llm = self.llm_factory(settings, self.data / 'llm-cache')
            judge = make_judge(self.jev_factory(), self.data / 'llm-cache')
            self.store.update(bid, status='running')

            def on_progress(event: dict) -> None:
                self.store.update(bid, progress=event)

            try:
                res = run_long(prep, self.store.site_dir(bid), self.store.path(bid, 'book.json'), job.chapters, llm,
                               dic, slug=bid, workers=settings.max_workers, web=True, judge=judge,
                               progress=on_progress, stop=job.stop)
            except LLMError:
                self._record_done(bid)
                raise
            finally:
                self._add_usage(bid, llm, judge)
                if judge is not None:
                    judge.close()
        finally:
            dic.close()
        meta = self.store.read_meta(bid)
        counts = res.book.long_counts() if res.book is not None else meta.get('long_counts', {})
        left = [c for c in job.chapters if c not in res.done]
        last = dict(meta.get('progress') or {})
        last['usage'] = usage_of(llm, judge).to_dict()
        message = '；'.join(res.notices)          # 原文和已译版本对不上、跳过的章节
        if message:
            last['notice'] = message             # 网页进度面板在任务结束后显示 progress.notice
        if res.stopped and left:
            self.store.update(bid, status='paused', chapters=left, long_counts=counts, progress=last, message=message)
        else:
            self.store.update(bid, status='done', chapters=[], long_counts=counts, progress=last, message=message)

    def _audio(self, job: Job) -> None:
        bid = job.book_id
        self.set_audio(bid, state='running', message='', progress={}, voice=job.voice)
        book = Book.load(self.store.path(bid, 'book.json'))
        site = self.store.site_dir(bid)
        try:
            engine = engine_for(job.voice, self.tts_factory, self.kokoro_factory)
            res = build_audio(book, site, self.data / 'tts-cache', engine=engine, voice=job.voice,
                              chapter_ids=job.chapters if job.subset else None, stop=job.stop,
                              progress=lambda ev: self.set_audio(bid, progress=ev))
        finally:
            if self.store.exists(bid) and (site / 'index.html').is_file():
                render_book(book, site, bid, shelf=SHELF_HREF)          # 挂上播放器（停下或出错时做完的章也能听）
            self._audio_summary(bid)
        self.set_audio(bid, state='stopped' if res.stopped else 'done', message='')
        if res.done:
            self.set_audio(bid, m4b_message='')                 # 旧的 m4b 已作废，「已合成」的提示也去掉

    def _m4b(self, job: Job) -> None:
        bid = job.book_id
        self.set_audio(bid, m4b_state='running', m4b_message='')
        book = Book.load(self.store.path(bid, 'book.json'))
        try:
            _, n = make_m4b(book, self.store.site_dir(bid))
        finally:
            self._audio_summary(bid)
        self.set_audio(bid, m4b_state='', m4b_message=f'整本 m4b 已合成（{n} 章）')

    def _audio_summary(self, bid: str) -> None:
        try:
            site = self.store.site_dir(bid)
        except KeyError:
            return
        chapters = read_manifest(site / 'audio').get('chapters', {})
        self.set_audio(bid, chapters=len(chapters), have=list(chapters),
                       dur=round(sum(c.get('dur', 0) for c in chapters.values()), 1),
                       m4b=(site / 'audio' / 'book.m4b').is_file())

    def _rebuild_dict(self) -> None:
        with self._cv:
            self.dict_status = {'state': 'running', 'message': ''}
        try:
            fetch(self.data)
            fetch_list(self.data)
            fetch_cefrj(self.data)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            status = {'state': 'error', 'message': str(e)}
        else:
            status = {'state': 'done', 'message': '词库已重建'}
        with self._cv:
            self.dict_status = status
