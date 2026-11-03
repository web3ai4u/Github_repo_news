"""Расписание (Europe/Moscow): публикация по воскресеньям в publish_hour, срезы ежедневно в snapshot_hour."""
from __future__ import annotations

from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Moscow")
PUBLISH_WEEKDAY = 6  # понедельник = 0 ... воскресенье = 6


def now_msk() -> datetime:
    return datetime.now(TZ)


def _anchor(now: datetime, publish_hour: int) -> datetime:
    """Момент, от которого отсчитываем слот недели: now, если слот сегодня уже наступил."""
    slot_today = now.replace(hour=publish_hour, minute=0, second=0, microsecond=0)
    return now if now >= slot_today else now - timedelta(days=1)


def governing_publish_date(publish_hour: int, now: datetime | None = None) -> date:
    """Дата слота недели: ближайшее прошедшее воскресенье 09:00 МСК (включая сегодня)."""
    now = now or now_msk()
    anchor = _anchor(now, publish_hour)
    offset = (anchor.weekday() - PUBLISH_WEEKDAY) % 7
    return (anchor - timedelta(days=offset)).date()


def next_publish_dt(publish_hour: int, now: datetime | None = None) -> datetime:
    """Следующий слот публикации (сегодняшний, если он ещё впереди)."""
    now = now or now_msk()
    candidate_date = now.replace(hour=publish_hour, minute=0, second=0, microsecond=0)
    offset = (now.weekday() - PUBLISH_WEEKDAY) % 7
    candidate = candidate_date - timedelta(days=offset)
    if candidate <= now:
        candidate += timedelta(days=7)
    return candidate


def next_snapshot_dt(snapshot_hour: int, now: datetime | None = None) -> datetime:
    """Следующий ежедневный срез звёзд."""
    now = now or now_msk()
    candidate = now.replace(hour=snapshot_hour, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate
