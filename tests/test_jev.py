"""Jev（假接口，不连网）：配置、请求格式和请求头、worth 阈值和等级换算、缓存、出错、连续失败后停用、并发上限。"""
import json
import threading
import time

import httpx
import pytest

from readbuddy import __version__
from readbuddy.jev import (CRITERIA, JEV_DOWN, JEV_MAX_FAILS, JEV_PASS, JEV_PRICE_IN, JEV_WORKERS, LEVEL_Q, QUESTIONS,
                           WORTH_Q, JevError, JevJudge, JevSettings, combined_score, jev_level, jev_ping, make_judge,
                           verdict)
from readbuddy.llm import Usage, total_usage

KEY = 'SECRET-JEV-KEY-123'
S = JevSettings(base_url='https://jev.example.com/v1/systemone', api_key=KEY, model='jev-latest')


def ok_body(worth=0.62, score=3.06, inp=500):
    return {'model': 'jev-1.14.0',
            'answers': {'worth': {'type': 'noul', 'noul': worth},
                        'level': {'type': 'score', 'score': score, 'confidence': 0.23, 'legend': {}, 'probabilities': {}}},
            'usage': {'input_tokens': inp, 'output_tokens': 79}}


def judge_with(handler, tmp_path=None):
    return JevJudge(S, tmp_path, transport=httpx.MockTransport(handler))


def test_settings_from_env_needs_all_three():
    env = {'READBUDDY_JEV_BASE_URL': ' https://h.example/v1/systemone ', 'READBUDDY_JEV_API_KEY': 'k',
           'READBUDDY_JEV_MODEL': 'jev-latest'}
    s = JevSettings.from_env(env)
    assert s.enabled and s.base_url == 'https://h.example/v1/systemone' and s.host == 'h.example'
    for k in env:
        assert not JevSettings.from_env({**env, k: ''}).enabled
    assert make_judge(JevSettings(), None) is None                      # 没配置：完全不调用 Jev


def test_request_format_and_headers():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        return httpx.Response(200, json=ok_body())
    v = judge_with(handler).judge('A hard sentence.')
    req = seen[0]
    assert req.method == 'POST' and str(req.url) == S.base_url
    assert req.headers['authorization'] == f'Bearer {KEY}'
    assert req.headers['user-agent'] == f'readbuddy/{__version__}'          # 不能用 Python 默认的 UA（中转回 403）
    assert req.headers['content-type'] == 'application/json'
    body = json.loads(req.content)
    assert body['model'] == 'jev-latest' and body['state'] == 'A hard sentence.'
    q = body['questions']
    assert q == QUESTIONS and set(q) == {'worth', 'level'}                  # 一个请求问两个问题
    assert q['worth'] == {'type': 'noul', 'instructions': WORTH_Q} and 'CET-6 level struggle' in WORTH_Q
    assert q['level'] == {'type': 'score', 'instructions': LEVEL_Q, 'criteria': CRITERIA}
    assert 'GRAMMATICAL STRUCTURE (not vocabulary, not length alone)' in LEVEL_Q
    assert [c.split(':')[0] for c in CRITERIA] == ['CET-4', 'CET-6', 'Postgraduate exam (考研)', 'IELTS/TOEFL', 'GRE']
    assert v.worth and v.level == 5 and v.p == 0.62 and v.score == 3.06


def test_combined_score_threshold_and_level():
    assert JEV_PASS == 0.46
    assert combined_score(0.6, 2.0) == pytest.approx(0.55)
    assert verdict(0.6, 1.4).worth and not verdict(0.5, 1.6).worth           # 0.475 过；0.45 不过
    assert verdict(0.2, 3.0).worth and not verdict(0.62, 0.4).worth          # 两个分互相补：只看 worth 会判反
    assert verdict(0.67, 2.98).combined == pytest.approx(0.7075)
    assert verdict(0.9, 0.2).level == 3                                     # 最低六级（选四级、六级时长难句全显示）
    assert [jev_level(x) for x in (0.22, 0.53, 1.77, 2.34, 2.5, 2.98, 3.06, -1, 9)] == [3, 3, 4, 4, 5, 5, 5, 3, 7]


def test_usage_and_cache(tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=ok_body(inp=500))
    j = judge_with(handler, tmp_path)
    j.judge('One.')
    j.judge('One.')                                                    # 第二次走缓存
    assert len(calls) == 1
    assert (j.usage.calls, j.usage.cached, j.usage.input_tokens, j.usage.output_tokens) == (1, 1, 500, 79)
    assert j.usage.cost == pytest.approx(500 * JEV_PRICE_IN / 1e6)
    files = list(tmp_path.glob('*.json'))
    assert len(files) == 1 and KEY not in files[0].read_text('utf-8')
    j2 = JevJudge(JevSettings(S.base_url, S.api_key, 'jev-other'), tmp_path, transport=httpx.MockTransport(handler))
    j2.judge('One.')                                                   # 换模型：缓存键不同
    assert len(calls) == 2
    j.judge('Two.')                                                    # 换句子：缓存键不同
    assert len(calls) == 3


def test_cache_key_covers_question_set(tmp_path, monkeypatch):
    import readbuddy.jev as jev
    j = JevJudge(S, tmp_path)
    before = j._key('One.')
    monkeypatch.setitem(jev.QUESTIONS, 'level', {**QUESTIONS['level'], 'criteria': CRITERIA[:4]})
    assert j._key('One.') != before                                   # 改了问法（哪怕只是一档的说明）就不命中旧缓存


@pytest.mark.parametrize('resp', [
    httpx.Response(500, text='boom'), httpx.Response(403, text='forbidden'), httpx.Response(200, text='not json'),
    httpx.Response(200, json={'answers': {}}), httpx.Response(200, json={'answers': {'worth': {'noul': 'x'},
                                                                                     'level': {'score': 1}}}),
])
def test_bad_responses_raise_without_key(resp):
    j = judge_with(lambda req: resp)
    with pytest.raises(JevError) as e:
        j.judge('One.')
    assert KEY not in str(e.value)
    assert j.try_judge('One.') is None and j.usage.failed == 1


def test_timeout_is_jev_error():
    def handler(req):
        raise httpx.ReadTimeout('slow', request=req)
    with pytest.raises(JevError):
        judge_with(handler).judge('One.')


def test_consecutive_failures_disable_and_notice_once():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(502)
    j = judge_with(handler)
    assert j.judge_many([f'S{i}.' for i in range(JEV_MAX_FAILS + 3)]) == [None] * (JEV_MAX_FAILS + 3)
    assert j.disabled and len(calls) <= JEV_MAX_FAILS + JEV_WORKERS        # 停用后不再请求（在路上的几个除外）
    n = len(calls)
    assert j.try_judge('More.') is None and len(calls) == n
    assert j.take_notice() and not j.take_notice()
    assert JEV_DOWN == 'Jev 不可用，已改用主模型判定'


def test_success_resets_failure_count():
    state = {'n': 0}

    def handler(req):
        state['n'] += 1
        return httpx.Response(200, json=ok_body()) if state['n'] % 4 == 0 else httpx.Response(500)
    j = judge_with(handler)
    for i in range(12):
        j.try_judge(f'S{i}.')
    assert not j.disabled and not j.take_notice()


def test_at_most_four_requests_in_flight():
    lock, state = threading.Lock(), {'now': 0, 'max': 0}

    def handler(req):
        with lock:
            state['now'] += 1
            state['max'] = max(state['max'], state['now'])
        time.sleep(0.02)
        with lock:
            state['now'] -= 1
        return httpx.Response(200, json=ok_body())
    j = judge_with(handler)
    out = j.judge_many([f'S{i}.' for i in range(12)])
    assert all(v is not None and v.worth for v in out) and state['max'] <= JEV_WORKERS == 4


def test_ping_shows_host_and_model_only():
    ok, msg = jev_ping(S, transport=httpx.MockTransport(lambda req: httpx.Response(200, json=ok_body())))
    assert ok and 'jev-latest @ jev.example.com' in msg and KEY not in msg and '/v1/systemone' not in msg
    assert '综合分 0.69、等级 5' in msg
    ok, msg = jev_ping(S, transport=httpx.MockTransport(lambda req: httpx.Response(401)))
    assert not ok and '401' in msg and KEY not in msg


def test_total_usage_adds_up():
    a, b = Usage(calls=1, input_tokens=10, cost=0.5), Usage(calls=2, cached=1, input_tokens=5, cost=0.25)
    t = total_usage(a, None, b)
    assert (t.calls, t.cached, t.input_tokens, t.cost) == (3, 1, 15, 0.75)
    assert (a.calls, b.calls) == (1, 2)                                 # 不改原来的


def test_cache_hits_do_not_reset_failure_count(tmp_path):
    """缓存命中不算 Jev 恢复：命中和失败交替时，真实请求连续失败 JEV_MAX_FAILS 次照样停用。"""
    j = judge_with(lambda req: httpx.Response(200, json=ok_body()), tmp_path)
    j.judge('Cached.')                                                 # 先存一条缓存
    j.http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(502)))
    for i in range(JEV_MAX_FAILS):
        assert j.try_judge('Cached.') is not None                      # 命中缓存
        assert not j.disabled
        assert j.try_judge(f'Fail{i}.') is None
    assert j.disabled and j.usage.failed == JEV_MAX_FAILS


def test_judge_closes_http_client():
    with judge_with(lambda req: httpx.Response(200, json=ok_body())) as j:
        j.judge('One.')
    assert j.http.is_closed
    j2 = judge_with(lambda req: httpx.Response(200, json=ok_body()))
    j2.close()
    assert j2.http.is_closed


def test_ping_closes_http_client(monkeypatch):
    import readbuddy.jev as jev
    made = []
    real = jev.JevJudge

    class Spy(real):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            made.append(self)
    monkeypatch.setattr(jev, 'JevJudge', Spy)
    jev_ping(S, transport=httpx.MockTransport(lambda req: httpx.Response(200, json=ok_body())))
    jev_ping(S, transport=httpx.MockTransport(lambda req: httpx.Response(401)))
    assert len(made) == 2 and all(j.http.is_closed for j in made)
