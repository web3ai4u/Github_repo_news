"""Локальные проверки без сети: хранилище, фильтры, ранжирование, разметка, планировщик.

Запуск: venv/bin/python tests/test_local.py
"""
from __future__ import annotations

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import Config
from src.digest import (build_practical_post, compute_practical_top, fmt_int,
                        is_practical, period_note_for, split_chunks, trim_sentences)
from src.scheduler import governing_publish_date, next_publish_dt
from src.storage import Storage

TZ = ZoneInfo("Europe/Moscow")
PASSED = 0


def check(name: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"ПРОВАЛ: {name}")
    PASSED += 1
    print(f"OK: {name}")


def make_row(full_name: str, captured_on: str, stars: int, **overrides) -> dict:
    row = {
        "full_name": full_name,
        "captured_on": captured_on,
        "stars": stars,
        "forks": 12,
        "description": "CLI tool for practical work",
        "language": "Python",
        "topics": "ai,cli",
        "license_spdx": "MIT",
        "html_url": f"https://github.com/{full_name}",
        "created_at": "2026-09-01",
        "pushed_at": captured_on,
        "archived": 0,
        "is_fork": 0,
    }
    row.update(overrides)
    return row


def make_cfg(db_path: Path) -> Config:
    return Config(
        telegram_token="test-token",
        admin_chat_id=1,
        group_chat_ids=(2, 3),
        github_token="",
        openrouter_api_key="",
        openrouter_models=("openrouter/free",),
        db_path=db_path,
        publish_on_start=False,
        snapshot_hour=4,
        publish_hour=9,
        top_limit=10,
        min_stars_base=100,
        min_stars_riser=30,
        require_license=True,
        download_pool_size=300,
        llm_max_tokens=500,
        request_timeout=40,
        log_level="INFO",
    )


def test_storage(tmp: Path) -> None:
    storage = Storage(tmp / "bot.db")
    day1 = (date(2026, 11, 1)).isoformat()
    day8 = (date(2026, 11, 8)).isoformat()
    storage.save_snapshot_rows([
        make_row("owner/alpha", day1, 1000),
        make_row("owner/alpha", day8, 1500),
        make_row("owner/beta", day8, 200),
    ])
    check("storage: latest_meta возвращает по 1 записи на репо",
          {m["full_name"] for m in storage.latest_meta()} == {"owner/alpha", "owner/beta"})
    alpha = next(m for m in storage.latest_meta() if m["full_name"] == "owner/alpha")
    check("storage: latest_meta берёт самую свежую дату", alpha["stars"] == 1500)
    check("storage: stars_on за прошлое число", storage.stars_on("owner/alpha", day1) == 1000)
    check("storage: snapshot_dates", storage.snapshot_dates("owner/alpha") == [day1, day8])

    storage.mark_sent("practical", "owner/alpha", day8, stars=1500)
    check("storage: mark_sent/sent_full_names",
          storage.sent_full_names("practical") == {"owner/alpha"})
    storage.state_set("last_publish_date", day8)
    check("storage: state roundtrip", storage.state_get("last_publish_date") == day8)
    stats = storage.stats()
    check("storage: stats", stats["pool"] == 2 and stats["sent_practical"] == 1)
    storage.close()


def test_is_practical() -> None:
    good = make_row("owner/tool", "2026-11-01", 500)
    check("фильтр: практичный проект проходит", is_practical(good))
    check("фильтр: без описания отсекается",
          not is_practical(make_row("owner/x", "2026-11-01", 500, description="")))
    check("фильтр: мусорная тема отсекается",
          not is_practical(make_row("owner/x", "2026-11-01", 500, topics="awesome")))
    check("фильтр: без лицензии отсекается (require_license=True)",
          not is_practical(make_row("owner/x", "2026-11-01", 500, license_spdx="")))
    check("фильтр: лицензия необязательна при require_license=False",
          is_practical(make_row("owner/x", "2026-11-01", 500, license_spdx=""),
                       require_license=False))
    check("фильтр: форк отсекается",
          not is_practical(make_row("owner/x", "2026-11-01", 500, is_fork=1)))
    check("фильтр: 'ai' внутри 'chai' не срабатывает (граница слова)",
          not is_practical(make_row("owner/chai-recipes", "2026-11-01", 500,
                                    description="Рецепты чая и сервис доставки", topics="")))
    check("фильтр: standalone 'ai' работает",
          is_practical(make_row("owner/tea", "2026-11-01", 500,
                                description="AI assistant for tea brewing", topics="")))


def test_ranking(tmp: Path) -> None:
    cfg = make_cfg(tmp / "rank.db")
    storage = Storage(cfg.db_path)
    base_day = date(2026, 11, 1).isoformat()
    today = date(2026, 11, 8)
    # дельта: alpha +500, beta +1000, gamma +10 (дельта меньше порога не срезается - ранжируем)
    storage.save_snapshot_rows([
        make_row("owner/alpha", base_day, 1000),
        make_row("owner/beta", base_day, 200),
        make_row("owner/gamma", base_day, 900),
        make_row("owner/alpha", today.isoformat(), 1500),
        make_row("owner/beta", today.isoformat(), 1200),
        make_row("owner/gamma", today.isoformat(), 910),
    ])
    storage.mark_sent("practical", "owner/gamma", base_day)
    top = compute_practical_top(storage, cfg, today)
    check("ранжирование: отправленное исключено",
          all(m["full_name"] != "owner/gamma" for m, _d, _p in top))
    check("ранжирование: сортировка по дельте",
          [m["full_name"] for m, _d, _p in top][:2] == ["owner/beta", "owner/alpha"])
    beta_delta = next(d for m, d, _p in top if m["full_name"] == "owner/beta")
    check("ранжирование: дельта beta = 1000", beta_delta == 1000)
    period = next(p for m, _d, p in top if m["full_name"] == "owner/beta")
    check("ранжирование: период = 7 дней", period == 7)
    check("шапка: период формулируется", period_note_for(top) == "7 дней")
    storage.close()

    # добор без дельты (первая неделя): только сегодняшний срез
    storage2 = Storage(tmp / "rank2.db")
    storage2.save_snapshot_rows([
        make_row("owner/one", today.isoformat(), 3000),
        make_row("owner/two", today.isoformat(), 2000),
    ])
    top2 = compute_practical_top(storage2, cfg, today)
    check("первая неделя: добор по звёздам",
          [m["full_name"] for m, d, _p in top2] == ["owner/one", "owner/two"]
          and all(d == 0 for _m, d, _p in top2))
    storage2.close()


def test_chunks_and_format() -> None:
    check("формат чисел: 1234567", fmt_int(1234567) == "1 234 567")
    check("обрезка предложений: короткий текст не трогается",
          trim_sentences("Короткий текст.", 850) == "Короткий текст.")
    long_text = "Предложение первое. " * 60
    trimmed = trim_sentences(long_text, 200)
    check("обрезка предложений: лимит и точка", len(trimmed) <= 201 and trimmed.endswith("."))

    title = "Т" * 100
    entries = [f"запись {i} " + "x" * 800 for i in range(1, 12)]
    chunks = split_chunks(title, entries, "футер")
    check("разбивка: ни одно сообщение не превышает 4096",
          all(len(c) <= 4096 for c in chunks))
    check("разбивка: несколько частей", len(chunks) >= 3)
    check("разбивка: метки частей проставлены",
          "(часть 1/" in chunks[0] and f"(часть {len(chunks)}/{len(chunks)})" in chunks[-1])
    check("разбивка: футер только в последней части",
          "футер" in chunks[-1] and "футер" not in chunks[0])
    joined = "\n".join(chunks)
    check("разбивка: все записи на месте", all(f"запись {i} " in joined for i in range(1, 12)))

    meta = make_row("owner/demo", "2026-11-08", 5000)
    post = build_practical_post([(meta, 320, 7)], ["Текст анализа."], "7 дней")
    check("пост: собирается из одной записи", len(post) == 1 and "owner/demo" in post[0])
    check("пост: ссылка и звёзды в записи",
          'href="https://github.com/owner/demo"' in post[0] and "5 000 звёзд" in post[0])


def test_scheduler() -> None:
    tue = datetime(2026, 11, 3, 15, 0, tzinfo=TZ)      # вторник
    sun_morning = datetime(2026, 11, 8, 8, 0, tzinfo=TZ)   # вс до 09:00
    sun_after = datetime(2026, 11, 8, 10, 0, tzinfo=TZ)    # вс после 09:00
    mon_early = datetime(2026, 11, 9, 0, 30, tzinfo=TZ)    # пн после полуночи

    nxt = next_publish_dt(9, now=tue)
    check("планировщик: со вторника -> вс 09:00",
          nxt.date() == date(2026, 11, 8) and nxt.hour == 9)
    check("планировщик: вс 08:00 -> сегодня 09:00",
          next_publish_dt(9, now=sun_morning).date() == date(2026, 11, 8))
    check("планировщик: вс 10:00 -> следующее вс",
          next_publish_dt(9, now=sun_after).date() == date(2026, 11, 15))
    check("планировщик: слот вс 08:00 = прошлый вс",
          governing_publish_date(9, now=sun_morning) == date(2026, 11, 1))
    check("планировщик: слот вс 10:00 = сегодня",
          governing_publish_date(9, now=sun_after) == date(2026, 11, 8))
    check("планировщик: пн 00:30 -> слот вчера (вс)",
          governing_publish_date(9, now=mon_early) == date(2026, 11, 8))
    check("планировщик: пн 00:30 -> следующий вс 15 числа",
          next_publish_dt(9, now=mon_early).date() == date(2026, 11, 15))


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        test_storage(tmp)
        test_is_practical()
        test_ranking(tmp)
        test_chunks_and_format()
        test_scheduler()
    print(f"\nВсе проверки пройдены: {PASSED}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
