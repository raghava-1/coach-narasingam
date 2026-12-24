"""
CoachLLM -- swappable interface for all LLM calls.

Every call to an LLM goes through this class so the provider
can be swapped from Claude to an open-source model later
with a config change.
"""

from abc import ABC, abstractmethod
from anthropic import AsyncAnthropic
from app.config import settings


class BaseLLM(ABC):
    """Interface that any LLM provider must implement."""

    @abstractmethod
    async def chat(self, system: str, messages: list[dict], max_tokens: int = 1024) -> str:
        ...

    @abstractmethod
    async def vision(self, system: str, image_data: bytes, prompt: str) -> str:
        ...


class ClaudeLLM(BaseLLM):
    """Claude API implementation (default)."""

    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        self.model = "claude-3-5-sonnet-20241022"

    async def chat(self, system: str, messages: list[dict], max_tokens: int = 1024) -> str:
        response = await self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
        )
        return response.content[0].text

    async def vision(self, system: str, image_data: bytes, prompt: str) -> str:
        import base64

        b64 = base64.standard_b64encode(image_data).decode("utf-8")
        response = await self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": b64,
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        )
        return response.content[0].text


def get_llm() -> BaseLLM:
    """Factory -- swap provider here."""
    return ClaudeLLM()
