"""命令行：python -m readbuddy <子命令>。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from .cost import estimate, estimate_long, long_counts
from .ecdict import Dictionary, fetch, fetch_cefrj
from .enrich import relevel
from .epub import EpubError
from .jev import JevSettings, jev_ping, make_judge
from .llm import LLMError, LLMSettings, make_llm
from .model import Book, long_todo
from .phrases import fetch_list
from .pipeline import ping, prepare, run, run_long, title_count, usage_of
from .render import render_book


def data_dir() -> Path:
    return Path(os.environ.get('READBUDDY_DATA', 'data'))


def slugify(name: str) -> str:
    return re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-').lower() or 'book'


def book_slug(epub_path: str, title: str) -> str:
    """文件名 → 书名 → 'book-' + 路径哈希：非英文文件名（傲慢与偏见.epub）也不会都叫 book。"""
    for name in (Path(epub_path).stem, title):
        s = slugify(name)
        if s != 'book':
            return s
    return 'book-' + hashlib.sha1(str(Path(epub_path).resolve()).encode()).hexdigest()[:8]


def parse_chapters(spec: str, n: int) -> list[int]:
    """'1-3,5' → [0, 1, 2, 4]（从 1 开始计，超出范围的忽略）。"""
    keep: list[int] = []
    for part in spec.split(','):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r'(\d+)(?:-(\d+))?', part)
        if not m:
            raise EpubError(f'--chapters 格式不对：{spec}，应为 1-3 或 2,5')
        lo, hi = int(m[1]), int(m[2] or m[1])
        keep += [i - 1 for i in range(lo, hi + 1) if 1 <= i <= n and i - 1 not in keep]
    return keep


def print_estimate(e: dict) -> None:
    cost = (f'约 ${e["cost_low"]:.2f}~${e["cost_high"]:.2f}' if e['cost_usd'] is not None
            else '（这个模型没有价目，无法估算费用）')
    if e['cost_usd'] is not None and not e.get('light_priced', True):
        cost += '（不含轻量模型）'
    print(f'预估：{e["chapters"]} 章 / {e["paragraphs"]} 段 / {e["chars"]:,} 字符 / {e["batches"]} 批；'
          f'输入约 {e["input_tokens"]:,}、输出约 {e["output_tokens"]:,} tokens；'
          f'模型 {e["model"]}（术语表和章节标题用 {e["model_light"]}，{e["light_calls"]} 次），{cost}',
          file=sys.stderr)


def print_long_estimate(e: dict) -> None:
    if e['cost_usd'] is None:
        cost = '（这个模型没有价目，无法估算费用）'
    else:
        cost = f'约 ${e["cost_low"]:.2f}~${e["cost_high"]:.2f}'
    how = f'Jev 判定（约 {e["jev_tokens"]:,} tokens）+ {e["model"]} 解析' if e['jev'] else f'{e["model"]} 判定和解析'
    print(f'长难句：候选句 {e["cands"]} 句；{how}，{cost}', file=sys.stderr)


def cmd_translate(a, data: Path) -> int:
    dic = Dictionary(data / 'ecdict.db')
    try:
        return _translate(a, data, dic)
    finally:
        dic.close()


def _translate(a, data: Path, dic: Dictionary) -> int:
    if dic.legacy:
        print('提示：词库是旧版（缺牛津 3000 和柯林斯星级）；'
              '运行 python -m readbuddy fetch-dict 重建（已下载的文件不会重新下载）', file=sys.stderr)
    if not dic.cefrj:
        print(f'提示：没有 CEFR-J 词表 {data / "cefrj.csv"}，单词等级只按考试标签和词频定（cute、excited 这类常用词会偏高）；'
              f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
    chosen_ids: list[str] = []

    def parsed(book: Book, has_list: bool) -> None:
        if not has_list:
            print(f'提示：没有短语表 {data / "phrase-list.tsv"}，候选短语只用 ECDICT 和句法分析、短语级别全靠 AI；'
                  f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
        chosen = book.chapters
        if a.chapters:
            chosen = [book.chapters[i] for i in parse_chapters(a.chapters, len(book.chapters))]
        if not chosen:
            raise EpubError('没有找到要翻译的正文章节')
        chosen_ids[:] = [ch.id for ch in chosen]
        print(f'《{book.title}》共 {len(book.chapters)} 章（本次翻译 {len(chosen)} 章），正在分析英文…', file=sys.stderr)

    prep = prepare(a.epub, data, dic, on_parsed=parsed)
    book = prep.book
    chosen = [ch for ch in book.chapters if ch.id in chosen_ids]
    settings = LLMSettings.from_env()
    jev = JevSettings.from_env()
    sub = book.model_copy(update={'chapters': chosen})
    print_estimate(estimate(sub, settings, names=len(prep.cands), titles=title_count(book)))
    if not a.no_long:
        print_long_estimate(estimate_long(long_counts(sub), settings, jev.enabled))
    if a.dry_run:
        for name, reason in book.skipped_docs:
            print(f'  跳过 {name}：{reason}', file=sys.stderr)
        refs = [r for ch in book.chapters for p in ch.paras for r in p.refs]
        notes = sum(1 for ch in book.chapters for p in ch.paras if p.backref)
        if refs or notes:
            dead = sum(1 for r in refs if not r.target)
            print(f'  脚注引用 {len(refs)} 处（其中 {dead} 处找不到注释）、注释 {notes} 条', file=sys.stderr)
        for n, ch in enumerate(book.chapters, 1):
            para1 = next((p.en for p in ch.paras if p.kind == 'text'), '')
            sub = f'（副标题：{ch.subtitle[:40]}）' if ch.subtitle else ''
            print(f'  {n}. {ch.title}{sub}　{para1[:50]}', file=sys.stderr)
        return 0
    if not a.yes:
        try:
            answer = input('开始翻译？[y/N] ')
        except EOFError:
            print('非交互环境，请加 --yes 直接开始', file=sys.stderr)
            return 1
        if answer.strip().lower() not in ('y', 'yes'):
            print('已取消', file=sys.stderr)
            return 0
    llm = make_llm(settings, data / 'llm-cache')
    judge = make_judge(jev, data / 'llm-cache') if not a.no_long else None
    slug = book_slug(a.epub, book.title)
    out = Path(a.out) if a.out else Path('out') / slug
    try:
        res = run(prep, out, out / 'book.json', chosen_ids, llm, dic, slug=slug, workers=settings.max_workers,
                  merge=False, log=lambda s: print(s, file=sys.stderr), long=not a.no_long, judge=judge)
    finally:
        if judge is not None:
            judge.close()
    report = res.report
    u = usage_of(llm, judge)
    summary = {'seconds': res.seconds, 'usage': u.to_dict(), 'pending': report.pending,
               'suspect': report.suspect, 'blocked': report.blocked, 'long': sum(res.book.long_counts().values()) if res.book else 0}
    (out / 'report.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'完成：用时 {summary["seconds"]} 秒；调用 {u.calls} 次（缓存命中 {u.cached}）；'
          f'输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；约 ${u.cost:.2f}', file=sys.stderr)
    if not a.no_long:
        print(f'长难句：标出 {summary["long"]} 句', file=sys.stderr)
    if report.pending:
        print(f'待翻译 {len(report.pending)} 段（其中被审核拦截 {len(report.blocked)} 段）：'
              f'{", ".join(report.pending[:20])}{" …" if len(report.pending) > 20 else ""}'
              f'。重跑同一条命令会自动补上。', file=sys.stderr)
    if report.suspect:
        print(f'译文长度可疑 {len(report.suspect)} 段：{", ".join(report.suspect[:20])}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_long(a, data: Path) -> int:
    dic = Dictionary(data / 'ecdict.db')
    try:
        return _long(a, data, dic)
    finally:
        dic.close()


def _long(a, data: Path, dic: Dictionary) -> int:
    """补做长难句：读 -o 目录（默认 out/<书名>）里的 book.json，只处理已翻译、还没做过长难句的章节。"""
    where: list[Path] = []

    def parsed(book: Book, has_list: bool) -> None:
        """解析完、全书分析（约 20 秒）之前先查 book.json 在不在。"""
        out = Path(a.out) if a.out else Path('out') / book_slug(a.epub, book.title)
        if not (out / 'book.json').exists():
            raise EpubError(f'没有 {out / "book.json"}：先用 translate 翻译，再补做长难句')
        where.append(out)

    prep = prepare(a.epub, data, dic, on_parsed=parsed)
    book = prep.book
    out = where[0]
    path = out / 'book.json'
    try:
        stored = Book.load(path)
    except (ValueError, OSError) as e:
        raise EpubError(f'{path} 无法读取：{" ".join(str(e).split())[:200]}') from None
    ids = None
    if a.chapters:
        ids = {book.chapters[i].id for i in parse_chapters(a.chapters, len(book.chapters))}
    want = set(long_todo([ch.id for ch in book.chapters], {ch.id for ch in stored.chapters},
                         {ch.id for ch in stored.chapters if ch.long_done}, ids))
    todo = [ch for ch in book.chapters if ch.id in want]
    if not todo:
        print('没有要补做的章节：选中的章节都做过长难句，或者还没翻译', file=sys.stderr)
        return 0
    settings, jev = LLMSettings.from_env(), JevSettings.from_env()
    print(f'《{book.title}》补做长难句：{len(todo)} 章', file=sys.stderr)
    print_long_estimate(estimate_long(long_counts(book.model_copy(update={'chapters': todo})), settings, jev.enabled))
    if a.dry_run:
        return 0
    if not a.yes:
        try:
            answer = input('开始补做？[y/N] ')
        except EOFError:
            print('非交互环境，请加 --yes 直接开始', file=sys.stderr)
            return 1
        if answer.strip().lower() not in ('y', 'yes'):
            print('已取消', file=sys.stderr)
            return 0
    llm = make_llm(settings, data / 'llm-cache')
    judge = make_judge(jev, data / 'llm-cache')
    try:
        res = run_long(prep, out, path, [ch.id for ch in todo], llm, dic, slug=stored.slug or out.name,
                       workers=settings.max_workers, judge=judge, log=lambda s: print(s, file=sys.stderr))
    finally:
        if judge is not None:
            judge.close()
    u = usage_of(llm, judge)
    print(f'完成：{len(res.done)} 章，全书共标出长难句 {sum((res.book or stored).long_counts().values())} 句；用时 {res.seconds} 秒；'
          f'调用 {u.calls} 次（缓存命中 {u.cached}）；输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；'
          f'约 ${u.cost:.2f}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_render(a, data: Path) -> int:
    """用 book.json 重新生成网页（不调用大模型）；和翻译、补做一样，先按现在的规则重算全书单词等级（enrich.relevel）。"""
    path = Path(a.book_json)
    try:
        book = Book.load(path)
    except (ValueError, OSError) as e:          # 含 pydantic ValidationError（坏 JSON / 字段不对）、编码错误
        msg = ' '.join(str(e).split())
        print(f'错误：book.json 无法读取：{msg[:300]}', file=sys.stderr)
        return 1
    out = Path(a.out) if a.out else path.parent
    try:
        dic = Dictionary(data / 'ecdict.db')
    except (OSError, sqlite3.Error):            # 没有词库或打不开：照原样生成
        print(f'提示：没有词库 {data / "ecdict.db"}，单词等级照 book.json 原样、没有按现在的规则重算；'
              f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
    else:
        try:
            relevel(book, dic)
        finally:
            dic.close()
    render_book(book, out, book.slug or slugify(out.name))
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_audio(a, data: Path) -> int:
    """给已翻译的书生成英文朗读：读 book.json，音频写进同目录的 audio/，再重新生成阅读页（挂上播放器）。"""
    from .audio import TTSError, build_audio, default_voice, fmt_dur, is_kokoro, kokoro_url, make_m4b, read_manifest

    path = Path(a.book_json)
    if path.is_dir():
        path = path / 'book.json'
    try:
        book = Book.load(path)
    except (ValueError, OSError) as e:
        print(f'错误：book.json 无法读取：{" ".join(str(e).split())[:300]}', file=sys.stderr)
        return 1
    out = path.parent
    ids = None
    if a.chapters:
        ids = [book.chapters[i].id for i in parse_chapters(a.chapters, len(book.chapters))]
        if not ids:
            print('错误：--chapters 没有选中任何已翻译的章节', file=sys.stderr)
            return 1
    voice = a.voice or read_manifest(out / 'audio').get('voice') or default_voice()
    if voice == 'ai':
        from .voicepick import suggest_voice
        settings = LLMSettings.from_env()
        llm = make_llm(settings, data / 'llm-cache')
        pick = suggest_voice(book, llm, kokoro=bool(kokoro_url()))
        if pick is None:
            print('错误：AI 没有给出可用的推荐，请用 --voice 指定音色', file=sys.stderr)
            return 1
        voice = pick[0]
        print(f'AI 推荐音色 {voice}：{pick[1]}（约 ${llm.usage.cost:.3f}）', file=sys.stderr)
    if is_kokoro(voice) and not kokoro_url():
        print(f'错误：{voice} 是 Kokoro 的音色，要先设置 READBUDDY_KOKORO_URL（Kokoro 服务的地址）', file=sys.stderr)
        return 1
    n = len(ids) if ids is not None else len(book.chapters)
    print(f'《{book.title}》生成朗读：{n} 章，音色 {voice}（已合成的段落走缓存 {data / "tts-cache"}）', file=sys.stderr)
    try:
        res = build_audio(book, out, data / 'tts-cache', voice=voice, chapter_ids=ids,
                          workers=a.workers, log=lambda s: print(s, file=sys.stderr))
    except TTSError as e:
        print(f'错误：{e}。已做完的章节已经写好，重跑同一条命令会接着做。', file=sys.stderr)
        render_book(book, out, book.slug or slugify(out.name))
        return 1
    render_book(book, out, book.slug or slugify(out.name))
    total = sum(c['dur'] for c in read_manifest(out / 'audio').get('chapters', {}).values())
    print(f'完成：{len(res.done)} 章；新合成 {res.synthesized} 段（其余走缓存）；用时 {res.seconds} 秒；'
          f'全书音频共 {fmt_dur(total)}', file=sys.stderr)
    print(f'网页：{out / "index.html"}（章节页顶栏「朗读」）', file=sys.stderr)
    if a.m4b:
        print('合成整本 m4b…', file=sys.stderr)
        try:
            m4b, n = make_m4b(book, out)
        except TTSError as e:
            print(f'错误：m4b 没合成：{e}', file=sys.stderr)
            return 1
        print(f'有声书：{m4b}（{n} 章）', file=sys.stderr)
    return 0


def cmd_publish(a, data: Path) -> int:
    """把命令行生成的阅读页（out/<书名>/，连同每章朗读）发布到 Cloudflare Pages。项目名记在输出目录的 publish.json。"""
    import time

    from .publish import CFSettings, PublishError, check_project, default_project, fmt_size, plan, publish

    path = Path(a.book_json)
    if path.is_dir():
        path = path / 'book.json'
    out = path.parent
    if (out / 'meta.json').is_file():
        print('错误：这是网页界面里的书，请在网页的书籍详情页点「发布到网上」', file=sys.stderr)
        return 1
    try:
        book = Book.load(path)
    except (ValueError, OSError) as e:
        print(f'错误：book.json 无法读取：{" ".join(str(e).split())[:300]}', file=sys.stderr)
        return 1
    if not (out / 'index.html').is_file():
        print(f'错误：{out} 里还没有阅读页，先运行 render 或 translate', file=sys.stderr)
        return 1
    cf = CFSettings.from_env()
    if not cf.enabled:
        print(f'错误：没有配置 Cloudflare：请在 .env 里填 {"、".join(cf.missing)}'
              '（令牌只需要 Account → Cloudflare Pages → Edit 权限）', file=sys.stderr)
        return 1
    state_file = out / 'publish.json'
    try:
        state = json.loads(state_file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        state = {}
    fixed = state.get('project', '') if state.get('at') else ''
    if fixed and a.project and a.project != fixed:
        print(f'错误：这本书已经发布到项目 {fixed}，项目名不能再改', file=sys.stderr)
        return 1
    slug = book.slug or slugify(out.name)
    name = a.project or fixed or default_project(slug)
    try:
        check_project(name)
    except PublishError as e:
        print(f'错误：{e}', file=sys.stderr)
        return 1
    p = plan(book, out)
    print(f'《{book.title}》发布到 Cloudflare Pages 项目 {name}：{p.chapters} 章阅读页，其中 {len(p.audio)} 章带朗读；'
          f'图片和音频共 {fmt_size(p.size)}（不带整本 m4b）', file=sys.stderr)
    for x in p.skipped:
        print(f'  {x["id"]} {x["title"][:40]}：音频 {fmt_size(x["size"])}，超过 25 MB，这一章不带朗读', file=sys.stderr)
    if not fixed:
        print('提示：发布后任何拿到网址的人都能看；只给自己看的话，在 Cloudflare 控制台 Zero Trust → Access '
              '给这个网址加一条只允许你邮箱登录的规则。项目名发布后不能再改（用 --project 换一个）。', file=sys.stderr)
        if not a.yes:
            try:
                answer = input('开始发布？[y/N] ')
            except EOFError:
                print('非交互环境，请加 --yes 直接开始', file=sys.stderr)
                return 1
            if answer.strip().lower() not in ('y', 'yes'):
                print('已取消', file=sys.stderr)
                return 0
    last = {'n': -1}

    def progress(ev: dict) -> None:
        if ev.get('stage') == 'upload' and ev['done_files'] != last['n']:
            last['n'] = ev['done_files']
            print(f'  上传 {ev["done_files"]} / {ev["files"]} 个文件（{fmt_size(ev["done_bytes"])} / '
                  f'{fmt_size(ev["bytes"])}）', file=sys.stderr)
        elif ev.get('stage') == 'deploy':
            print('  部署…', file=sys.stderr)

    started = time.time()

    def created(project: str) -> None:
        state_file.write_text(json.dumps({**state, 'created': project}, ensure_ascii=False, indent=1), encoding='utf-8')

    try:
        res = publish(book, out, name, cf, slug=slug, progress=progress, new=not fixed,
                      owned=state.get('created', ''), on_created=created)
    except PublishError as e:
        print(f'错误：发布失败：{e}', file=sys.stderr)
        return 1
    state = {'project': res.project, 'url': res.url, 'deployment_url': res.deployment_url, 'at': started,
             'created': state.get('created', '') or (res.project if not fixed else '')}
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'完成：{res.files} 个文件，这次上传 {res.uploaded} 个（其余线上已有）；用时 {res.seconds} 秒', file=sys.stderr)
    print(f'网址：{res.url}', file=sys.stderr)
    return 0


def cmd_ping() -> int:
    ok, msg = ping(LLMSettings.from_env(), make_llm)
    print(msg, file=sys.stderr)
    jev = JevSettings.from_env()
    if jev.enabled:
        jok, jmsg = jev_ping(jev)
        print(jmsg, file=sys.stderr)
        ok = ok and jok
    return 0 if ok else 1


def cmd_serve(a, data: Path) -> int:
    import uvicorn                               # 只有网页服务要用，命令行其他子命令不需要装

    from .web.app import create_app
    uvicorn.run(create_app(data), host=a.host, port=a.port, log_level='info')
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='readbuddy', description='书搭子：英文 EPUB → 中英对照学习网页')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('fetch-dict', help='下载 ECDICT、PHRASE List 和 CEFR-J 词表并建词库（只需一次）')
    t = sub.add_parser('translate', help='翻译一本书并生成网页')
    t.add_argument('epub')
    t.add_argument('-o', '--out', help='输出目录（默认 out/<书名>）')
    t.add_argument('--chapters', help='只翻译部分章节，如 1-3 或 2,5')
    t.add_argument('--yes', action='store_true', help='不询问，直接开始')
    t.add_argument('--dry-run', action='store_true', help='只解析和估算费用，不调用大模型')
    t.add_argument('--no-long', action='store_true', help='不做长难句解析（默认翻译时顺带做）')
    lg = sub.add_parser('long', help='对已翻译的章节补做长难句解析（不重新翻译）')
    lg.add_argument('epub')
    lg.add_argument('-o', '--out', help='已有的输出目录（默认 out/<书名>，里面要有 book.json）')
    lg.add_argument('--chapters', help='只补做部分章节，如 1-3 或 2,5')
    lg.add_argument('--yes', action='store_true', help='不询问，直接开始')
    lg.add_argument('--dry-run', action='store_true', help='只估算费用，不调用大模型')
    r = sub.add_parser('render', help='用已有的 book.json 重新生成网页（不调用大模型）')
    r.add_argument('book_json')
    r.add_argument('-o', '--out')
    au = sub.add_parser('audio', help='给已翻译的章节生成英文朗读（每章 mp3 + 句子时间表；加 --m4b 再合成整本）')
    au.add_argument('book_json', help='book.json 或它所在的输出目录')
    au.add_argument('--voice', help='edge-tts 音色，如 en-US-ChristopherNeural、en-GB-OliverNeural；'
                                    'Kokoro 音色，如 af_heart、bf_emma（要设置 READBUDDY_KOKORO_URL）；'
                                    'ai = 让 AI 按书的内容挑（轻量模型一次调用）。默认沿用上次的，'
                                    '否则读 READBUDDY_TTS_VOICE，再否则 en-US-AndrewNeural')
    au.add_argument('--chapters', help='只做部分章节（按 book.json 里的顺序），如 1-3 或 2,5')
    au.add_argument('--m4b', action='store_true', help='做完后把所有已有音频的章节合成整本 audio/book.m4b（要 ffmpeg）')
    au.add_argument('--workers', type=int, default=3, help='同时合成的段落数（默认 3；Kokoro 固定一次一批）')
    pb = sub.add_parser('publish', help='把阅读页（连同每章朗读）发布到 Cloudflare Pages')
    pb.add_argument('book_json', help='book.json 或它所在的输出目录（out/<书名>）')
    pb.add_argument('--project', help='Pages 项目名（第一次发布时用；默认用书名生成，发布后不能再改）')
    pb.add_argument('--yes', action='store_true', help='第一次发布也不询问，直接开始')
    sub.add_parser('ping', help='测试大模型连接')
    w = sub.add_parser('serve', help='启动网页界面（书架、上传、翻译进度、阅读）')
    w.add_argument('--host', default='127.0.0.1', help='监听地址（默认 127.0.0.1；容器里用 0.0.0.0，由端口映射限制在本机）')
    w.add_argument('--port', type=int, default=8781)
    a = ap.parse_args(argv)
    data = data_dir()
    try:
        if a.cmd == 'fetch-dict':
            fetch(data)
            fetch_list(data)
            fetch_cefrj(data)
            return 0
        if a.cmd == 'render':
            return cmd_render(a, data)
        if a.cmd == 'ping':
            return cmd_ping()
        if a.cmd == 'serve':
            return cmd_serve(a, data)
        if a.cmd == 'audio':
            return cmd_audio(a, data)
        if a.cmd == 'publish':
            return cmd_publish(a, data)
        if a.cmd == 'long':
            return cmd_long(a, data)
        return cmd_translate(a, data)
    except (EpubError, LLMError, FileNotFoundError, RuntimeError) as e:
        print(f'错误：{e}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\n已中断。已完成的批次都在缓存里，重跑同一条命令会接着翻。', file=sys.stderr)
        return 130
