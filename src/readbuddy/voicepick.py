"""AI 推荐朗读音色：给轻量模型看书名、作者、章节名和正文开头，从 audio.CATALOG 里挑一个，附中文理由。
Kokoro 可用时（READBUDDY_KOKORO_URL）候选里再加上 Kokoro 的 28 个音色，提示词多一段说明；不可用时请求和以前完全一样。

一次调用（约 2k tokens 输入），走 llm-cache：同一本书同样的内容再问直接命中缓存、不花钱。
"""
from __future__ import annotations

import json

from pydantic import BaseModel

from .audio import CATALOG, KOKORO_CATALOG, segments
from .model import Book

EXCERPT_CHARS = 2000

SYSTEM = """你在帮一位中文母语的英语学习者给一本英文书挑朗读音色（微软 Edge 神经网络语音），他会边看中英对照边听。
从给出的音色列表里选一个最合适的，voice 只能填列表里的 id。依次考虑：
1. 叙述者：第一人称叙述时，音色性别尽量和叙述者一致（日记、回忆录尤其如此）；
2. 地域和时代：英国作者或以英国为背景的书可以考虑英式口音；
3. 文体和基调：小说、日记、非虚构、童书；沉重、幽默、悬疑、温情；categories 含 Novel 的音色更适合长篇朗读；
4. 学习者听得清：吐字清楚、语速平稳优先，不要选太戏剧化的。
group 是网页上的分组：「童声」只在童书、以孩子口吻写的书时考虑；「多语言版」和同名的标准版是同一个人的另一套模型，
两者都合适时优先标准版，除非 note 里写了质量升级。
reason 用中文写一两句（60 字以内），要提到这本书的具体特点，不要泛泛而谈。"""

SYSTEM_KOKORO = """

列表里 engine 为 kokoro 的是本地开源模型 Kokoro 的音色（id 形如 af_heart：a 美式、b 英式，f 女、m 男），
不联网、语气比微软的对话风格音色克制，适合沉重、严肃的书。grade 是官方给的音质等级：A 最好，其次 A-、B-，
C 档一般，D、F 档明显差，只考虑 C+ 及以上。traits_unofficial 是第三方博客写的风格描述（官方没有），
没有测试依据，只能作弱参考，以 grade 为准。选 Kokoro 时要在 reason 里说明为什么不选微软的音色。"""


class VoicePick(BaseModel):
    voice: str
    reason: str


def excerpt(book: Book, limit: int = EXCERPT_CHARS) -> str:
    """正文开头：按顺序取文字段落（跳过很短的，如献词、题记），凑够 limit 个字符。"""
    out, n = [], 0
    for ch in book.chapters:
        for seg in segments(ch):
            if not seg.sents or len(seg.text) < 40:
                continue
            out.append(seg.text)
            n += len(seg.text)
            if n >= limit:
                return '\n\n'.join(out)[:limit]
    return '\n\n'.join(out)[:limit]


def request(book: Book, kokoro: bool = False) -> str:
    voices = [{'id': v.id, 'group': v.group, 'accent': v.accent, 'gender': v.gender, 'categories': v.categories,
               'traits': v.traits, **({'note': v.note} if v.note else {})} for v in CATALOG]
    if kokoro:
        voices += [{'id': v.id, 'engine': 'kokoro', 'accent': v.accent, 'gender': v.gender, 'grade': v.grade,
                    'traits_unofficial': v.traits, **({'note': v.note} if v.note else {})} for v in KOKORO_CATALOG]
    return json.dumps({'title': book.title, 'author': book.author,
                       'chapters': [ch.title for ch in book.chapters[:20]],
                       'excerpt': excerpt(book), 'voices': voices}, ensure_ascii=False, indent=1)


def suggest_voice(book: Book, llm, kokoro: bool = False) -> tuple[str, str] | None:
    """返回 (音色 id, 中文理由)；模型拒答、输出不合格或选了列表外的音色时返回 None。
    kokoro：Kokoro 服务可用，把它的音色也放进候选。"""
    ids = {v.id for v in CATALOG} | ({v.id for v in KOKORO_CATALOG} if kokoro else set())
    system = SYSTEM + SYSTEM_KOKORO if kokoro else SYSTEM
    out = llm.ask('light', system, request(book, kokoro), VoicePick, max_tokens=1000)
    if out is None or out.voice not in ids:
        return None
    return out.voice, ' '.join(out.reason.split())[:200]
