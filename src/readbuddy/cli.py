"""命令行：python -m readbuddy <子命令>。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from pydantic import BaseModel

from .cost import estimate
from .ecdict import Dictionary, fetch
from .enrich import finalize
from .epub import Epub, EpubError
from .extract import extract
from .glossary import build_glossary, locate_names, translate_titles
from .llm import LLMError, LLMSettings, make_llm
from .model import Book
from .nlp import analyze
from .phrases import PhraseIndex, fetch_list, load_list, unify_phrase_levels
from .render import render_book
from .translate import translate_book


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


def cmd_translate(a, data: Path) -> int:
    dic = Dictionary(data / 'ecdict.db')
    try:
        return _translate(a, data, dic)
    finally:
        dic.close()


def _translate(a, data: Path, dic: Dictionary) -> int:
    if dic.legacy:
        print('提示：词库是旧版（缺牛津 3000 和柯林斯星级），cannot 这类没有词频名次的词会被当成超纲；'
              '运行 python -m readbuddy fetch-dict 重建（已下载的文件不会重新下载）', file=sys.stderr)
    ranks = load_list(data / 'phrase-list.tsv')
    if not ranks:
        print(f'提示：没有短语表 {data / "phrase-list.tsv"}，候选短语只用 ECDICT 和句法分析、短语级别全靠 AI；'
              f'运行 python -m readbuddy fetch-dict 可以补上', file=sys.stderr)
    phrases = PhraseIndex(ranks, dic)
    book, images = extract(Epub.load(a.epub))
    chosen = book.chapters
    if a.chapters:
        chosen = [book.chapters[i] for i in parse_chapters(a.chapters, len(book.chapters))]
    if not chosen:
        raise EpubError('没有找到要翻译的正文章节')
    print(f'《{book.title}》共 {len(book.chapters)} 章（本次翻译 {len(chosen)} 章），正在分析英文…', file=sys.stderr)
    cands = analyze(book, phrases)          # 专名预扫看全书：试译几章和整本跑出来的术语表（也就是缓存键）一致
    settings = LLMSettings.from_env()
    titles = sum(1 + bool(ch.subtitle) for ch in book.chapters)       # 术语表、标题都按全书翻
    print_estimate(estimate(book.model_copy(update={'chapters': chosen}), settings, names=len(cands), titles=titles))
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
    t0 = time.time()
    llm = make_llm(settings, data / 'llm-cache')
    print('统一专名译名、翻译章节标题…', file=sys.stderr)
    book.glossary = build_glossary(book, cands, llm)
    translate_titles(book, llm)
    book.chapters = chosen
    locate_names(book)
    print('翻译正文…', file=sys.stderr)
    report = translate_book(book, llm, dic, settings.max_workers)
    unify_phrase_levels(book, phrases)      # 各章并行翻完后，按全书顺序统一短语级别
    finalize(book, dic)

    slug = book_slug(a.epub, book.title)
    out = Path(a.out) if a.out else Path('out') / slug
    (out / 'images').mkdir(parents=True, exist_ok=True)
    used = {p.src for ch in book.chapters for p in ch.paras if p.kind == 'image'}
    for src, blob in images.items():
        if src in used:
            (out / src).write_bytes(blob)
    book.slug = slug
    book.save(out / 'book.json')
    render_book(book, out, slug)

    u = llm.usage
    summary = {'seconds': round(time.time() - t0), 'usage': u.to_dict(), 'pending': report.pending,
               'suspect': report.suspect, 'blocked': report.blocked}
    (out / 'report.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'完成：用时 {summary["seconds"]} 秒；调用 {u.calls} 次（缓存命中 {u.cached}）；'
          f'输入 {u.input_tokens:,} / 输出 {u.output_tokens:,} tokens；约 ${u.cost:.2f}', file=sys.stderr)
    if report.pending:
        print(f'待翻译 {len(report.pending)} 段（其中被审核拦截 {len(report.blocked)} 段）：'
              f'{", ".join(report.pending[:20])}{" …" if len(report.pending) > 20 else ""}'
              f'。重跑同一条命令会自动补上。', file=sys.stderr)
    if report.suspect:
        print(f'译文长度可疑 {len(report.suspect)} 段：{", ".join(report.suspect[:20])}', file=sys.stderr)
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_render(a) -> int:
    path = Path(a.book_json)
    try:
        book = Book.load(path)
    except (ValueError, OSError) as e:          # 含 pydantic ValidationError（坏 JSON / 字段不对）、编码错误
        msg = ' '.join(str(e).split())
        print(f'错误：book.json 无法读取：{msg[:300]}', file=sys.stderr)
        return 1
    out = Path(a.out) if a.out else path.parent
    render_book(book, out, book.slug or slugify(out.name))
    print(f'网页：{out / "index.html"}', file=sys.stderr)
    return 0


def cmd_ping() -> int:
    class Pong(BaseModel):
        ok: bool
    settings = LLMSettings.from_env()
    t0 = time.time()
    r = make_llm(settings, None).ask('light', '按要求回答。', '请回答 ok=true。', Pong, max_tokens=1000, use_cache=False)
    if r is None:
        print('模型没有给出有效回答（可能被拒答或输出格式不对）', file=sys.stderr)
        return 1
    print(f'{"连接正常" if r and r.ok else "有回应但结果不对"}：{settings.model_light} @ '
          f'{settings.effective_base_url}，{time.time() - t0:.1f} 秒', file=sys.stderr)
    return 0 if r and r.ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='readbuddy', description='书搭子：英文 EPUB → 中英对照学习网页')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('fetch-dict', help='下载 ECDICT 和 PHRASE List 并建词库（只需一次）')
    t = sub.add_parser('translate', help='翻译一本书并生成网页')
    t.add_argument('epub')
    t.add_argument('-o', '--out', help='输出目录（默认 out/<书名>）')
    t.add_argument('--chapters', help='只翻译部分章节，如 1-3 或 2,5')
    t.add_argument('--yes', action='store_true', help='不询问，直接开始')
    t.add_argument('--dry-run', action='store_true', help='只解析和估算费用，不调用大模型')
    r = sub.add_parser('render', help='用已有的 book.json 重新生成网页（不调用大模型）')
    r.add_argument('book_json')
    r.add_argument('-o', '--out')
    sub.add_parser('ping', help='测试大模型连接')
    a = ap.parse_args(argv)
    data = data_dir()
    try:
        if a.cmd == 'fetch-dict':
            fetch(data)
            fetch_list(data)
            return 0
        if a.cmd == 'render':
            return cmd_render(a)
        if a.cmd == 'ping':
            return cmd_ping()
        return cmd_translate(a, data)
    except (EpubError, LLMError, FileNotFoundError, RuntimeError) as e:
        print(f'错误：{e}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\n已中断。已完成的批次都在缓存里，重跑同一条命令会接着翻。', file=sys.stderr)
        return 130
