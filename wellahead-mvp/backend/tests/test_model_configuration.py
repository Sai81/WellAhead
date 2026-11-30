"""Local model configuration is explicit, bounded, and restricted to loopback."""

from urllib.parse import urlsplit

import pytest
from pydantic import ValidationError

from app.config import Settings


def configured(**values):
    return Settings(app_mode="test", database_url="", _env_file=None, **values)


def test_ollama_does_not_require_an_openai_key():
    settings = configured(llm_backend="ollama", llm_model="qwen2.5:7b-instruct", llm_api_key="")
    assert settings.llm_backend == "ollama"
    assert settings.llm_model == "qwen2.5:7b-instruct"
    assert settings.llm_api_key == ""


def test_default_ollama_endpoint_is_local_and_timeout_is_bounded():
    settings = configured()
    endpoint = urlsplit(settings.ollama_base_url)
    assert endpoint.scheme == "http"
    assert endpoint.hostname == "127.0.0.1"
    assert endpoint.port == 11434
    assert 0 < settings.llm_timeout_seconds <= 300


@pytest.mark.parametrize(
    "endpoint", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"]
)
def test_loopback_endpoints_are_allowed(endpoint):
    settings = configured(llm_backend="ollama", ollama_base_url=endpoint)
    assert urlsplit(settings.ollama_base_url).hostname in {"localhost", "127.0.0.1", "::1"}


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://example.org:11434",
        "http://192.168.1.10:11434",
        "http://0.0.0.0:11434",
        "http://127.0.0.1.example.org:11434",
        "http://localhost.example.org:11434",
        "http://user:password@127.0.0.1:11434",
        "http://127.0.0.1:11434/api",
        "http://127.0.0.1:11434/redirect",
        "http://127.0.0.1:11434?redirect=https://example.org",
        "http://127.0.0.1:11434#fragment",
        "file:///tmp/ollama",
        "ftp://127.0.0.1:11434",
        "http:",
        "http://127.0.0.1",
        "http://127.0.0.1:0",
        "http://127.0.0.1:65536",
    ],
)
def test_ollama_base_url_rejects_remote_hosts_redirect_parameters_and_non_origins(endpoint):
    with pytest.raises(ValidationError):
        configured(llm_backend="ollama", ollama_base_url=endpoint)


@pytest.mark.parametrize("timeout", [0, -1, 300.1, 301, float("inf"), float("nan")])
def test_model_timeout_must_be_positive_finite_and_at_most_300_seconds(timeout):
    with pytest.raises(ValidationError):
        configured(llm_backend="ollama", llm_timeout_seconds=timeout)


@pytest.mark.parametrize("timeout", [0.5, 20, 120, 300])
def test_supported_timeout_boundaries(timeout):
    assert configured(llm_timeout_seconds=timeout).llm_timeout_seconds == timeout


@pytest.mark.parametrize("backend", ["disabled", "openai", "ollama", "gemini"])
def test_supported_backends_remain_explicit(backend):
    assert configured(llm_backend=backend).llm_backend == backend


def test_arbitrary_model_backend_is_rejected():
    with pytest.raises(ValidationError):
        configured(llm_backend="unconfigured-provider")


def test_gemini_uses_dedicated_key_without_requiring_an_openai_key():
    settings = configured(
        llm_backend="gemini",
        llm_model="configured-gemini-model",
        gemini_api_key="fictional-gemini-key",
        llm_api_key="",
    )
    assert settings.model_configured is True
    assert settings.model_api_key == "fictional-gemini-key"
    assert settings.model_location == "external"


def test_gemini_key_priority_and_unconfigured_fallback():
    settings = configured(
        llm_backend="gemini",
        llm_model="configured-gemini-model",
        gemini_api_key="fictional-dedicated",
        llm_api_key="fictional-shared",
    )
    assert settings.model_api_key == "fictional-dedicated"
    settings.gemini_api_key = ""
    assert settings.model_api_key == "fictional-shared"
    settings.llm_api_key = ""
    assert settings.model_configured is False
