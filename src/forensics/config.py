"""Runtime configuration (env-driven)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FORENSICS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    extraction_model: str = "gpt-4o-mini"
    classification_model: str = "gpt-4o-mini"
    summarization_model: str = "gpt-4o-mini"
    judge_model: str = "gpt-4o"

    db_path: Path = Path("./forensics.sqlite3")
    traces_dir: Path = Path("./traces")
    eval_set_path: Path = Path("./eval/cases.jsonl")

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8090, ge=1, le=65535)

    request_timeout_s: float = Field(default=60.0, gt=0)
    max_retries: int = Field(default=2, ge=0, le=10)
    log_level: str = "INFO"


def load_settings(**overrides: Any) -> Settings:
    return Settings(**overrides)
