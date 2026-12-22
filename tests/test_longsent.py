"""长难句的 AI 判定和讲解：提示词、chunks 校验、主模型判定、Jev 判定（假接口）、失败改由主模型、暂停。"""
import re
import threading

import httpx
from helpers import FakeLLM

from readbuddy.jev import JEV_DOWN, JevJudge, JevSettings
from readbuddy.llm import ContentBlocked
from readbuddy.longsent import (MAX_LONG_BATCH, SYSTEM_EXPLAIN, SYSTEM_JUDGE, ChunkOut, Item, LayerOut, LongAnalyzer,
                                LongOut, SentOut, analyze_chapters, build_long_prompt, chapter_items, chunks_match,
                                make_analysis)
from readbuddy.model import Chapter, LongCand, Para
from readbuddy.translate import BatchOut

HARD = 'However little known his views may be, this truth is so well fixed, that he is considered as property.'
EASY = 'She said that she would come home and that he would cook and that they would eat, sing and dance.'
CHUNKS = [('However little known his views may be,', 'sub'), ('this truth is so well fixed,', 'main'),
          ('that he is considered as property.', 'sub')]
ID = re.compile(r'^\[(c\d+-p\d+-s\d+)\]$', re.M)


def cand(sent=0, tags=('让步倒装',)):
    return LongCand(sent=sent, words=19, clauses=2, depth=2, subj=2, gap=2, coord=0.0, tags=list(tags))


def chapter(*texts, cid='c1'):
    paras = []
    for i, t in enumerate(texts, 1):
        paras.append(Para(id=f'{cid}-p{i}', en=t, zh=f'译文{i}', sents=[(0, len(t))], lscand=[cand()]))
    return Chapter(id=cid, title='I', paras=paras + [Para(id=f'{cid}-px', kind='image', src='a.png')])


def good(sid, level=4, worth=True):
    return SentOut(id=sid, worth=worth, level=level, tags=['让步倒装', 'so…that'],
                   chunks=[ChunkOut(text=t, role=r) for t, r in CHUNKS] if worth else [],
                   trunk_en='this truth is fixed' if worth else '', trunk_zh='这条真理扎根' if worth else '',
                   layers=[LayerOut(en='However … may be', zh='不管多么不为人知', role='让步')] if worth else [],
                   point='难点' if worth else '', how='读法' if worth else '')


def responder_yes_for_hard(tier, content, schema, use_cache):
    """主模型：HARD 句值得、其他不值得。"""
    assert schema is LongOut and tier == 'heavy'
    items = []
    for sid in ID.findall(content):
        block = content.split(f'[{sid}]')[1]
        items.append(good(sid) if block.lstrip().startswith('However') else good(sid, worth=False))
    return LongOut(items=items)


def test_prompt_and_cache_key():
    ch = chapter(HARD)
    items = chapter_items(ch)
    full, key = build_long_prompt(items), build_long_prompt(items, with_zh=False)
    assert '[c1-p1-s0]' in full and HARD in full and '（所在段落的译文）译文1' in full
    assert '程序指标：19 词，从句 2 个，嵌套 2 层' in full and '程序识别的结构：让步倒装' in full
    assert '译文1' not in key and HARD in key                     # 缓存键只由本批原文和程序指标决定
    items[0].level = 4
    assert '难度（已定）：考研' in build_long_prompt(items)


def test_chunks_match_ignores_space_and_punctuation():
    assert chunks_match([ChunkOut(text=t) for t, _ in CHUNKS], HARD)
    assert chunks_match([ChunkOut(text='However little known his views may be'), ChunkOut(text=HARD[39:])], HARD)
    assert not chunks_match([ChunkOut(text='However little known his views may be,')], HARD)        # 缺了后半句
    assert not chunks_match([], HARD)


def test_make_analysis_validates_and_clamps():
    it = Item(chapter(HARD).paras[0], cand())
    o = good('c1-p1-s0', level=9)
    o.chunks[0].role = 'clause'
    a = make_analysis(it, o)
    assert a.level == 7 and a.chunks[0].role == 'mod' and a.words == 19 and a.sent == 0
    assert [(x.en, x.zh, x.role) for x in a.layers] == [('However … may be', '不管多么不为人知', '让步')]
    assert make_analysis(it, good('c1-p1-s0', level=1)).level == 3     # 最低六级：选四级、六级时长难句全显示
    assert make_analysis(it, good('c1-p1-s0', level=2)).level == 3
    bad = good('c1-p1-s0')
    bad.chunks = bad.chunks[:2]
    assert make_analysis(it, bad) is None                           # 拼不回原句：丢弃，不报错
    it.level = 5
    assert make_analysis(it, good('c1-p1-s0', level=3)).level == 5    # Jev 定的等级优先


def test_main_model_judges_and_explains():
    ch = chapter(HARD, EASY)
    llm = FakeLLM(responder_yes_for_hard)
    assert LongAnalyzer(llm).analyze_chapter(ch)
    assert ch.long_done and [len(p.analyses) for p in ch.paras] == [1, 0, 0]
    a = ch.paras[0].analyses[0]
    assert a.level == 4 and a.trunk_zh == '这条真理扎根' and [c.role for c in a.chunks] == ['sub', 'main', 'sub']
    assert len(llm.calls) == 1 and llm.calls[0][2] == 'LongOut'
    tier, content, _, use_cache, key = llm.calls[0]
    assert '译文1' in content and '译文1' not in key


def test_system_prompts():
    assert '宁缺毋滥' in SYSTEM_JUDGE and '不要为了凑数' in SYSTEM_JUDGE and '平铺' in SYSTEM_JUDGE
    assert '初步判定为值得解析' in SYSTEM_EXPLAIN and 'worth=false' in SYSTEM_EXPLAIN and 'chunks' in SYSTEM_EXPLAIN
    for s in (SYSTEM_JUDGE, SYSTEM_EXPLAIN):
        assert '固定说法' in s and 'not half so' in s                   # 只靠一个词组卡住的不算长难句
        assert 'role 是这一层在句中的作用' in s and '不要用破折号、括号补充作用' in s
        assert '3=六级' in s and '2=四级' not in s                         # 长难句等级 3~7


def test_no_candidates_no_call_but_marked_done():
    ch = Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='Short.', sents=[(0, 6)])])
    llm = FakeLLM(responder_yes_for_hard)
    assert LongAnalyzer(llm).analyze_chapter(ch) and ch.long_done and llm.calls == []


def test_batches_of_eight():
    ch = chapter(*[HARD] * (MAX_LONG_BATCH + 2))
    llm = FakeLLM(responder_yes_for_hard)
    LongAnalyzer(llm).analyze_chapter(ch)
    assert len(llm.calls) == 2 and all(len(p.analyses) == 1 for p in ch.paras if p.kind == 'text')


def test_unparseable_answer_retried_once_then_skipped():
    ch = chapter(HARD)
    llm = FakeLLM(lambda *a: None)
    assert LongAnalyzer(llm).analyze_chapter(ch) and ch.paras[0].analyses == []
    assert [c[3] for c in llm.calls] == [True, False]
    wrong = FakeLLM(lambda *a: BatchOut(paras=[]))                   # 形状不对的回答也当没拿到
    assert LongAnalyzer(wrong).analyze_chapter(chapter(HARD))


def test_content_blocked_skips_batch():
    def boom(*a):
        return ContentBlocked('拦下')
    ch = chapter(HARD)
    assert LongAnalyzer(FakeLLM(boom)).analyze_chapter(ch) and ch.long_done and ch.paras[0].analyses == []


def test_stop_leaves_chapter_untouched():
    ch = chapter(HARD)
    ch.paras[0].analyses = []
    stop = threading.Event()
    stop.set()
    llm = FakeLLM(responder_yes_for_hard)
    assert not LongAnalyzer(llm, stop=stop).analyze_chapter(ch)
    assert not ch.long_done and llm.calls == []


def jev(handler):
    s = JevSettings(base_url='https://jev.example.com/v1/systemone', api_key='k', model='jev-latest')
    return JevJudge(s, None, transport=httpx.MockTransport(handler))


def body(worth, score):
    return {'answers': {'worth': {'noul': worth}, 'level': {'score': score}}, 'usage': {'input_tokens': 400}}


def test_with_jev_only_worthy_sentences_go_to_main_model():
    import json

    def handler(req):
        state = json.loads(req.content)['state']
        return httpx.Response(200, json=body(0.67, 2.98) if state.startswith('However') else body(0.21, 0.53))
    ch = chapter(HARD, EASY)
    seen = []

    def resp(tier, content, schema, use_cache):
        seen.append(content)
        return LongOut(items=[good(i, level=3) for i in ID.findall(content)])
    llm = FakeLLM(resp)
    judge = jev(handler)
    assert LongAnalyzer(llm, judge).analyze_chapter(ch)
    assert len(seen) == 1 and '[c1-p1-s0]' in seen[0] and '[c1-p2-s0]' not in seen[0]
    assert '难度（已定）：雅思/托福' in seen[0]
    assert ch.paras[0].analyses[0].level == 5 and ch.paras[1].analyses == []        # 等级用 Jev 的：2 + round(2.98)
    assert judge.usage.calls == 2 and judge.usage.input_tokens == 800


def test_with_jev_main_model_can_still_say_no():
    ch = chapter(HARD, EASY)

    def resp(tier, content, schema, use_cache):
        return LongOut(items=[good(i, level=3, worth=i == 'c1-p1-s0') for i in ID.findall(content)])
    llm = FakeLLM(resp)
    assert LongAnalyzer(llm, jev(lambda req: httpx.Response(200, json=body(0.67, 2.98)))).analyze_chapter(ch)
    assert llm.calls and [len(p.analyses) for p in ch.paras if p.kind == 'text'] == [1, 0]   # 两句都过了 Jev，主模型否了一句


def test_jev_failure_falls_back_to_main_model_judging():
    def handler(req):
        return httpx.Response(500)
    systems = []

    class Spy(FakeLLM):
        def ask(self, tier, system, content, schema, **kw):
            systems.append(system)
            return super().ask(tier, system, content, schema, **kw)
    llm = Spy(responder_yes_for_hard)
    notices = []
    ch = chapter(*[HARD] * 6)
    judge = jev(handler)
    analyze_chapters([ch], llm, judge=judge, notice=notices.append)
    assert systems == [SYSTEM_JUDGE]                                     # 全部交给主模型判定
    assert all(len(p.analyses) == 1 for p in ch.paras if p.kind == 'text')
    assert notices == [JEV_DOWN] and judge.disabled


def test_analyze_chapters_parallel_progress_and_error():
    chs = [chapter(HARD, cid=f'c{i}') for i in range(1, 4)]
    done = []
    analyze_chapters(chs, FakeLLM(responder_yes_for_hard), workers=2, progress=lambda ch: done.append(ch.id))
    assert sorted(done) == ['c1', 'c2', 'c3'] and all(ch.long_done for ch in chs)
    from readbuddy.llm import LLMError

    def fail(*a):
        return LLMError('额度用完')
    chs = [chapter(HARD, cid='c9')]
    try:
        analyze_chapters(chs, FakeLLM(fail))
    except LLMError as e:
        assert '额度' in str(e)
    else:
        raise AssertionError('LLMError 应该抛出来')
    assert not chs[0].long_done
