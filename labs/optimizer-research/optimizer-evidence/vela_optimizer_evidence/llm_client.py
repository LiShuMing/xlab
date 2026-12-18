"""LLM client for AI-powered optimizer analysis (backed by ``norma.llm`` when installed)."""

from __future__ import annotations

import time
from typing import Any

import httpx
from pydantic import BaseModel

from vela_optimizer_evidence.config import LLMConfig

try:
    from norma.core.types import ChatMessage as _NormaChatMessage
    from norma.llm.client import ChatClient as _NormaChatClient
    from norma.llm.client import OpenAICompatibleProvider as _NormaOpenAIProvider
    from norma.llm.client import RetryPolicy as _NormaRetryPolicy

    NORMA_AVAILABLE = True
except ImportError:  # pragma: no cover - bare CI without sibling norma package
    _NormaChatMessage = None  # type: ignore[assignment]
    _NormaChatClient = None  # type: ignore[assignment]
    _NormaOpenAIProvider = None  # type: ignore[assignment]
    _NormaRetryPolicy = None  # type: ignore[assignment]
    NORMA_AVAILABLE = False


class ChatMessage(BaseModel):
    """Chat message structure."""

    role: str
    content: str


class LLMClient:
    """OpenAI-compatible LLM client delegating to ``norma.llm`` when installed."""

    def __init__(self, config: LLMConfig, max_retries: int = 3, *, use_norma: bool = True):
        self.config = config
        self.max_retries = max_retries
        self._use_norma = bool(use_norma and NORMA_AVAILABLE)
        self._norma_provider: Any = None
        self._norma_client: Any = None
        self._client: httpx.Client | None = None
        if self._use_norma:
            self._norma_provider = _NormaOpenAIProvider(
                base_url=config.base_url,
                api_key=config.api_key,
                timeout_s=float(config.timeout),
                trust_env=config.trust_env,
            )
            self._norma_client = _NormaChatClient(
                self._norma_provider,
                retry=_NormaRetryPolicy(max_attempts=max(1, max_retries), base_delay_s=1.0),
            )
            self._client = self._norma_provider._client
        else:
            self._client = httpx.Client(
                base_url=config.base_url,
                timeout=config.timeout,
                trust_env=config.trust_env,
                headers={
                    "Authorization": f"Bearer {config.api_key}",
                    "Content-Type": "application/json",
                },
            )

    @property
    def backend(self) -> str:
        """Report whether transport uses ``norma`` or fallback ``httpx``."""
        return "norma" if self._use_norma else "httpx"

    def chat(
        self,
        messages: list[ChatMessage],
        temperature: float | None = 0.7,
        max_tokens: int = 4096,
    ) -> str:
        """Send chat completion request with retry logic (including 429/5xx when using Norma)."""
        eff_temp = None if self.config.model.strip().lower() == "auto" else temperature
        if self._use_norma and self._norma_client is not None:
            norma_msgs = [
                _NormaChatMessage(role=m.role, content=m.content)  # type: ignore[arg-type]
                for m in messages
            ]
            resp = self._norma_client.complete(
                norma_msgs,
                model=self.config.model,
                temperature=eff_temp,
                max_tokens=max_tokens,
                use_cache=False,
            )
            return resp.content

        assert self._client is not None
        last_error: Exception | None = None
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [m.model_dump() for m in messages],
            "max_tokens": max_tokens,
        }
        if eff_temp is not None:
            payload["temperature"] = eff_temp
        for attempt in range(self.max_retries):
            try:
                response = self._client.post("/chat/completions", json=payload)
                if response.status_code in {429, 502, 503, 504} and attempt < self.max_retries - 1:
                    time.sleep(2**attempt)
                    continue
                response.raise_for_status()
                data = response.json()
                return data["choices"][0]["message"]["content"]
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    time.sleep(2**attempt)
                continue
        raise last_error if last_error else RuntimeError("Unknown error")

    def analyze_code(
        self,
        code: str,
        question: str,
        context: str | None = None,
    ) -> str:
        """Analyze code with a specific question."""
        system_prompt = """You are an expert in database query optimizers.
Analyze the provided code and answer questions about optimizer architecture,
rules, cost models, and implementation patterns.
Be precise and reference specific code sections when relevant."""

        user_content = f"Code:\n```\n{code}\n```\n\nQuestion: {question}"
        if context:
            user_content = f"Context: {context}\n\n{user_content}"

        return self.chat(
            [
                ChatMessage(role="system", content=system_prompt),
                ChatMessage(role="user", content=user_content),
            ]
        )

    def close(self) -> None:
        """Close the HTTP client."""
        if self._norma_provider is not None:
            self._norma_provider.close()
            self._norma_provider = None
            self._client = None
        elif self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def create_llm_client(config: LLMConfig | None = None) -> LLMClient:
    """Create LLM client from config or environment."""
    if config is None:
        config = LLMConfig.from_env()
    return LLMClient(config)
