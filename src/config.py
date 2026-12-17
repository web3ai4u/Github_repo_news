"""Загрузка и валидация конфигурации из .env.

Секреты читаются только из переменных окружения и никогда не пишутся в логи.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class ConfigError(Exception):
    """Ошибка конфигурации: отсутствуют обязательные переменные или они некорректны."""


def _str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value.strip() if value is not None else default


def _int(name: str, default: int) -> int:
    raw = _str(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name}: ожидается целое число, получено: {raw!r}") from exc


def _bool(name: str, default: bool) -> bool:
    raw = _str(name).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on", "да")


@dataclass(frozen=True)
class Config:
    telegram_token: str
    admin_chat_id: int
    group_chat_ids: tuple
    github_token: str
    openrouter_api_key: str
    openrouter_models: tuple
    db_path: Path
    publish_on_start: bool
    snapshot_hour: int
    publish_hour: int
    top_limit: int
    min_stars_base: int
    min_stars_riser: int
    require_license: bool
    download_pool_size: int
    llm_max_tokens: int
    request_timeout: int
    log_level: str


def load_config(env_file: str | Path | None = None) -> Config:
    """Читает .env, проверяет обязательные поля и возвращает Config.

    Выбрасывает ConfigError со списком всех проблем сразу, а не по одной.
    """
    load_dotenv(env_file or BASE_DIR / ".env")
    problems: list[str] = []

    telegram_token = _str("TELEGRAM_BOT_TOKEN")
    if not telegram_token:
        problems.append("TELEGRAM_BOT_TOKEN не задан (токен от @BotFather)")

    admin_raw = _str("ADMIN_CHAT_ID")
    admin_chat_id = 0
    try:
        admin_chat_id = int(admin_raw)
    except ValueError:
        problems.append("ADMIN_CHAT_ID должен быть целым числом (ID вашего личного чата)")

    group_ids: list[int] = []
    for part in _str("TELEGRAM_CHAT_IDS").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            group_ids.append(int(part))
        except ValueError:
            problems.append(f"TELEGRAM_CHAT_IDS: элемент {part!r} не целое число")
    if not group_ids:
        problems.append("TELEGRAM_CHAT_IDS не задан (ID групп через запятую)")

    if problems:
        raise ConfigError("Проверьте файл .env:\n- " + "\n- ".join(problems))

    db_path = Path(_str("DB_PATH", str(DATA_DIR / "bot.db")))
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    models_raw = _str("OPENROUTER_MODELS", "openrouter/free")
    models = tuple(m.strip() for m in models_raw.split(",") if m.strip()) or ("openrouter/free",)

    return Config(
        telegram_token=telegram_token,
        admin_chat_id=admin_chat_id,
        group_chat_ids=tuple(group_ids),
        github_token=_str("GITHUB_TOKEN"),
        openrouter_api_key=_str("OPENROUTER_API_KEY"),
        openrouter_models=models,
        db_path=db_path,
        publish_on_start=_bool("PUBLISH_ON_START", False),
        snapshot_hour=_int("SNAPSHOT_HOUR", 9),
        publish_hour=_int("PUBLISH_HOUR", 9),
        top_limit=_int("TOP_LIMIT", 12),
        min_stars_base=_int("MIN_STARS_BASE", 100),
        min_stars_riser=_int("MIN_STARS_RISER", 30),
        require_license=_bool("REQUIRE_LICENSE", True),
        download_pool_size=_int("DOWNLOAD_POOL_SIZE", 300),
        llm_max_tokens=_int("LLM_MAX_TOKENS", 500),
        request_timeout=_int("REQUEST_TIMEOUT", 40),
        log_level=_str("LOG_LEVEL", "INFO").upper(),
    )
