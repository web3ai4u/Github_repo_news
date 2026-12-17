"""Расписание (Europe/Moscow): публикация и срезы ежедневно."""
from __future__ import annotations

from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Moscow")


def now_msk() -> datetime:
    return datetime.now(TZ)


def _anchor(now: datetime, publish_hour: int) -> datetime:
    """Момент, от которого отсчитываем слот: now, если сегодняшний выпуск наступил."""
    slot_today = now.replace(hour=publish_hour, minute=0, second=0, microsecond=0)
    return now if now >= slot_today else now - timedelta(days=1)


def governing_publish_date(publish_hour: int, now: datetime | None = None) -> date:
    """Дата последнего ежедневного слота публикации (включая сегодняшний)."""
    now = now or now_msk()
    return _anchor(now, publish_hour).date()


def next_publish_dt(publish_hour: int, now: datetime | None = None) -> datetime:
    """Следующий слот публикации (сегодняшний, если он ещё впереди)."""
    now = now or now_msk()
    candidate_date = now.replace(hour=publish_hour, minute=0, second=0, microsecond=0)
    candidate = candidate_date
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def next_snapshot_dt(snapshot_hour: int, now: datetime | None = None) -> datetime:
    """Следующий ежедневный срез звёзд."""
    now = now or now_msk()
    candidate = now.replace(hour=snapshot_hour, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate
