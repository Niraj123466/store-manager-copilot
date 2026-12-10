"""Application configuration loaded strictly from environment variables (NFR-001)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_REFERENCE_DATE = "2026-12-04"
DEFAULT_STORE_TZ = "Asia/Kolkata"
TRUSTED_STORE_ID = "STORE-001"
TRUSTED_SECONDARY_LOCATION_ID = "WH-002"
TRUSTED_ACTOR_ID = "MGR-001"

CLASSIFICATION_TOTAL_BUDGET_SECONDS = 5.0
CLASSIFICATION_ATTEMPT_TIMEOUT_SECONDS = 3.0
CLASSIFICATION_RETRY_MIN_REMAINING_SECONDS = 1.5
CLASSIFICATION_MAX_TRANSIENT_RETRIES = 1
MEMORY_RECENT_TURNS_LIMIT = 10
MEMORY_LOOKBACK_TURNS_LIMIT = 50
MEMORY_MAX_VALIDATED_RECORDS = 15
MEMORY_INACTIVITY_TTL_HOURS = 24
MEMORY_MAX_TURN_CHARS = 500
MEMORY_MAX_TOTAL_CONTEXT_CHARS = 6000


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings; store/actor identity cannot be overridden by client input."""

    store_id: str = TRUSTED_STORE_ID
    secondary_location_id: str = TRUSTED_SECONDARY_LOCATION_ID
    actor_id: str = TRUSTED_ACTOR_ID
    db_path: Path = Path("data/store_copilot.db")
    reference_date: date = field(default_factory=lambda: date.fromisoformat(DEFAULT_REFERENCE_DATE))
    store_tz: str = DEFAULT_STORE_TZ
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    auth_secret: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    rate_limit_per_minute: int = 120
    classification_total_budget_seconds: float = CLASSIFICATION_TOTAL_BUDGET_SECONDS
    classification_attempt_timeout_seconds: float = CLASSIFICATION_ATTEMPT_TIMEOUT_SECONDS
    log_level: str = "INFO"
    log_file: Path | None = None
    log_file_level: str = "DEBUG"
    log_include_text: bool = False

    @classmethod
    def from_env(cls) -> Settings:
        """Load settings from environment variables with validated defaults."""
        ref_raw = os.getenv("REFERENCE_DATE", DEFAULT_REFERENCE_DATE)
        ref_date = date.fromisoformat(ref_raw)
        tz_name = os.getenv("STORE_TZ", DEFAULT_STORE_TZ)
        ZoneInfo(tz_name)  # Validate IANA timezone
        db_path = Path(os.getenv("DB_PATH", "data/store_copilot.db"))
        api_key = os.getenv("GEMINI_API_KEY") or None
        model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        auth_secret = os.getenv("AUTH_SECRET") or secrets.token_urlsafe(32)
        rate_limit = max(1, int(os.getenv("RATE_LIMIT_PER_MINUTE", "120")))
        log_level = os.getenv("LOG_LEVEL", "INFO")
        log_file_raw = os.getenv("LOG_FILE", "logs/store_copilot.jsonl").strip()
        log_file = None if log_file_raw.lower() in ("", "none", "off") else Path(log_file_raw)
        log_file_level = os.getenv("LOG_FILE_LEVEL", "DEBUG")
        log_include_text = os.getenv("LOG_INCLUDE_TEXT", "false").strip().lower() in ("1", "true", "yes")
        return cls(
            db_path=db_path,
            reference_date=ref_date,
            store_tz=tz_name,
            gemini_api_key=api_key,
            gemini_model=model,
            auth_secret=auth_secret,
            rate_limit_per_minute=rate_limit,
            log_level=log_level,
            log_file=log_file,
            log_file_level=log_file_level,
            log_include_text=log_include_text,
        )

