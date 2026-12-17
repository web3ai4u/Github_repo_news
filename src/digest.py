"""Ядро дайджеста: срезы звёзд, отбор, ранжирование, промпты LLM и разметка постов.

Эмодзи в этом файле встречаются только в шаблонах текстов постов (пользовательский
контент Telegram); идентификаторы и логика - чистый ASCII по регламенту.
"""
from __future__ import annotations

import html
import logging
import re
import time
from datetime import date, timedelta

from .config import Config
from .github_client import GitHubClient
from .storage import Storage

log = logging.getLogger("digest")

DAY_DELTA_DAYS = 1  # сравниваем одинаковые ежедневные срезы за последние 24 часа

PRACTICAL_TOPICS = frozenset({
    "ai", "llm", "llms", "agent", "agents", "automation", "developer-tools",
    "cli", "api", "database", "devops", "security", "productivity", "finance",
    "ecommerce", "no-code", "web", "backend", "frontend", "mcp", "rag",
    "workflow", "framework", "sdk", "self-hosted", "monitoring", "observability",
})
BAD_TOPICS = frozenset({
    "tutorial", "awesome-list", "awesome", "interview-questions", "roadmap",
    "cheatsheet", "portfolio", "resume", "learning", "course", "blog", "list",
})
# Короткие ключи (len <= 2) ищутся по границе слова, остальные - подстрокой.
PRACTICAL_KEYWORDS = (
    "agent", "ai", "llm", "automation", "cli", "api", "database", "devops",
    "security", "dashboard", "bot", "workflow", "sdk", "tool", "scanner",
    "monitor", "gateway", "framework", "library", "server", "proxy",
    "backup", "migration", "testing", "compiler", "runtime",
)


def meta_topics(meta: dict) -> list:
    raw = meta.get("topics") or ""
    return [t for t in raw.split(",") if t]


def _keyword_hit(lower_text: str) -> bool:
    for keyword in PRACTICAL_KEYWORDS:
        if len(keyword) <= 2:
            if re.search(rf"\b{keyword}\b", lower_text):
                return True
        elif keyword in lower_text:
            return True
    return False


def is_practical(meta: dict, require_license: bool = True) -> bool:
    """Практический профиль: описание, не архив и не форк, темы без мусора."""
    if not (meta.get("description") or "").strip():
        return False
    if meta.get("archived") or meta.get("is_fork"):
        return False
    topics = set(meta_topics(meta))
    if topics & BAD_TOPICS:
        return False
    if require_license and not (meta.get("license_spdx") or "").strip():
        return False
    haystack = f"{meta.get('full_name', '')} {meta.get('description', '')}".lower()
    return bool(topics & PRACTICAL_TOPICS) or _keyword_hit(haystack)


def candidate_queries(cfg: Config, today: date) -> list:
    """Поисковые запросы дневного среза: широкая база + быстрые новички + практические темы."""
    d14 = (today - timedelta(days=14)).isoformat()
    d90 = (today - timedelta(days=90)).isoformat()
    suffix = " archived:false fork:false"
    return [
        (f"stars:>={cfg.min_stars_base} pushed:>={d14}{suffix}", 2),
        (f"stars:>={cfg.min_stars_riser} created:>={d90}{suffix}", 2),
        (f"topic:ai stars:>=40 pushed:>={d14}{suffix}", 1),
        (f"topic:llm stars:>=40 pushed:>={d14}{suffix}", 1),
        (f"topic:agent stars:>=40 pushed:>={d14}{suffix}", 1),
        (f"topic:developer-tools stars:>=40 pushed:>={d14}{suffix}", 1),
    ]


def collect_snapshot(gh: GitHubClient, storage: Storage, cfg: Config, today: date) -> int:
    """Один дневной срез: поиск по запросам, сохранение звёзд и метаданных. Возвращает число репо."""
    captured_on = today.isoformat()
    rows: dict = {}
    for query, pages in candidate_queries(cfg, today):
        items = gh.search_repositories(query, pages=pages)
        log.info("Поиск (%s позиций): %s", len(items), query)
        for item in items:
            full_name = item.get("full_name") or ""
            if not full_name or full_name in rows:
                continue
            license_info = item.get("license") or {}
            rows[full_name] = {
                "full_name": full_name,
                "captured_on": captured_on,
                "stars": int(item.get("stargazers_count") or 0),
                "forks": int(item.get("forks_count") or 0),
                "description": (item.get("description") or "")[:500],
                "language": item.get("language") or "",
                "topics": ",".join(item.get("topics") or []),
                "license_spdx": license_info.get("spdx_id") or "",
                "html_url": item.get("html_url") or f"https://github.com/{full_name}",
                "created_at": (item.get("created_at") or "")[:10],
                "pushed_at": (item.get("pushed_at") or "")[:10],
                "archived": 1 if item.get("archived") else 0,
                "is_fork": 1 if item.get("fork") else 0,
            }
    storage.save_snapshot_rows(list(rows.values()))
    log.info("Срез %s сохранён: %s репозиториев", captured_on, len(rows))
    return len(rows)


def compute_popularity_top(storage: Storage, cfg: Config, today: date) -> list:
    """Репозитории с наибольшим суточным ростом: (meta, stars_delta, forks_delta)."""
    baseline_date = (today - timedelta(days=DAY_DELTA_DAYS)).isoformat()
    current_date = today.isoformat()
    candidates: list = []
    for meta in storage.latest_meta():
        full_name = meta["full_name"]
        if (meta["captured_on"] != current_date
                or not is_practical(meta, require_license=False)):
            continue
        base_stars = storage.stars_on(full_name, baseline_date)
        base_forks = storage.forks_on(full_name, baseline_date)
        if base_stars is None or base_forks is None:
            continue
        stars_delta = max(int(meta["stars"]) - base_stars, 0)
        forks_delta = max(int(meta["forks"]) - base_forks, 0)
        if stars_delta == 0 and forks_delta == 0:
            continue
        candidates.append((meta, stars_delta, forks_delta))

    max_stars = max((row[1] for row in candidates), default=0)
    max_forks = max((row[2] for row in candidates), default=0)
    candidates.sort(
        key=lambda row: (
            (row[1] / max_stars if max_stars else 0)
            + (row[2] / max_forks if max_forks else 0),
            row[1],
            row[2],
        ),
        reverse=True,
    )
    return candidates[:12]


def compute_downloads_top(gh: GitHubClient, storage: Storage, cfg: Config,
                          pool_limit: int | None = None) -> list:
    """Топ по скачиваниям релизов (сумма download_count за всё время).

    Пул - самые звёздные проекты из недельного мониторинга. Возвращает [(meta, downloads)].
    """
    limit = pool_limit or cfg.download_pool_size
    pool = storage.latest_meta()[:limit]
    sent = storage.sent_full_names("downloads")
    scored: list = []
    for meta in pool:
        full_name = meta["full_name"]
        if full_name in sent:
            continue
        try:
            downloads = gh.release_downloads(full_name)
        except Exception as exc:  # один сбой не должен рушить весь выпуск
            log.warning("Релизы %s не получены: %s", full_name, exc)
            continue
        time.sleep(0.05)
        if downloads > 0:
            scored.append((meta, downloads))
    scored.sort(key=lambda entry: entry[1], reverse=True)
    return scored[:cfg.top_limit]


def build_prompt(meta: dict, stars_delta: int, forks_delta: int, readme: str) -> str:
    """Промпт для LLM: абзац 4-6 предложений на простом русском."""
    topics = ", ".join(meta_topics(meta)) or "нет"
    created = (meta.get("created_at") or "")[:10]
    license_spdx = (meta.get("license_spdx") or "нет")[:20]
    return (
        "Ты редактор технологического дайджеста для обычных пользователей.\n\n"
        "Данные репозитория GitHub:\n"
        f"Название: {meta['full_name']}\n"
        f"Описание: {meta.get('description') or 'нет'}\n"
        f"Язык: {meta.get('language') or 'не указан'}\n"
        f"Темы: {topics}\n"
        f"Звёзды: {meta.get('stars')} (+{stars_delta} за сутки)  "
        f"Форки: {meta.get('forks')} (+{forks_delta} за сутки)  "
        f"Создан: {created}  Лицензия: {license_spdx}\n"
        "Фрагмент README:\n"
        f"{(readme or 'нет')[:3000]}\n\n"
        "Напиши на простом русском языке 4-6 коротких предложений (до 750 символов): "
        "что это за проект, почему он попал в топ (укажи рост звёзд и/или форков за сутки), "
        "кому он пригодится и конкретный простой способ применить его на практике.\n"
        "Правила: без воды и восторженных оценок; не выдумывай функции, которых нет "
        "в данных; если README не объясняет установку или запуск, не придумывай команды; "
        "не используй markdown-разметку, эмодзи и списки."
    )


def fallback_comment(meta: dict, stars_delta: int, forks_delta: int) -> str:
    """Шаблонный текст, если LLM недоступен (лимит 429, сеть, нет ключа)."""
    parts = []
    desc = (meta.get("description") or "").strip() or "Описание не указано."
    parts.append(desc if desc.endswith((".", "!", "?")) else desc + ".")
    if meta.get("language"):
        parts.append(f"Реализация на {meta['language']}.")
    growth = []
    if stars_delta:
        growth.append(f"+{fmt_int(stars_delta)} звёзд")
    if forks_delta:
        growth.append(f"+{fmt_int(forks_delta)} форков")
    parts.append("За сутки: " + ", ".join(growth) + ".")
    parts.append("На практике: начните с примера из README на тестовой задаче; "
                 "перед внедрением проверьте требования и лицензию.")
    return " ".join(parts)[:800]


def trim_sentences(text: str, limit: int = 850) -> str:
    """Обрезка ответа LLM по последнему полному предложению в пределах лимита."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    dot = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
    if dot > limit * 0.5:
        return cut[:dot + 1]
    return cut.rstrip() + "..."


def fmt_int(value: int) -> str:
    return f"{int(value):,}".replace(",", " ")


def _repo_link(meta: dict) -> str:
    url = html.escape(str(meta.get("html_url") or ""), quote=True)
    name = html.escape(str(meta.get("full_name") or ""))
    return f'<a href="{url}">{name}</a>'


def render_popularity_entry(pos: int, meta: dict, stars_delta: int,
                            forks_delta: int, comment: str) -> str:
    head = f"<b>{pos}. {_repo_link(meta)}</b>"
    growth = []
    if stars_delta:
        growth.append(f"+{fmt_int(stars_delta)} звёзд")
    if forks_delta:
        growth.append(f"+{fmt_int(forks_delta)} форков")
    head += f"  <code>{' · '.join(growth)} за 24 ч</code>"
    tail = []
    if meta.get("language"):
        tail.append(html.escape(str(meta["language"])))
    if meta.get("license_spdx"):
        tail.append(html.escape(str(meta["license_spdx"])))
    tail.append(f"{fmt_int(int(meta['stars']))} звёзд")
    tail.append(f"{fmt_int(int(meta['forks']))} форков")
    body = html.escape(comment, quote=False)
    return f"{head}\n{body}\n<i>{' · '.join(tail)}</i>\n"


def render_downloads_entry(pos: int, meta: dict, downloads: int, comment: str) -> str:
    head = f"<b>{pos}. {_repo_link(meta)}</b>  <code>{fmt_int(downloads)} скачиваний</code>"
    tail = []
    if meta.get("language"):
        tail.append(html.escape(str(meta["language"])))
    tail.append(f"{fmt_int(int(meta['stars']))} звёзд")
    body = html.escape(comment, quote=False)
    return f"{head}\n{body}\n<i>{' · '.join(tail)}</i>\n"


def split_chunks(title: str, entries: list, footer: str, max_len: int = 3900) -> list:
    """Делит пост на части по границам записей с запасом до лимита Telegram 4096."""
    chunks: list = []
    current: list = []
    current_len = len(title)
    for entry in entries:
        if current and current_len + len(entry) > max_len:
            chunks.append(current)
            current, current_len = [], len(title)
        current.append(entry)
        current_len += len(entry)
    if current:
        chunks.append(current)
    total = len(chunks)
    result = []
    for idx, parts in enumerate(chunks, start=1):
        label = f" (часть {idx}/{total})" if total > 1 else ""
        text = title + label + "\n\n" + "\n".join(parts)
        if idx == total and footer:
            text += "\n" + footer
        result.append(text)
    return result


def build_popularity_post(top: list, comments: list) -> list:
    title = (
        "🔥 <b>Топ-12 набирающих популярность репозиториев GitHub за 24 часа</b>\n"
        "Рейтинг учитывает прирост звёзд и форков за сутки. Просмотры и клоны "
        "не участвуют: GitHub открывает эти данные только владельцам/пользователям "
        "с правом записи, а бот не может получить их для произвольных публичных проектов. "
        "В описании — причина попадания в топ и практическая идея использования."
    )
    entries = [
        render_popularity_entry(pos, meta, stars_delta, forks_delta, comment)
        for pos, ((meta, stars_delta, forks_delta), comment)
        in enumerate(zip(top, comments), start=1)
    ]
    return split_chunks(title, entries, "Показатели звёзд и форков сравниваются по ежедневным срезам GitHub.")


def build_downloads_post(top: list, comments: list) -> list:
    title = (
        "⬇️ <b>Топ-10 GitHub по скачиваниям релизов (за всё время)</b>\n"
        "Метрика: сумма загрузок файлов релизов (assets) по данным GitHub API. "
        "Пул: активные проекты из недельного мониторинга. Повторы прошлых выпусков исключены."
    )
    entries = [
        render_downloads_entry(pos, meta, downloads, comment)
        for pos, ((meta, downloads), comment) in enumerate(zip(top, comments), start=1)
    ]
    return split_chunks(title, entries, "Комментарии сгенерированы ИИ и могут требовать проверки.")
