"""End-to-end проверка пайплайна без сети: срез -> два топа -> посты -> отметки -> антиповторы.

Подставной GitHub-клиент имитирует поиск, релизы и README.
Запуск: python tests/test_pipeline_mock.py
"""
from __future__ import annotations

import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import Config
from src import main as main_module
from src.main import run_pipeline
from src import scheduler as scheduler_module
from src.storage import Storage

TODAY = "2026-11-08"
BASE = "2026-11-07"

SEARCH_RESULTS = [
    # страница 1 запроса "базовый пул"
    {"full_name": "owner/alpha", "stargazers_count": 1500, "forks_count": 120,
     "description": "AI agent framework for practical automation",
     "language": "Python", "topics": ["ai", "agent"],
     "license": {"spdx_id": "MIT"}, "html_url": "https://github.com/owner/alpha",
     "created_at": "2026-09-10T00:00:00Z", "pushed_at": "2026-11-08T00:00:00Z",
     "archived": False, "fork": False},
    {"full_name": "owner/beta", "stargazers_count": 1200, "forks_count": 90,
     "description": "CLI tool to manage databases",
     "language": "Go", "topics": ["cli", "database"],
     "license": {"spdx_id": "Apache-2.0"}, "html_url": "https://github.com/owner/beta",
     "created_at": "2026-08-01T00:00:00Z", "pushed_at": "2026-11-07T00:00:00Z",
     "archived": False, "fork": False},
    {"full_name": "owner/noise", "stargazers_count": 3000, "forks_count": 400,
     "description": "Awesome list of interview questions",
     "language": None, "topics": ["awesome-list"],
     "license": None, "html_url": "https://github.com/owner/noise",
     "created_at": "2026-07-01T00:00:00Z", "pushed_at": "2026-11-08T00:00:00Z",
     "archived": False, "fork": False},
]
SEARCH_PAGE2 = []  # вторая страница пустая

RELEASES = {"owner/alpha": 123456, "owner/beta": 45678, "owner/noise": 0}
README = {"owner/alpha": "Alpha is an agent framework. Install: pip install alpha."}


class FakeGitHub:
    """Имитация GitHubClient: те же методы, что нужны пайплайну."""

    def __init__(self):
        self.search_calls = 0

    def search_repositories(self, query: str, pages: int = 1, sort: str = "stars") -> list:
        self.search_calls += 1
        return list(SEARCH_RESULTS) if pages >= 1 else []

    def release_downloads(self, full_name: str, max_pages: int = 3) -> int:
        return RELEASES.get(full_name, 0)

    def readme_text(self, full_name: str, max_chars: int = 3000) -> str:
        return README.get(full_name, "")


def make_cfg(db_path: Path) -> Config:
    return Config(
        telegram_token="test-token", admin_chat_id=1, group_chat_ids=(2, 3),
        github_token="", openrouter_api_key="", openrouter_models=("openrouter/free",),
        db_path=db_path, publish_on_start=False, snapshot_hour=4, publish_hour=9,
        top_limit=10, min_stars_base=100, min_stars_riser=30, require_license=True,
        download_pool_size=300, llm_max_tokens=500, request_timeout=40, log_level="INFO",
    )


def seed_history(storage: Storage) -> None:
    rows = []
    for item in SEARCH_RESULTS:
        name = item["full_name"]
        base_stars = {"owner/alpha": 1000, "owner/beta": 1100, "owner/noise": 2900}[name]
        rows.append({
            "full_name": name, "captured_on": BASE, "stars": base_stars,
            "forks": item["forks_count"], "description": item["description"],
            "language": item["language"] or "", "topics": ",".join(item["topics"]),
            "license_spdx": (item["license"] or {}).get("spdx_id", ""),
            "html_url": item["html_url"], "created_at": item["created_at"][:10],
            "pushed_at": item["pushed_at"][:10], "archived": 0, "is_fork": 0,
        })
        rows.append(dict(rows[-1], captured_on=TODAY, stars=item["stargazers_count"]))
    storage.save_snapshot_rows(rows)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        cfg = make_cfg(tmp / "bot.db")
        storage = Storage(cfg.db_path)
        gh = FakeGitHub()
        test_now = lambda: datetime.fromisoformat(
            "2026-11-08T10:00:00+03:00"
        ).astimezone(ZoneInfo("Europe/Moscow"))
        main_module.now_msk = test_now
        scheduler_module.now_msk = test_now
        seed_history(storage)

        summary = run_pipeline(cfg, storage, gh, llm=None, tg=None,
                               chat_ids=[cfg.admin_chat_id], record=True,
                               prefix="", pool_limit=10)
        print(summary)
        assert "Топ популярных за сутки: 2" in summary, "в топ должны попасть alpha и beta"
        assert "noise" not in summary, "awesome-list не должен проходить фильтр"

        sent = storage.sent_full_names("popularity")
        assert sent == {"owner/alpha", "owner/beta"}, sent
        assert storage.state_get("last_publish_date") == TODAY
        assert storage.state_get("last_snapshot_date") == TODAY

        # Повторный запуск в течение суток сохраняет прежний рейтинг, не обнуляя рост.
        summary2 = run_pipeline(cfg, storage, gh, llm=None, tg=None,
                                chat_ids=[cfg.admin_chat_id], record=True,
                                prefix="", pool_limit=10)
        print(summary2)
        assert "Топ популярных за сутки: 2" in summary2
        stats = storage.stats()
        assert stats["sent_popularity"] == 2
        storage.close()
    print("\nПайплайн работает корректно: отбор, ранжирование, отметки, антиповторы.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
