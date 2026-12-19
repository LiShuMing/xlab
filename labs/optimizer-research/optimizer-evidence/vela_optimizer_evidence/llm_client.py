"""LLM client for AI-powered optimizer analysis backed directly by ``norma.llm``."""

from __future__ import annotations

from norma.core.types import ChatMessage as NormaChatMessage
from norma.llm import ChatClient, OpenAICompatibleProvider, RetryPolicy
from pydantic import BaseModel

from vela_optimizer_evidence.config import LLMConfig


class ChatMessage(BaseModel):
    """Chat message structure."""

    role: str
    content: str


class LLMClient:
    """OpenAI-compatible LLM client powered directly by ``norma.llm.ChatClient``."""

    def __init__(self, config: LLMConfig, max_retries: int = 3):
        self.config = config
        self.max_retries = max_retries
        provider = OpenAICompatibleProvider(
            base_url=config.base_url,
            api_key=config.api_key,
            timeout_s=float(config.timeout),
            trust_env=config.trust_env,
        )
        self._chat = ChatClient(
            provider,
            retry=RetryPolicy(max_attempts=max(1, max_retries), base_delay_s=1.0),
        )

    def chat(
        self,
        messages: list[ChatMessage],
        temperature: float | None = 0.7,
        max_tokens: int = 4096,
    ) -> str:
        """Send chat completion request with Norma retries (including 429/5xx)."""
        eff_temp = None if self.config.model.strip().lower() == "auto" else temperature
        norma_msgs = [
            NormaChatMessage(role=m.role, content=m.content)  # type: ignore[arg-type]
            for m in messages
        ]
        resp = self._chat.complete(
            norma_msgs,
            model=self.config.model,
            temperature=eff_temp,
            max_tokens=max_tokens,
            use_cache=False,
        )
        return resp.content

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
        """Close the underlying Norma HTTP provider."""
        self._chat.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def create_llm_client(config: LLMConfig | None = None) -> LLMClient:
    """Create LLM client from config or environment."""
    if config is None:
        config = LLMConfig.from_env()
    return LLMClient(config)
