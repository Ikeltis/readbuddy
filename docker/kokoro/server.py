"""Kokoro 朗读 sidecar：直接调 kokoro 包的小 HTTP 服务（为什么不用 Kokoro-FastAPI 见 docs/adr/0003-kokoro-sidecar.md）。

    POST /synth   {"paras": ["...", "..."], "voice": "af_heart"}
      → 200 {"model": "kokoro-82m-v1.0", "paras": [{"audio": "<base64 mp3>", "words": [{"start", "end", "text"}, ...]}, ...]}
      → 400 音色不认识 / 段落为空；500 合成失败
    GET  /health  → 200 {"model": "...", "voices": [...], "threads": 2}

一批段落用空格连起来合成（split_pattern=None，长的 kokoro 自己在句末切块），再按逐词时间切回每段、
修剪首尾空白，每段编码成和 edge-tts 一样的 mp3（MPEG-2 Layer III、24kHz、48kbps、单声道）。一次只合成一个请求。

环境变量：KOKORO_THREADS（PyTorch 线程数，默认 2）、KOKORO_HEAD_PAD / KOKORO_TAIL_PAD（每段前后留的静音秒数，
默认 0.05 / 0.3：加上 ReadBuddy 补的 0.3 秒段间静音，段间停顿约 0.65 秒，和 edge 差不多）。
"""
from __future__ import annotations

import base64
import logging
import os
import subprocess
import threading
import traceback

THREADS = int(os.environ.get('KOKORO_THREADS') or 2)
HEAD_PAD = float(os.environ.get('KOKORO_HEAD_PAD') or 0.05)
TAIL_PAD = float(os.environ.get('KOKORO_TAIL_PAD') or 0.3)
MAX_CHARS = 10_000                      # 一批最多这么多字符（ReadBuddy 一批约 50 个词，长段也就几千字符）
ENCODER_DELAY = 1105 / 24000            # libmp3lame 在开头垫的采样（576 + 529），逐词时间往后挪这么多

import numpy as np  # noqa: E402
import torch  # noqa: E402

torch.set_num_threads(THREADS)
torch.set_num_interop_threads(1)

from fastapi import FastAPI, HTTPException  # noqa: E402
from kokoro import KModel, KPipeline  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from core import MODEL, REPO_ID, SR, VOICES, Tok, join_paras, split_batch  # noqa: E402

log = logging.getLogger('kokoro-sidecar')

model = KModel(repo_id=REPO_ID).eval()
pipes = {lc: KPipeline(lang_code=lc, repo_id=REPO_ID, model=model) for lc in 'ab'}
for _v in VOICES:
    pipes[_v[0]].load_voice(_v)         # 启动时把 28 个音色都载入（镜像里已下载，不联网）
lock = threading.Lock()
app = FastAPI(title='kokoro-sidecar', docs_url=None, redoc_url=None, openapi_url=None)


class SynthIn(BaseModel):
    paras: list[str]
    voice: str


def encode_mp3(seg: np.ndarray) -> bytes:
    return subprocess.run(
        ['ffmpeg', '-nostdin', '-loglevel', 'error', '-f', 'f32le', '-ar', str(SR), '-ac', '1', '-i', 'pipe:0',
         '-c:a', 'libmp3lame', '-b:a', '48k', '-write_xing', '0', '-id3v2_version', '0', '-f', 'mp3', 'pipe:1'],
        input=seg.astype('<f4').tobytes(), capture_output=True, check=True).stdout


def synth_batch(paras: list[str], voice: str) -> list[dict]:
    text, _ = join_paras(paras)
    chunks, toks, offset = [], [], 0.0
    for r in pipes[voice[0]](text, voice=voice, speed=1, split_pattern=None):
        if r.audio is None:
            continue
        a = r.audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
        for t in r.tokens or []:
            if t.start_ts is not None and t.end_ts is not None:
                toks.append(Tok(offset + float(t.start_ts), offset + float(t.end_ts), t.text))
        chunks.append(a)
        offset += len(a) / SR
    if not chunks:
        raise RuntimeError('没有合成出音频')
    pieces = split_batch(np.concatenate(chunks), toks, paras, head_pad=HEAD_PAD, tail_pad=TAIL_PAD,
                         word_shift=ENCODER_DELAY)
    return [{'audio': base64.b64encode(encode_mp3(seg)).decode(), 'words': words} for seg, words in pieces]


@app.get('/health')
def health():
    return {'model': MODEL, 'voices': VOICES, 'threads': THREADS}


@app.post('/synth')
def synth(body: SynthIn):
    if body.voice not in VOICES:
        raise HTTPException(400, f'不认识的音色：{body.voice}')
    paras = [' '.join(p.split()) for p in body.paras]
    if not paras or not all(paras):
        raise HTTPException(400, '段落为空')
    if sum(map(len, paras)) > MAX_CHARS:
        raise HTTPException(400, f'一批太长（超过 {MAX_CHARS} 个字符）')
    try:
        with lock:                      # 一次只合成一个请求：CPU 本来就占满了，并发只会更慢
            out = synth_batch(paras, body.voice)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        raise HTTPException(500, f'合成失败：{type(e).__name__}: {e}') from None
    return {'model': MODEL, 'paras': out}
