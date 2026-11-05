"""
backend/app/config.py — Application settings.

OpenAI is the only model provider: report reasoning, the persona and the backtest.
"""

from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # ── OpenAI (report reasoning, persona, backtest) ─────────────────────────
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    # Report reasoning extraction; empty falls back to openai_model
    report_reasoning_model: str = ""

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
