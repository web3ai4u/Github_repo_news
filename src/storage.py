"""SQLite-хранилище: срезы звёзд, метаданные репозиториев, история отправок, состояние.

Файл базы данных (bot.db) живёт на VPS в каталоге data/ и не попадает в Git.
"""
from __future__ import annotations

import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    full_name     TEXT    NOT NULL,
    captured_on   TEXT    NOT NULL,
    stars         INTEGER NOT NULL,
    forks         INTEGER NOT NULL DEFAULT 0,
    description   TEXT    NOT NULL DEFAULT '',
    language      TEXT    NOT NULL DEFAULT '',
    topics        TEXT    NOT NULL DEFAULT '',
    license_spdx  TEXT    NOT NULL DEFAULT '',
    html_url      TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL DEFAULT '',
    pushed_at     TEXT    NOT NULL DEFAULT '',
    archived      INTEGER NOT NULL DEFAULT 0,
    is_fork       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (full_name, captured_on)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_date ON snapshots(captured_on);

CREATE TABLE IF NOT EXISTS sent_repos (
    full_name     TEXT    NOT NULL,
    category      TEXT    NOT NULL,
    published_on  TEXT    NOT NULL,
    stars         INTEGER NOT NULL DEFAULT 0,
    downloads     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (full_name, category)
);

CREATE TABLE IF NOT EXISTS run_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at  TEXT NOT NULL,
    kind    TEXT NOT NULL,
    status  TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Storage:
    """Обёртка над sqlite3. Все методы коммитят сами, потокобезопасность не требуется."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.execute("PRAGMA journal_mode=WAL")

    def close(self) -> None:
        self.conn.close()

    # --- срезы звёзд и метаданные ---

    def save_snapshot_rows(self, rows: list[dict]) -> None:
        self.conn.executemany(
            "INSERT OR REPLACE INTO snapshots "
            "(full_name, captured_on, stars, forks, description, language, topics, "
            " license_spdx, html_url, created_at, pushed_at, archived, is_fork) "
            "VALUES (:full_name, :captured_on, :stars, :forks, :description, :language, "
            "        :topics, :license_spdx, :html_url, :created_at, :pushed_at, :archived, :is_fork)",
            rows,
        )
        self.conn.commit()

    def snapshot_dates(self, full_name: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT captured_on FROM snapshots WHERE full_name = ? ORDER BY captured_on",
            (full_name,),
        ).fetchall()
        return [r["captured_on"] for r in rows]

    def stars_on(self, full_name: str, captured_on: str) -> int | None:
        row = self.conn.execute(
            "SELECT stars FROM snapshots WHERE full_name = ? AND captured_on = ?",
            (full_name, captured_on),
        ).fetchone()
        return int(row["stars"]) if row else None

    def forks_on(self, full_name: str, captured_on: str) -> int | None:
        row = self.conn.execute(
            "SELECT forks FROM snapshots WHERE full_name = ? AND captured_on = ?",
            (full_name, captured_on),
        ).fetchone()
        return int(row["forks"]) if row else None

    def latest_meta(self) -> list[dict]:
        """Последние по дате записи по каждому репозиторию, отсортированы по звёздам."""
        rows = self.conn.execute(
            "SELECT s.* FROM snapshots s "
            "JOIN (SELECT full_name, MAX(captured_on) AS d FROM snapshots GROUP BY full_name) t "
            "  ON s.full_name = t.full_name AND s.captured_on = t.d "
            "ORDER BY s.stars DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    # --- отправленное (антиповторы) ---

    def sent_full_names(self, category: str) -> set:
        rows = self.conn.execute(
            "SELECT full_name FROM sent_repos WHERE category = ?",
            (category,),
        ).fetchall()
        return {r["full_name"] for r in rows}

    def mark_sent(self, category: str, full_name: str, published_on: str,
                  stars: int = 0, downloads: int = 0) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO sent_repos (full_name, category, published_on, stars, downloads) "
            "VALUES (?, ?, ?, ?, ?)",
            (full_name, category, published_on, stars, downloads),
        )
        self.conn.commit()

    # --- состояние и журнал запусков ---

    def state_get(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def state_set(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
        self.conn.commit()

    def claim_cooldown(self, key: str, interval_seconds: int,
                       now: float | None = None) -> int:
        """Атомарно резервирует cooldown; возвращает оставшиеся секунды, либо 0."""
        now = time.time() if now is None else now
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT value FROM state WHERE key = ?", (key,)
            ).fetchone()
            if row:
                try:
                    last = float(row["value"])
                except ValueError as exc:
                    raise ValueError(f"Некорректное значение cooldown для {key}") from exc
                remaining = interval_seconds - (now - last)
                if remaining > 0:
                    self.conn.rollback()
                    return math.ceil(remaining)
            self.conn.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                (key, str(now)),
            )
            self.conn.commit()
            return 0
        except Exception:
            self.conn.rollback()
            raise

    def log_run(self, kind: str, status: str, detail: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.conn.execute(
            "INSERT INTO run_log (run_at, kind, status, detail) VALUES (?, ?, ?, ?)",
            (now, kind, status, detail[:500]),
        )
        self.conn.commit()

    def stats(self) -> dict:
        pool = self.conn.execute(
            "SELECT COUNT(DISTINCT full_name) AS n FROM snapshots"
        ).fetchone()["n"]
        sent_practical = self.conn.execute(
            "SELECT COUNT(*) AS n FROM sent_repos WHERE category = 'practical'"
        ).fetchone()["n"]
        sent_downloads = self.conn.execute(
            "SELECT COUNT(*) AS n FROM sent_repos WHERE category = 'downloads'"
        ).fetchone()["n"]
        sent_popularity = self.conn.execute(
            "SELECT COUNT(*) AS n FROM sent_repos WHERE category = 'popularity'"
        ).fetchone()["n"]
        return {"pool": int(pool), "sent_practical": int(sent_practical),
                "sent_downloads": int(sent_downloads),
                "sent_popularity": int(sent_popularity)}
