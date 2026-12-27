"""有声：把 book.json 里已翻译章节的英文读出来（设计见 docs/design/2026-12-22-audio.md、2026-12-25-kokoro.md）。

两个引擎，按音色名选：…Neural 走 edge-tts（联网），af_heart 这样带下划线的走 Kokoro（本地 sidecar，READBUDDY_KOKORO_URL）。
edge 按段落调 TTS；Kokoro 把短段和相邻段凑成一批合成、sidecar 再切回每段（batch_texts）。都缓存在 data/tts-cache/。
每章拼成一个 mp3，段与段之间补一小段静音；
句子起点用 TTS 给的逐词时间戳对到 Para.sents，写进 audio/c{n}.js（window.RB_AUDIO），阅读页据此高亮、点句跳转。
mp3 直接拼帧、不重新编码：时长按帧头数出来（edge-tts 是固定码率，数出来和 ffprobe 一致）。
整本 m4b 按需合成（make_m4b，要 ffmpeg）：有章节重新生成时删掉旧的 book.m4b，免得下载到过时的。

产物（都在站点目录的 audio/ 下）：
    c{n}.mp3        一章的朗读
    c{n}.js         window.RB_AUDIO = {src, dur, s: [[句子元素 id, 起始秒, 读完秒, [[词起, 词止, 读到句子几成], ...]], ...]}
    manifest.json   引擎、最近用的音色、各章的时长和音色（每章可以不同）
    book.m4b        整本（带章节）
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from base64 import b64decode
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import httpx

from .model import Book, Chapter

DEFAULT_VOICE = 'en-US-AndrewNeural'


@dataclass(frozen=True)
class Voice:
    id: str
    group: str                              # 网页下拉框里的分组
    accent: str                             # 美式 / 英式
    gender: str                             # 男 / 女
    traits: str                             # 微软 VoiceTag.VoicePersonalities 的中文
    categories: str                         # 微软 VoiceTag.ContentCategories（原文，给 AI 推荐看）
    note: str = ''                          # 补充说明（显示在下拉框里，也给 AI 推荐看）
    engine: str = 'edge'                    # edge / kokoro
    grade: str = ''                         # Kokoro 官方音色表的等级（A、A-、B-、C+ …）

    @property
    def name(self) -> str:
        if self.engine == 'kokoro':
            return self.id                      # 用官方名，如 af_heart
        n = self.id.split('-')[2].removesuffix('Neural')
        return n.replace('Multilingual', ' 多语言版')

    @property
    def label(self) -> str:
        if self.engine == 'kokoro':
            desc = f'等级 {self.grade}' + (f' · 非官方描述：{self.traits}' if self.traits else '')
        else:
            desc = self.traits
        return f'{self.name} · {self.accent}{self.gender}声 · {desc}' + (f'（{self.note}）' if self.note else '')


NOVEL, CHAT, MULTI = '适合读小说（微软标注：新闻、小说）', '对话风格', '多语言版（同一个人，另一套模型）'
GENERAL, BRITISH, CHILD = '通用', '英式', '童声（适合童书）'
UPGRADED = '微软 2024-08 发布说明里有质量升级'
# 网页上可选的音色：edge-tts list_voices() 里全部美式（17 个）和英式（2 个）音色，描述取自 VoiceTag（2026-12 实测）；
# 写死在这里，不在页面打开时去拉接口。命令行 --voice 可以填任何 edge-tts 音色。
CATALOG = [
    Voice('en-US-AriaNeural', NOVEL, '美式', '女', '积极、自信', 'News, Novel'),
    Voice('en-US-MichelleNeural', NOVEL, '美式', '女', '友好、悦耳', 'News, Novel'),
    Voice('en-US-ChristopherNeural', NOVEL, '美式', '男', '可靠、有权威感', 'News, Novel'),
    Voice('en-US-GuyNeural', NOVEL, '美式', '男', '有激情', 'News, Novel'),
    Voice('en-US-EricNeural', NOVEL, '美式', '男', '理性', 'News, Novel'),
    Voice('en-US-SteffanNeural', NOVEL, '美式', '男', '理性', 'News, Novel'),
    Voice('en-US-RogerNeural', NOVEL, '美式', '男', '活泼', 'News, Novel'),
    Voice('en-US-AndrewNeural', CHAT, '美式', '男', '温暖、自信、真诚、坦率', 'Conversation, Copilot'),
    Voice('en-US-BrianNeural', CHAT, '美式', '男', '平易近人、随意、真挚', 'Conversation, Copilot'),
    Voice('en-US-AvaNeural', CHAT, '美式', '女', '有表现力、体贴、悦耳、友好', 'Conversation, Copilot'),
    Voice('en-US-EmmaNeural', CHAT, '美式', '女', '开朗、清晰、口语化', 'Conversation, Copilot'),
    Voice('en-US-AndrewMultilingualNeural', MULTI, '美式', '男', '温暖、自信、真诚、坦率', 'Conversation, Copilot', UPGRADED),
    Voice('en-US-BrianMultilingualNeural', MULTI, '美式', '男', '平易近人、随意、真挚', 'Conversation, Copilot'),
    Voice('en-US-AvaMultilingualNeural', MULTI, '美式', '女', '有表现力、体贴、悦耳、友好', 'Conversation, Copilot', UPGRADED),
    Voice('en-US-EmmaMultilingualNeural', MULTI, '美式', '女', '开朗、清晰、口语化', 'Conversation, Copilot'),
    Voice('en-US-JennyNeural', GENERAL, '美式', '女', '友好、体贴、舒适', 'General'),
    Voice('en-GB-OliverNeural', BRITISH, '英式', '男', '友好、积极', 'General'),
    Voice('en-GB-HollieNeural', BRITISH, '英式', '女', '友好、积极', 'General'),
    Voice('en-US-AnaNeural', CHILD, '美式', '女', '可爱', 'Cartoon, Conversation'),
]
VOICES = [(v.id, v.label) for v in CATALOG]
VOICE_IDS = {v.id for v in CATALOG}

# Kokoro-82M v1.0 官方的 28 个英语音色（hexgrad/Kokoro-82M VOICES.md），等级是官方给的总评；按等级排序。
# 前缀：a = 美式、b = 英式；f = 女、m = 男。sidecar 只认这 28 个（docker/kokoro/core.py 里同样一份）。
# 每个音色：(id, 官方等级, 风格描述, 补充说明)。官方没有风格描述，这里的描述译自第三方 deAPI 的博客
# （deapi.ai/blog/kokoro-tts-guide-how-to-control-41-voices-with-nothing-but-punctuation，2026-07），
# 没有测试依据，下拉框里标「非官方描述」，给 AI 推荐时也注明。补充说明里的「读得慢」是我们实测的（ADR 0003）。
GRADES = ['A', 'A-', 'B+', 'B', 'B-', 'C+', 'C', 'C-', 'D+', 'D', 'D-', 'F+', 'F']
KOKORO_GROUP = 'Kokoro 本地朗读（按官方等级排序）'
_KOKORO_RAW = [
    ('af_heart', 'A', '有感情、温暖', '官方唯一的 A 级'),
    ('af_alloy', 'C', '中性、百搭', ''),
    ('af_aoede', 'C+', '柔和、有旋律感', ''),
    ('af_bella', 'A-', '温暖、友好', ''),
    ('af_jessica', 'D', '干练、清晰', ''),
    ('af_kore', 'C+', '有表现力、年轻', ''),
    ('af_nicole', 'B-', '自然、口语化', '读得慢'),
    ('af_nova', 'C', '有活力、播音腔', ''),
    ('af_river', 'D', '平静、克制', ''),
    ('af_sarah', 'C+', '温暖、口语化', ''),
    ('af_sky', 'C-', '明亮、轻快', ''),
    ('am_adam', 'F+', '低沉、有权威感', ''),
    ('am_echo', 'D', '中性', ''),
    ('am_eric', 'D', '温暖、适合叙述', ''),
    ('am_fenrir', 'C+', '低沉、有力', ''),
    ('am_liam', 'D', '年轻、随意', ''),
    ('am_michael', 'C+', '经典、专业', ''),
    ('am_onyx', 'D', '非常低沉、有戏剧感', ''),
    ('am_puck', 'C+', '俏皮、轻快', ''),
    ('am_santa', 'D-', '低沉、有节日气氛', ''),
    ('bf_alice', 'D', '经典英式、优雅', ''),
    ('bf_emma', 'B-', '温暖、适合叙述（标准英音）', ''),
    ('bf_isabella', 'C', '偏年轻、有表现力', ''),
    ('bf_lily', 'D', '细腻、轻柔', ''),
    ('bm_daniel', 'D', '干练、清晰', ''),
    ('bm_fable', 'C', '适合讲故事、叙述', ''),
    ('bm_george', 'C', '成熟、有权威感', ''),
    ('bm_lewis', 'D+', '自然、口语化', ''),
]
KOKORO_CATALOG = sorted(
    (Voice(vid, KOKORO_GROUP, '美式' if vid[0] == 'a' else '英式', '女' if vid[1] == 'f' else '男', traits, '',
           note, engine='kokoro', grade=grade) for vid, grade, traits, note in _KOKORO_RAW),
    key=lambda v: GRADES.index(v.grade))     # sorted 是稳定的：同等级保持上面的顺序
KOKORO_IDS = {v.id for v in KOKORO_CATALOG}


def voices(kokoro: bool) -> list[Voice]:
    """网页上可选的音色：edge 的 19 个，Kokoro 可用时再加它的 28 个。"""
    return CATALOG + KOKORO_CATALOG if kokoro else list(CATALOG)


def _find(vid: str) -> Voice | None:
    return next((v for v in (*CATALOG, *KOKORO_CATALOG) if v.id == vid), None)
# 已下架的英式音色：接口不报错，但实际用同性别的在列音色读（逐词时间戳和 Hollie / Oliver 完全一样，2026-12-24 实测）
DEPRECATED = {'en-GB-RyanNeural': 'en-GB-OliverNeural', 'en-GB-ThomasNeural': 'en-GB-OliverNeural',
              'en-GB-SoniaNeural': 'en-GB-HollieNeural', 'en-GB-LibbyNeural': 'en-GB-HollieNeural',
              'en-GB-MaisieNeural': 'en-GB-HollieNeural'}


def voice_name(vid: str) -> str:
    """音色的显示名：Andrew、Andrew 多语言版、af_heart；不认识的就用 id 中间那段。"""
    v = _find(vid)
    if v is not None:
        return v.name
    parts = vid.split('-')
    return parts[2].removesuffix('Neural') if len(parts) >= 3 else vid


def voice_label(vid: str) -> str:
    """下拉框里的文字；已下架的音色注明实际是谁的声音。"""
    v = _find(vid)
    if v is not None:
        return v.label
    if vid in DEPRECATED:
        return f'{voice_name(vid)}（已下架，实际是 {voice_name(DEPRECATED[vid])} 的声音）'
    return vid


VOICE_RE = re.compile(r'^[a-z]{2,3}-[A-Z]{2}(?:-[A-Za-z]+)?-[A-Za-z]+Neural$')
KOKORO_RE = re.compile(r'^[ab][fm]_[a-z]+$')       # Kokoro 的英语音色：a/b = 美式/英式，f/m = 女/男
GAP = 0.3                                   # 段与段之间补的静音（秒）；edge-tts 每段末尾本身还有约 0.35 秒
TICK = 10_000_000                           # edge-tts 的时间单位：100 纳秒


class TTSError(RuntimeError):
    """合成失败（重试后仍然失败）。"""


class TTSRejected(TTSError):
    """服务明确拒绝（音色不认识、模型版本不对等）：重试也没用，不重试。"""


def default_voice() -> str:
    return os.environ.get('READBUDDY_TTS_VOICE') or DEFAULT_VOICE


def check_voice(voice: str) -> str:
    if not (VOICE_RE.fullmatch(voice or '') or KOKORO_RE.fullmatch(voice or '')):
        raise TTSError(f'音色名不对：{voice}（edge 的音色像 {DEFAULT_VOICE}，Kokoro 的像 af_heart）')
    return voice


def is_kokoro(voice: str) -> bool:
    """音色名带下划线（af_heart）的走 Kokoro，…Neural 的走 edge。"""
    return bool(KOKORO_RE.fullmatch(voice or ''))


def kokoro_url() -> str:
    """Kokoro sidecar 的地址（READBUDDY_KOKORO_URL）；没设置为空串，这时网页上不出现 Kokoro 音色。"""
    return (os.environ.get('READBUDDY_KOKORO_URL') or '').strip().rstrip('/')


# ---------- 引擎 ----------

@dataclass
class Word:
    start: float                            # 秒，相对本段音频开头
    end: float
    text: str


@dataclass
class Speech:
    audio: bytes                            # mp3
    words: list[Word]


class Engine(Protocol):
    name: str                               # 进缓存键：换引擎不会误用旧音频

    async def synth(self, text: str, voice: str) -> Speech: ...


class EdgeTTS:
    """微软 Edge 朗读（edge-tts，非官方接口）：24kHz / 48kbps 单声道 mp3 + 逐词时间戳。"""
    name = 'edge'

    async def synth(self, text: str, voice: str) -> Speech:
        import edge_tts                     # 只有生成音频时才需要

        com = edge_tts.Communicate(text, voice, boundary='WordBoundary')
        audio, words = bytearray(), []
        async for ch in com.stream():
            if ch['type'] == 'audio':
                audio += ch['data']
            elif ch['type'] == 'WordBoundary':
                s = ch['offset'] / TICK
                words.append(Word(s, s + ch['duration'] / TICK, ch['text']))
        if not audio:
            raise TTSError('没有收到音频')
        return Speech(bytes(audio), words)


KOKORO_MODEL = 'kokoro-82m-v1.0'         # sidecar 返回的模型版本必须是它；升级模型时两边一起改（进缓存键，旧缓存不会误用）


class KokoroTTS:
    """本地 Kokoro sidecar（docker/kokoro/）：一次发一批段落，返回每段各自的 mp3（格式和 edge 一样）和逐词时间。
    sidecar 一次只合成一个请求，所以这边也一次只发一批（max_workers = 1）。"""
    max_workers = 1

    def __init__(self, url: str, *, timeout: float = 600.0, transport: httpx.AsyncBaseTransport | None = None):
        self.url, self.timeout, self.transport = url.rstrip('/'), timeout, transport
        self.name = 'kokoro-' + KOKORO_MODEL.removeprefix('kokoro-82m-')        # kokoro-v1.0

    @classmethod
    def from_env(cls) -> KokoroTTS | None:
        """READBUDDY_KOKORO_URL 设置了才有；没设置返回 None（网页上不显示 Kokoro 音色）。"""
        url = kokoro_url()
        return cls(url) if url else None

    async def synth(self, text: str, voice: str) -> Speech:
        return (await self.synth_batch([text], voice))[0]

    async def synth_batch(self, texts: list[str], voice: str) -> list[Speech]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as c:
                r = await c.post(f'{self.url}/synth', json={'paras': texts, 'voice': voice})
        except httpx.ConnectError as e:
            raise TTSError(f'Kokoro 服务连不上（{self.url}）') from e
        except httpx.TimeoutException as e:
            raise TTSError(f'Kokoro 服务超时（{self.url}）') from e
        except httpx.HTTPError as e:
            raise TTSError(f'Kokoro 服务出错：{type(e).__name__}: {e}') from e
        if r.status_code != 200:
            try:
                detail = str(r.json().get('detail', ''))
            except (ValueError, AttributeError):
                detail = r.text
            detail = ' '.join(detail.split())[:300]
            cls = TTSRejected if r.status_code == 400 else TTSError
            raise cls(f'Kokoro 服务返回 HTTP {r.status_code}' + (f'：{detail}' if detail else ''))
        try:
            data = r.json()
            model, paras = data.get('model'), data['paras']
            out = [Speech(b64decode(p['audio']), [Word(float(w['start']), float(w['end']), str(w['text']))
                                                   for w in p['words']]) for p in paras]
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise TTSError(f'Kokoro 服务返回的内容看不懂：{type(e).__name__}: {e}') from e
        if model != KOKORO_MODEL:
            raise TTSRejected(f'Kokoro 服务的模型是 {model}，ReadBuddy 要的是 {KOKORO_MODEL}（两边要一起升级）')
        if len(out) != len(texts):
            raise TTSError(f'Kokoro 服务返回了 {len(out)} 段，发过去的是 {len(texts)} 段')
        if not all(sp.audio for sp in out):
            raise TTSError('Kokoro 服务有一段没有返回音频')
        return out


def engine_for(voice: str, edge_factory: Callable[[], Engine] | None = None,
               kokoro_factory: Callable[[], Engine | None] | None = None) -> Engine:
    """按音色名选引擎。Kokoro 没配置（READBUDDY_KOKORO_URL 为空）时报错，不悄悄换成 edge。"""
    if is_kokoro(voice):
        eng = (kokoro_factory or KokoroTTS.from_env)()
        if eng is None:
            raise TTSError(f'{voice} 是 Kokoro 的音色，但没有配置 Kokoro 服务（READBUDDY_KOKORO_URL）')
        return eng
    return (edge_factory or EdgeTTS)()


# ---------- mp3 帧 ----------

_BR = {1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],      # MPEG-1 Layer III
       2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}          # MPEG-2 / 2.5 Layer III
_SR = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def strip_id3(data: bytes) -> bytes:
    """去掉开头的 ID3v2 标签（拼接时标签不能夹在中间）。"""
    if data[:3] == b'ID3' and len(data) >= 10:
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        return data[10 + size + (10 if data[5] & 0x10 else 0):]
    return data


def mp3_seconds(data: bytes) -> float:
    """按帧头数出 mp3 的时长（只认 Layer III；遇到对不上的字节就往后找下一个帧头）。"""
    data = strip_id3(data)
    i, n, total = 0, len(data), 0.0
    while i + 4 <= n:
        h = int.from_bytes(data[i:i + 4], 'big')
        ver, layer = (h >> 19) & 3, (h >> 17) & 3
        bri, sri, pad = (h >> 12) & 15, (h >> 10) & 3, (h >> 9) & 1
        if h >> 21 != 0x7FF or ver == 1 or layer != 1 or bri in (0, 15) or sri == 3:
            i += 1
            continue
        br, sr = _BR[1 if ver == 3 else 2][bri] * 1000, _SR[ver][sri]
        samples = 1152 if ver == 3 else 576
        size = samples // 8 * br // sr + pad
        if i + size > n:
            break
        total += samples / sr
        i += size
    return total


def silence(seconds: float, cache_dir: Path) -> bytes:
    """和 edge-tts 同格式（MPEG-2，24kHz，48kbps，单声道）的静音；没有 ffmpeg 时返回空（段间就不补静音）。"""
    if seconds <= 0 or not shutil.which('ffmpeg'):
        return b''
    path = cache_dir / f'silence-24k-48k-{round(seconds * 1000)}ms.mp3'
    if not path.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f'.{os.getpid()}.tmp')
        subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                        'anullsrc=r=24000:cl=mono', '-t', f'{seconds}', '-c:a', 'libmp3lame', '-b:a', '48k',
                        '-write_xing', '0', '-id3v2_version', '0', '-f', 'mp3', str(tmp)],
                       check=True, capture_output=True)
        os.replace(tmp, path)
    return path.read_bytes()


# ---------- 朗读内容 ----------

@dataclass
class Segment:
    key: str                                # 段落 id；章标题是 '<章 id>-title'
    text: str
    sents: list[tuple[int, int]] = field(default_factory=list)   # 空 = 不高亮（章标题）


def segments(ch: Chapter) -> list[Segment]:
    """一章要读的内容：章标题（有副标题就接在后面）+ 正文文字段落；跳过插图和脚注注释段（backref）。"""
    title = ch.title.strip()
    if ch.subtitle.strip():
        title = f'{title}. {ch.subtitle.strip()}' if title else ch.subtitle.strip()
    out = [Segment(f'{ch.id}-title', title)] if title else []
    for p in ch.paras:
        if p.kind != 'text' or p.backref or not p.en.strip():
            continue
        out.append(Segment(p.id, p.en, list(p.sents) or [(0, len(p.en))]))
    return out


_QUOTES = str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"', '—': '-', '–': '-'})


def align(text: str, words: Iterable[Word]) -> list[int | None]:
    """逐词时间戳 → 每个词在原文里的起始偏移（按顺序往后找；找不到的记 None，不影响后面的词）。"""
    norm = text.translate(_QUOTES)
    out, cur = [], 0
    for w in words:
        k = norm.find(w.text.translate(_QUOTES), cur)
        if k < 0 or k - cur > 200:              # 太远了多半是对错了位置
            out.append(None)
            continue
        out.append(k)
        cur = k + len(w.text)
    return out


@dataclass
class SentTiming:
    start: float                            # 秒，相对本段开头：句子里第一个对上的词的起点
    end: float | None                       # 最后一个对上的词读完的时刻（不含句末停顿）；一个词都没对上为 None
    words: list[tuple[float, float, float]] = field(default_factory=list)   # (词起, 词止, 读到这个词末尾时句子的几成)


def sentence_timings(text: str, sents: list[tuple[int, int]], words: list[Word], dur: float) -> list[SentTiming]:
    """每句的时间：起点、读完的时刻和逐词进度（阅读页按它推进底色，停顿时不动）。
    一个词都没对上的句子沿用上一句的起点、没有逐词进度。"""
    offs = align(text, words)
    hits = [(o, o + len(w.text), w) for o, w in zip(offs, words) if o is not None]
    out, prev, j = [], 0.0, 0
    for ss, se in sents:
        while j < len(hits) and hits[j][0] < ss:
            j += 1
        mine = []
        while j < len(hits) and hits[j][0] < se:
            mine.append(hits[j])
            j += 1
        if not mine:
            t = min(prev, dur)
            out.append(SentTiming(t, None))
            prev = t
            continue
        start = min(max(mine[0][2].start, prev), dur)
        span = max(1, se - ss)
        marks = [(max(w.start, start), max(w.end, w.start), min(1.0, (e - ss) / span)) for _, e, w in mine]
        out.append(SentTiming(start, min(max(marks[-1][1], start), dur), marks))
        prev = start
    return out


def sentence_starts(text: str, sents: list[tuple[int, int]], words: list[Word], dur: float) -> list[float]:
    """每句的起始秒（相对本段开头）。"""
    return [s.start for s in sentence_timings(text, sents, words, dur)]


# ---------- 缓存 + 并发合成 ----------

def cache_key(engine: str, voice: str, text: str) -> str:
    return hashlib.sha256(f'{engine}\n{voice}\n{text}'.encode()).hexdigest()[:32]


def batch_keys(engine: str, voice: str, batch: tuple[str, ...]) -> list[str]:
    """一批里每段的缓存键。只有一段时和按段缓存的键一样；多段时按整批的文字算（批里哪段改了，整批重新合成）。"""
    if len(batch) == 1:
        return [cache_key(engine, voice, batch[0])]
    joined = '\n\x1e\n'.join(batch)
    return [cache_key(engine, voice, f'{joined}\n#{i}') for i in range(len(batch))]


BATCH_SHORT = 20                            # Kokoro 凑批：少于这么多词的段和下一段合成一批
BATCH_MAX = 50                              # 每批最多这么多词；本身更长的段单独一批（依据见 kokoro 设计文档第 5 节）


def batch_texts(texts: list[str], short: int = BATCH_SHORT, most: int = BATCH_MAX) -> list[tuple[str, ...]]:
    """按顺序把短段和相邻段凑成批：凑够 short 个词就收一批，加上下一段会超过 most 就先收。
    收下的批还不够 short 个词（后一段太长或已到章末）时，能并进前一批（不超过 most）就并进去。"""
    out: list[list[str]] = []
    sizes: list[int] = []
    cur: list[str] = []
    n = 0

    def flush() -> None:
        nonlocal cur, n
        if not cur:
            return
        if n < short and out and sizes[-1] + n <= most:
            out[-1].extend(cur)
            sizes[-1] += n
        else:
            out.append(cur)
            sizes.append(n)
        cur, n = [], 0

    for t in texts:
        w = len(t.split())
        if cur and n + w > most:
            flush()
        cur.append(t)
        n += w
        if n >= short:
            flush()
    flush()
    return [tuple(b) for b in out]


class SpeechCache:
    """按段缓存：<key>.mp3 + <key>.json（逐词时间戳）。两个文件都在才算命中。"""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _paths(self, key: str) -> tuple[Path, Path]:
        d = self.root / key[:2]
        return d / f'{key}.mp3', d / f'{key}.json'

    def get(self, key: str) -> Speech | None:
        mp3, js = self._paths(key)
        try:
            words = [Word(*w) for w in json.loads(js.read_text(encoding='utf-8'))]
            return Speech(mp3.read_bytes(), words)
        except (OSError, ValueError, TypeError):
            return None

    def put(self, key: str, sp: Speech) -> None:
        mp3, js = self._paths(key)
        mp3.parent.mkdir(parents=True, exist_ok=True)
        tag = f'.{os.getpid()}.{threading.get_ident()}.tmp'
        for path, blob in ((mp3, sp.audio), (js, json.dumps([[w.start, w.end, w.text] for w in sp.words]).encode())):
            tmp = path.with_name(path.name + tag)
            tmp.write_bytes(blob)
            os.replace(tmp, path)


class Stopped(Exception):
    """收到停止信号。"""


async def _synth_many(texts: list[str], engine: Engine, voice: str, cache: SpeechCache, *, workers: int,
                      retries: int, backoff: float, stop: threading.Event | None,
                      on_done: Callable[[], None]) -> dict[str, Speech]:
    """合成 texts（一章按顺序的段落）里缓存没有的，返回 文字 → Speech。
    edge：一段一合成，同样的文字只合成一次。能批量合成的引擎（有 synth_batch，即 Kokoro）：按 batch_texts 凑批，
    一批里有一段没缓存就整批重新合成。并发数不超过引擎的 max_workers。"""
    batched = hasattr(engine, 'synth_batch')
    groups = list(dict.fromkeys(batch_texts(texts))) if batched else [(t,) for t in dict.fromkeys(texts)]
    out: dict[str, Speech] = {}
    todo = []
    for g in groups:
        keys = batch_keys(engine.name, voice, g)
        hits = [cache.get(k) for k in keys]
        if all(h is not None for h in hits):
            out.update(zip(g, hits))
        else:
            todo.append((g, keys))
    sem = asyncio.Semaphore(max(1, min(workers, getattr(engine, 'max_workers', workers))))
    failed = asyncio.Event()                # 有一批失败了：还在排队的批不要再发（Kokoro 一批要几十秒）

    async def one(g: tuple[str, ...], keys: list[str]) -> None:
        async with sem:
            if failed.is_set():
                return
            try:
                sps = await attempt_all(g)
            except BaseException:
                failed.set()
                raise
            for k, t, sp in zip(keys, g, sps):
                cache.put(k, sp)
                out[t] = sp
                on_done()

    async def attempt_all(g: tuple[str, ...]) -> list[Speech]:
        for attempt in range(retries + 1):
            if stop is not None and stop.is_set():
                raise Stopped
            try:
                return await engine.synth_batch(list(g), voice) if batched else [await engine.synth(g[0], voice)]
            except TTSRejected:
                raise
            except Exception as e:  # noqa: BLE001  网络、限流、服务端断开都按可重试处理
                if attempt == retries:
                    why = str(e) if isinstance(e, TTSError) else f'{type(e).__name__}: {e}'.rstrip(': ')
                    raise TTSError(f'合成失败（已重试 {retries} 次）：{why}') from e
                await asyncio.sleep(backoff * 2 ** attempt)
        raise AssertionError('unreachable')

    tasks = [asyncio.ensure_future(one(g, k)) for g, k in todo]
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return out


# ---------- 一章、全书 ----------

@dataclass
class ChapterAudio:
    id: str
    title: str
    path: Path
    dur: float


def chapter_js(src: str, dur: float, sents: list[tuple[str, SentTiming]]) -> str:
    """s 里每句：[句子元素 id, 起始秒, 读完秒（没有为 null）, [[词起, 词止, 几成], ...]]，秒保留两位、几成保留三位。"""
    def row(i: str, s: SentTiming) -> list:
        return [i, round(s.start, 3), None if s.end is None else round(s.end, 2),
                [[round(a, 2), round(b, 2), round(f, 3)] for a, b, f in s.words]]
    data = json.dumps({'src': src, 'dur': round(dur, 3), 's': [row(i, s) for i, s in sents]},
                      ensure_ascii=False, separators=(',', ':'))
    for a, b in (('<', '\\u003c'), ('>', '\\u003e'), ('&', '\\u0026')):
        data = data.replace(a, b)
    return f'window.RB_AUDIO={data};\n'


def assemble(segs: list[Segment], speech: dict[str, Speech], gap: bytes) -> tuple[bytes, float, list[tuple[str, SentTiming]]]:
    """按顺序拼成一章：返回 (mp3, 总时长, [(句子元素 id, 章内时间)])。句子元素 id 和 render.render_en 一致：<段 id>-s<k>。"""
    parts, starts, t = [], [], 0.0
    gap_dur = mp3_seconds(gap) if gap else 0.0
    for n, seg in enumerate(segs):
        if n and gap:
            parts.append(gap)
            t += gap_dur
        sp = speech[seg.text]
        audio = strip_id3(sp.audio)
        dur = mp3_seconds(audio)
        if seg.sents:
            for k, s in enumerate(sentence_timings(seg.text, seg.sents, sp.words, dur)):
                starts.append((f'{seg.key}-s{k}', SentTiming(t + s.start, None if s.end is None else t + s.end,
                                                             [(t + a, t + b, f) for a, b, f in s.words])))
        parts.append(audio)
        t += dur
    return b''.join(parts), t, starts


def _write(path: Path, blob: bytes) -> None:
    tmp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    tmp.write_bytes(blob)
    os.replace(tmp, path)


def has_ffmpeg() -> bool:
    return shutil.which('ffmpeg') is not None


def _ffmeta(s: str) -> str:
    return re.sub(r'([=;#\\\n])', r'\\\1', s)


def build_m4b(chapters: list[ChapterAudio], out: Path, title: str, author: str) -> Path:
    """用 ffmpeg 把各章 mp3 合成一个带章节标记的 m4b（AAC 64kbps）。"""
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        lst, meta = Path(td) / 'list.txt', Path(td) / 'meta.txt'
        quote = lambda p: p.resolve().as_posix().replace("'", "'\\''")   # noqa: E731  concat 清单里的单引号转义
        lst.write_text(''.join(f"file '{quote(c.path)}'\n" for c in chapters), encoding='utf-8')
        lines = [';FFMETADATA1', f'title={_ffmeta(title)}', f'artist={_ffmeta(author)}', 'genre=Audiobook']
        t = 0.0
        for c in chapters:
            end = t + c.dur
            lines += ['[CHAPTER]', 'TIMEBASE=1/1000', f'START={round(t * 1000)}', f'END={round(end * 1000)}',
                      f'title={_ffmeta(c.title)}']
            t = end
        meta.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        tmp = Path(td) / 'book.m4b'
        subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(lst),
                        '-i', str(meta), '-map_metadata', '1', '-map_chapters', '1', '-vn', '-c:a', 'aac', '-b:a', '64k',
                        '-movflags', '+faststart', '-f', 'mp4', str(tmp)], check=True, capture_output=True)
        os.replace(tmp, out)
    return out


@dataclass
class AudioResult:
    done: list[str] = field(default_factory=list)          # 这次生成了音频的章节 id
    stopped: bool = False
    seconds: float = 0.0                                    # 用时
    synthesized: int = 0                                    # 实际调 TTS 的段数（其余是缓存）


def read_manifest(audio_dir: Path) -> dict:
    try:
        return json.loads((audio_dir / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def build_audio(book: Book, site_dir, cache_dir, *, engine: Engine | None = None, voice: str = '',
                chapter_ids: Iterable[str] | None = None, workers: int = 3, retries: int = 4,
                backoff: float = 2.0, stop: threading.Event | None = None,
                progress: Callable[[dict], None] | None = None, log: Callable[[str], None] | None = None) -> AudioResult:
    """给 book 的章节生成音频，写进 site_dir/audio/。一章做完就写出这一章（中途停下，做完的章已经能听）。
    chapter_ids 为 None：全部章节。每章记下自己的音色（只重做几章时可以换音色，别的章不动）。
    有章节写出时删掉旧的 book.m4b（已过时），要整本时再调 make_m4b。"""
    voice = check_voice(voice or default_voice())
    engine = engine or engine_for(voice)
    t0 = time.monotonic()
    site, cache = Path(site_dir), SpeechCache(Path(cache_dir))
    audio_dir = site / 'audio'
    audio_dir.mkdir(parents=True, exist_ok=True)
    want = None if chapter_ids is None else set(chapter_ids)
    order = [ch for ch in book.chapters]
    chosen = [(i, ch, segments(ch)) for i, ch in enumerate(order) if want is None or ch.id in want]
    chosen = [x for x in chosen if x[2]]
    total = sum(len(s) for _, _, s in chosen)
    res, count = AudioResult(), {'done': 0}
    say = log or (lambda s: None)
    manifest = read_manifest(audio_dir)
    if manifest.get('engine') != engine.name:
        manifest = {'engine': engine.name, 'chapters': {}}                     # 换了引擎：旧的章节作废
    old_voice = manifest.get('voice', '')
    for c in manifest['chapters'].values():
        c.setdefault('voice', old_voice)                                        # 旧版 manifest 只有全书一个音色
    manifest['voice'] = voice
    gap = silence(GAP, Path(cache_dir))

    def emit(chapter: str) -> None:
        if progress:
            progress({'stage': 'audio', 'done': count['done'], 'total': total, 'chapter': chapter,
                      'chapters_done': len(res.done), 'chapters_total': len(chosen)})

    def save_manifest() -> None:
        _write(audio_dir / 'manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1).encode())

    emit('')
    for i, ch, segs in chosen:
        if stop is not None and stop.is_set():
            res.stopped = True
            break
        before = count['done']

        def on_done(cid=ch.id) -> None:
            count['done'] += 1
            res.synthesized += 1
            emit(cid)

        try:
            speech = asyncio.run(_synth_many([s.text for s in segs], engine, voice, cache, workers=workers,
                                             retries=retries, backoff=backoff, stop=stop, on_done=on_done))
        except Stopped:
            res.stopped = True
            break
        count['done'] = before + len(segs)                  # 缓存命中的段也算进进度
        blob, dur, starts = assemble(segs, speech, gap)
        _write(audio_dir / f'{ch.id}.mp3', blob)
        _write(audio_dir / f'{ch.id}.js', chapter_js(f'audio/{ch.id}.mp3', dur, starts).encode())
        manifest['chapters'][ch.id] = {'title': ch.title, 'dur': round(dur, 3), 'segments': len(segs), 'voice': voice}
        save_manifest()
        (audio_dir / 'book.m4b').unlink(missing_ok=True)    # 整本 m4b 过时了
        res.done.append(ch.id)
        emit(ch.id)
        say(f'  {ch.id} {ch.title[:40]}：{len(segs)} 段，{fmt_dur(dur)}')
    save_manifest()
    res.seconds = round(time.monotonic() - t0, 1)
    return res


def audio_chapters(book: Book, site_dir) -> list[ChapterAudio]:
    """已有音频的章节（按书中顺序）。"""
    audio_dir = Path(site_dir) / 'audio'
    chapters = read_manifest(audio_dir).get('chapters', {})
    return [ChapterAudio(ch.id, ch.title or ch.id, audio_dir / f'{ch.id}.mp3', chapters[ch.id]['dur'])
            for ch in book.chapters if ch.id in chapters and (audio_dir / f'{ch.id}.mp3').is_file()]


def make_m4b(book: Book, site_dir) -> tuple[Path, int]:
    """把所有已有音频的章节合成 audio/book.m4b，返回 (路径, 章数)。没有音频或没有 ffmpeg 时抛 TTSError。"""
    have = audio_chapters(book, site_dir)
    if not have:
        raise TTSError('还没有任何章节的音频')
    if not has_ffmpeg():
        raise TTSError('没有 ffmpeg，合成不了 m4b')
    try:
        return build_m4b(have, Path(site_dir) / 'audio' / 'book.m4b', book.title, book.author), len(have)
    except subprocess.CalledProcessError as e:
        raise TTSError(f'ffmpeg 出错：{(e.stderr or b"").decode(errors="replace").strip()[-300:]}') from None


PREVIEW_MAX = 240                           # 试听最多读这么多字符


def sample_text(book: Book) -> str:
    """试听用的句子：正文里第一句至少 6 个词的句子（太长就截到 PREVIEW_MAX，断在词边界）；找不到就读书名。"""
    first = ''
    for ch in book.chapters:
        for seg in segments(ch):
            for ss, se in seg.sents:
                s = seg.text[ss:se].strip()
                if not s:
                    continue
                first = first or s
                if len(s.split()) >= 6:
                    return _clip(s)
    return _clip(first or book.title or 'Hello.')


def _clip(s: str) -> str:
    if len(s) <= PREVIEW_MAX:
        return s
    cut = s[:PREVIEW_MAX].rsplit(' ', 1)[0].rstrip(',;:—-')
    return cut + '…'


def preview(book: Book, voice: str, cache_dir, engine: Engine | None = None) -> bytes:
    """用 voice 读一句试听，返回 mp3。和正式生成共用按段缓存：同一句同一音色第二次直接命中。"""
    voice = check_voice(voice)
    engine = engine or engine_for(voice)
    text = sample_text(book)
    speech = asyncio.run(_synth_many([text], engine, voice, SpeechCache(Path(cache_dir)), workers=1, retries=1,
                                     backoff=1.0, stop=None, on_done=lambda: None))
    return speech[text].audio


def fmt_dur(s: float) -> str:
    s = int(round(s))
    return f'{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'


def has_audio(site_dir, chapter_id: str) -> bool:
    """阅读页要不要挂播放器：这一章有 audio/<章>.js 和 .mp3。"""
    d = Path(site_dir) / 'audio'
    return (d / f'{chapter_id}.js').is_file() and (d / f'{chapter_id}.mp3').is_file()
