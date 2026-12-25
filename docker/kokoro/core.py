"""Kokoro sidecar 里不依赖 kokoro / torch 的部分：音色表，和「一批段落连起来合成 → 切回每段」的逻辑。
只用 numpy，ReadBuddy 的 pytest 直接 import 这个文件测（tests/test_kokoro_core.py），不用装 PyTorch。
设计见 docs/design/2026-12-25-kokoro.md 第 3 节。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MODEL = 'kokoro-82m-v1.0'               # 和 readbuddy.audio.KOKORO_MODEL 一致；升级模型时两边一起改
REPO_ID = 'hexgrad/Kokoro-82M'
SR = 24000                              # Kokoro 输出 24kHz 单声道

# 官方的 28 个英语音色（和 readbuddy.audio.KOKORO_CATALOG 同一份）。前缀 a = 美式、b = 英式。
VOICES = [
    'af_heart', 'af_alloy', 'af_aoede', 'af_bella', 'af_jessica', 'af_kore', 'af_nicole', 'af_nova', 'af_river',
    'af_sarah', 'af_sky',
    'am_adam', 'am_echo', 'am_eric', 'am_fenrir', 'am_liam', 'am_michael', 'am_onyx', 'am_puck', 'am_santa',
    'bf_alice', 'bf_emma', 'bf_isabella', 'bf_lily',
    'bm_daniel', 'bm_fable', 'bm_george', 'bm_lewis',
]

FRAME = SR // 100                       # 找有声部分时按 10ms 一帧看峰值
SILENCE = 0.01                          # 峰值低于它算静音（Kokoro 输出是 -1..1 的浮点）
_QUOTES = str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"', '—': '-', '–': '-'})


@dataclass
class Tok:
    start: float                        # 秒，相对整批音频开头
    end: float
    text: str


def join_paras(paras: list[str]) -> tuple[str, list[int]]:
    """用空格把段落连起来（不能用换行：kokoro 默认按换行切开分别合成），返回 (全文, 每段在全文里的起点)。"""
    starts, pos = [], 0
    for p in paras:
        starts.append(pos)
        pos += len(p) + 1
    return ' '.join(paras), starts


def locate(text: str, toks: list[Tok]) -> list[tuple[int, Tok]]:
    """token 在全文里的字符位置（按顺序往后找）。只留含字母或数字的 token（标点不算词）；找不到的丢掉。
    kokoro 的 token 保留原文（5:10、a.m.、Granny’s），所以大多能直接找到。"""
    norm = text.translate(_QUOTES)
    out, cur = [], 0
    for t in toks:
        if not any(c.isalnum() for c in t.text):
            continue
        k = norm.find(t.text.translate(_QUOTES), cur)
        if k < 0 or k - cur > 200:
            continue
        out.append((k, t))
        cur = k + len(t.text)
    return out


def cut_points(starts: list[int], located: list[tuple[int, Tok]], total: float) -> list[float]:
    """每段的起止时间 [0, c1, c2, …, total]：相邻两段之间，切在前一段最后一个词读完和后一段第一个词开始的中点。"""
    cuts = [0.0]
    for b in starts[1:]:
        prev = next((t for k, t in reversed(located) if k < b), None)
        nxt = next((t for k, t in located if k >= b), None)
        if prev and nxt:
            c = (prev.end + nxt.start) / 2
        elif nxt:
            c = nxt.start
        else:
            c = total
        cuts.append(min(max(c, cuts[-1]), total))
    cuts.append(total)
    return cuts


def voiced_span(seg: np.ndarray, head_pad: float, tail_pad: float) -> tuple[int, int]:
    """去掉首尾的静音，前后各留 head_pad / tail_pad 秒：返回保留部分的 [起, 止) 采样下标。整段都是静音就不剪。"""
    n = len(seg)
    frames = n // FRAME + (n % FRAME > 0)
    if frames == 0:
        return 0, 0
    padded = np.zeros(frames * FRAME, dtype=np.float32)
    padded[:n] = np.abs(seg)
    loud = np.flatnonzero(padded.reshape(frames, FRAME).max(axis=1) > SILENCE)
    if len(loud) == 0:
        return 0, n
    first, last = loud[0] * FRAME, min(n, (loud[-1] + 1) * FRAME)
    return max(0, first - round(head_pad * SR)), min(n, last + round(tail_pad * SR))


def split_batch(audio: np.ndarray, toks: list[Tok], paras: list[str], *, head_pad: float, tail_pad: float,
                word_shift: float = 0.0) -> list[tuple[np.ndarray, list[dict]]]:
    """整批的音频和 token 时间 → 每段的 (音频, 逐词时间)。逐词时间相对本段（修剪后）开头，再加 word_shift
    （mp3 编码器在开头垫的那一小段）。"""
    text, starts = join_paras(paras)
    located = locate(text, toks)
    cuts = cut_points(starts, located, len(audio) / SR)
    out = []
    for i, p in enumerate(paras):
        c0, c1 = round(cuts[i] * SR), round(cuts[i + 1] * SR)
        seg = audio[c0:c1]
        s0, s1 = voiced_span(seg, head_pad, tail_pad)
        seg = seg[s0:s1]
        base, dur = (c0 + s0) / SR, len(seg) / SR
        lo, hi = starts[i], starts[i] + len(p)
        words = []
        for k, t in located:
            if lo <= k < hi:
                a = min(max(t.start - base, 0.0), dur)
                b = min(max(t.end - base, a), dur)
                words.append({'start': round(a + word_shift, 3), 'end': round(b + word_shift, 3), 'text': t.text})
        out.append((seg, words))
    return out
