"""Application configuration loaded strictly from environment variables (NFR-001)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_REFERENCE_DATE = "2026-12-04"
DEFAULT_STORE_TZ = "Asia/Kolkata"
TRUSTED_STORE_ID = "STORE-001"
TRUSTED_SECONDARY_LOCATION_ID = "WH-002"
TRUSTED_ACTOR_ID = "MGR-001"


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
    gemini_model: str = "gemini-2.5-flash"

    @classmethod
    def from_env(cls) -> Settings:
        """Load settings from environment variables with validated defaults."""
        ref_raw = os.getenv("REFERENCE_DATE", DEFAULT_REFERENCE_DATE)
        ref_date = date.fromisoformat(ref_raw)
        tz_name = os.getenv("STORE_TZ", DEFAULT_STORE_TZ)
        ZoneInfo(tz_name)  # Validate IANA timezone
        db_path = Path(os.getenv("DB_PATH", "data/store_copilot.db"))
        api_key = os.getenv("GEMINI_API_KEY") or None
        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        return cls(
            db_path=db_path,
            reference_date=ref_date,
            store_tz=tz_name,
            gemini_api_key=api_key,
            gemini_model=model,
        )

