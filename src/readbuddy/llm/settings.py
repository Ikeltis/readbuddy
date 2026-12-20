"""大模型配置，只从环境变量读（仓库是公开的，令牌不进代码）：

- READBUDDY_LLM_PROVIDER：anthropic（默认，Claude 原生接口）或 openai（OpenAI 兼容接口，如 newapi）
- READBUDDY_LLM_BASE_URL / _API_KEY / _AUTH_TOKEN
- READBUDDY_LLM_MODEL_LIGHT / _MODEL_HEAVY / _EFFORT_LIGHT / _EFFORT_HEAVY / _MAX_WORKERS
- provider=anthropic 且上面没填时，Anthropic SDK 会自己读 ANTHROPIC_BASE_URL、ANTHROPIC_AUTH_TOKEN、ANTHROPIC_API_KEY。

两档模型：light 做专名译名、章节标题；heavy 做正文翻译。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, fields


@dataclass
class LLMSettings:
    provider: str = 'anthropic'
    base_url: str = ''
    api_key: str = ''
    auth_token: str = ''
    model_light: str = 'claude-haiku-5-5'
    model_heavy: str = 'claude-sonnet-5-5'
    effort_light: str = 'low'
    effort_heavy: str = 'medium'
    max_workers: int = 4

    @classmethod
    def from_env(cls, env=None) -> 'LLMSettings':
        env = os.environ if env is None else env
        s = cls()
        for f in fields(cls):
            v = env.get(f'READBUDDY_LLM_{f.name.upper()}')
            if v not in (None, ''):
                if f.type in ('int', int):
                    try:
                        n = int(str(v).strip())
                    except ValueError:
                        n = 0
                    if n < 1:
                        from .client import LLMError           # 延迟导入，避免循环
                        raise LLMError(f'READBUDDY_LLM_{f.name.upper()} 必须是不小于 1 的整数，现在是 {v!r}')
                    setattr(s, f.name, n)
                else:
                    setattr(s, f.name, str(v).strip())
        return s

    @property
    def effective_base_url(self) -> str:
        if self.provider == 'openai':
            return self.base_url
        return self.base_url or os.environ.get('ANTHROPIC_BASE_URL', '') or 'https://api.anthropic.com'

    @property
    def has_credentials(self) -> bool:
        if self.provider == 'openai':
            return bool(self.api_key)
        return bool(self.api_key or self.auth_token or os.environ.get('ANTHROPIC_API_KEY')
                    or os.environ.get('ANTHROPIC_AUTH_TOKEN'))

    def model(self, tier: str) -> str:
        return self.model_heavy if tier == 'heavy' else self.model_light

    def effort(self, tier: str) -> str:
        return self.effort_heavy if tier == 'heavy' else self.effort_light
