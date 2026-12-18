"""Shared pytest fixtures and pure-Python LLM stubs for agent tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest


class StubLLMClient:
    """Lightweight callable LLM stub recording chat calls without unittest.mock."""

    def __init__(self, response: str = "{}") -> None:
        self._response = response
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def chat(self, *args: Any, **kwargs: Any) -> str:
        self.calls.append((args, kwargs))
        return self._response

    @property
    def called(self) -> bool:
        return bool(self.calls)

    @property
    def last_messages(self) -> Any:
        return self.calls[-1][0][0]


@pytest.fixture
def make_llm_stub() -> Callable[[str], StubLLMClient]:
    """Factory fixture returning a StubLLMClient configured with response text."""

    def _factory(response: str = "{}") -> StubLLMClient:
        return StubLLMClient(response=response)

    return _factory
