"""有声：mp3 帧计时、词时间戳对句子、按段缓存和续跑、产物（mp3 / js / manifest / m4b）、阅读页挂播放器、命令行。"""
import json
import re
import shutil
import subprocess
import threading

import pytest

import readbuddy.audio as audio
from readbuddy.audio import (Segment, Speech, TTSError, Word, align, build_audio, mp3_seconds, read_manifest,
                             segments, sentence_starts, strip_id3)
from readbuddy.cli import main
from readbuddy.model import Book, Chapter, Para
from readbuddy.pipeline import write_site
from readbuddy.render import render_book

FRAME = bytes.fromhex('fff364c4') + bytes(140)      # MPEG-2 Layer III，24kHz，48kbps：144 字节 = 0.024 秒
WORD_T = 0.12                                      # 假引擎：每个词 0.12 秒（5 帧）


class FakeTTS:
    """按空格切词，每个词 5 帧；fail：前几次调用抛错（测重试）；calls 记下合成过的文字。"""
    name = 'fake'

    def __init__(self, fail: int = 0, on_call=None):
        self.calls, self.fail, self.on_call = [], fail, on_call

    async def synth(self, text, voice):
        if self.on_call:
            self.on_call(text)
        if self.fail:
            self.fail -= 1
            raise ConnectionError('boom')
        self.calls.append(text)
        words = [Word(i * WORD_T, (i + 1) * WORD_T, w.strip('.,;!?“”"')) for i, w in enumerate(text.split())]
        return Speech(FRAME * (5 * len(words)), words)


def make_book() -> Book:
    def para(pid, en, sents=None, **kw):
        return Para(id=pid, en=en, zh='译文', sents=sents if sents is not None else [(0, len(en))], status='ok', **kw)
    s1 = 'It is a truth. “My dear,” said she.'
    return Book(title='Test Book', author='Jane Doe', slug='test', chapters=[
        Chapter(id='c1', title='CHAPTER I.', title_zh='第一章', paras=[
            para('c1-p1', s1, [(0, 14), (15, len(s1))]),
            Para(id='c1-p2', kind='image', src='images/x.png'),
            para('c1-p3', 'Short one.'),
        ]),
        Chapter(id='c2', title='CHAPTER II.', title_zh='第二章', paras=[
            para('c2-p1', 'Second chapter here.'),
            para('c2-p2', 'A note body.', backref='c2-p1'),        # 脚注注释段：不读
        ]),
    ])


def js_data(path):
    return json.loads(re.fullmatch(r'window\.RB_AUDIO=(\{.*\});\n', path.read_text()).group(1))


# ---------- mp3 帧 ----------

def test_mp3_seconds_counts_frames_and_skips_id3_and_junk():
    assert mp3_seconds(FRAME * 10) == pytest.approx(0.24)
    id3 = b'ID3\x04\x00\x00' + bytes([0, 0, 0, 5]) + b'xxxxx'
    assert mp3_seconds(id3 + FRAME * 3) == pytest.approx(0.072)
    assert strip_id3(id3 + FRAME) == FRAME
    assert mp3_seconds(b'\x00\x01' + FRAME * 2) == pytest.approx(0.048)   # 前面的垃圾字节跳过
    assert mp3_seconds(FRAME + FRAME[:50]) == pytest.approx(0.024)          # 截断的最后一帧不算
    mpeg1 = bytes.fromhex('fffb9064') + bytes(413)                          # MPEG-1，44.1kHz，128kbps：417 字节
    assert mp3_seconds(mpeg1 * 2) == pytest.approx(2 * 1152 / 44100)


# ---------- 对齐 ----------

def test_align_follows_order_and_normalizes_quotes():
    text = '“It’s here,” she said. It’s there.'
    words = [Word(0, 1, "It's"), Word(1, 2, 'here'), Word(2, 3, 'zzz'), Word(3, 4, 'she'), Word(5, 6, "It's")]
    assert align(text, words) == [1, 6, None, 13, 23]


def test_sentence_starts_uses_first_word_and_stays_monotonic():
    text = 'One two. Three four. ... Five.'
    words = [Word(0.1, 0.5, 'One'), Word(0.5, 0.9, 'two'), Word(1.2, 1.5, 'Three'), Word(1.5, 1.8, 'four'),
             Word(2.4, 2.8, 'Five')]
    sents = [(0, 8), (9, 20), (21, 24), (25, 30)]       # 第三句（...）一个词都没有：沿用上一句的起点
    assert sentence_starts(text, sents, words, 3.0) == [0.1, 1.2, 1.2, 2.4]


def test_sentence_timings_end_and_word_progress():
    from readbuddy.audio import sentence_timings
    text = 'One two. Three, four. ... Five.'
    words = [Word(0.1, 0.5, 'One'), Word(0.5, 0.9, 'two'), Word(1.2, 1.5, 'Three'), Word(2.0, 2.3, 'four'),
             Word(3.0, 3.4, 'Five')]
    t = sentence_timings(text, [(0, 8), (9, 21), (22, 25), (26, 31)], words, 4.0)
    assert [s.start for s in t] == [0.1, 1.2, 1.2, 3.0]
    assert [s.end for s in t] == [0.9, 2.3, None, 3.4]          # 句末停顿不算；没有词的句子没有终点
    assert t[1].words == [(1.2, 1.5, pytest.approx(5 / 12)), (2.0, 2.3, pytest.approx(11 / 12))]   # 逗号后的停顿不推进
    assert t[2].words == []


def test_segments_reads_title_and_text_only():
    ch = make_book().chapters[1]
    ch.subtitle = 'In which'
    assert [(s.key, s.text) for s in segments(ch)] == [('c2-title', 'CHAPTER II.. In which'), ('c2-p1', 'Second chapter here.')]
    assert segments(Chapter(id='c9', title='', paras=[])) == []


# ---------- build_audio ----------

def test_build_writes_chapters_js_manifest_and_uses_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, 'silence', lambda s, d: FRAME * 10)          # 段间 0.24 秒（不依赖 ffmpeg）
    book, eng, events = make_book(), FakeTTS(), []
    res = build_audio(book, tmp_path / 'site', tmp_path / 'cache', engine=eng, voice='en-GB-RyanNeural',
                      progress=events.append, backoff=0)
    assert res.done == ['c1', 'c2'] and not res.stopped and res.synthesized == 5
    assert not (tmp_path / 'site' / 'audio' / 'book.m4b').exists()        # m4b 按需合成，生成朗读时不做
    d = tmp_path / 'site' / 'audio'
    a = js_data(d / 'c1.js')
    # 标题 2 词 0.24 秒 + 静音 0.24；第一段 8 个词：第二句从第 5 个词 “My 开始
    assert a['src'] == 'audio/c1.mp3' and 'next' not in a                 # 读完不自动跳到下一章
    assert [x[0] for x in a['s']] == ['c1-p1-s0', 'c1-p1-s1', 'c1-p3-s0']
    assert [x[1] for x in a['s']] == pytest.approx([0.48, 0.48 + 4 * WORD_T, 0.48 + 8 * WORD_T + 0.24])
    # 读完的时刻 = 本句最后一个词读完（不含句末停顿和段间静音）；逐词进度按字符位置
    s0 = a['s'][0]
    assert s0[2] == pytest.approx(0.48 + 4 * WORD_T, abs=0.01)
    assert [w[2] for w in s0[3]] == pytest.approx([2 / 14, 5 / 14, 7 / 14, 13 / 14], abs=0.001)   # It is a truth.
    assert s0[3][0][:2] == pytest.approx([0.48, 0.48 + WORD_T], abs=0.01)
    assert a['dur'] == pytest.approx(mp3_seconds((d / 'c1.mp3').read_bytes()))
    assert [x[0] for x in js_data(d / 'c2.js')['s']] == ['c2-p1-s0']
    m = read_manifest(d)
    assert m['voice'] == 'en-GB-RyanNeural' and m['engine'] == 'fake' and set(m['chapters']) == {'c1', 'c2'}
    assert events[-1]['done'] == events[-1]['total'] == 5 and events[-1]['chapters_done'] == 2
    assert 'A note body.' not in eng.calls

    eng2 = FakeTTS()
    res = build_audio(book, tmp_path / 'site', tmp_path / 'cache', engine=eng2, voice='en-GB-RyanNeural')
    assert eng2.calls == [] and res.synthesized == 0 and res.done == ['c1', 'c2']      # 全走缓存
    build_audio(book, tmp_path / 'site', tmp_path / 'cache', engine=eng2, voice='en-US-AvaNeural',
                chapter_ids=['c2'])
    assert len(eng2.calls) == 2                                                          # 换音色要重做
    m = read_manifest(d)
    assert m['voice'] == 'en-US-AvaNeural' and set(m['chapters']) == {'c1', 'c2'}        # 别的章不动
    assert {k: c['voice'] for k, c in m['chapters'].items()} == {'c1': 'en-GB-RyanNeural', 'c2': 'en-US-AvaNeural'}


def test_old_manifest_without_chapter_voice(tmp_path):
    book = make_book()
    build_audio(book, tmp_path, tmp_path / 'cache', engine=FakeTTS(), voice='en-GB-RyanNeural', chapter_ids=['c1'])
    p = tmp_path / 'audio' / 'manifest.json'
    m = json.loads(p.read_text())
    del m['chapters']['c1']['voice']                                     # 上一版的 manifest：音色只记在全书上
    p.write_text(json.dumps(m))
    build_audio(book, tmp_path, tmp_path / 'cache', engine=FakeTTS(), voice='en-US-AvaNeural', chapter_ids=['c2'])
    assert read_manifest(tmp_path / 'audio')['chapters']['c1']['voice'] == 'en-GB-RyanNeural'


def test_retry_then_fail(tmp_path):
    book = make_book()
    res = build_audio(book, tmp_path / 's', tmp_path / 'c', engine=FakeTTS(fail=2), voice='en-US-AvaNeural',
                      chapter_ids=['c2'], workers=1, backoff=0)
    assert res.done == ['c2']
    with pytest.raises(TTSError, match='已重试 1 次'):
        build_audio(book, tmp_path / 's2', tmp_path / 'c2', engine=FakeTTS(fail=99), voice='en-US-AvaNeural',
                    retries=1, backoff=0)


def test_stop_keeps_finished_chapters(tmp_path):
    stop = threading.Event()
    eng = FakeTTS(on_call=lambda text: stop.set() if text.startswith('CHAPTER II') else None)
    res = build_audio(make_book(), tmp_path / 's', tmp_path / 'c', engine=eng, voice='en-US-AvaNeural', stop=stop,
                      workers=1, backoff=0)
    assert res.stopped and res.done == ['c1']
    assert (tmp_path / 's' / 'audio' / 'c1.js').exists() and not (tmp_path / 's' / 'audio' / 'c2.js').exists()


def test_bad_voice(tmp_path):
    with pytest.raises(TTSError, match='音色'):
        build_audio(make_book(), tmp_path, tmp_path, engine=FakeTTS(), voice='en-US-x; rm')


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='没有 ffmpeg')
def test_m4b_on_demand_and_invalidated(tmp_path):
    from readbuddy.audio import make_m4b
    book = make_book()
    with pytest.raises(TTSError, match='还没有'):
        make_m4b(book, tmp_path / 's')
    build_audio(book, tmp_path / 's', tmp_path / 'c', engine=FakeTTS(), voice='en-US-AvaNeural')
    m4b, n = make_m4b(book, tmp_path / 's')
    assert m4b == tmp_path / 's' / 'audio' / 'book.m4b' and n == 2
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_chapters', '-of', 'json', str(m4b)],
                         capture_output=True, text=True, check=True).stdout
    assert [c['tags']['title'] for c in json.loads(out)['chapters']] == ['CHAPTER I.', 'CHAPTER II.']
    build_audio(book, tmp_path / 's', tmp_path / 'c', engine=FakeTTS(), voice='en-US-AvaNeural', chapter_ids=['c2'])
    assert not m4b.exists()                                               # 重做了一章：旧的 m4b 作废


def test_m4b_without_ffmpeg(tmp_path, monkeypatch):
    from readbuddy.audio import make_m4b
    build_audio(make_book(), tmp_path, tmp_path / 'c', engine=FakeTTS(), voice='en-US-AvaNeural')
    monkeypatch.setattr(audio.shutil, 'which', lambda name: None)
    with pytest.raises(TTSError, match='ffmpeg'):
        make_m4b(make_book(), tmp_path)


# ---------- 阅读页 ----------

def test_render_hooks_player_only_for_chapters_with_audio(tmp_path):
    book = make_book()
    build_audio(book, tmp_path, tmp_path / 'cache', engine=FakeTTS(), voice='en-US-AvaNeural',
                chapter_ids=['c1'])
    render_book(book, tmp_path, 'test')
    c1, c2 = (tmp_path / 'c1.html').read_text(), (tmp_path / 'c2.html').read_text()
    assert '<script src="audio/c1.js"></script>' in c1 and 'audio/' not in c2
    for sid, *_ in js_data(tmp_path / 'audio' / 'c1.js')['s']:       # 时间表里的句子 id 页面上都有
        assert f'id="{sid}"' in c1


def test_write_site_web_keeps_audio(tmp_path):
    book = make_book()
    site = tmp_path / 'site'
    write_site(book, {}, site, 'test', web=True)
    build_audio(book, site, tmp_path / 'cache', engine=FakeTTS(), voice='en-US-AvaNeural')
    write_site(book, {}, site, 'test', web=True)                      # 重新翻译后整个站点重建
    assert (site / 'audio' / 'c1.mp3').is_file() and 'audio/c1.js' in (site / 'c1.html').read_text()


# ---------- 试听 ----------

def test_sample_text_picks_first_real_sentence():
    from readbuddy.audio import PREVIEW_MAX, sample_text
    book = make_book()
    assert sample_text(book) == 'It is a truth.'          # 没有 6 个词以上的句子：读正文第一句（不读章标题）
    long = 'word ' * 100
    book.chapters[0].paras[0] = Para(id='c1-p1', en='Short. ' + long, sents=[(0, 6), (7, 7 + len(long))], status='ok')
    s = sample_text(book)
    assert s.startswith('word word') and s.endswith('…') and len(s) <= PREVIEW_MAX + 1   # 跳过太短的句子，长句截断
    assert sample_text(Book(title='Only Title')) == 'Only Title'


def test_preview_uses_cache(tmp_path):
    from readbuddy.audio import preview
    eng = FakeTTS()
    a = preview(make_book(), 'en-GB-SoniaNeural', tmp_path, engine=eng)
    b = preview(make_book(), 'en-GB-SoniaNeural', tmp_path, engine=eng)
    assert a == b and mp3_seconds(a) > 0 and eng.calls == ['It is a truth.']
    with pytest.raises(TTSError):
        preview(make_book(), 'bad', tmp_path, engine=eng)


# ---------- AI 推荐音色 ----------

def test_suggest_voice_and_excerpt():
    import json as _json

    from helpers import FakeLLM

    from readbuddy.audio import CATALOG
    from readbuddy.voicepick import VoicePick, excerpt, suggest_voice
    book = make_book()
    book.chapters[0].paras[0].en = 'x' * 30                                 # 太短的段落（献词之类）不进摘录
    assert excerpt(book) == ''
    book.chapters[1].paras[0].en = 'A long enough opening paragraph that tells the reader who is speaking here.'
    assert excerpt(book).startswith('A long enough') and 'A note body' not in excerpt(book)
    llm = FakeLLM(lambda tier, content, schema, uc: VoicePick(voice='en-GB-OliverNeural', reason='  英国  背景。 '))
    assert suggest_voice(book, llm) == ('en-GB-OliverNeural', '英国 背景。')
    sent = _json.loads(llm.calls[0][1])
    assert sent['title'] == 'Test Book' and len(sent['voices']) == len(CATALOG) and llm.calls[0][0] == 'light'
    assert suggest_voice(book, FakeLLM(lambda *a: None)) is None                         # 拒答
    assert suggest_voice(book, FakeLLM(lambda *a: VoicePick(voice='en-GB-RyanNeural', reason=''))) is None


def test_catalog_labels():
    from readbuddy.audio import CATALOG, DEFAULT_VOICE, DEPRECATED, VOICE_IDS, voice_label, voice_name
    # 微软列表里全部美式 17 个 + 英式 2 个
    assert DEFAULT_VOICE in VOICE_IDS and len(VOICE_IDS) == len(CATALOG) == 19
    assert sum(v.id.startswith('en-US-') for v in CATALOG) == 17
    assert {v.group for v in CATALOG} == {audio.NOVEL, audio.CHAT, audio.MULTI, audio.GENERAL, audio.BRITISH, audio.CHILD}
    by = {v.id: v for v in CATALOG}
    assert by['en-GB-HollieNeural'].label == 'Hollie · 英式女声 · 友好、积极'
    assert by['en-US-AndrewMultilingualNeural'].label == ('Andrew 多语言版 · 美式男声 · 温暖、自信、真诚、坦率'
                                                          '（微软 2024-08 发布说明里有质量升级）')
    assert by['en-US-BrianMultilingualNeural'].note == ''              # 只有 Andrew、Ava 有升级记录
    assert voice_name('en-US-EmmaMultilingualNeural') == 'Emma 多语言版' and voice_name('en-US-JennyNeural') == 'Jenny'
    assert not set(DEPRECATED) & VOICE_IDS and set(DEPRECATED.values()) <= VOICE_IDS
    assert voice_label('en-GB-RyanNeural') == 'Ryan（已下架，实际是 Oliver 的声音）'
    assert voice_label('en-GB-SoniaNeural') == 'Sonia（已下架，实际是 Hollie 的声音）'
    assert voice_label('en-XX-WhoNeural') == 'en-XX-WhoNeural'


# ---------- 命令行 ----------

def test_cli_audio(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'data'))
    monkeypatch.delenv('READBUDDY_TTS_VOICE', raising=False)
    monkeypatch.setattr(audio, 'EdgeTTS', FakeTTS)
    out = tmp_path / 'out'
    book = make_book()
    render_book(book, out, 'test')
    book.save(out / 'book.json')
    assert main(['audio', str(out), '--chapters', '2', '--voice', 'en-GB-RyanNeural']) == 0
    err = capsys.readouterr().err
    assert '1 章，音色 en-GB-RyanNeural' in err and 'm4b' not in err and not (out / 'audio' / 'book.m4b').exists()
    assert 'audio/c2.js' in (out / 'c2.html').read_text() and not (out / 'audio' / 'c1.mp3').exists()
    assert main(['audio', str(out / 'book.json')]) == 0                                  # 沿用上次的音色
    assert '音色 en-GB-RyanNeural' in capsys.readouterr().err
    if shutil.which('ffmpeg'):
        assert main(['audio', str(out), '--chapters', '1', '--m4b']) == 0
        assert '有声书：' in capsys.readouterr().err and (out / 'audio' / 'book.m4b').is_file()
    assert main(['audio', str(tmp_path / 'nope')]) == 1

    import readbuddy.cli as cli
    from helpers import FakeLLM

    from readbuddy.voicepick import VoicePick
    monkeypatch.setattr(cli.LLMSettings, 'from_env', classmethod(lambda c: None))
    monkeypatch.setattr(cli, 'make_llm', lambda s, d: FakeLLM(lambda *a: VoicePick(voice='en-US-EricNeural', reason='理性叙述。')))
    assert main(['audio', str(out), '--voice', 'ai', '--chapters', '1']) == 0
    err = capsys.readouterr().err
    assert 'AI 推荐音色 en-US-EricNeural：理性叙述。' in err and '音色 en-US-EricNeural' in err
    monkeypatch.setattr(cli, 'make_llm', lambda s, d: FakeLLM(lambda *a: None))
    assert main(['audio', str(out), '--voice', 'ai']) == 1
