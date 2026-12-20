"""Environment-driven application settings."""

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "runtime" / "factorytrace.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FACTORYTRACE_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
    demo_data_dir: Path = PROJECT_ROOT / "data" / "demo" / "observations"
    model_dir: Path = PROJECT_ROOT / "data" / "runtime" / "models"
    import_max_file_bytes: int = Field(default=8 * 1024 * 1024, ge=1, le=64 * 1024 * 1024)
    import_max_request_bytes: int = Field(default=32 * 1024 * 1024, ge=1, le=128 * 1024 * 1024)
    import_max_rows: int = Field(default=100_000, ge=1, le=500_000)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("demo_data_dir", "model_dir")
    @classmethod
    def resolve_data_dir(cls, value: Path) -> Path:
        return (PROJECT_ROOT / value).resolve()

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            url = make_url(value)
        except ArgumentError as exc:
            raise ValueError("Invalid database URL") from exc
        if url.drivername not in {"sqlite", "sqlite+pysqlite"} or not url.database:
            raise ValueError("A SQLite database URL with a database path is required")
        if url.database != ":memory:":
            database_path = Path(url.database)
            if not database_path.is_absolute():
                database_path = PROJECT_ROOT / database_path
            return url.set(database=database_path.as_posix()).render_as_string()
        return value
