"""Shared access to the language model.

Every journey (reactive, proactive, conversation) reaches the model through this module, so the
provider, model name, time limits and error handling live in one place. A caller sends a prompt
with the JSON shape it wants back and gets parsed JSON, or a `ModelError` it answers by falling
back to its own rules.

The model is off unless WELLAHEAD_ASSISTANT=model. Tests and the demo run without it.
"""

import json
from typing import Any, Protocol

import anthropic

DEFAULT_MODEL = "claude-opus-5-5"
# A student is waiting on this call and the caller has rules to fall back on, so give up early.
TIMEOUT_SECONDS = 20
MAX_RETRIES = 1
MAX_TOKENS = 16000  # the model's thinking counts towards this, so leave room
EFFORT = "low"  # replies are a few short JSON items; raise it if plans read poorly


class ModelError(Exception):
    """The model gave no usable reply. `code` says why, for logs and stored sessions."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Model(Protocol):
    """What a journey needs from a model. Tests pass a fake with the same shape."""

    provider: str
    name: str

    def complete(self, prompt: str, schema: dict[str, Any], *, system: str | None = None) -> Any:
        """Send one prompt and return the reply parsed as JSON matching `schema`."""


class ClaudeModel:
    provider = "Anthropic"

    def __init__(self, name: str = DEFAULT_MODEL, *, transport: Any = None):
        self.name = name
        # Credentials come from the environment: ANTHROPIC_API_KEY, or an `ant auth login` profile.
        self.client = anthropic.Anthropic(
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
            http_client=anthropic.DefaultHttpxClient(transport=transport) if transport else None,
        )
        if not (self.client.api_key or self.client.auth_token or self.client.credentials):
            raise ValueError(
                "WELLAHEAD_ASSISTANT=model needs Anthropic credentials. "
                "Run `ant auth login` or set ANTHROPIC_API_KEY."
            )

    def complete(self, prompt: str, schema: dict[str, Any], *, system: str | None = None) -> Any:
        request: dict[str, Any] = {"system": system} if system else {}
        reply_format = {"type": "json_schema", "schema": schema}
        try:
            reply = self.client.beta.messages.create(
                model=self.name,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": EFFORT, "format": reply_format},
                # If a safety classifier declines the request, the API retries it on the model
                # Anthropic recommends instead of returning a refusal.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **request,
            )
        except anthropic.APITimeoutError as error:
            raise ModelError("timeout") from error
        except anthropic.APIConnectionError as error:
            raise ModelError("unreachable") from error
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
            raise ModelError("not_authorized") from error
        except anthropic.RateLimitError as error:
            raise ModelError("rate_limited") from error
        except anthropic.APIStatusError as error:
            code = "provider_error" if error.status_code >= 500 else "bad_request"
            raise ModelError(code) from error

        if reply.stop_reason == "refusal":
            raise ModelError("refused")
        if reply.stop_reason == "max_tokens":
            raise ModelError("truncated")
        text = next((block.text for block in reply.content if block.type == "text"), None)
        if text is None:
            raise ModelError("empty_reply")
        try:
            return json.loads(text)
        except ValueError as error:
            raise ModelError("invalid_json") from error


def assistant_info(model: Model | None) -> dict[str, str | None]:
    """What the browser is told, so it can say when a check-in sends data to a model."""
    if model is None:
        return {"mode": "rules", "provider": None, "model": None}
    return {"mode": "model", "provider": model.provider, "model": model.name}
