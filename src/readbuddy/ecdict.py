"""ECDICT 词库（MIT，https://github.com/skywind3000/ECDICT）：下载 CSV → 建 SQLite → 查等级、音标、短释义、原形。"""
from __future__ import annotations

import csv
import os
import re
import sqlite3
import sys
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ECDICT_URL = 'https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv'
LEVEL_TAGS = {'zk': 0, 'gk': 1, 'cet4': 2, 'cet6': 3, 'ky': 4, 'toefl': 5, 'ielts': 5, 'gre': 6}
LEVEL_NAMES = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'}
BEYOND = 7
COMMON_RANK = 20000      # 不在任何词表里、但词频排名在此之内的词算「基础」，否则算「超纲」


@dataclass(frozen=True)
class Entry:
    word: str
    phonetic: str
    translation: str
    tags: tuple[str, ...]
    frq: int
    bnc: int
    exchange: str


def _int(v) -> int:
    v = (v or '').strip()
    return int(v) if v.isdigit() else 0


def build_db(csv_path, db_path) -> int:
    """CSV → SQLite。键是小写词形；大小写重复时保留本身就是小写的那条（truth 优先于 Truth）。"""
    db_path = Path(db_path)
    tmp = db_path.with_suffix('.tmp')
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT)')
    sql = ('INSERT INTO d VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(k) DO UPDATE SET word=excluded.word, '
           'phonetic=excluded.phonetic, translation=excluded.translation, tag=excluded.tag, frq=excluded.frq, '
           'bnc=excluded.bnc, exchange=excluded.exchange WHERE excluded.word = excluded.k')
    n = 0
    batch: list[tuple] = []
    with open(csv_path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            w = r['word'] or ''
            batch.append((w.lower(), w, r['phonetic'] or '', r['translation'] or '', r['tag'] or '',
                          _int(r['frq']), _int(r['bnc']), r['exchange'] or ''))
            if len(batch) >= 5000:
                con.executemany(sql, batch)
                n += len(batch)
                batch = []
    con.executemany(sql, batch)
    n += len(batch)
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    return n


def fetch(data_dir) -> Path:
    """下载 ECDICT（约 63 MB，已下载就跳过）并建库，返回数据库路径。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    csv_path, db = data_dir / 'ecdict.csv', data_dir / 'ecdict.db'
    if not csv_path.exists():
        print('下载 ECDICT（约 63 MB）…', file=sys.stderr)
        part = csv_path.with_suffix('.part')
        urllib.request.urlretrieve(ECDICT_URL, part)
        os.replace(part, csv_path)
    n = build_db(csv_path, db)
    print(f'词库已建好：{n} 条 → {db}', file=sys.stderr)
    return db


class Dictionary:
    def __init__(self, db_path):
        if not Path(db_path).exists():
            raise FileNotFoundError(f'找不到词库 {db_path}，请先运行：python -m readbuddy fetch-dict')
        self.con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, check_same_thread=False)
        self._cache: dict[str, Entry | None] = {}
        self._lock = threading.Lock()

    def entry(self, word: str) -> Entry | None:
        k = word.lower()
        if k in self._cache:
            return self._cache[k]
        with self._lock:
            row = self.con.execute('SELECT word, phonetic, translation, tag, frq, bnc, exchange FROM d WHERE k=?',
                                   (k,)).fetchone()
        e = None if row is None else Entry(row[0], row[1], row[2], tuple(row[3].split()), row[4], row[5], row[6])
        self._cache[k] = e
        return e

    def base_form(self, word: str) -> str | None:
        e = self.entry(word)
        if e is None:
            return None
        for part in e.exchange.split('/'):
            if part.startswith('0:') and part[2:]:
                return part[2:].lower()
        return None

    def resolve(self, word: str, lemma: str | None = None) -> str | None:
        """找出有释义的词头：先试 spaCy 原形，再试原词；碰到只记变形的条目（acknowledged）就跳到它的原形。"""
        for cand in (lemma, word.lower()):
            if not cand:
                continue
            e = self.entry(cand)
            if e is None:
                continue
            if not e.translation:
                base = self.base_form(cand)
                if base and self.entry(base) is not None and self.entry(base).translation:
                    return base
                continue
            return cand.lower()
        return None

    def level(self, key: str) -> int:
        e = self.entry(key)
        if e is None:
            return BEYOND
        lv = [LEVEL_TAGS[t] for t in e.tags if t in LEVEL_TAGS]
        if lv:
            return min(lv)
        ranks = [r for r in (e.frq, e.bnc) if r > 0]
        return 0 if ranks and min(ranks) <= COMMON_RANK else BEYOND

    def short_def(self, key: str, max_len: int = 60) -> str:
        e = self.entry(key)
        if e is None:
            return ''
        lines = [x.strip() for x in re.split(r'\\n|\n', e.translation)]
        lines = [x for x in lines if x and not x.startswith('[网络]')]
        s = '；'.join(lines[:2])
        return s if len(s) <= max_len else s[:max_len - 1] + '…'

    def phonetic(self, key: str) -> str:
        e = self.entry(key)
        return f'/{e.phonetic}/' if e and e.phonetic else ''
