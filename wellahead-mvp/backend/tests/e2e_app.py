"""Uvicorn factory that opts browser tests into an explicitly scripted model."""

from app.config import Settings
from app.main import create_app
from tests.fakes import scripted_decision


def create_e2e_app():
    return create_app(Settings(), decision_adapter=scripted_decision)
