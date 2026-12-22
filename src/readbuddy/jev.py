"""可选的长难句判定接口 Jev：逐句问两个问题，值不值得解析（worth，0~1）和语法结构的难度（level，0~4 分），
两者合成综合分决定标不标（依据 docs/research/2026-12-21-long-sentence-judging.md、2026-12-21-pride-calibration.md）。

配置只从环境变量读（`.env`），三项都有值才启用：
- READBUDDY_JEV_BASE_URL：完整的接口地址（如 https://host/v1/systemone），直接 POST 到这里
- READBUDDY_JEV_API_KEY：令牌（请求头 Authorization: Bearer …；不写进日志、缓存和报错）
- READBUDDY_JEV_MODEL：模型名（如 jev-latest）

单句失败返回 None，由调用方改用主模型判定；连续失败 JEV_MAX_FAILS 次后本次任务剩下的句子都不再请求。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import __version__
from .llm import Usage, cache_read, cache_write

JEV_PASS = 0.46                # 综合分 =（worth + score ÷ 4）÷ 2，不低于这个值才算值得解析（《傲慢与偏见》校准）
JEV_PRICE_IN = 0.042           # 每百万输入 token 的价格（美元）；输出免费
JEV_WORKERS = 4                # 最多同时发几个请求
JEV_MAX_FAILS = 5              # 连续失败这么多次，本次任务剩下的句子都改由主模型判定
JEV_TIMEOUT = 30.0
JEV_DOWN = 'Jev 不可用，已改用主模型判定'
LONG_MIN_LEVEL = 3             # 长难句等级最低六级（默认难度六级及以上时全部显示），最高 7（超纲）
USER_AGENT = f'readbuddy/{__version__}'          # 中转会拦 Python 默认的 UA（返回 403）
# 问法逐字照抄实验（docs/research/2026-12-21-long-sentence-judging-prompts.py）：worth 是朴素的 W0，level 是 L2
WORTH_Q = ("Would a Chinese reader at CET-6 level struggle to parse this sentence's grammatical structure on first "
           "reading? Sentences that are merely long but flat (lists, chains of 'and') or casual dialogue do not count.")
LEVEL_Q = ("Rate the difficulty of this sentence's GRAMMATICAL STRUCTURE (not vocabulary, not length alone) for a "
           "Chinese learner of English, by the exam level whose reading passages typically contain sentences this hard.")
CRITERIA = [
    'CET-4: simple or compound sentences, at most one ordinary subordinate clause; flat lists and dialogue',
    'CET-6: two or three ordinary clauses (relative, object, adverbial), participle phrases, passives; '
    'linear and readable on first pass',
    'Postgraduate exam (考研): classic long difficult sentence: nested clauses, insertions between subject and verb, '
    'long subjects, common inversion; the reader must stop and analyse',
    'IELTS/TOEFL: dense academic or literary sentence combining several devices (inversion plus nested clauses plus '
    'insertions), long-distance dependencies',
    'GRE: highly compressed, multiple embeddings, ellipsis, rare constructions; meaning hinges on subtle logic',
]
QUESTIONS = {'worth': {'type': 'noul', 'instructions': WORTH_Q},
             'level': {'type': 'score', 'instructions': LEVEL_Q, 'criteria': CRITERIA}}
PING_SENTENCE = ('However little known the feelings or views of such a man may be on his first entering a '
                 'neighbourhood, this truth is so well fixed in the minds of the surrounding families, that he is '
                 'considered as the rightful property of some one or other of their daughters.')


class JevError(RuntimeError):
    """单句请求失败（超时、连不上、非 200、返回格式不对）。说明里不带令牌。"""


@dataclass
class JevSettings:
    base_url: str = ''
    api_key: str = ''
    model: str = ''

    @classmethod
    def from_env(cls, env=None) -> 'JevSettings':
        env = os.environ if env is None else env
        return cls(*(str(env.get(f'READBUDDY_JEV_{k}') or '').strip() for k in ('BASE_URL', 'API_KEY', 'MODEL')))

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    @property
    def host(self) -> str:
        return urlparse(self.base_url).hostname or ''


@dataclass
class Verdict:
    worth: bool                # 综合分 ≥ JEV_PASS
    level: int                 # 3~7
    p: float                   # worth 的原始概率
    score: float               # level 的原始分（0~4）
    combined: float            # 综合分 =（p + score ÷ 4）÷ 2


def jev_level(score: float) -> int:
    """Jev 的 0~4 分 → 等级：2 + 四舍五入，截到 3~7（长难句最低六级），不加偏移。"""
    return min(7, max(LONG_MIN_LEVEL, 2 + math.floor(score + 0.5)))


def combined_score(p: float, score: float) -> float:
    """两个问题的平均：worth 的概率和 level 分（0~4，除以 4 折成 0~1）。"""
    return (p + score / 4) / 2


def verdict(p: float, score: float) -> Verdict:
    c = combined_score(p, score)
    return Verdict(worth=c >= JEV_PASS, level=jev_level(score), p=p, score=score, combined=c)


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(v)
    return float(v)


class JevJudge:
    def __init__(self, settings: JevSettings, cache_dir=None, transport=None):
        self.settings = settings
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.http = httpx.Client(timeout=JEV_TIMEOUT, transport=transport,
                                 headers={'Authorization': f'Bearer {settings.api_key}',
                                          'Content-Type': 'application/json', 'User-Agent': USER_AGENT})
        self.usage = Usage()
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(JEV_WORKERS)
        self._fails = 0
        self.disabled = False                      # 连续失败后置位：本次任务不再请求
        self._noticed = False

    def _key(self, sentence: str) -> str:
        blob = json.dumps(['jev', self.settings.model, sentence, QUESTIONS], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def judge(self, sentence: str, use_cache: bool = True) -> Verdict:
        """判定一句；失败抛 JevError。结果按（模型、句子、问题）缓存。"""
        key = self._key(sentence)
        if use_cache:
            hit = cache_read(self.cache_dir, key)
            if hit is not None:
                try:
                    v = verdict(_num(hit['worth']), _num(hit['score']))
                except (KeyError, ValueError):
                    pass                            # 缓存坏了 → 重新问
                else:
                    with self._lock:
                        self.usage.cached += 1
                    return v
        body = {'model': self.settings.model, 'state': sentence, 'questions': QUESTIONS}
        with self._slots:
            try:
                r = self.http.post(self.settings.base_url, json=body)
            except httpx.HTTPError as e:
                raise JevError(f'连不上 Jev（{type(e).__name__}）') from None
        if r.status_code != 200:
            raise JevError(f'Jev 接口出错（{r.status_code}）')
        try:
            data = r.json()
            answers = data['answers']
            p = _num(answers['worth']['noul'])
            score = _num(answers['level']['score'])
        except (ValueError, KeyError, TypeError):
            raise JevError('Jev 返回了无法识别的内容') from None
        usage = data.get('usage') if isinstance(data.get('usage'), dict) else {}
        inp = usage.get('input_tokens') if isinstance(usage.get('input_tokens'), int) else 0
        out = usage.get('output_tokens') if isinstance(usage.get('output_tokens'), int) else 0
        with self._lock:
            self._fails = 0                         # 只有真的请求成功才算 Jev 恢复（缓存命中不算）
            self.usage.calls += 1
            self.usage.input_tokens += inp
            self.usage.output_tokens += out
            self.usage.cost += inp * JEV_PRICE_IN / 1e6
        cache_write(self.cache_dir, key, {'worth': p, 'score': score})
        return verdict(p, score)

    def try_judge(self, sentence: str) -> Verdict | None:
        """判定一句；失败或已停用返回 None（由主模型判定）。真实请求连续失败 JEV_MAX_FAILS 次后停用
        （成功的请求才清零，缓存命中不清零）。"""
        if self.disabled:
            return None
        try:
            v = self.judge(sentence)
        except JevError:
            with self._lock:
                self._fails += 1
                self.usage.failed += 1
                if self._fails >= JEV_MAX_FAILS:
                    self.disabled = True
            return None
        return v

    def judge_many(self, sentences: list[str]) -> list[Verdict | None]:
        """并发判定（最多 JEV_WORKERS 个请求同时在路上），结果按输入顺序。"""
        if not sentences:
            return []
        with ThreadPoolExecutor(max_workers=min(JEV_WORKERS, len(sentences))) as ex:
            return list(ex.map(self.try_judge, sentences))

    def close(self) -> None:
        """关掉 HTTP 连接池（用完一次任务就关）。"""
        self.http.close()

    def __enter__(self) -> 'JevJudge':
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def take_notice(self) -> bool:
        """停用后第一次调用返回 True（进度信息里只提示一次）。"""
        with self._lock:
            if self.disabled and not self._noticed:
                self._noticed = True
                return True
            return False


def make_judge(settings: JevSettings, cache_dir, transport=None) -> JevJudge | None:
    """没配置 Jev 时返回 None（完全不调用 Jev）。用完要 close()（或用 with）。"""
    return JevJudge(settings, cache_dir, transport) if settings.enabled else None


def jev_ping(settings: JevSettings, transport=None) -> tuple[bool, str]:
    """测试 Jev 连接（不走缓存），返回（是否正常, 中文说明）。说明里只有模型名和主机名。"""
    t0 = time.time()
    try:
        with JevJudge(settings, None, transport) as j:
            v = j.judge(PING_SENTENCE, use_cache=False)
    except JevError as e:
        return False, f'Jev 连接失败：{e}（{settings.model} @ {settings.host}）'
    return True, (f'Jev 连接正常：{settings.model} @ {settings.host}，{time.time() - t0:.1f} 秒'
                  f'（示例句综合分 {v.combined:.2f}、等级 {v.level}）')
