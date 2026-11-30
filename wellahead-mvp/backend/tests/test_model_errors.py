"""Provider errors expose fixed categories without leaking key-bearing messages."""

import json
from types import SimpleNamespace

import pytest
from test_llm import make_scope

from app.llm import LLMAdapter


@pytest.mark.parametrize(
    "code,category",
    [
        (400, "MODEL_REQUEST_REJECTED"),
        (401, "MODEL_AUTHENTICATION_FAILED"),
        (403, "MODEL_AUTHENTICATION_FAILED"),
        (404, "MODEL_NOT_FOUND"),
        (429, "MODEL_RATE_LIMITED"),
        (503, "MODEL_PROVIDER_UNAVAILABLE"),
    ],
)
async def test_gemini_errors_keep_only_fixed_categories(code, category):
    class ApiError(Exception):
        def __init__(self):
            self.code = code
            super().__init__("synthetic-secret-key and private provider payload")

    async def reject(**kwargs):
        raise ApiError()

    client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=reject)))
    result = await LLMAdapter("gemini", "configured-gemini-model", client=client).choose_decision(
        make_scope(), consent=True
    )
    assert result["decision"] is None
    assert result["processing_mode"] == "model_unavailable"
    assert result["metrics"]["error_code"] == category
    assert "synthetic-secret-key" not in json.dumps(result)
