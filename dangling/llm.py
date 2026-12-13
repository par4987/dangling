"""A tiny SubQ client built on the standard library.

The API is OpenAI-compatible, but Dangling does not require the ``openai``
package: ``urllib`` is enough for the two calls it needs (a scan and a
follow-up question), and it keeps the project runnable anywhere.

Pricing constants match the published Savant 1.4 rates and are only used to
show a cost estimate in the report.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BASE_URL = "https://api.subq.ai/v1"
DEFAULT_MODEL = "subq-savant-1.4"

INPUT_USD_PER_M = 0.10
CACHED_USD_PER_M = 0.01
OUTPUT_USD_PER_M = 0.50


class SubQError(RuntimeError):
    """API or transport failure, with the HTTP status and error code when known."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def cost_usd(self) -> float:
        fresh = max(0, self.prompt_tokens - self.cached_tokens)
        return (
            fresh * INPUT_USD_PER_M
            + self.cached_tokens * CACHED_USD_PER_M
            + self.completion_tokens * OUTPUT_USD_PER_M
        ) / 1_000_000

    def as_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "cached_tokens": self.cached_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class ChatResult:
    content: str
    usage: Usage
    model: str
    finish_reason: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


def _usage_from(payload: dict[str, Any]) -> Usage:
    usage = payload.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    return Usage(
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        cached_tokens=int(details.get("cached_tokens") or 0),
    )


def load_dotenv(path: str | os.PathLike[str] = ".env") -> None:
    """Load KEY=VALUE pairs from .env without overriding the real environment."""
    try:
        with open(path, encoding="utf-8") as handle:
            content = handle.read()
    except OSError:
        return
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class SubQClient:
    """Minimal Chat Completions client for SubQ Savant."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 1800.0,
        max_retries: int = 5,
    ):
        load_dotenv()
        self.api_key = api_key or os.environ.get("SUBQ_API_KEY", "")
        if not self.api_key:
            raise SubQError(
                "SUBQ_API_KEY is not set. Export it or put it in a .env file "
                "(see .env.example)."
            )
        self.base_url = (base_url or os.environ.get("SUBQ_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.environ.get("SUBQ_MODEL") or DEFAULT_MODEL
        self.timeout = timeout
        self.max_retries = max_retries

    # -- internals ---------------------------------------------------------
    def _post(self, path: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        data = json.dumps(body).encode("utf-8")
        request_headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "dangling/0.1",
            **headers,
        }
        last_error: SubQError | None = None
        for attempt in range(self.max_retries + 1):
            request = urllib.request.Request(
                f"{self.base_url}{path}", data=data, headers=request_headers, method="POST"
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", errors="replace")
                code = None
                message = raw[:500]
                try:
                    error = json.loads(raw).get("error") or {}
                    code = error.get("code")
                    message = error.get("message") or message
                except (ValueError, AttributeError):
                    pass
                last_error = SubQError(
                    f"HTTP {exc.code}: {message}", status=exc.code, code=code
                )
                retryable = exc.code == 429 or exc.code >= 500
                if not retryable or attempt == self.max_retries:
                    raise last_error from exc
                delay = 2.0 ** attempt
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                if retry_after:
                    try:
                        delay = float(retry_after)
                    except ValueError:
                        pass  # HTTP-date form: keep the exponential backoff
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = SubQError(f"network error: {exc}")
                if attempt == self.max_retries:
                    raise last_error from exc
                delay = 2.0 ** attempt
            time.sleep(delay + random.uniform(0, 1.0))
        raise last_error or SubQError("request failed")

    # -- public ------------------------------------------------------------
    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        response_format: dict[str, Any] | None = None,
        reasoning_effort: str | None = "high",
        max_tokens: int | None = None,
        cache_key: str | None = None,
    ) -> ChatResult:
        """One Chat Completions call. Savant always reasons; effort is configurable."""
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if response_format is not None:
            body["response_format"] = response_format
        if reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
        if max_tokens:
            body["max_tokens"] = max_tokens
        if cache_key:
            # Same key on every turn of a room keeps the corpus prefix cached.
            body["prompt_cache_key"] = cache_key
        payload = self._post("/chat/completions", body, {})
        choices = payload.get("choices") or []
        if not choices:
            raise SubQError(f"no choices in response: {json.dumps(payload)[:300]}")
        choice = choices[0]
        message = choice.get("message") or {}
        return ChatResult(
            content=message.get("content") or "",
            usage=_usage_from(payload),
            model=payload.get("model") or self.model,
            finish_reason=choice.get("finish_reason") or "",
            raw=payload,
        )
