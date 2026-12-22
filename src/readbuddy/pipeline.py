"""翻译流程，命令行和网页共用。

- prepare：解析 EPUB、全书分析（spaCy、候选短语、专名候选），不调用大模型；
- preview：把 prepare 的结果整理成可以存成 preview.json 的预览数据（章节清单、单章预估费用、解析信息）；
- run：翻译选中的章节（long=True 时接着做长难句），合并进已有的 book.json（按章节 id 替换），重新生成网页；
- run_long：对已翻译、还没做过长难句的章节补做长难句解析，合并进 book.json，重新生成网页。

book.json 只保存已经翻完的章节（和命令行一样，`render` 命令可以直接用）；全书的章节清单在 preview.json 里。
"""
from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel

from .cost import SPREAD, estimate, estimate_long, long_counts
from .ecdict import Dictionary
from .enrich import finalize
from .epub import Epub, EpubError
from .extract import extract
from .glossary import build_glossary, locate_names, translate_titles
from .llm import LLMError, LLMSettings, Usage, make_llm, total_usage
from .longsent import analyze_chapters
from .model import Book, Chapter, long_todo
from .nlp import Candidate, analyze
from .phrases import PhraseIndex, load_list, unify_phrase_levels
from .render import render_book
from .translate import Report, make_batches, translate_book

PREVIEW_VERSION = 1
SHELF_HREF = '../../../'        # 网页模式下阅读页回书架的相对链接：/book/<编号>/read/xxx.html → /


@dataclass
class Prepared:
    book: Book                                   # 全书（所有章节；段落都是 status='new'）
    images: dict[str, bytes]
    cands: dict[str, Candidate]                  # 专名候选（全书）
    phrases: PhraseIndex
    has_phrase_list: bool


@dataclass
class RunResult:
    report: Report
    done: list[str] = field(default_factory=list)     # 这次翻完（run_long：做完长难句）的章节 id（按书中顺序）
    stopped: bool = False                             # 是不是被 stop 停下的
    book: Book | None = None                          # 写进 book.json 的书（只含已翻完的章节）；什么都没写时为 None
    seconds: int = 0
    skipped: list[str] = field(default_factory=list)  # run_long：原文和已译版本对不上、没做的章节 id
    notices: list[str] = field(default_factory=list)  # 要提示用户的事（中文，每条一句）


def prepare(epub_path, data_dir, dic: Dictionary,
            on_parsed: Callable[[Book, bool], None] | None = None) -> Prepared:
    """解析 + 全书分析（约 20 秒）。on_parsed(book, 有没有短语表)：解析完、分析前回调（命令行在这里挑章节、打印提示）。"""
    ranks = load_list(Path(data_dir) / 'phrase-list.tsv')
    phrases = PhraseIndex(ranks, dic)
    book, images = extract(Epub.load(epub_path))
    if on_parsed is not None:
        on_parsed(book, bool(ranks))
    cands = analyze(book, phrases)          # 专名预扫看全书：试译几章和整本跑出来的术语表（也就是缓存键）一致
    return Prepared(book, images, cands, phrases, bool(ranks))


def usage_of(llm, judge=None) -> Usage:
    """一次任务的总用量：大模型加 Jev（judge 是 None 时只算大模型）。"""
    return total_usage(llm.usage, judge.usage if judge is not None else None)


def title_count(book: Book) -> int:
    """要翻的章节标题和副标题个数（术语表、标题都按全书翻）。"""
    return sum(1 + bool(ch.subtitle) for ch in book.chapters)


def preview(prep: Prepared, settings: LLMSettings, jev: bool = False) -> dict:
    """可以存成 preview.json 的预览数据。单章费用 cost 只含正文（重模型）；light_cost 是术语表和章节标题
    （轻量模型，只在第一次翻译时花）。网页按所选章节的 cost 之和加 light_cost，再按 ±spread 显示区间。
    长难句单独算：每章 long 是候选句数、long_cost 是预估费用（jev=True 时判定按 Jev 价格算）。"""
    book = prep.book
    chapters = []
    for n, (ch, cands) in enumerate(zip(book.chapters, long_counts(book)), 1):
        one = estimate(book.model_copy(update={'chapters': [ch]}), settings)
        chapters.append({'n': n, 'id': ch.id, 'title': ch.title, 'subtitle': ch.subtitle,
                         'paras': one['paragraphs'], 'chars': one['chars'], 'batches': one['batches'],
                         'cost': one['cost_exact'], 'long': cands,
                         'long_cost': estimate_long([cands], settings, jev)['cost_exact']})
    names, titles = len(prep.cands), title_count(book)
    light = estimate(book.model_copy(update={'chapters': []}), settings, names=names, titles=titles)
    refs = [r for ch in book.chapters for p in ch.paras for r in p.refs]
    return {'version': PREVIEW_VERSION, 'title': book.title, 'author': book.author, 'chapters': chapters,
            'skipped': [list(x) for x in book.skipped_docs], 'refs': len(refs),
            'dead_refs': sum(1 for r in refs if not r.target),
            'notes': sum(1 for ch in book.chapters for p in ch.paras if p.backref),
            'names': names, 'titles': titles, 'light_cost': light['cost_exact'],
            'estimate': estimate(book, settings, names=names, titles=titles), 'spread': SPREAD,
            'model': settings.model_heavy, 'model_light': settings.model_light,
            'has_phrase_list': prep.has_phrase_list, 'jev': jev}


def _load_stored(path: Path) -> Book | None:
    if not path.exists():
        return None
    try:
        return Book.load(path)
    except (ValueError, OSError) as e:
        raise RuntimeError(f'已有的 {path.name} 无法读取（{" ".join(str(e).split())[:200]}），'
                           f'请先删除它再重新翻译') from None


def _graft(book: Book, stored: Book) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """把已有 book.json 里各章的译文、词条、长难句解析接到新分析的书上（按段落 id，原文相同才接），
    返回（{章 id: (中文章名, 中文副标题)}, 没能整章接上的章 id）。断句、词形、词性、候选短语、候选句都用新分析的结果。
    整章接上 = 两边的正文段落按 id 和原文一一对应；接不上的章不算做过长难句（long_done=False）。
    提取规则变了（如花体首字母拼回正文后段落编号前移）时会接不上：这种章节只能原样保留或重新翻译。"""
    old_chapters = {ch.id: ch for ch in stored.chapters}
    titles: dict[str, tuple[str, str]] = {}
    broken: set[str] = set()
    for ch in book.chapters:
        old = old_chapters.get(ch.id)
        if old is None:
            continue
        titles[ch.id] = (old.title_zh, old.subtitle_zh)
        old_paras = {p.id: p for p in old.paras if p.kind == 'text'}
        new_paras = [p for p in ch.paras if p.kind == 'text']
        whole = len(new_paras) == len(old_paras)
        for p in new_paras:
            q = old_paras.get(p.id)
            if q is not None and q.en == p.en:
                p.zh, p.notes, p.status, p.analyses = q.zh, q.notes, q.status, q.analyses
            else:
                whole = False
        ch.long_done = old.long_done and whole
        if not whole:
            broken.add(ch.id)
    return titles, broken


def _complete(ch: Chapter) -> bool:
    return all(p.status != 'new' for p in ch.paras if p.kind == 'text')


def _carry_audio(src: Path, dst: Path) -> None:
    """重新生成站点时把已有的音频（audio/，由 readbuddy audio 生成）带到新目录：能硬链接就硬链接，不占双份空间。"""
    if not src.is_dir() or src.is_symlink():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_file() and not f.is_symlink() and not f.name.endswith('.tmp'):
            try:
                os.link(f, dst / f.name)
            except OSError:
                shutil.copy2(f, dst / f.name)


def write_site(book: Book, images: dict[str, bytes], site_dir, slug: str, web: bool = False) -> Path:
    """生成阅读页，图片只写已翻章节用到的。web=True：整个目录重新生成（先写到旁边的临时目录再换过去，
    已有的音频 audio/ 一起带过去），阅读页带「返回书架」链接。"""
    site = Path(site_dir)
    target = site.with_name(site.name + '.new') if web else site
    if web:
        shutil.rmtree(target, ignore_errors=True)
    (target / 'images').mkdir(parents=True, exist_ok=True)
    if web:
        _carry_audio(site / 'audio', target / 'audio')
    used = {p.src for ch in book.chapters for p in ch.paras if p.kind == 'image'}
    for src, blob in images.items():
        if src in used:
            (target / src).write_bytes(blob)
    render_book(book, target, slug, shelf=SHELF_HREF if web else '')
    if web:
        old = site.with_name(site.name + '.old')
        shutil.rmtree(old, ignore_errors=True)
        if site.exists():
            site.rename(old)
        target.rename(site)
        shutil.rmtree(old, ignore_errors=True)
    return site


def _save(site: Book, prep: Prepared, dic: Dictionary, site_dir, book_json: Path, slug: str, web: bool) -> None:
    """统一短语级别、建小词典、生成阅读页、写 book.json（先写临时文件再替换）。"""
    unify_phrase_levels(site, prep.phrases)     # 各章并行翻完后，按全书顺序统一短语级别
    finalize(site, dic)
    site.slug = slug
    write_site(site, prep.images, site_dir, slug, web=web)
    book_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = book_json.with_name(book_json.name + '.tmp')
    site.save(tmp)
    os.replace(tmp, book_json)


def _long_step(chapters: list[Chapter], llm, judge, workers: int, stop, emit, usage, say, notice: str = '') -> None:
    """对 chapters 做长难句，发 'long' 进度事件（done/total 按章计）。notice：一开始就要提示的事（如跳过的章节），
    每个事件都带着；Jev 停用的提示只发一次，之后的事件都带着它（和 notice 用「；」接起来）。"""
    lock = threading.Lock()
    state = {'done': 0, 'notice': notice}

    def event(ch: Chapter | None) -> dict:
        e = {'stage': 'long', 'chapter': ch.id if ch else '', 'title': ch.title if ch else '',
             'done': state['done'], 'total': len(chapters), 'usage': usage()}
        if state['notice']:
            e['notice'] = state['notice']
        return e

    def on_chapter(ch: Chapter) -> None:
        with lock:
            state['done'] += 1
            emit(event(ch))

    def on_notice(msg: str) -> None:
        with lock:
            state['notice'] = '；'.join(x for x in (state['notice'], msg) if x)
            say(msg)
            emit(event(None))

    say('解析长难句…')
    emit(event(None))
    analyze_chapters(chapters, llm, judge=judge, workers=workers, stop=stop, progress=on_chapter, notice=on_notice)


def run(prep: Prepared, site_dir, book_json, chapter_ids: list[str], llm, dic: Dictionary, *, slug: str,
        workers: int, merge: bool = True, web: bool = False, progress: Callable[[dict], None] | None = None,
        stop: threading.Event | None = None, log: Callable[[str], None] | None = None,
        long: bool = False, judge=None) -> RunResult:
    """翻译 chapter_ids 里的章节，写 book.json 和阅读页。

    Prepared 只能用一次：一次 prepare 对应一次 run（run 会改动 prep.book），也不要在多个线程间共享。

    merge=True：先读已有的 book.json——第一次翻译时建好的术语表、已翻章节的标题译名直接复用，已翻章节保留，
    这次翻的章节按 id 替换。merge=False（命令行）：只写这次翻的章节。
    stop 置位后当前这一批翻完就停下：翻完的章节写入，没翻完的不写（原来有旧版本的保留旧版本）。
    long=True：翻完的章节接着做长难句（judge 是 JevJudge 或 None）；做完的章节 ch.long_done=True。暂停或出错时
    还没做长难句的章节照样写入（以后可以补做）。
    progress(event)：event['stage'] 是 'glossary'（术语表和标题）、'translate'（每批翻完一次，带 chapter、batch、
    batches、done、total、usage）、'long'（每做完一章长难句一次，带 chapter、title、done、total、usage，
    Jev 停用后还带 notice）或 'render'。usage 含 Jev 的用量。"""
    t0 = time.time()
    say = log or (lambda s: None)
    emit = progress or (lambda e: None)

    def usage() -> dict:
        return usage_of(llm, judge).to_dict()

    book_json = Path(book_json)
    book = prep.book
    stored = _load_stored(book_json) if merge else None
    stored_titles = _graft(book, stored)[0] if stored is not None else {}
    ids = set(chapter_ids)
    chosen = [ch for ch in book.chapters if ch.id in ids]
    if not chosen:
        raise EpubError('没有找到要翻译的正文章节')

    say('统一专名译名、翻译章节标题…')
    emit({'stage': 'glossary', 'usage': usage()})
    book.glossary = dict(stored.glossary) if stored is not None else build_glossary(book, prep.cands, llm)
    if any(ch.id not in stored_titles for ch in chosen):
        translate_titles(book, llm)             # 全书一起翻（提示词不变，补翻时多半直接命中缓存）
    for ch in book.chapters:
        if ch.id in stored_titles:
            ch.title_zh, ch.subtitle_zh = stored_titles[ch.id]
    locate_names(book)

    backup = {ch.id: ch.model_copy(deep=True) for ch in chosen if ch.id in stored_titles}
    for ch in chosen:                           # 重翻已翻过的章节（补待翻段落）：从头来，靠缓存续上
        for p in ch.paras:
            if p.kind == 'text':
                p.zh, p.notes, p.status = '', [], 'new'
    total = sum(len(make_batches([p for p in ch.paras if p.kind == 'text'])) for ch in chosen)
    lock = threading.Lock()
    count = [0]

    def on_batch(ch: Chapter, i: int, n: int) -> None:
        with lock:
            count[0] += 1
            emit({'stage': 'translate', 'chapter': ch.id, 'title': ch.title, 'batch': i, 'batches': n,
                  'done': count[0], 'total': total, 'usage': usage()})   # 锁内发，done 才按序送达

    say('翻译正文…')
    error: LLMError | None = None
    if stop is not None and stop.is_set():      # 术语表/标题期间按了暂停：不开始翻译
        report = Report()
    else:
        try:
            report = translate_book(book.model_copy(update={'chapters': chosen}), llm, dic, workers,
                                    stop=stop, progress=on_batch)
        except LLMError as e:                   # 中途出错：和暂停一样先写下已翻完的章节，再把错误抛出去
            report, error = Report(), e
    done = [ch.id for ch in chosen if _complete(ch)]
    if long and error is None and done and not (stop is not None and stop.is_set()):
        try:
            _long_step([ch for ch in chosen if ch.id in done], llm, judge, workers, stop, emit, usage, say)
        except LLMError as e:                   # 长难句出错：翻好的章节照样写入，再把错误抛出去
            error = e
    book.chapters = [backup.get(ch.id, ch) if ch.id in ids and ch.id not in done else ch for ch in book.chapters]
    keep = set(stored_titles) | set(done)
    result = RunResult(report=report, done=done, stopped=stop is not None and stop.is_set() and set(done) != {ch.id for ch in chosen})
    site = book.model_copy(update={'chapters': [ch for ch in book.chapters if ch.id in keep]})
    if site.chapters:
        emit({'stage': 'render', 'usage': usage()})
        _save(site, prep, dic, site_dir, book_json, slug, web)
        result.book = site
    if error is not None:
        raise error
    result.seconds = round(time.time() - t0)
    return result


def run_long(prep: Prepared, site_dir, book_json, chapter_ids: list[str] | None, llm, dic: Dictionary, *, slug: str,
             workers: int, web: bool = False, judge=None, progress: Callable[[dict], None] | None = None,
             stop: threading.Event | None = None, log: Callable[[str], None] | None = None) -> RunResult:
    """补做长难句：只处理已有 book.json 里已翻译、还没做过长难句（ch.long_done=False）的章节；chapter_ids 不是 None 时
    再和它取交集。译文、词条、术语表、标题都照搬 book.json（不调用轻量模型、不重翻）。

    只换掉这次做完的章节，book.json 里其他章节原样写回。要做的章节里，已译段落不能按段落 id 和原文全部接上的
    （如提取规则变了、段落编号前移）整章跳过、不写，记进 RunResult.skipped，提示「第 N 章原文和已译版本对不上…」
    （log、进度事件的 notice、RunResult.notices）。

    Prepared 只能用一次（同 run）。stop 置位后当前这一批做完就停：做完的章节写入，没做完的保持没做过。
    progress 事件：'long'（同 run）和 'render'。RunResult.done 是这次做完的章节；report 是空的。"""
    t0 = time.time()
    say = log or (lambda s: None)
    emit = progress or (lambda e: None)
    book_json = Path(book_json)
    stored = _load_stored(book_json)
    if stored is None or not stored.chapters:
        raise EpubError('还没有翻译过的章节：先翻译，再补做长难句')
    book = prep.book
    titles, broken = _graft(book, stored)
    book.glossary = dict(stored.glossary)
    for ch in book.chapters:
        if ch.id in titles:
            ch.title_zh, ch.subtitle_zh = titles[ch.id]
    locate_names(book)
    want = None if chapter_ids is None else set(chapter_ids)
    ids = set(long_todo([ch.id for ch in book.chapters], titles, {ch.id for ch in stored.chapters if ch.long_done}, want))
    skipped = [ch.id for ch in book.chapters if ch.id in ids and ch.id in broken]
    notices = [f'第 {n} 章原文和已译版本对不上，跳过；请重新翻译这一章'
               for n, ch in enumerate(book.chapters, 1) if ch.id in skipped]
    for msg in notices:
        say(msg)
    todo = [ch for ch in book.chapters if ch.id in ids and ch.id not in broken]

    def usage() -> dict:
        return usage_of(llm, judge).to_dict()

    error: LLMError | None = None
    if notices and not todo:
        emit({'stage': 'long', 'chapter': '', 'title': '', 'done': 0, 'total': 0, 'usage': usage(),
              'notice': '；'.join(notices)})
    if todo and not (stop is not None and stop.is_set()):
        try:
            _long_step(todo, llm, judge, workers, stop, emit, usage, say, '；'.join(notices))
        except LLMError as e:                   # 出错：先写下已做完的章节，再把错误抛出去
            error = e
    done = [ch.id for ch in todo if ch.long_done]
    result = RunResult(report=Report(), done=done, skipped=skipped, notices=notices,
                       stopped=stop is not None and stop.is_set() and len(done) < len(todo))
    if done:
        # 只换掉这次做完的章节，其他章节照搬 book.json（接不上的章、没选的章都不经过新分析的版本）
        fresh = {ch.id: ch for ch in todo if ch.id in done}
        site = book.model_copy(update={'chapters': [fresh.get(ch.id, ch) for ch in stored.chapters]})
        emit({'stage': 'render', 'usage': usage()})
        _save(site, prep, dic, site_dir, book_json, slug, web)
        result.book = site
    if error is not None:
        raise error
    result.seconds = round(time.time() - t0)
    return result


class _Pong(BaseModel):
    ok: bool


def ping(settings: LLMSettings, make=make_llm, host_only: bool = False) -> tuple[bool, str]:
    """测试大模型连接（轻量模型，不走缓存），返回（是否正常, 中文说明）。host_only：说明里只写接口的主机名（网页用）。"""
    t0 = time.time()
    r = make(settings, None).ask('light', '按要求回答。', '请回答 ok=true。', _Pong, max_tokens=1000, use_cache=False)
    if r is None:
        return False, '模型没有给出有效回答（可能被拒答或输出格式不对）'
    ok = bool(r.ok)
    where = (urlparse(settings.effective_base_url).hostname or '') if host_only else settings.effective_base_url
    return ok, f'{"连接正常" if ok else "有回应但结果不对"}：{settings.model_light} @ {where}，{time.time() - t0:.1f} 秒'
