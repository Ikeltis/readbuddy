import json

import httpx
import pytest
from pydantic import BaseModel

from readbuddy.llm import (BaseLLM, ContentBlocked, LLMError, LLMSettings, OpenAICompatLLM, make_llm, price_of)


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
