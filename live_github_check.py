"""Живая проверка GitHub API (без Telegram и LLM). Запускать вручную:
    venv/bin/python tests/live_github_check.py
Выполняет 3 запроса к api.github.com и печатает результат.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.github_client import GitHubClient


def main() -> int:
    gh = GitHubClient(os.getenv("GITHUB_TOKEN", ""))
    items = gh.search_repositories("stars:>=1000 archived:false fork:false", pages=1)
    print(f"Поиск: получено {len(items)} репозиториев")
    for item in items[:3]:
        print(f"  - {item['full_name']}: {item['stargazers_count']} звёзд, "
              f"темы: {','.join(item.get('topics', [])[:5]) or 'нет'}")
    downloads = gh.release_downloads("psf/requests")
    print(f"Скачивания релизов psf/requests: {downloads}")
    readme = gh.readme_text("psf/requests", max_chars=120)
    print(f"README psf/requests (первые 120 символов): {readme}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
