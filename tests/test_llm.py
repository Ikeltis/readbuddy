import json
import threading
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from pydantic import BaseModel, ValidationError

from readbuddy.llm import (AnthropicLLM, BaseLLM, ContentBlocked, LLMError, LLMSettings, OpenAICompatLLM, make_llm, price_of)


class Out(BaseModel):
    x: int


class StubLLM(BaseLLM):
    def __init__(self, settings, cache_dir, results):
        super().__init__(settings, cache_dir)
        self.results = list(results)
        self.n = 0

    def _call(self, model, effort, system, content, schema, max_tokens):
        self.n += 1
        return self.results.pop(0)


def test_settings_from_env():
    s = LLMSettings.from_env({'READBUDDY_LLM_MODEL_HEAVY': 'm-h', 'READBUDDY_LLM_MAX_WORKERS': '2'})
    assert s.model('heavy') == 'm-h' and s.model('light') == 'claude-haiku-5-5'
    assert s.effort('heavy') == 'medium' and s.max_workers == 2


def test_cache_hit(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=1), False)])
    assert llm.ask('heavy', 'sys', 'c', Out).x == 1
    assert llm.ask('heavy', 'sys', 'c', Out).x == 1
    assert llm.n == 1 and llm.usage.cached == 1


def test_use_cache_false_refreshes(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=1), False), (Out(x=2), False)])
    llm.ask('heavy', 'sys', 'c', Out)
    assert llm.ask('heavy', 'sys', 'c', Out, use_cache=False).x == 2
    assert llm.ask('heavy', 'sys', 'c', Out).x == 2


def test_cache_key_replaces_content(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=1), False), (Out(x=2), False)])
    assert llm.ask('heavy', 'sys', 'c1', Out, cache_key='k').x == 1
    assert llm.ask('heavy', 'sys', 'c2', Out, cache_key='k').x == 1
    assert llm.n == 1
    assert llm.ask('heavy', 'sys', 'c2', Out).x == 2                # 不给 cache_key 仍按 content


def test_refusal_cached_failure_not(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(None, True)])
    assert llm.ask('heavy', 's', 'a', Out) is None and llm.usage.refused == 1
    assert llm.ask('heavy', 's', 'a', Out) is None and llm.n == 1
    llm2 = StubLLM(LLMSettings(), tmp_path, [(None, False), (Out(x=3), False)])
    assert llm2.ask('heavy', 's', 'b', Out) is None
    assert llm2.ask('heavy', 's', 'b', Out).x == 3


def test_openai_compat_parses_fenced_json(tmp_path):
    def handler(req):
        body = json.loads(req.content)
        assert body['response_format'] == {'type': 'json_object'} and body['model'] == 'ds'
        assert req.headers['authorization'] == 'Bearer k'
        return httpx.Response(200, json={'choices': [{'message': {'content': '```json\n{"x": 5}\n```'},
                                                      'finish_reason': 'stop'}],
                                         'usage': {'prompt_tokens': 10, 'completion_tokens': 3}})
    s = LLMSettings(provider='openai', base_url='http://x/v1', api_key='k', model_heavy='ds')
    llm = OpenAICompatLLM(s, tmp_path, transport=httpx.MockTransport(handler))
    assert llm.ask('heavy', 'sys', 'c', Out).x == 5
    assert llm.usage.input_tokens == 10 and llm.usage.output_tokens == 3


def test_openai_compat_content_blocked(tmp_path):
    s = LLMSettings(provider='openai', base_url='http://x/v1', api_key='k')
    llm = OpenAICompatLLM(s, tmp_path, transport=httpx.MockTransport(
        lambda req: httpx.Response(400, text='{"error":{"message":"Content Exists Risk"}}')))
    with pytest.raises(ContentBlocked):
        llm.ask('heavy', 'sys', 'c', Out)


def test_make_llm_requires_credentials(monkeypatch):
    for k in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(LLMError):
        make_llm(LLMSettings(), None)


def test_price_of():
    assert price_of('claude-sonnet-5-5') == (2.0, 10.0)
    assert price_of('deepseek-chat') is None


# ---------- 修复轮新增 ----------

def _oa(tmp_path, handler, **kw):
    s = LLMSettings(provider='openai', base_url='http://x/v1', api_key='SECRET-KEY-123', **kw)
    return OpenAICompatLLM(s, tmp_path, transport=httpx.MockTransport(handler))


def test_put_concurrent_same_key_no_error(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [])
    errs = []
    barrier = threading.Barrier(8)

    def w():
        try:
            barrier.wait()
            for _ in range(50):
                llm._put('k', {'parsed': {'x': 1}})
        except Exception as e:                              # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=w) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == []
    assert not list(tmp_path.glob('*.tmp'))


def test_put_oserror_ignored(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [])
    llm.cache_dir = tmp_path / 'gone' / 'deeper'            # 目录不存在 → 写失败
    llm._put('k', {'a': 1})


def test_corrupt_cache_is_miss(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=7), False), (Out(x=8), False), (Out(x=9), False)])
    llm.ask('heavy', 's', 'c', Out)
    f = next(tmp_path.glob('*.json'))
    for bad in ('', '{not json'):
        f.write_text(bad)
        assert llm.ask("heavy", "s", "c", Out).x in (8, 9)
    assert llm.n == 3


@pytest.mark.parametrize('resp', [
    lambda: httpx.Response(200, text='<html>oops</html>'),
    lambda: httpx.Response(200, json={'choices': []}),
    lambda: httpx.Response(200, json={}),
])
def test_openai_malformed_200(tmp_path, resp):
    llm = _oa(tmp_path, lambda req: resp())
    with pytest.raises(LLMError, match='无法识别') as ei:
        llm.ask('heavy', 's', 'c', Out)
    assert not isinstance(ei.value, ContentBlocked)


def test_openai_403_account_review_is_llmerror(tmp_path):
    llm = _oa(tmp_path, lambda req: httpx.Response(403, text='账号审核中'))
    with pytest.raises(LLMError) as ei:
        llm.ask('heavy', 's', 'c', Out)
    assert not isinstance(ei.value, ContentBlocked)


@pytest.mark.parametrize('code', [400, 403])
def test_openai_block_phrase_blocked(tmp_path, code):
    llm = _oa(tmp_path, lambda req: httpx.Response(code, text='Content Exists Risk'))
    with pytest.raises(ContentBlocked):
        llm.ask('heavy', 's', 'c', Out)


def test_openai_500_never_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr('readbuddy.llm.client.time.sleep', lambda s: None)
    llm = _oa(tmp_path, lambda req: httpx.Response(500, text='Content Exists Risk'))
    with pytest.raises(LLMError) as ei:
        llm.ask('heavy', 's', 'c', Out)
    assert not isinstance(ei.value, ContentBlocked)


@pytest.mark.parametrize('code', [401, 404, 429])
def test_openai_status_errors(tmp_path, monkeypatch, code):
    monkeypatch.setattr('readbuddy.llm.client.time.sleep', lambda s: None)
    llm = _oa(tmp_path, lambda req: httpx.Response(code, text='x'))
    with pytest.raises(LLMError) as ei:
        llm.ask('heavy', 's', 'c', Out)
    assert not isinstance(ei.value, ContentBlocked)


def test_openai_content_filter_finish(tmp_path):
    llm = _oa(tmp_path, lambda req: httpx.Response(200, json={
        'choices': [{'message': {'content': ''}, 'finish_reason': 'content_filter'}]}))
    with pytest.raises(ContentBlocked):
        llm.ask('heavy', 's', 'c', Out)


def test_openai_unparseable_not_cached(tmp_path):
    llm = _oa(tmp_path, lambda req: httpx.Response(200, json={
        'choices': [{'message': {'content': 'not json'}, 'finish_reason': 'stop'}]}))
    assert llm.ask('heavy', 's', 'c', Out) is None
    assert llm.usage.failed == 1 and not list(tmp_path.glob('*.json'))


def test_cache_never_contains_api_key(tmp_path):
    llm = _oa(tmp_path, lambda req: httpx.Response(200, json={
        'choices': [{'message': {'content': '{"x": 1}'}, 'finish_reason': 'stop'}]}))
    assert llm.ask('heavy', 's', 'c', Out).x == 1
    files = list(tmp_path.iterdir())
    assert files and all('SECRET-KEY-123' not in f.read_text() for f in files)


# ---- Anthropic ----

def _resp(code):
    return httpx.Response(code, request=httpx.Request('POST', 'http://x/v1/messages'))


class _Msgs:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.n = result, exc, 0

    def parse(self, **kw):
        self.n += 1
        if self.exc:
            raise self.exc
        return self.result


def _ant(tmp_path, result=None, exc=None):
    llm = AnthropicLLM(LLMSettings(api_key='SECRET-KEY-123'), tmp_path)
    llm.client = SimpleNamespace(messages=_Msgs(result, exc))
    return llm


def _r(stop='end_turn', parsed=None):
    return SimpleNamespace(
        usage=SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=5,
                              cache_creation_input_tokens=7),
        stop_reason=stop, parsed_output=parsed)


def test_anthropic_success_and_usage(tmp_path):
    llm = _ant(tmp_path, _r(parsed=Out(x=9)))
    assert llm.ask('heavy', 's', 'c', Out).x == 9
    u = llm.usage
    assert (u.calls, u.input_tokens, u.output_tokens, u.cache_read, u.cache_write) == (1, 100, 20, 5, 7)
    assert u.cost > 0
    assert llm.ask('heavy', 's', 'c', Out).x == 9 and llm.client.messages.n == 1


def test_anthropic_refusal_cached(tmp_path):
    llm = _ant(tmp_path, _r(stop='refusal'))
    assert llm.ask('heavy', 's', 'c', Out) is None
    assert llm.ask('heavy', 's', 'c', Out) is None
    assert llm.usage.refused == 1 and llm.client.messages.n == 1


def test_anthropic_validation_error_not_cached(tmp_path):
    try:
        Out.model_validate({'x': 'a'})
    except ValidationError as e:
        ve = e
    llm = _ant(tmp_path, exc=ve)
    assert llm.ask('heavy', 's', 'c', Out) is None
    assert llm.usage.failed == 1 and not list(tmp_path.glob('*.json'))


def test_anthropic_permission_denied_policy_blocked(tmp_path):
    e = anthropic.PermissionDeniedError('Blocked by content policy', response=_resp(403), body=None)
    with pytest.raises(ContentBlocked):
        _ant(tmp_path, exc=e).ask('heavy', 's', 'c', Out)


def test_anthropic_permission_denied_other_is_llmerror(tmp_path):
    e = anthropic.PermissionDeniedError('账号审核中', response=_resp(403), body=None)
    with pytest.raises(LLMError) as ei:
        _ant(tmp_path, exc=e).ask('heavy', 's', 'c', Out)
    assert not isinstance(ei.value, ContentBlocked)


def test_anthropic_auth_error(tmp_path):
    e = anthropic.AuthenticationError('bad', response=_resp(401), body=None)
    with pytest.raises(LLMError) as ei:
        _ant(tmp_path, exc=e).ask('heavy', 's', 'c', Out)
    assert not isinstance(ei.value, ContentBlocked)


def test_anthropic_cache_has_no_key(tmp_path):
    llm = _ant(tmp_path, _r(parsed=Out(x=1)))
    llm.ask('heavy', 's', 'c', Out)
    assert all('SECRET-KEY-123' not in f.read_text() for f in tmp_path.iterdir())


# ---- settings / make_llm ----

@pytest.mark.parametrize('v', ['abc', '0', '-2'])
def test_max_workers_invalid(v):
    with pytest.raises(LLMError, match='MAX_WORKERS'):
        LLMSettings.from_env({'READBUDDY_LLM_MAX_WORKERS': v})


def test_openai_missing_key_message(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
    with pytest.raises(LLMError) as ei:
        make_llm(LLMSettings(provider='openai', base_url='http://x/v1'), None)
    assert 'READBUDDY_LLM_API_KEY' in str(ei.value) and 'ANTHROPIC' not in str(ei.value)


def test_make_llm_validates_provider_first(monkeypatch):
    for k in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(LLMError, match='PROVIDER'):
        make_llm(LLMSettings(provider='bogus'), None)


def test_ask_meta_reports_cache_hit(tmp_path):
    llm = StubLLM(LLMSettings(), tmp_path, [(Out(x=1), False), (None, True)])
    m: dict = {}
    llm.ask('heavy', 's', 'c', Out, meta=m)
    assert m == {'cached': False}
    llm.ask('heavy', 's', 'c', Out, meta=m)
    assert m == {'cached': True}
    llm.ask('heavy', 's', 'r', Out, meta=m)                        # 拒答（新问）
    assert m == {'cached': False}
    assert llm.ask('heavy', 's', 'r', Out, meta=m) is None and m == {'cached': True}


@pytest.mark.parametrize('usage', [None, [], 'n/a', 5])
def test_openai_non_dict_usage_tolerated(tmp_path, usage):
    llm = _oa(tmp_path, lambda req: httpx.Response(200, json={
        'choices': [{'message': {'content': '{"x": 4}'}, 'finish_reason': 'stop'}], 'usage': usage}))
    assert llm.ask('heavy', 's', 'c', Out).x == 4
    assert llm.usage.calls == 1 and llm.usage.input_tokens == 0


def test_openai_list_content_joined(tmp_path):
    llm = _oa(tmp_path, lambda req: httpx.Response(200, json={
        'choices': [{'message': {'content': [{'type': 'text', 'text': '```json\n{"x": '},
                                             {'type': 'image_url', 'image_url': {'url': 'x'}},
                                             'junk',
                                             {'type': 'text', 'text': '7}\n```'}]},
                     'finish_reason': 'stop'}],
        'usage': {'prompt_tokens': 3, 'completion_tokens': 2}}))
    assert llm.ask('heavy', 's', 'c', Out).x == 7
    assert llm.usage.input_tokens == 3
