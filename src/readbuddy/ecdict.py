"""ECDICT 词库（MIT，https://github.com/skywind3000/ECDICT）：下载 CSV → 建 SQLite → 查等级、音标、短释义、原形。

单词等级（docs/adr/0001-cefrj-first-word-levels.md）：考试标签、CEFR-J 词表、wordfreq 词频档取较低的一档。
"""
from __future__ import annotations

import csv
import functools
import os
import re
import sqlite3
import sys
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ECDICT_URL = 'https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv'
# CEFR-J Wordlist v1.5（东京外国语大学投野研究室，注明出处可免费用）：A1~B2 约 7800 词
CEFRJ_URL = ('https://raw.githubusercontent.com/openlanguageprofiles/olp-en-cefrj/master/'
             'cefrj-vocabulary-profile-1.5.csv')
CEFRJ_FILE = 'cefrj.csv'       # 放在词库同一个目录（data/）
LEVEL_TAGS = {'zk': 0, 'gk': 1, 'cet4': 2, 'cet6': 3, 'ky': 4, 'toefl': 5, 'ielts': 5, 'gre': 6}
LEVEL_NAMES = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'}
BEYOND = 7
CEFR_LEVELS = {'A1': 0, 'A2': 1, 'B1': 2, 'B2': 3}     # CEFR-J 档 → 等级
# CEFR-J 查不到的词按 wordfreq 的 Zipf 词频分档：(Zipf 下限, 等级)，低于最后一档（含查不到）→ 超纲
ZIPF_BANDS = [(5.0, 0), (4.5, 2), (4.0, 3), (3.5, 4), (3.0, 5), (2.5, 6)]
# PHRASE List 短语按名次定级：(名次上限, 等级)，超出最后一档 → 超纲（单词不再用 ECDICT 的词频名次）
FREQ_BANDS = [(3000, 0), (6000, 3), (10000, 4), (15000, 5), (25000, 6)]
# ECDICT exchange 的「1:」字段里算真正变形的类型：过去式、过去分词、三单、复数、比较级、最高级。
# 现在分词（i）要看语境词性：当动词用才算（名词化的 longing、shelling 不算）
INFLECTIONS = frozenset('pd3srt')
VERB_POS = ('VERB', 'AUX')
# 变形类型 → 语境里该是什么词性才算这种变形（重算已有词条时换原形用，见 context_lemma）
KIND_POS = {'p': VERB_POS, 'd': VERB_POS, '3': VERB_POS, 'i': VERB_POS, 's': ('NOUN', 'PROPN'),
            'r': ('ADJ', 'ADV'), 't': ('ADJ', 'ADV')}
MAX_SENSE_LINES = 4      # 本书小词典每个词头最多几行释义（每行一个词性）
# spaCy 词性 → ECDICT 词性前缀，按优先级分组：先找第一组，找不到再找下一组
UPOS_TAGS: dict[str, tuple[tuple[str, ...], ...]] = {
    'VERB': (('v.', 'vt.', 'vi.'),),
    'AUX': (('aux.',), ('v.', 'vt.', 'vi.')),
    'NOUN': (('n.',),), 'PROPN': (('n.',),),
    'ADJ': (('a.', 'adj.'),),
    'ADV': (('adv.',),),
    'ADP': (('prep.',),),
    'CCONJ': (('conj.',),), 'SCONJ': (('conj.',),),
    'PRON': (('pron.',),),
    'DET': (('art.', 'a.'),),
    'NUM': (('num.',),),
    'INTJ': (('int.', 'interj.'),),
}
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
    oxford: int = 0      # 1 = 牛津 3000 核心词
    collins: int = 0     # 柯林斯星级 1~5，0 = 没有


def freq_level(rank: int) -> int:
    """按名次分档（FREQ_BANDS）；名次 ≤0 或超出最后一档 → 超纲。只给 PHRASE List 短语用。"""
    if rank > 0:
        for limit, level in FREQ_BANDS:
            if rank <= limit:
                return level
    return BEYOND


@functools.lru_cache(maxsize=65536)
def zipf_level(word: str) -> int:
    """wordfreq 的 Zipf 词频分档（ZIPF_BANDS）；低于最后一档或查不到 → 超纲。"""
    from wordfreq import zipf_frequency        # 第一次查时才载入词频数据
    z = zipf_frequency(word, 'en')
    return next((level for low, level in ZIPF_BANDS if z >= low), BEYOND)


def load_cefrj(path) -> dict[str, int]:
    """读 CEFR-J 词表 CSV（列 headword、pos、CEFR）→ {小写词: 等级}。词头里用 / 分开的异体（adviser/advisor）各算一个；
    同一个词有几个词性时取最低的一档。读不了、格式不对的行跳过。"""
    out: dict[str, int] = {}
    with open(path, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            level = CEFR_LEVELS.get((r.get('CEFR') or '').strip().upper())
            if level is None:
                continue
            for w in (r.get('headword') or '').split('/'):
                w = w.strip().lower()
                if w:
                    out[w] = min(level, out.get(w, level))
    return out


def _int(v) -> int:
    v = (v or '').strip()
    return int(v) if v.isdigit() else 0


def _cut(s: str, max_len: int) -> str:
    return s if len(s) <= max_len else s[:max_len - 1] + '…'


def line_tags(line: str) -> set[str]:
    """一行释义开头的词性前缀（'n./v. 希望' → {'n.', 'v.'}）；没有前缀返回空集。"""
    m = _POS_RE.match(line)
    return set(m.group(1).split('/')) if m else set()


def best_sense(lines: list[str], upos: str) -> int:
    """和 spaCy 词性对得上的那一行释义的序号；都对不上（或没有词性）返回 0，即照原来的行序。"""
    for tier in UPOS_TAGS.get(upos, ()):
        for i, line in enumerate(lines):
            if line_tags(line) & set(tier):
                return i
    return 0


def build_db(csv_path, db_path) -> int:
    """CSV → SQLite。键是小写词形；大小写重复时保留本身就是小写的那条（truth 优先于 Truth）。"""
    db_path = Path(db_path)
    tmp = db_path.with_suffix('.tmp')
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT, oxford INTEGER, collins INTEGER)')
    sql = ('INSERT INTO d VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(k) DO UPDATE SET word=excluded.word, '
           'phonetic=excluded.phonetic, translation=excluded.translation, tag=excluded.tag, frq=excluded.frq, '
           'bnc=excluded.bnc, exchange=excluded.exchange, oxford=excluded.oxford, collins=excluded.collins '
           'WHERE excluded.word = excluded.k')
    n = 0
    batch: list[tuple] = []
    with open(csv_path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            w = r['word'] or ''
            batch.append((w.lower(), w, r['phonetic'] or '', r['translation'] or '', r['tag'] or '',
                          _int(r['frq']), _int(r['bnc']), r['exchange'] or '', _int(r.get('oxford')),
                          _int(r.get('collins'))))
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


def fetch_cefrj(data_dir) -> Path:
    """下载 CEFR-J 词表（约 230 KB，已下载就跳过），返回 CSV 路径。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / CEFRJ_FILE
    if not path.exists():
        print('下载 CEFR-J 词表（约 230 KB）…', file=sys.stderr)
        part = path.with_suffix('.part')
        try:
            urllib.request.urlretrieve(CEFRJ_URL, part)
            if not load_cefrj(part):
                raise OSError('文件里没有词条')
            os.replace(part, path)
        except (OSError, ValueError, csv.Error) as e:   # 含 URLError / HTTPError / 磁盘写入错误 / 内容不对
            try:
                part.unlink()
            except OSError:
                pass
            raise RuntimeError(f'下载 CEFR-J 词表失败：{e}。请检查网络后重试') from None
    print(f'CEFR-J 词表：{len(load_cefrj(path))} 词 → {path}', file=sys.stderr)
    return path


class Dictionary:
    def __init__(self, db_path, cefrj_path=None):
        """cefrj_path 默认是词库同目录的 cefrj.csv；没有这个文件（或读不了）时不用 CEFR-J，只按考试标签和词频定级。"""
        if not Path(db_path).exists():
            raise FileNotFoundError(f'找不到词库 {db_path}，请先运行：python -m readbuddy fetch-dict')
        cefrj_path = Path(db_path).with_name(CEFRJ_FILE) if cefrj_path is None else Path(cefrj_path)
        try:
            self.cefrj = load_cefrj(cefrj_path)
        except (OSError, ValueError, csv.Error):
            self.cefrj = {}
        self.con = sqlite3.connect(Path(db_path).resolve().as_uri() + '?mode=ro', uri=True, check_same_thread=False)
        self._cache: dict[str, Entry | None] = {}
        self._lock = threading.Lock()
        cols = {r[1] for r in self.con.execute('PRAGMA table_info(d)')}
        # v1.3 之前建的库没有 oxford、collins 两列：照样能用（定级不用这两列），由命令行提示重建
        self.legacy = not {'oxford', 'collins'} <= cols
        self._cols = ('word, phonetic, translation, tag, frq, bnc, exchange'
                      + (', 0, 0' if self.legacy else ', oxford, collins'))

    def close(self) -> None:
        self.con.close()

    def entry(self, word: str) -> Entry | None:
        k = word.lower()
        if k in self._cache:
            return self._cache[k]
        with self._lock:
            row = self.con.execute(f'SELECT {self._cols} FROM d WHERE k=?', (k,)).fetchone()
        e = None if row is None else Entry(row[0], row[1], row[2], tuple(row[3].split()), row[4], row[5], row[6],
                                           row[7] or 0, row[8] or 0)
        self._cache[k] = e
        return e

    def multiword(self, first: str) -> tuple[str, ...]:
        """以 first 开头的多词词条（小写词头，按字母序）。只要 2~5 个词、全小写、不含数字的；
        第一条释义以领域标签（[医]、[法]、[计]……）开头的是专业术语，不要。
        不缓存：调用方 PhraseIndex 按第一个词缓存过滤、建好索引的结果。"""
        first = first.lower()
        with self._lock:
            rows = self.con.execute('SELECT word, translation FROM d WHERE k >= ? AND k < ? ORDER BY k',
                                    (first + ' ', first + '!')).fetchall()
        out = []
        for word, tr in rows:
            lines = [x.strip() for x in re.split(r'\\n|\n', tr or '') if x.strip()]
            if word == word.lower() and _MULTIWORD_RE.match(word) and lines and not _DOMAIN_RE.match(lines[0]):
                out.append(word)
        return tuple(out)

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

    def inflection_base(self, key: str, upos: str = '') -> str | None:
        """key 是另一个词的真正变形（时态、复数、比较级、分词）时返回那个原形，否则 None。依据 ECDICT 的 exchange：
        「0:」是原形，「1:」是变形类型；只是现在分词（i）时还要看语境词性 upos，当动词用才算变形，
        名词化的 -ing 词（the shelling）不算。原形就是自己（excited）或词库里没有原形的，返回 None。"""
        e = self.entry(key)
        if e is None:
            return None
        fields = dict(part.split(':', 1) for part in e.exchange.split('/') if ':' in part)
        base, kinds = fields.get('0', '').lower(), set(fields.get('1', ''))
        if not base or base == key.lower() or self.entry(base) is None:
            return None
        if set(fields) - {'0', '1'}:
            # 本身也是一个词（rose 有自己的复数 roses，ground、found 也是）：只在语境词性对得上变形类型时才算变形
            return base if any(upos in KIND_POS.get(k, ()) for k in kinds) else None
        return base if kinds & INFLECTIONS or ('i' in kinds and upos in VERB_POS) else None

    def lemma(self, key: str, upos: str = '') -> str:
        """词条用的原形：真正的变形（comes、rang、landmarks）换成有释义的原形，其他照旧。"""
        base = self.inflection_base(key, upos)
        be = self.entry(base) if base else None
        return base if be is not None and be.translation else key.lower()

    def context_lemma(self, key: str, upos: str) -> str:
        """比 lemma 更保守：只有语境词性 upos 对得上变形类型时才换成原形（comes 作动词 → come），
        本身也是一个词的（rose 作名词不换成 rise，excited 作形容词）和没有语境词性的一律不换。
        重算已经写进 book.json 的词条（enrich.relevel）用：宁可不换，不能把对的词头换错。"""
        base = self.lemma(key, upos)
        if not upos or base == key.lower():
            return key
        e = self.entry(key)             # lemma 换了原形，说明 key 在词库里
        fields = dict(part.split(':', 1) for part in e.exchange.split('/') if ':' in part)
        return base if any(upos in KIND_POS.get(k, ()) for k in fields.get('1', '')) else key

    def exam_level(self, key: str) -> int | None:
        """词条本身的考试标签里最低的一档；没有标签返回 None。"""
        e = self.entry(key)
        levels = [LEVEL_TAGS[t] for t in e.tags if t in LEVEL_TAGS] if e is not None else []
        return min(levels) if levels else None

    def level(self, key: str, upos: str = '') -> int:
        """单词等级：各来源取较低的一档（docs/adr/0001-cefrj-first-word-levels.md）。
        - 考试标签：词条本身没有时，借原形的，但只限真正的变形（见 inflection_base，-ing 词要看语境词性 upos）；
        - CEFR-J 能查到（只按原词查，不借原形）：CEFR-J 档和考试标签取较低；
        - CEFR-J 查不到：考试标签和 wordfreq 词频档取较低；都没有 → 超纲。"""
        k = key.lower()
        exam = self.exam_level(k)
        if exam is None:
            base = self.inflection_base(k, upos)
            exam = self.exam_level(base) if base else None
        other = self.cefrj.get(k)
        if other is None:
            other = zipf_level(k)
        return other if exam is None else min(exam, other)

    def senses(self, key: str, limit: int = MAX_SENSE_LINES) -> list[str]:
        """紧凑后的释义行（每行带词性前缀、最多 4 个义项），按词典原来的行序，最多 limit 行。"""
        e = self.entry(key)
        if e is None:
            return []
        lines = [x.strip() for x in re.split(r'\\n|\n', e.translation)]
        lines = [x for x in lines if x and not x.startswith('[网络]')]
        plain = [x for x in lines if not _DOMAIN_RE.match(x)]    # 专业领域行（[医] …）优先丢掉
        return [c for c in (self._compact(x) for x in (plain or lines)) if c][:limit]

    def short_def(self, key: str, max_len: int = 60) -> str:
        return _cut('；'.join(self.senses(key, limit=2)), max_len)

    def dict_def(self, key: str, max_len: int = 60) -> str:
        """本书小词典里的释义：最多 4 行（每行超长截断），用换行连接；网页弹窗按词性挑行。"""
        return '\n'.join(_cut(x, max_len) for x in self.senses(key))

    def common_def(self, key: str, upos: str = '', max_len: int = 40, one_line: bool = False) -> str:
        """熟词僻义候选后面附的「常用义」：词性对得上的那一行在前，再跟原来的下一行，最多两行；one_line 只给词性对得上的那一行。"""
        lines = self.senses(key)
        if not lines:
            return ''
        i = best_sense(lines, upos)
        if one_line:
            return _cut(lines[i], max_len)
        return _cut('；'.join(([lines[i]] + lines[:i] + lines[i + 1:])[:2]), max_len)

    def polysemous(self, key: str) -> bool:
        """有多个义项：至少 2 行释义，或者 1 行里至少 4 个义项。"""
        lines = self.senses(key)
        if len(lines) != 1:
            return len(lines) >= 2
        return len(_SENSE_SEP.split(_POS_RE.sub('', lines[0]))) // 2 + 1 >= 4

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
