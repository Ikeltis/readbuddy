"""短语：PHRASE List（Martinez & Schmitt 2012）的下载与解析。"""
from __future__ import annotations

import itertools
import os
import re
import sys
import urllib.request
from pathlib import Path

PHRASE_LIST_URL = ('https://www.norbertschmitt.co.uk/_files/ugd/5f2482_63c555de9e3f4c09af4170ba051b3bbe.doc'
                   '?dn=AL%20Martinez%20and%20Schmitt%20-%20PHRASE%20List.doc')
_RUN_RE = re.compile(rb'[\x20-\x7e\r\t]{2,}')
_ENTRY_RE = re.compile(r"\n(\d{2,5})\n([A-Z][A-Z '\-\(\)/,\.]+)\n(\d{2,6})\n")


def doc_text(data: bytes) -> str:
    """Word 97 二进制 .doc → 粗文本：取出连续的可打印 ASCII 片段（至少 2 个字符），每段一行。"""
    return '\n'.join(m.decode('latin1') for m in _RUN_RE.findall(data))


def parse_doc(data: bytes) -> list[tuple[int, str, int]]:
    """表格里的每一行 →（名次, 原样短语, 频次）。表格单元格在 .doc 里被不可打印字符隔开，抽出来正好各占一行。"""
    return [(int(r), p.strip(), int(f)) for r, p, f in _ENTRY_RE.findall(doc_text(data))]


def normalize(raw: str) -> list[str]:
    """去掉括号里的义项说明、斜杠展开、转小写：UP TO (MAXIMUM) → [up to]；THERE IS/ARE → [there is, there are]。"""
    s = re.sub(r'\([^)]*\)', ' ', raw).lower().replace('’', "'")
    s = re.sub(r'[,.]', ' ', s)
    out: list[str] = []
    for combo in itertools.product(*[w.split('/') for w in s.split()]):
        ph = ' '.join(x for x in combo if x)
        if len(ph.split()) >= 2 and ph not in out:
            out.append(ph)
    return out


def build_list(data: bytes) -> list[tuple[int, str, int]]:
    """.doc → [(名次, 短语, 频次)]，按名次排序；同一短语出现多次（USED TO 两个义项）取名次最靠前的。"""
    best: dict[str, tuple[int, int]] = {}
    for rank, raw, freq in parse_doc(data):
        for ph in normalize(raw):
            if ph not in best or rank < best[ph][0]:
                best[ph] = (rank, freq)
    return sorted(((r, ph, f) for ph, (r, f) in best.items()), key=lambda x: (x[0], x[1]))


def save_list(rows: list[tuple[int, str, int]], path) -> None:
    Path(path).write_text(''.join(f'{r}\t{ph}\t{f}\n' for r, ph, f in rows), encoding='utf-8')


def load_list(path) -> dict[str, int]:
    """phrase-list.tsv → {短语: 名次}；文件不存在时返回空表。"""
    p = Path(path)
    if not p.exists():
        return {}
    out: dict[str, int] = {}
    for line in p.read_text(encoding='utf-8').splitlines():
        cols = line.split('\t')
        if len(cols) >= 2 and cols[0].isdigit() and cols[1].strip():
            out[cols[1].strip()] = int(cols[0])
    return out


def fetch_list(data_dir) -> Path:
    """下载 PHRASE List（.doc，约 800 KB，已下载就跳过）并解析成 data/phrase-list.tsv，返回 tsv 路径。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    doc, tsv = data_dir / 'phrase-list.doc', data_dir / 'phrase-list.tsv'
    if not doc.exists():
        print('下载 PHRASE List（约 800 KB）…', file=sys.stderr)
        part = doc.with_suffix('.part')
        try:
            urllib.request.urlretrieve(PHRASE_LIST_URL, part)
            os.replace(part, doc)
        except OSError as e:                     # 含 URLError / HTTPError / 磁盘写入错误
            try:
                part.unlink()
            except OSError:
                pass
            raise RuntimeError(f'下载 PHRASE List 失败：{e}。请检查网络后重试') from None
    rows = build_list(doc.read_bytes())
    if not rows:
        raise RuntimeError(f'PHRASE List 里解析不出短语：{doc}。删掉这个文件后重新运行 fetch-dict')
    save_list(rows, tsv)
    print(f'短语表已建好：{len(rows)} 条 → {tsv}', file=sys.stderr)
    return tsv
