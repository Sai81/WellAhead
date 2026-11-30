from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=APP_ROOT / ".env", extra="ignore")

    app_mode: Literal["live", "demo", "test"] = "live"
    app_origin: str = "http://localhost:5173"
    api_origin: str = "http://localhost:8000"
    database_url: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/callback"
    token_encryption_key: str = ""
    llm_backend: Literal["disabled", "openai", "ollama", "gemini"] = "disabled"
    llm_model: str = ""
    llm_api_key: str = ""
    gemini_api_key: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_timeout_seconds: float = 20
    sync_interval_seconds: int = 3600
    max_questions: int = 2

    @model_validator(mode="after")
    def isolate_modes(self):
        if not self.database_url:
            self.database_url = f"sqlite:///{APP_ROOT / 'var' / (self.app_mode + '.db')}"
        if not self.database_url.startswith("sqlite:///"):
            raise ValueError("This local MVP supports SQLite only")
        path = Path(self.database_url.removeprefix("sqlite:///"))
        if path.is_symlink() or path.resolve().name != f"{self.app_mode}.db":
            raise ValueError("Database filename must match APP_MODE: live.db, demo.db, or test.db")
        if self.sync_interval_seconds < 1 or self.max_questions != 2:
            raise ValueError("Sync interval must be positive; assessment question limit is two")
        for field in ("app_origin", "api_origin"):
            value = getattr(self, field)
            parsed = urlparse(value)
            try:
                valid_port = parsed.port is None or 1 <= parsed.port <= 65535
            except ValueError:
                valid_port = False
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
                or not valid_port
            ):
                raise ValueError(f"{field.upper()} must be an exact HTTP(S) origin")
            setattr(self, field, value.rstrip("/"))
        endpoint = urlparse(self.ollama_base_url)
        try:
            local = (
                endpoint.hostname == "localhost" or ip_address(endpoint.hostname or "").is_loopback
            )
            valid_port = endpoint.port is not None and 1 <= endpoint.port <= 65535
        except ValueError:
            local, valid_port = False, False
        if (
            endpoint.scheme not in {"http", "https"}
            or not local
            or not valid_port
            or endpoint.username
            or endpoint.password
            or endpoint.path not in {"", "/"}
            or endpoint.query
            or endpoint.fragment
        ):
            raise ValueError(
                "OLLAMA_BASE_URL must be a loopback HTTP(S) origin without credentials or a path"
            )
        self.ollama_base_url = self.ollama_base_url.rstrip("/")
        if not 0 < self.llm_timeout_seconds <= 300:
            raise ValueError("LLM_TIMEOUT_SECONDS must be positive and at most 300")
        return self

    @property
    def browser_origins(self):
        """Trust configured origins and conventional loopback aliases on the same port."""
        origins = {self.app_origin, self.api_origin}
        for origin in tuple(origins):
            parsed = urlparse(origin)
            if parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
                port = f":{parsed.port}" if parsed.port is not None else ""
                for host in ("localhost", "127.0.0.1", "[::1]"):
                    origins.add(f"{parsed.scheme}://{host}{port}")
        return sorted(origins)

    @property
    def model_configured(self):
        return bool(
            self.llm_model
            and (
                self.llm_backend == "ollama"
                or self.model_api_key
                and self.llm_backend in {"openai", "gemini"}
            )
        )

    @property
    def model_api_key(self):
        return (
            (self.gemini_api_key or self.llm_api_key)
            if self.llm_backend == "gemini"
            else self.llm_api_key
        )

    @property
    def model_location(self):
        return {
            "ollama": "local",
            "openai": "external",
            "gemini": "external",
            "disabled": "disabled",
        }[self.llm_backend]

    @property
    def model_consent_scope(self):
        endpoint = self.ollama_base_url if self.llm_backend == "ollama" else self.llm_backend
        return f"{self.llm_backend}:{self.llm_model}:{endpoint}"

    @property
    def secure_cookie(self):
        return urlparse(self.api_origin).hostname not in {"localhost", "127.0.0.1", "::1"}
