"""开跑前的费用预估（粗估，只为让人心里有数；走中转时以中转计费为准）。"""
from __future__ import annotations

from .llm import LLMSettings, price_of
from .model import Book
from .translate import make_batches

SYSTEM_TOKENS = 2100     # 系统提示约 2100 token（含定级标准），命中提示缓存后按 0.1 倍计
PHRASE_IN_TOKENS = 40    # 每段的候选短语列表
PHRASE_OUT_TOKENS = 40   # 每段多出来的短语释义


def estimate(book: Book, settings: LLMSettings) -> dict:
    paras = [p for ch in book.chapters for p in ch.paras if p.kind == 'text']
    chars = sum(len(p.en) for p in paras)
    batches = sum(len(make_batches([p for p in ch.paras if p.kind == 'text'])) for ch in book.chapters)
    en_tokens = chars / 4
    inp = en_tokens * 1.8 + batches * 150 + len(paras) * PHRASE_IN_TOKENS   # 原文 + 上文 + 术语表 + 候选词和短语
    sys_tok = batches * SYSTEM_TOKENS
    out = en_tokens * 2.5 + len(paras) * PHRASE_OUT_TOKENS                  # 译文 + 词条 + 重点表达
    price = price_of(settings.model_heavy) if settings.provider == 'anthropic' else None
    cost = None if price is None else (inp * price[0] + sys_tok * price[0] * 0.1 + out * price[1]) / 1e6
    return {'chapters': len(book.chapters), 'paragraphs': len(paras), 'chars': chars, 'batches': batches,
            'input_tokens': int(inp + sys_tok), 'output_tokens': int(out), 'model': settings.model_heavy,
            'cost_usd': None if cost is None else round(cost, 2)}
