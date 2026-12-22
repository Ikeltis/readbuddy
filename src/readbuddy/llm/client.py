"""调大模型：结构化输出、按内容哈希缓存、用量与费用统计。

改写自缮本 epub_typesetter/llm/client.py：去掉了服务端 fallbacks（中转不支持），加了 OpenAI 兼容接口。
同样的（接口类型、模型、effort、系统提示、输入、输出格式）只问一次，结果存在缓存目录，重跑不重复花钱。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import anthropic
import httpx
from pydantic import BaseModel, ValidationError

from .settings import LLMSettings

# 每百万 token 的官方价（输入, 输出）；按前缀匹配，长的写前面
PRICES = {
    'claude-haiku-5-5': (0.10, 0.50), 'claude-sonnet-5-5': (2.0, 10.0), 'claude-opus-5-5': (4.0, 20.0),
    'claude-sonnet-5': (2.0, 10.0), 'claude-opus-5': (5.0, 25.0), 'claude-fable-5-1': (10.0, 50.0),
    'claude-haiku-4-5': (1.0, 5.0), 'claude-sonnet-4-6': (3.0, 15.0), 'claude-opus-4-8': (5.0, 25.0),
}
BLOCK_WORDS = ('content exists risk', 'content_filter', 'content_policy', 'content policy',
               'content management policy', '内容审核', '敏感内容')


def _is_block(text) -> bool:
    t = str(text).lower()
    return any(w in t for w in BLOCK_WORDS)


def price_of(model: str) -> tuple[float, float] | None:
    for k, v in PRICES.items():
        if model.startswith(k):
            return v
    return None


class LLMError(RuntimeError):
    """给用户看的错误（配置不对、额度、网络）：整次运行应当停下。"""


class ContentBlocked(LLMError):
    """接口方的内容审核拦下了某一条：只影响这一条。"""


@dataclass
class Usage:
    calls: int = 0
    cached: int = 0
    refused: int = 0
    failed: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost: float = 0.0

    def to_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


def total_usage(*items: Usage | None) -> Usage:
    """几份用量加起来（大模型 + Jev），返回新的 Usage；None 跳过。"""
    out = Usage()
    for u in items:
        if u is not None:
            for k in out.__dict__:
                setattr(out, k, getattr(out, k) + getattr(u, k))
    return out


def cache_read(cache_dir: Path | None, key: str) -> dict | None:
    """读缓存（llm-cache/<key>.json）；没有、读不了、损坏都当作没命中。"""
    if cache_dir is None:
        return None
    p = Path(cache_dir) / f'{key}.json'
    try:
        v = json.loads(p.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None                                         # 缓存损坏 → 当作没命中
    return v if isinstance(v, dict) else None


def cache_write(cache_dir: Path | None, key: str, value) -> None:
    """写缓存：唯一临时名 + 替换（并发写同一个 key 不会互相踩）；写不进去就算了（缓存只是省钱用的）。"""
    if cache_dir is None:
        return
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=cache_dir, prefix=f'{key}.',
                                         suffix='.tmp', delete=False) as f:
            tmp = f.name
            f.write(json.dumps(value, ensure_ascii=False))
        os.replace(tmp, Path(cache_dir) / f'{key}.json')
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


class BaseLLM:
    def __init__(self, settings: LLMSettings, cache_dir=None):
        self.settings = settings
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.usage = Usage()
        self._lock = threading.Lock()

    # ---------- 缓存 ----------

    def _key(self, model, effort, system, content, schema) -> str:
        blob = json.dumps([self.settings.provider, model, effort, system, content, schema.model_json_schema()],
                          ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _get(self, key: str):
        return cache_read(self.cache_dir, key)

    def _put(self, key: str, value) -> None:
        cache_write(self.cache_dir, key, value)

    # ---------- 调用 ----------

    def ask(self, tier: str, system: str, content: str, schema: type[BaseModel], max_tokens: int = 8000,
            use_cache: bool = True, cache_key: str | None = None, meta: dict | None = None):
        """问一次，返回 schema 实例；模型拒答或输出不合格返回 None。use_cache=False 时强制重问并覆盖缓存。
        给了 cache_key 时缓存按它（代替 content）认，请求仍然发 content。
        给了 meta 时写入 meta['cached']：这次结果是否直接取自缓存（没花钱）。"""
        if meta is not None:
            meta['cached'] = False
        model, effort = self.settings.model(tier), self.settings.effort(tier)
        key = self._key(model, effort, system, content if cache_key is None else cache_key, schema)
        if use_cache:
            hit = self._get(key)
            if hit is not None:
                with self._lock:
                    self.usage.cached += 1
                if hit.get('refused'):
                    if meta is not None:
                        meta['cached'] = True
                    return None
                try:
                    out = schema.model_validate(hit['parsed'])
                except (ValidationError, KeyError):
                    pass                                    # 缓存是旧格式 → 重新问
                else:
                    if meta is not None:
                        meta['cached'] = True
                    return out
        parsed, refused = self._call(model, effort, system, content, schema, max_tokens)
        if refused:
            with self._lock:
                self.usage.refused += 1
            self._put(key, {'refused': True})
            return None
        if parsed is None:
            with self._lock:
                self.usage.failed += 1
            return None
        self._put(key, {'parsed': parsed.model_dump()})
        return parsed

    def _call(self, model, effort, system, content, schema, max_tokens) -> tuple[BaseModel | None, bool]:
        """返回（解析结果或 None, 是否拒答）。"""
        raise NotImplementedError

    def _account(self, model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> None:
        p = price_of(model) or (0.0, 0.0)
        cost = (inp * p[0] + cache_write * p[0] * 1.25 + cache_read * p[0] * 0.1 + out * p[1]) / 1e6
        with self._lock:
            u = self.usage
            u.calls += 1
            u.input_tokens += inp
            u.output_tokens += out
            u.cache_read += cache_read
            u.cache_write += cache_write
            u.cost += cost


class AnthropicLLM(BaseLLM):
    def __init__(self, settings: LLMSettings, cache_dir=None):
        super().__init__(settings, cache_dir)
        kw = {'max_retries': 3, 'timeout': 300.0}
        if settings.base_url:
            kw['base_url'] = settings.base_url
        if settings.api_key:
            kw['api_key'] = settings.api_key
        if settings.auth_token:
            kw['auth_token'] = settings.auth_token
        self.client = anthropic.Anthropic(**kw)

    def _call(self, model, effort, system, content, schema, max_tokens):
        try:
            r = self.client.messages.parse(
                model=model, max_tokens=max_tokens, output_config={'effort': effort},
                system=[{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
                messages=[{'role': 'user', 'content': content}], output_format=schema)
        except anthropic.AuthenticationError:
            raise LLMError('令牌无效（401），请检查 READBUDDY_LLM_* 或 ANTHROPIC_* 环境变量') from None
        except anthropic.PermissionDeniedError as e:
            if _is_block(e.message):
                raise ContentBlocked('接口方的内容审核拦下了这条请求') from None
            raise LLMError(f'没有权限（403）：{e.message}') from None
        except anthropic.NotFoundError:
            raise LLMError(f'模型 {model} 或接口地址不存在（404）') from None
        except anthropic.RateLimitError:
            raise LLMError('请求太频繁或额度用完（429），稍后再试') from None
        except anthropic.BadRequestError as e:
            if _is_block(e.message):
                raise ContentBlocked('接口方的内容审核拦下了这条请求') from None
            raise LLMError(f'请求被拒绝（400）：{e.message}') from None
        except anthropic.APIStatusError as e:
            raise LLMError(f'接口出错（{e.status_code}）：{e.message}') from None
        except anthropic.APIConnectionError:
            raise LLMError(f'连不上 {self.settings.effective_base_url}，请检查网络或接口地址') from None
        except (ValidationError, ValueError):
            return None, False                                 # 输出不是合格 JSON（例如被 max_tokens 截断）
        u = r.usage
        self._account(model, u.input_tokens, u.output_tokens, getattr(u, 'cache_read_input_tokens', 0) or 0,
                      getattr(u, 'cache_creation_input_tokens', 0) or 0)
        if r.stop_reason == 'refusal':
            return None, True
        return r.parsed_output, False


def _tokens(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


class OpenAICompatLLM(BaseLLM):
    def __init__(self, settings: LLMSettings, cache_dir=None, transport=None):
        super().__init__(settings, cache_dir)
        if not settings.base_url:
            raise LLMError('provider=openai 时必须设置 READBUDDY_LLM_BASE_URL（如 https://xxx/v1）')
        self.http = httpx.Client(timeout=300.0, transport=transport)

    def _call(self, model, effort, system, content, schema, max_tokens):
        sys_prompt = (system + '\n\n只输出一个 JSON 对象，不要任何其他文字。它必须符合下面的 JSON Schema：\n'
                      + json.dumps(schema.model_json_schema(), ensure_ascii=False))
        body = {'model': model, 'max_tokens': max_tokens, 'response_format': {'type': 'json_object'},
                'messages': [{'role': 'system', 'content': sys_prompt}, {'role': 'user', 'content': content}]}
        url = self.settings.base_url.rstrip('/') + '/chat/completions'
        headers = {'Authorization': f'Bearer {self.settings.api_key}'}
        r = None
        for attempt in range(3):
            try:
                r = self.http.post(url, json=body, headers=headers)
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise LLMError(f'连不上 {url}：{e}') from None
                time.sleep(3 * 2 ** attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(3 * 2 ** attempt)
                continue
            break
        if r.status_code == 401:
            raise LLMError('令牌无效（401），请检查 READBUDDY_LLM_API_KEY')
        if r.status_code == 404:
            raise LLMError(f'模型 {model} 或接口地址不存在（404）')
        if r.status_code == 429:
            raise LLMError('请求太频繁或额度用完（429），稍后再试')
        if r.status_code >= 400:
            if r.status_code in (400, 403) and _is_block(r.text):
                raise ContentBlocked('接口方的内容审核拦下了这条请求')
            raise LLMError(f'接口出错（{r.status_code}）：{r.text[:200]}')
        try:
            data = r.json()
            choice = data['choices'][0]
            if not isinstance(choice, dict):
                raise TypeError
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError(f'接口返回了无法识别的内容：{r.text[:200]}') from None
        u = data.get('usage') if isinstance(data, dict) else None
        u = u if isinstance(u, dict) else {}
        self._account(model, _tokens(u.get('prompt_tokens')), _tokens(u.get('completion_tokens')))
        if choice.get('finish_reason') == 'content_filter':
            raise ContentBlocked('接口方的内容审核拦下了这条请求')
        message = choice.get('message')
        msg = message.get('content') if isinstance(message, dict) else None
        if isinstance(msg, list):                           # 有的接口把 content 拆成 [{type: text, text: …}, …]
            msg = ''.join(it.get('text') or '' for it in msg
                          if isinstance(it, dict) and it.get('type') == 'text' and isinstance(it.get('text'), str))
        if not isinstance(msg, str):
            msg = ''
        msg = re.sub(r'^```(?:json)?\s*|\s*```$', '', msg.strip())
        try:
            return schema.model_validate_json(msg), False
        except ValidationError:
            return None, False


def make_llm(settings: LLMSettings, cache_dir) -> BaseLLM:
    if settings.provider not in ('anthropic', 'openai'):
        raise LLMError(f'READBUDDY_LLM_PROVIDER 只能是 anthropic 或 openai，现在是 {settings.provider}')
    if not settings.has_credentials:
        if settings.provider == 'openai':
            raise LLMError('没有配置大模型令牌：provider=openai 时请设置 READBUDDY_LLM_API_KEY')
        raise LLMError('没有配置大模型令牌：设置 ANTHROPIC_AUTH_TOKEN / ANTHROPIC_API_KEY，'
                       '或 READBUDDY_LLM_API_KEY / READBUDDY_LLM_AUTH_TOKEN')
    if settings.provider == 'openai':
        return OpenAICompatLLM(settings, cache_dir)
    return AnthropicLLM(settings, cache_dir)
