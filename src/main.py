"""Точка входа.

Режимы:
  listen   - демон: long polling команд + ежедневный сбор и публикация
  snapshot - один срез звёзд и выход
  test     - тестовый дайджест только администратору (не помечается как отправленный)
  publish  - полный выпуск в группы немедленно
  dryrun   - сборка постов без отправки и без LLM (шаблонные тексты), вывод в консоль
  status   - состояние бота без сетевых вызовов
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from .config import Config, ConfigError, load_config
from .digest import (build_popularity_post, build_prompt, collect_snapshot,
                     compute_popularity_top, fallback_comment, trim_sentences)
from .github_client import GitHubClient
from .llm_client import LLMClient
from .scheduler import governing_publish_date, next_publish_dt, next_snapshot_dt, now_msk
from .storage import Storage
from .telegram_client import TelegramClient, TelegramError

log = logging.getLogger("main")

HELP_TEXT = (
    "Команды бота:\n"
    "/top - получить топ-12 за сутки (не чаще раза в час для всего бота)\n"
    "/test - тестовый дайджест только вам в личку\n"
    "/run - опубликовать дайджест в группы немедленно\n"
    "/snapshot - обновить срез звёзд сейчас\n"
    "/status - расписание, пул, история\n"
    "/help - этот текст"
)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )


def run_pipeline(cfg: Config, storage: Storage, gh: GitHubClient, llm: LLMClient | None,
                 tg: TelegramClient | None, chat_ids: list, record: bool,
                 prefix: str, pool_limit: int | None) -> str:
    """Полный цикл выпуска: срез -> трендовый топ -> комментарии -> отправка."""
    today = now_msk().date()
    today_iso = today.isoformat()
    if storage.state_get("last_snapshot_date") != today_iso:
        count = collect_snapshot(gh, storage, cfg, today)
        storage.state_set("last_snapshot_date", today_iso)
        log.info("Срез перед выпуском: %s репозиториев", count)

    top = compute_popularity_top(storage, cfg, today)

    comments: dict = {}
    readme_cache: dict = {}

    def comment_for(meta: dict, stars_delta: int, forks_delta: int) -> str:
        full_name = meta["full_name"]
        if full_name in comments:
            return comments[full_name]
        if full_name not in readme_cache:
            readme_cache[full_name] = gh.readme_text(full_name) if gh else ""
        text = None
        if llm is not None and llm.available:
            raw = llm.complete(
                build_prompt(meta, stars_delta, forks_delta, readme_cache[full_name]),
                max_tokens=cfg.llm_max_tokens,
            )
            if raw:
                text = trim_sentences(raw, 850)
        if not text:
            text = fallback_comment(meta, stars_delta, forks_delta)
        comments[full_name] = text
        return text

    if not top:
        text = (prefix + "Топ за последние 24 часа пока не собран: нет репозиториев "
                "с двумя ежедневными срезами и приростом звёзд или форков.\n"
                "Проверьте, что ежедневные срезы собираются; для нового запуска бота "
                "понадобится накопить данные за сутки.")
        if tg:
            for chat_id in chat_ids:
                tg.send_message(chat_id, text)
        if record:
            storage.state_set("last_publish_date",
                              governing_publish_date(cfg.publish_hour).isoformat())
        storage.log_run("publish" if record else "test", "ok", "пусто")
        return text

    texts = [
        comment_for(meta, stars_delta, forks_delta)
        for meta, stars_delta, forks_delta in top
    ]
    post_lists = [build_popularity_post(top, texts)]

    if tg:
        first = True
        for chunks in post_lists:
            for chunk in chunks:
                text = (prefix + chunk) if first else chunk
                first = False
                for chat_id in chat_ids:
                    tg.send_message(chat_id, text)
                    time.sleep(0.8)

    if record:
        for meta, _stars_delta, _forks_delta in top:
            storage.mark_sent("popularity", meta["full_name"], today_iso,
                              stars=int(meta["stars"]))
        storage.state_set("last_publish_date",
                          governing_publish_date(cfg.publish_hour).isoformat())

    storage.log_run("publish" if record else "test", "ok",
                    f"popularity={len(top)} "
                    f"chats={len(chat_ids)}")
    return (f"Готово.\nТоп популярных за сутки: {len(top)} репозиториев.\n"
            f"Получателей: {len(chat_ids)}.")


def run_publish(cfg: Config, storage: Storage, gh: GitHubClient,
                llm: LLMClient, tg: TelegramClient) -> str:
    return run_pipeline(cfg, storage, gh, llm, tg, list(cfg.group_chat_ids),
                        record=True, prefix="", pool_limit=cfg.download_pool_size)


def run_test(cfg: Config, storage: Storage, gh: GitHubClient,
             llm: LLMClient, tg: TelegramClient) -> str:
    return run_pipeline(cfg, storage, gh, llm, tg, [cfg.admin_chat_id],
                        record=False, prefix="[ТЕСТ]\n",
                        pool_limit=min(cfg.download_pool_size, 40))


def status_text(cfg: Config, storage: Storage) -> str:
    stats = storage.stats()
    last_publish = storage.state_get("last_publish_date") or "ещё не публиковался"
    last_snapshot = storage.state_get("last_snapshot_date") or "ещё не было"
    llm_note = (f"настроен ({', '.join(cfg.openrouter_models)})"
                if cfg.openrouter_api_key else "ключ не задан, тексты по шаблону")
    gh_note = "есть" if cfg.github_token else "нет (лимит 60 запросов/час)"
    return "\n".join([
        "Состояние бота:",
        f"Следующая публикация: {next_publish_dt(cfg.publish_hour).strftime('%d.%m.%Y %H:%M МСК')}",
        f"Следующий срез звёзд: {next_snapshot_dt(cfg.snapshot_hour).strftime('%d.%m.%Y %H:%M МСК')}",
        f"Последний слот публикации: {governing_publish_date(cfg.publish_hour).isoformat()}",
        f"Последняя публикация: {last_publish}",
        f"Последний срез: {last_snapshot}",
        f"Репозиториев в пуле: {stats['pool']}",
        f"Отправлено в топ популярности: {stats['sent_popularity']}",
        f"LLM: {llm_note}",
        f"GitHub token: {gh_note}",
        f"Групп в списке: {len(cfg.group_chat_ids)}",
    ])


class Daemon:
    """Демон: long polling команд администратора + планировщик срезов и выпуска."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.storage = Storage(cfg.db_path)
        self.gh = GitHubClient(cfg.github_token, cfg.request_timeout)
        self.llm = LLMClient(cfg.openrouter_api_key, cfg.openrouter_models,
                             timeout=max(cfg.request_timeout, 60))
        self.tg = TelegramClient(cfg.telegram_token, timeout=cfg.request_timeout + 30)
        self.offset = 0

    # --- планировщик ---

    def run_snapshot(self, reason: str) -> int:
        today = now_msk().date()
        try:
            count = collect_snapshot(self.gh, self.storage, self.cfg, today)
            self.storage.state_set("last_snapshot_date", today.isoformat())
            self.storage.log_run("snapshot", "ok", f"repos={count} ({reason})")
            return count
        except Exception as exc:
            log.exception("Срез звёзд не удался: %s", exc)
            self.storage.log_run("snapshot", "error", str(exc)[:300])
            return 0

    def run_daily(self) -> None:
        try:
            run_publish(self.cfg, self.storage, self.gh, self.llm, self.tg)
        except Exception as exc:
            log.exception("Ежедневная публикация не удалась: %s", exc)
            self.storage.log_run("publish", "error", str(exc)[:300])
            try:
                self.tg.send_message(self.cfg.admin_chat_id,
                                     f"Ошибка ежедневной публикации: {exc}")
            except TelegramError:
                log.exception("Не удалось сообщить администратору об ошибке")

    def tick(self) -> None:
        now = now_msk()
        today_iso = now.date().isoformat()
        if (self.storage.state_get("last_snapshot_date") != today_iso
                and now.hour >= self.cfg.snapshot_hour):
            log.info("Плановый срез звёзд")
            self.run_snapshot("scheduled")
        governing = governing_publish_date(self.cfg.publish_hour)
        last = self.storage.state_get("last_publish_date")
        if last and governing.isoformat() > last:
            log.info("Плановая ежедневная публикация (слот %s)", governing)
            self.run_daily()

    # --- команды ---

    def dispatch(self, text: str) -> str:
        command = text.split()[0].split("@")[0].lower() if text else ""
        if command in ("/start", "/help"):
            return HELP_TEXT
        if command == "/status":
            return status_text(self.cfg, self.storage)
        if command == "/snapshot":
            count = self.run_snapshot("manual")
            return f"Срез звёзд обновлён: {count} репозиториев."
        if command == "/test":
            self.tg.send_message(self.cfg.admin_chat_id,
                                 "Готовлю тестовый дайджест, это займёт пару минут.")
            return run_test(self.cfg, self.storage, self.gh, self.llm, self.tg)
        if command == "/run":
            return run_publish(self.cfg, self.storage, self.gh, self.llm, self.tg)
        if command.startswith("/"):
            return "Неизвестная команда.\n" + HELP_TEXT
        return ""

    def handle_top_request(self, chat_id: int) -> None:
        retry_after = self.storage.claim_cooldown("top_request_last_at", 3600)
        if retry_after:
            minutes = (retry_after + 59) // 60
            self.tg.send_message(
                chat_id,
                f"Топ уже запрашивали недавно. Попробуйте снова примерно через {minutes} мин.",
            )
            return

        today = now_msk().date()
        count = collect_snapshot(self.gh, self.storage, self.cfg, today)
        self.storage.state_set("last_snapshot_date", today.isoformat())
        self.storage.log_run("top_request", "ok", f"repos={count} chat={chat_id}")
        top = compute_popularity_top(self.storage, self.cfg, today)
        if not top:
            self.tg.send_message(
                chat_id,
                "Пока нет топа за последние 24 часа: нужны два ежедневных среза "
                "с приростом звёзд или форков. Попробуйте завтра.",
            )
            return

        comments = [
            fallback_comment(meta, stars_delta, forks_delta)
            for meta, stars_delta, forks_delta in top
        ]
        chunks = build_popularity_post(top, comments)
        self.tg.send_chunks([chat_id], chunks)

    def handle_update(self, update: dict) -> None:
        self.offset = int(update.get("update_id", 0)) + 1
        message = update.get("message") or {}
        text = (message.get("text") or "").strip()
        command = text.split()[0].split("@")[0].lower() if text else ""
        chat_id = int((message.get("chat") or {}).get("id") or 0)
        sender_id = int((message.get("from") or {}).get("id") or 0)
        if command == "/top" and chat_id:
            try:
                self.handle_top_request(chat_id)
            except Exception as exc:
                log.exception("Запрос /top не выполнен")
                self.storage.log_run("top_request", "error", str(exc)[:300])
                try:
                    self.tg.send_message(
                        chat_id,
                        "Не удалось обновить топ. Ошибка записана в журнал; попробуйте позже.",
                    )
                except TelegramError:
                    log.exception("Не удалось сообщить об ошибке запроса /top")
            return
        if not text or sender_id != self.cfg.admin_chat_id:
            return
        try:
            reply = self.dispatch(text)
        except Exception as exc:
            log.exception("Команда %s упала", text.split()[0])
            self.storage.log_run("command", "error", f"{text}: {exc}"[:300])
            reply = f"Ошибка при выполнении команды: {exc}"
        if reply:
            try:
                self.tg.send_message(self.cfg.admin_chat_id, reply)
            except TelegramError as exc:
                log.error("Не удалось отправить ответ: %s", exc)

    def poll_once(self) -> None:
        try:
            updates = self.tg.get_updates(self.offset, poll_timeout=45)
        except TelegramError as exc:
            log.warning("getUpdates: %s", exc)
            time.sleep(5)
            return
        for update in updates:
            self.handle_update(update)

    def run(self) -> None:
        cfg = self.cfg
        log.info("Демон запущен: ежедневный выпуск в %02d:00 МСК, срезы ежедневно в %02d:00 МСК",
                 cfg.publish_hour, cfg.snapshot_hour)
        governing = governing_publish_date(cfg.publish_hour)
        last = self.storage.state_get("last_publish_date")
        if not last and cfg.publish_on_start:
            log.info("PUBLISH_ON_START=1: публикую первый выпуск сразу")
            self.run_daily()
        elif not last:
            self.storage.state_set("last_publish_date", governing.isoformat())
        elif last and governing.isoformat() > last:
            log.info("Пропущенная публикация, выполняю догоняющий выпуск")
            self.run_daily()
        errors = 0
        while True:
            try:
                self.tick()
                self.poll_once()
                errors = 0
            except KeyboardInterrupt:
                log.info("Остановка по Ctrl+C")
                return
            except Exception:
                log.exception("Ошибка основного цикла")
                errors += 1
                time.sleep(min(10 * errors, 120))


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Топ популярных GitHub-репозиториев для Telegram-каналов")
    parser.add_argument("mode", choices=["listen", "snapshot", "test", "publish",
                                         "dryrun", "status"],
                        help="режим запуска")
    parser.add_argument("--env", default=None, help="путь к .env (по умолчанию .env проекта)")
    args = parser.parse_args(argv)

    try:
        cfg = load_config(args.env)
    except ConfigError as exc:
        print(f"ОШИБКА КОНФИГУРАЦИИ:\n{exc}", file=sys.stderr)
        return 2
    setup_logging(cfg.log_level)

    storage = Storage(cfg.db_path)
    gh = GitHubClient(cfg.github_token, cfg.request_timeout)
    llm = LLMClient(cfg.openrouter_api_key, cfg.openrouter_models,
                    timeout=max(cfg.request_timeout, 60))
    tg = TelegramClient(cfg.telegram_token, timeout=cfg.request_timeout + 30)

    if args.mode == "listen":
        Daemon(cfg).run()
    elif args.mode == "snapshot":
        count = collect_snapshot(gh, storage, cfg, now_msk().date())
        storage.state_set("last_snapshot_date", now_msk().date().isoformat())
        print(f"OK: срез сохранён, репозиториев: {count}")
    elif args.mode == "test":
        print(run_test(cfg, storage, gh, llm, tg))
    elif args.mode == "publish":
        print(run_publish(cfg, storage, gh, llm, tg))
    elif args.mode == "dryrun":
        today = now_msk().date()
        if storage.state_get("last_snapshot_date") != today.isoformat():
            collect_snapshot(gh, storage, cfg, today)
            storage.state_set("last_snapshot_date", today.isoformat())
        top = compute_popularity_top(storage, cfg, today)
        comments = [fallback_comment(meta, stars_delta, forks_delta)
                    for meta, stars_delta, forks_delta in top]
        chunks = build_popularity_post(top, comments) if top else []
        print(f"Топ популярности: {len(top)} позиций, сообщений: {len(chunks)}")
        for number, chunk in enumerate(chunks, start=1):
            print(f"----- сообщение {number} ({len(chunk)} символов) -----")
            print(chunk)
    elif args.mode == "status":
        print(status_text(cfg, storage))
    storage.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
