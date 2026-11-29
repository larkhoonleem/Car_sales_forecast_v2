"""
backend/app/config.py — Application settings.

Claude (Anthropic API) is the model provider for every LLM call: app/agents/llm.py.
"""

from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # ── Claude (all LLM calls go through app/agents/llm.py) ─────────────────
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    # low | medium | high | xhigh | max; empty keeps the model's default (medium on Claude Opus 5.5)
    anthropic_effort: str = ""

    # ── App Settings ──────────────────────────────────────────────────────────
    cors_origins: list[str] = [
        "http://localhost:3000", "http://127.0.0.1:3000",
        "http://localhost:3100", "http://127.0.0.1:3100",
    ]

    class Config:
        env_file = ".env"
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
