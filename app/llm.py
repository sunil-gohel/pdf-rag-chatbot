"""Streaming answers from Groq, grounded only in the retrieved excerpts."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Protocol

import groq

from .vector_store import SearchHit

log = logging.getLogger(__name__)

# The model replies with exactly this when the excerpts don't hold the answer.
# The server catches it and shows a friendly message instead.
NOT_FOUND = "NOT_IN_DOCUMENTS"

SYSTEM_PROMPT = f"""You answer questions about the user's uploaded PDF documents.

Rules:
- Use ONLY the numbered excerpts in the user's message. Never use outside or general knowledge, even if you know the answer.
- If the excerpts don't contain the answer, reply with exactly {NOT_FOUND} and nothing else.
- After each fact, cite the excerpt it came from in square brackets, like [1] or [2][3].
- Reply in the same language as the question. Be clear and concise. Use short paragraphs or bullet lists, and no tables."""


class LLMError(Exception):
    """A problem talking to the LLM. The message is safe to show to the user."""


class ChatModel(Protocol):
    def stream(self, system: str, user: str) -> Iterator[str]: ...


def build_user_message(question: str, hits: list[SearchHit]) -> str:
    excerpts = "\n\n".join(
        f"[{n}] {hit.chunk.doc_name}, page {hit.chunk.page}:\n{hit.chunk.text}"
        for n, hit in enumerate(hits, start=1)
    )
    return f"Excerpts:\n\n{excerpts}\n\nQuestion: {question}"


class GroqChat:
    def __init__(
        self, api_key: str, model: str, reasoning_effort: str, timeout_seconds: float
    ) -> None:
        self._client = groq.Groq(api_key=api_key, timeout=timeout_seconds, max_retries=1)
        self._model = model
        self._reasoning_effort = reasoning_effort

    def stream(self, system: str, user: str) -> Iterator[str]:
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                stream=True,
                temperature=0.2,
                max_completion_tokens=2048,
                # gpt-oss models think before answering. Keep that out of the
                # reply; reasoning_format isn't supported for these models.
                include_reasoning=False,
                reasoning_effort=self._reasoning_effort,
            )
            for event in response:
                if not event.choices:
                    continue
                text = event.choices[0].delta.content
                if text:
                    yield text
        except groq.AuthenticationError as exc:
            log.error("Groq rejected the API key: %s", exc)
            raise LLMError("The server's AI key isn't working. Please tell the site owner.") from exc
        except groq.RateLimitError as exc:
            log.warning("Groq rate limit: %s", exc)
            raise LLMError("The AI service is busy right now. Please try again in a minute.") from exc
        except groq.APITimeoutError as exc:
            log.warning("Groq timeout: %s", exc)
            raise LLMError("The AI service took too long to answer. Please try again.") from exc
        except groq.APIConnectionError as exc:
            log.warning("Groq connection error: %s", exc)
            raise LLMError("Couldn't reach the AI service. Please try again.") from exc
        except groq.APIStatusError as exc:
            log.error("Groq error %s: %s", exc.status_code, exc)
            raise LLMError("The AI service had a problem. Please try again.") from exc
