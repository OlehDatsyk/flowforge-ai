"""
FlowForge AI - Configuration
Loads all runtime configuration from environment variables with safe defaults.
Nothing here should ever contain a real secret value.
"""
from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val)
    except ValueError:
        return default


class Settings:
    APP_NAME: str = "FlowForge AI"
    APP_SUBTITLE: str = "Visual AI Workflow Automation & Orchestration Platform"
    APP_VERSION: str = "1.0.0"
    AUTHOR: str = "Oleh Datsyk"

    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./flowforge.db")

    # AI Providers
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")

    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-20241022")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")

    PRIMARY_AI_PROVIDER: str = os.getenv("PRIMARY_AI_PROVIDER", "openai")
    FALLBACK_AI_PROVIDER: str = os.getenv("FALLBACK_AI_PROVIDER", "anthropic")
    SECONDARY_FALLBACK_AI_PROVIDER: str = os.getenv("SECONDARY_FALLBACK_AI_PROVIDER", "gemini")

    # Engine limits
    MAX_AI_RETRIES: int = _int("MAX_AI_RETRIES", 2)
    MAX_NODE_RETRIES: int = _int("MAX_NODE_RETRIES", 3)
    MAX_PARALLEL_NODES: int = _int("MAX_PARALLEL_NODES", 5)
    MAX_WORKFLOW_EXECUTION_SECONDS: int = _int("MAX_WORKFLOW_EXECUTION_SECONDS", 300)
    MAX_WORKFLOW_CHAIN_DEPTH: int = _int("MAX_WORKFLOW_CHAIN_DEPTH", 5)
    MIN_SCHEDULE_INTERVAL_SECONDS: int = _int("MIN_SCHEDULE_INTERVAL_SECONDS", 60)
    MAX_WEBHOOK_PAYLOAD_BYTES: int = _int("MAX_WEBHOOK_PAYLOAD_BYTES", 1_048_576)
    MAX_HTTP_RESPONSE_BYTES: int = _int("MAX_HTTP_RESPONSE_BYTES", 1_048_576)
    MAX_AI_INPUT_CHARS: int = _int("MAX_AI_INPUT_CHARS", 50_000)
    MAX_NODE_TIMEOUT_SECONDS: int = _int("MAX_NODE_TIMEOUT_SECONDS", 30)
    MAX_DELAY_SECONDS: int = _int("MAX_DELAY_SECONDS", 30)

    ALLOW_PRIVATE_HTTP_REQUESTS: bool = _bool("ALLOW_PRIVATE_HTTP_REQUESTS", False)

    # Rate limiting (simple in-memory token bucket per key)
    RATE_LIMIT_WEBHOOK_PER_MINUTE: int = _int("RATE_LIMIT_WEBHOOK_PER_MINUTE", 30)
    RATE_LIMIT_AI_PER_MINUTE: int = _int("RATE_LIMIT_AI_PER_MINUTE", 20)
    RATE_LIMIT_RUN_PER_MINUTE: int = _int("RATE_LIMIT_RUN_PER_MINUTE", 20)

    WEB_CONCURRENCY: int = _int("WEB_CONCURRENCY", 1)

    SCHEDULER_POLL_SECONDS: int = _int("SCHEDULER_POLL_SECONDS", 15)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
