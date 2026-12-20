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
# 无考试标签的词按词频（frq/bnc 取较小的非零排名）定级：(排名上限, 等级)，超出最后一档或无排名 → 超纲
FREQ_BANDS = [(3000, 0), (6000, 3), (10000, 4), (15000, 5), (25000, 6)]
_POS_RE = re.compile(r'^([a-z]+\.(?:/[a-z]+\.)*)\s*')
_DOMAIN_RE = re.compile(r'^\[[^\]]*\]\s*')
_SENSE_SEP = re.compile(r'(,\s*|，|；)')
# 候选短语只用 2~5 个词、全小写、只有字母（可带撇号）的多词词条：数字、连字符、sb./sth. 之类的都不要
_MULTIWORD_RE = re.compile(r"^[a-z]+(?:'[a-z]+)*(?: [a-z]+(?:'[a-z]+)*){1,4}$")


@dataclass(frozen=True)
class Entry:
    word: str
    phonetic: str
    translation: str
    tags: tuple[str, ...]
    frq: int
    bnc: int
    exchange: str


def freq_level(rank: int) -> int:
    """按词频名次分档（FREQ_BANDS）；名次 ≤0 或超出最后一档 → 超纲。单词和 PHRASE List 短语共用。"""
    if rank > 0:
        for limit, level in FREQ_BANDS:
            if rank <= limit:
                return level
    return BEYOND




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
        try:
            urllib.request.urlretrieve(ECDICT_URL, part)
            os.replace(part, csv_path)
        except OSError as e:                     # 含 URLError / HTTPError / 磁盘写入错误
            try:
                part.unlink()
            except OSError:
                pass
            raise RuntimeError(f'下载 ECDICT 失败：{e}。请检查网络后重试') from None
    n = build_db(csv_path, db)
    print(f'词库已建好：{n} 条 → {db}', file=sys.stderr)
    return db


class Dictionary:
    def __init__(self, db_path):
        if not Path(db_path).exists():
            raise FileNotFoundError(f'找不到词库 {db_path}，请先运行：python -m readbuddy fetch-dict')
        self.con = sqlite3.connect(Path(db_path).resolve().as_uri() + '?mode=ro', uri=True, check_same_thread=False)
        self._cache: dict[str, Entry | None] = {}
        self._multi: dict[str, tuple[str, ...]] = {}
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

    def multiword(self, first: str) -> tuple[str, ...]:
        """以 first 开头的多词词条（小写词头，按字母序）。只要 2~5 个词、全小写、不含数字的；
        第一条释义以领域标签（[医]、[法]、[计]……）开头的是专业术语，不要。"""
        first = first.lower()
        if first in self._multi:
            return self._multi[first]
        with self._lock:
            rows = self.con.execute('SELECT word, translation FROM d WHERE k >= ? AND k < ? ORDER BY k',
                                    (first + ' ', first + '!')).fetchall()
        out = []
        for word, tr in rows:
            lines = [x.strip() for x in re.split(r'\\n|\n', tr or '') if x.strip()]
            if word == word.lower() and _MULTIWORD_RE.match(word) and lines and not _DOMAIN_RE.match(lines[0]):
                out.append(word)
        self._multi[first] = tuple(out)
        return self._multi[first]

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
                be = self.entry(base) if base else None
                if be is not None and be.translation:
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
        return freq_level(min(ranks)) if ranks else BEYOND

    def short_def(self, key: str, max_len: int = 60) -> str:
        e = self.entry(key)
        if e is None:
            return ''
        lines = [x.strip() for x in re.split(r'\\n|\n', e.translation)]
        lines = [x for x in lines if x and not x.startswith('[网络]')]
        plain = [x for x in lines if not _DOMAIN_RE.match(x)]    # 专业领域行（[医] …）优先丢掉
        out = [self._compact(x) for x in (plain or lines)[:2]]
        s = '；'.join(x for x in out if x)
        return s if len(s) <= max_len else s[:max_len - 1] + '…'

    @staticmethod
    def _compact(line: str) -> str:
        line = _DOMAIN_RE.sub('', line)
        m = _POS_RE.match(line)
        pos, rest = (m.group(1) + ' ', line[m.end():]) if m else ('', line)
        parts = _SENSE_SEP.split(rest)    # [义, 分隔符, 义, …]
        senses = [(parts[i - 1] if i else '', parts[i].strip()) for i in range(0, len(parts), 2)]
        senses = [(sep, _DOMAIN_RE.sub('', t).strip(), bool(_DOMAIN_RE.match(t))) for sep, t in senses]
        senses = [x for x in senses if x[1]]    # 逐条去领域标签、丢空义项
        # 取前 4 条：无标签的义项优先，名额没满再用带标签的补，最后仍按原顺序
        order = [i for i, x in enumerate(senses) if not x[2]] + [i for i, x in enumerate(senses) if x[2]]
        kept = [senses[i][:2] for i in sorted(order[:4])]
        # 保留原分隔符（；表示义项组分界），逗号统一成全角
        body = ''.join((('，' if sep.startswith(',') else sep) if j else '') + t for j, (sep, t) in enumerate(kept))
        return pos + body

    def phonetic(self, key: str) -> str:
        e = self.entry(key)
        return f'/{e.phonetic}/' if e and e.phonetic else ''
