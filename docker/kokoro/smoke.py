"""Kokoro sidecar 的冒烟测试（手动跑，不在 pytest 里）：

    docker compose --profile kokoro up -d --build kokoro
    docker compose exec kokoro python smoke.py              # 默认连 http://127.0.0.1:8000
    docker compose exec kokoro python smoke.py --out /tmp   # 顺便把每段 mp3 存下来听

检查：/health；一批 3 段（含短段和 5:10 a.m.）返回 3 段、mp3 格式和 edge 一样、逐词时间按顺序对得回原文、
首尾空白修剪过；不认识的音色回 400。只用标准库。
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PARAS = [
    'The night had been quiet until, at 5:10 a.m., a dull thud shook the windows of Granny’s flat.',
    'Then I realised it was an explosion.',
    'We sat in the corridor, away from the glass, and waited for the sirens to stop before anyone dared to speak.',
]
_QUOTES = str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"'})


def call(url: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def mp3_info(data: bytes) -> tuple[str, float]:
    """第一帧的格式描述和按帧头数出来的时长（只认 MPEG-2 Layer III）。"""
    i, n, total, desc = 0, len(data), 0.0, ''
    while i + 4 <= n:
        h = int.from_bytes(data[i:i + 4], 'big')
        if h >> 21 != 0x7FF:
            i += 1
            continue
        ver, layer, bri, sri, pad, mode = (h >> 19) & 3, (h >> 17) & 3, (h >> 12) & 15, (h >> 10) & 3, (h >> 9) & 1, (h >> 6) & 3
        if ver != 2 or layer != 1 or sri != 1:
            raise AssertionError(f'不是 MPEG-2 Layer III 24kHz：ver={ver} layer={layer} sr={sri}')
        br = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160][bri] * 1000
        desc = desc or f'MPEG-2 L3 24kHz {br // 1000}kbps {"mono" if mode == 3 else "stereo"}'
        size = 576 // 8 * br // 24000 + pad
        total += 576 / 24000
        i += size
    return desc, total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='http://127.0.0.1:8000')
    ap.add_argument('--voice', default='af_heart')
    ap.add_argument('--out', help='把每段 mp3 存到这个目录')
    a = ap.parse_args()

    code, h = call(a.url, '/health')
    assert code == 200 and a.voice in h['voices'] and len(h['voices']) == 28, (code, h)
    print(f'health: {h["model"]}，{len(h["voices"])} 个音色，{h["threads"]} 线程')

    t0 = time.monotonic()
    code, r = call(a.url, '/synth', {'paras': PARAS, 'voice': a.voice})
    took = time.monotonic() - t0
    assert code == 200, (code, r)
    assert r['model'] == h['model'] and len(r['paras']) == len(PARAS), r.keys()
    total = 0.0
    for i, (text, p) in enumerate(zip(PARAS, r['paras'])):
        audio = base64.b64decode(p['audio'])
        desc, dur = mp3_info(audio)
        assert desc == 'MPEG-2 L3 24kHz 48kbps mono', desc
        words = p['words']
        assert words, f'第 {i + 1} 段没有逐词时间'
        norm, cur = text.translate(_QUOTES), 0
        for w in words:
            k = norm.find(w['text'].translate(_QUOTES), cur)
            assert k >= 0, f'第 {i + 1} 段的词 {w["text"]!r} 对不回原文'
            cur = k + len(w['text'])
            assert 0 <= w['start'] <= w['end'] <= dur + 0.1, w
        head, tail = words[0]['start'], dur - words[-1]['end']
        assert head < 0.3 and tail < 0.8, f'第 {i + 1} 段首尾空白没修剪：开头 {head:.2f}s，结尾 {tail:.2f}s'
        total += dur
        print(f'  段 {i + 1}：{dur:.2f}s，{len(words)} 个词，开头空白 {head:.2f}s、结尾 {tail:.2f}s；'
              f'词：{" ".join(w["text"] for w in words[:8])}…')
        if a.out:
            Path(a.out, f'smoke-{a.voice}-{i + 1}.mp3').write_bytes(audio)
    print(f'synth: 3 段共 {total:.1f}s 音频，用时 {took:.1f}s（比实时快 {total / took:.2f} 倍）')

    code, r = call(a.url, '/synth', {'paras': PARAS[:1], 'voice': 'xx_nobody'})
    assert code == 400, (code, r)
    code, r = call(a.url, '/synth', {'paras': ['  '], 'voice': a.voice})
    assert code == 400, (code, r)
    print('400：不认识的音色、空段落 OK')
    print('全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
