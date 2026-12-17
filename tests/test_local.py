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
from src.digest import (build_popularity_post, compute_popularity_top, fmt_int,
                        is_practical, split_chunks, trim_sentences)
from src.main import Daemon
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
    check("cooldown: первый запрос разрешён",
          storage.claim_cooldown("top_request_last_at", 3600, now=1000) == 0)
    check("cooldown: повтор до часа отклонён",
          storage.claim_cooldown("top_request_last_at", 3600, now=4599) == 1)
    check("cooldown: запрос через час разрешён",
          storage.claim_cooldown("top_request_last_at", 3600, now=4600) == 0)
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
    base_day = date(2026, 11, 7).isoformat()
    today = date(2026, 11, 8)
    # Суточная динамика: alpha +500/+10, beta +1000/+90, gamma +10/+20.
    storage.save_snapshot_rows([
        make_row("owner/alpha", base_day, 1000, forks=10),
        make_row("owner/beta", base_day, 200, forks=10),
        make_row("owner/gamma", base_day, 900, forks=10),
        make_row("owner/stale", "2026-11-06", 100, forks=1),
        make_row("owner/stale", base_day, 1000, forks=100),
        make_row("owner/alpha", today.isoformat(), 1500, forks=20),
        make_row("owner/beta", today.isoformat(), 1200, forks=100),
        make_row("owner/gamma", today.isoformat(), 910, forks=30),
    ])
    storage.mark_sent("practical", "owner/gamma", base_day)
    top = compute_popularity_top(storage, cfg, today)
    check("ранжирование: повторно популярный репозиторий не исключается",
          any(m["full_name"] == "owner/gamma" for m, _s, _f in top))
    check("ранжирование: устаревшие срезы не выдаются за прирост за сутки",
          all(m["full_name"] != "owner/stale" for m, _s, _f in top))
    check("ранжирование: учитываются обе метрики",
          [m["full_name"] for m, _s, _f in top][:2] == ["owner/beta", "owner/alpha"])
    beta_deltas = next((s, f) for m, s, f in top if m["full_name"] == "owner/beta")
    check("ранжирование: суточный прирост beta по звёздам и форкам",
          beta_deltas == (1000, 90))
    storage.close()

    # Без предыдущего суточного среза нельзя утверждать, что репозиторий набрал популярность.
    storage2 = Storage(tmp / "rank2.db")
    storage2.save_snapshot_rows([
        make_row("owner/one", today.isoformat(), 3000),
        make_row("owner/two", today.isoformat(), 2000),
    ])
    top2 = compute_popularity_top(storage2, cfg, today)
    check("нет суточной истории: неподтверждённые кандидаты не попадают в топ", not top2)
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
    post = build_popularity_post([(meta, 320, 12)], ["Текст анализа."])
    check("пост: собирается из одной записи", len(post) == 1 and "owner/demo" in post[0])
    check("пост: ссылка и суточный рост метрик",
          'href="https://github.com/owner/demo"' in post[0]
          and "5 000 звёзд" in post[0] and "+320 звёзд" in post[0]
          and "+12 форков" in post[0])


def test_scheduler() -> None:
    morning = datetime(2026, 11, 8, 8, 0, tzinfo=TZ)
    after = datetime(2026, 11, 8, 10, 0, tzinfo=TZ)
    next_day = datetime(2026, 11, 9, 0, 30, tzinfo=TZ)

    check("планировщик: выпуск каждый день в 09:00",
          next_publish_dt(9, now=morning).date() == date(2026, 11, 8))
    check("планировщик: после выпуска следующий слот завтра",
          next_publish_dt(9, now=after).date() == date(2026, 11, 9))
    check("планировщик: до слота дата последнего выпуска вчера",
          governing_publish_date(9, now=morning) == date(2026, 11, 7))
    check("планировщик: после слота дата последнего выпуска сегодня",
          governing_publish_date(9, now=after) == date(2026, 11, 8))
    check("планировщик: слот прошлого дня сохраняется после полуночи",
          governing_publish_date(9, now=next_day) == date(2026, 11, 8))


def test_top_command_route() -> None:
    daemon = Daemon.__new__(Daemon)
    daemon.offset = 0
    requested_chats = []
    daemon.handle_top_request = lambda chat_id: requested_chats.append(chat_id)
    daemon.handle_update({
        "update_id": 1,
        "message": {
            "text": "/top@sample_bot",
            "from": {"id": 999},
            "chat": {"id": -100123},
        },
    })
    check("команда /top доступна пользователю в групповом чате",
          requested_chats == [-100123])


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        test_storage(tmp)
        test_is_practical()
        test_ranking(tmp)
        test_chunks_and_format()
        test_scheduler()
        test_top_command_route()
    print(f"\nВсе проверки пройдены: {PASSED}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
