"""开跑前的费用预估（粗估，只为让人心里有数；走中转时以中转计费为准）。

系数来自两次实测：v1.1《傲慢与偏见》第 2~3 章（8,776 字符，$0.25）和 v1.2 战时日记第 6、11、19、60 章
（28,387 字符，$0.71），推算过程见 docs/superpowers/plans/2026-12-20-readbuddy-v1.3-lookup.md 的 Task 5。
"""
from __future__ import annotations

import math

from .glossary import CHUNK
from .llm import LLMSettings, price_of
from .model import Book
from .translate import make_batches

IN_PER_KCHAR = 1310          # 正文每千个英文字符的输入 token：原文、上文、术语表、候选难词和短语（不含系统提示）
RARE_IN_PER_KCHAR = 580      # 熟词僻义候选行（v1.3 新增；精简后每个候选约 19 token、每千字符约 31 个候选）
OUT_PER_KCHAR = 2080         # 正文每千个英文字符的输出 token：译文、词条、重点表达（含模型思考）
RARE_OUT_PER_KCHAR = 210     # 熟词僻义词条（估：每千字符约 7 段，每段约半条、30 token）
SYSTEM_TOKENS = 2200         # 每批的系统提示（含输出格式），走提示缓存：写入按 1.25 倍、读取按 0.1 倍计
NAME_IN, NAME_OUT = 37, 59   # 轻量模型 · 术语表：每个专名候选的输入、输出 token
TITLE_IN, TITLE_OUT = 12, 15  # 轻量模型 · 章节标题（含副标题）：每个标题的输入、输出 token
LIGHT_CALL_IN = 1200         # 轻量模型每次调用的系统提示和输出格式（太短，不走提示缓存）
SPREAD = 0.3                 # 预估区间 ±30%


def estimate(book: Book, settings: LLMSettings, names: int = 0, titles: int = 0) -> dict:
    """book：本次要翻的章节；names：专名候选个数；titles：要翻的章节标题和副标题个数（这两项都按全书算）。"""
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
    chars = sum(len(p.en) for p in paras)
    batches = sum(len(make_batches([p for p in ch.paras if p.kind == 'text'])) for ch in book.chapters)
    k = chars / 1000
    heavy_in = k * (IN_PER_KCHAR + RARE_IN_PER_KCHAR)
    heavy_out = k * (OUT_PER_KCHAR + RARE_OUT_PER_KCHAR)
    writes = min(len(book.chapters), settings.max_workers, batches)     # 同时在翻的几章各写一次提示缓存
    sys_write, sys_read = writes * SYSTEM_TOKENS, (batches - writes) * SYSTEM_TOKENS
    light_calls = math.ceil(names / CHUNK) + (1 if titles else 0)
    light_in = names * NAME_IN + titles * TITLE_IN + light_calls * LIGHT_CALL_IN
    light_out = names * NAME_OUT + titles * TITLE_OUT
    anthropic = settings.provider == 'anthropic'
    hp = price_of(settings.model_heavy) if anthropic else None
    lp = price_of(settings.model_light) if anthropic else None
    light_priced = lp is not None
    lp = lp or (0.0, 0.0)
    cost = None
    if hp is not None:
        cost = ((heavy_in + sys_write * 1.25 + sys_read * 0.1) * hp[0] + heavy_out * hp[1]
                + light_in * lp[0] + light_out * lp[1]) / 1e6
    return {'chapters': len(book.chapters), 'paragraphs': len(paras), 'chars': chars, 'batches': batches,
            'light_calls': light_calls, 'input_tokens': int(heavy_in + sys_write + sys_read + light_in),
            'output_tokens': int(heavy_out + light_out), 'model': settings.model_heavy,
            'model_light': settings.model_light, 'light_priced': light_priced,
            'cost_usd': None if cost is None else round(cost, 2),
            'cost_exact': None if cost is None else round(cost, 6),      # 不四舍五入到分：网页按章累加用
            'cost_low': None if cost is None else round(cost * (1 - SPREAD), 2),
            'cost_high': None if cost is None else round(cost * (1 + SPREAD), 2)}
