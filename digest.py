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

WEEK_DELTA_DAYS = 7          # целевой период прироста звёзд
BASELINE_TOLERANCE_DAYS = 2  # допустимое отклонение базовой даты от целевой
BASELINE_MAX_AGE_DAYS = 10   # максимальный возраст запасной базовой точки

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


def _baseline(storage: Storage, full_name: str, today: date):
    """Базовая точка для дельты: (дата, звёзды) или None."""
    base_dates = []
    for raw in storage.snapshot_dates(full_name):
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            continue
        base_dates.append(parsed)
    if not base_dates:
        return None
    target = today - timedelta(days=WEEK_DELTA_DAYS)
    near = [(abs((d - target).days), d) for d in base_dates
            if abs((d - target).days) <= BASELINE_TOLERANCE_DAYS]
    if near:
        near.sort()
        base = near[0][1]
    else:
        older = [d for d in base_dates
                 if 1 <= (today - d).days <= BASELINE_MAX_AGE_DAYS]
        if not older:
            return None
        base = min(older)
    stars = storage.stars_on(full_name, base.isoformat())
    if stars is None:
        return None
    return base, stars


def compute_practical_top(storage: Storage, cfg: Config, today: date) -> list:
    """Практический топ: [(meta, delta, period_days)] по убыванию прироста звёзд.

    Уже отправленные репозитории исключаются. Если дельту посчитать не по чему
    (первая неделя), добираем позициями с максимальным числом звёзд.
    """
    sent = storage.sent_full_names("practical")
    ranked: list = []
    no_delta: list = []
    for meta in storage.latest_meta():
        full_name = meta["full_name"]
        if full_name in sent or not is_practical(meta, cfg.require_license):
            continue
        base = _baseline(storage, full_name, today)
        if base is None:
            no_delta.append(meta)
            continue
        base_date, base_stars = base
        delta = int(meta["stars"]) - int(base_stars)
        if delta <= 0:
            continue
        period = max((today - base_date).days, 1)
        ranked.append((meta, delta, period))
    ranked.sort(key=lambda entry: entry[1], reverse=True)
    top = ranked[:cfg.top_limit]
    if len(top) < cfg.top_limit:
        no_delta.sort(key=lambda m: int(m["stars"]), reverse=True)
        for meta in no_delta:
            if len(top) >= cfg.top_limit:
                break
            top.append((meta, 0, 0))
    return top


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


def build_prompt(meta: dict, delta: int, readme: str) -> str:
    """Промпт для LLM: абзац 4-6 предложений на простом русском."""
    topics = ", ".join(meta_topics(meta)) or "нет"
    created = (meta.get("created_at") or "")[:10]
    license_spdx = (meta.get("license_spdx") or "нет")[:20]
    delta_line = f"Прирост звёзд за последние 7 дней: +{delta}." if delta > 0 else ""
    return (
        "Ты редактор технологического дайджеста для предпринимателей и разработчиков.\n\n"
        "Данные репозитория GitHub:\n"
        f"Название: {meta['full_name']}\n"
        f"Описание: {meta.get('description') or 'нет'}\n"
        f"Язык: {meta.get('language') or 'не указан'}\n"
        f"Темы: {topics}\n"
        f"Звёзды: {meta.get('stars')}  Форки: {meta.get('forks')}  "
        f"Создан: {created}  Лицензия: {license_spdx}\n"
        f"{delta_line}\n"
        "Фрагмент README:\n"
        f"{(readme or 'нет')[:3000]}\n\n"
        "Напиши один абзац на простом русском языке: 4-6 предложений, суммарно до 750 символов.\n"
        "Структура: 1) что это и какую практическую задачу решает; "
        "2) чем выделяется и насколько зрелый проект; 3) кому полезно и с чего начать.\n"
        "Правила: без воды и восторженных оценок; не выдумывай функции, которых нет "
        "в данных; не используй markdown-разметку, эмодзи и списки; "
        "пиши как человек, а не как реклама."
    )


def fallback_comment(meta: dict, delta: int) -> str:
    """Шаблонный текст, если LLM недоступен (лимит 429, сеть, нет ключа)."""
    parts = []
    desc = (meta.get("description") or "").strip() or "Описание не указано."
    parts.append(desc if desc.endswith((".", "!", "?")) else desc + ".")
    if meta.get("language"):
        parts.append(f"Реализация на {meta['language']}.")
    if delta > 0:
        parts.append(f"За последние 7 дней проект набрал +{delta} звёзд.")
    parts.append("Подробности и документация - по ссылке на репозиторий.")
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


def _plural_days(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} день"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} дня"
    return f"{n} дней"


def period_note_for(top: list) -> str:
    """Формулировка периода для шапки по фактическим базовым точкам."""
    periods = [p for _meta, _delta, p in top if p > 0]
    if not periods:
        return f"{WEEK_DELTA_DAYS} дней"
    most_common = max(set(periods), key=periods.count)
    return _plural_days(most_common)


def _repo_link(meta: dict) -> str:
    url = html.escape(str(meta.get("html_url") or ""), quote=True)
    name = html.escape(str(meta.get("full_name") or ""))
    return f'<a href="{url}">{name}</a>'


def render_practical_entry(pos: int, meta: dict, delta: int, comment: str) -> str:
    head = f"<b>{pos}. {_repo_link(meta)}</b>"
    if delta > 0:
        head += f"  <code>+{fmt_int(delta)} звёзд за неделю</code>"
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


def build_practical_post(top: list, comments: list, note: str) -> list:
    title = (
        "🛠 <b>Практический топ-10 GitHub - итоги недели</b>\n"
        f"Отбор: прирост звёзд за последние {note}. Пул: активные проекты с практическим "
        "профилем - есть описание, лицензия и рабочие темы. Повторы прошлых выпусков исключены."
    )
    entries = [
        render_practical_entry(pos, meta, delta, comment)
        for pos, ((meta, delta, _period), comment) in enumerate(zip(top, comments), start=1)
    ]
    return split_chunks(title, entries, "Комментарии сгенерированы ИИ и могут требовать проверки.")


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
