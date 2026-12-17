"""Central configuration. All settings come from environment variables (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name} (see .env.example)")
    return value


@dataclass(frozen=True)
class Settings:
    pg_host: str
    pg_port: int
    pg_database: str
    pg_user: str
    pg_password: str
    raw_data_dir: Path
    log_level: str

    @property
    def sqlalchemy_url(self) -> str:
        return (f"postgresql+psycopg://{self.pg_user}:{self.pg_password}"
                f"@{self.pg_host}:{self.pg_port}/{self.pg_database}")


def get_settings() -> Settings:
    raw_dir = Path(os.getenv("RAW_DATA_DIR", "data/raw"))
    if not raw_dir.is_absolute():
        raw_dir = PROJECT_ROOT / raw_dir
    return Settings(
        pg_host=os.getenv("PGHOST", "localhost"),
        pg_port=int(os.getenv("PGPORT", "5432")),
        pg_database=os.getenv("PGDATABASE", "ecommerce_dw"),
        pg_user=_require("PGUSER"),
        pg_password=_require("PGPASSWORD"),
        raw_data_dir=raw_dir,
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )
