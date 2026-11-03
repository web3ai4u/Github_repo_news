"""Клиент GitHub REST API: поиск репозиториев, счётчики релизов, README.

Без токена лимит 60 запросов/час, с токеном (PAT без прав) - 5000/час.
"""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger("github")

SEARCH_URL = "https://api.github.com/search/repositories"
RELEASES_URL = "https://api.github.com/repos/{full_name}/releases"
README_URL = "https://api.github.com/repos/{full_name}/readme"

RETRYABLE_STATUSES = (429, 500, 502, 503, 504)


class GitHubError(Exception):
    """Ошибка при обращении к GitHub API (после всех повторов)."""


class GitHubClient:
    def __init__(self, token: str = "", timeout: int = 40, max_retries: int = 2):
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "github-weekly-digest-bot",
        })
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    def _get(self, url: str, params: dict | None = None,
             raw: bool = False, extra_headers: dict | None = None):
        """GET с ограниченным числом повторов. 404 возвращает None, а не исключение."""
        attempt = 0
        while True:
            try:
                resp = self.session.get(
                    url, params=params, timeout=self.timeout, headers=extra_headers
                )
            except requests.RequestException as exc:
                if attempt >= self.max_retries:
                    raise GitHubError(f"Сеть недоступна: {exc}") from exc
                attempt += 1
                time.sleep(3 * attempt)
                continue
            if resp.status_code == 200:
                return resp.text if raw else resp.json()
            if resp.status_code == 404:
                return None
            is_rate_limited = (resp.status_code == 403
                               and "rate limit" in resp.text.lower())
            if ((resp.status_code in RETRYABLE_STATUSES or is_rate_limited)
                    and attempt < self.max_retries + 1):
                wait = int(resp.headers.get("Retry-After", "0") or 0) or 5 * (attempt + 1)
                reason = "лимит запросов" if is_rate_limited else f"HTTP {resp.status_code}"
                log.warning("GitHub %s, повтор через %s c: %s",
                            reason, wait, url.split("?")[0])
                attempt += 1
                time.sleep(min(wait, 60))
                continue
            raise GitHubError(f"GitHub HTTP {resp.status_code}: {resp.text[:200]}")

    def search_repositories(self, query: str, pages: int = 1, sort: str = "stars") -> list:
        """Поисковая выдача GitHub по квалификаторам, до pages страниц по 100 позиций."""
        items: list = []
        for page in range(1, max(pages, 1) + 1):
            data = self._get(SEARCH_URL, params={
                "q": query, "sort": sort, "order": "desc", "per_page": 100, "page": page,
            })
            page_items = data.get("items", []) if isinstance(data, dict) else []
            if not page_items:
                break
            items.extend(page_items)
            if len(page_items) < 100:
                break
        return items

    def release_downloads(self, full_name: str, max_pages: int = 3) -> int:
        """Сумма download_count по assets всех релизов (до max_pages * 100 релизов)."""
        total = 0
        for page in range(1, max_pages + 1):
            releases = self._get(
                RELEASES_URL.format(full_name=full_name),
                params={"per_page": 100, "page": page},
            )
            if not releases:
                break
            for release in releases:
                for asset in release.get("assets", []):
                    total += int(asset.get("download_count") or 0)
            if len(releases) < 100:
                break
        return total

    def readme_text(self, full_name: str, max_chars: int = 3000) -> str:
        """Первые max_chars символов README одним абзацем (для промпта LLM)."""
        text = self._get(
            README_URL.format(full_name=full_name),
            raw=True,
            extra_headers={"Accept": "application/vnd.github.raw+json"},
        )
        if not text:
            return ""
        collapsed = " ".join(str(text).split())
        return collapsed[:max_chars]
