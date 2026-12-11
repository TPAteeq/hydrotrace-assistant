from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_env_file(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from .env without overriding variables already set."""
    path = path or PROJECT_ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    db_path: str
    nlu_backend: str
    anthropic_api_key: str
    anthropic_model: str
    openai_base_url: str
    openai_api_key: str
    openai_model: str
    llm_timeout_s: float
    label_printer_url: str
    log_path: str


def get_settings() -> Settings:
    load_env_file()
    env = os.environ.get
    return Settings(
        db_path=env("HYDRO_DB_PATH", str(PROJECT_ROOT / "data" / "hydrotrace.db")),
        nlu_backend=env("HYDRO_NLU_BACKEND", "hybrid").lower(),
        anthropic_api_key=env("ANTHROPIC_API_KEY", ""),
        anthropic_model=env("HYDRO_ANTHROPIC_MODEL", "claude-haiku-5-5"),
        openai_base_url=env("HYDRO_OPENAI_BASE_URL", "http://localhost:11434/v1"),
        openai_api_key=env("HYDRO_OPENAI_API_KEY", "ollama"),
        openai_model=env("HYDRO_OPENAI_MODEL", "qwen2.5:3b"),
        llm_timeout_s=float(env("HYDRO_LLM_TIMEOUT", "90")),
        label_printer_url=env("HYDRO_LABEL_PRINTER_URL", ""),
        log_path=env("HYDRO_LOG_PATH", str(PROJECT_ROOT / "logs" / "turns.jsonl")),
    )


def today() -> date:
    """HYDRO_TODAY pins the date so tests and recorded transcripts are reproducible."""
    pinned = os.environ.get("HYDRO_TODAY")
    return date.fromisoformat(pinned) if pinned else date.today()
