"""Клиент Telegram Bot API: отправка сообщений (HTML) и long polling.

Ключевые защиты: повтор при 429 с учётом retry_after, откат на простой текст,
если разметка HTML не разобралась, лимит длины сообщения 4096 символов.
"""
from __future__ import annotations

import logging
import re
import time

import requests

log = logging.getLogger("telegram")

TAG_RE = re.compile(r"<[^>]+>")
TELEGRAM_LIMIT = 4096


class TelegramError(Exception):
    """Ошибка при обращении к Telegram Bot API (после всех повторов)."""


def strip_html(text: str) -> str:
    return TAG_RE.sub("", text)


class TelegramClient:
    def __init__(self, token: str, timeout: int = 70):
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.timeout = timeout  # должно быть больше таймаута long polling

    def _call(self, method: str, payload: dict) -> dict:
        last_error: TelegramError | None = None
        for attempt in range(2):
            try:
                resp = requests.post(f"{self.base_url}/{method}",
                                     json=payload, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = TelegramError(f"Сеть: {exc}")
                time.sleep(3)
                continue
            if resp.status_code == 429:
                retry_after = 5
                try:
                    body = resp.json()
                    retry_after = int(body.get("parameters", {}).get("retry_after", 5))
                except (ValueError, AttributeError):
                    pass
                log.warning("Telegram 429, пауза %s c", retry_after)
                time.sleep(min(retry_after + 1, 60))
                last_error = TelegramError("429 после повтора")
                continue
            try:
                data = resp.json()
            except ValueError as exc:
                raise TelegramError(f"Telegram {method}: некорректный ответ HTTP "
                                    f"{resp.status_code}") from exc
            if data.get("ok"):
                return data
            raise TelegramError(f"Telegram {method}: "
                                f"{data.get('description', 'неизвестная ошибка')}")
        raise last_error or TelegramError("Превышено число попыток")

    def send_message(self, chat_id: int, text: str) -> None:
        """Отправка одного сообщения. Если HTML не разобрался - шлём без разметки."""
        text = text[:TELEGRAM_LIMIT]
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            self._call("sendMessage", payload)
            return
        except TelegramError as exc:
            if "parse entities" not in str(exc).lower():
                raise
        log.warning("HTML-разметка не принята, отправляю как простой текст")
        self._call("sendMessage", {
            "chat_id": chat_id,
            "text": strip_html(text),
            "disable_web_page_preview": True,
        })

    def get_updates(self, offset: int, poll_timeout: int = 45) -> list:
        data = self._call("getUpdates", {
            "offset": offset,
            "timeout": poll_timeout,
            "allowed_updates": ["message"],
        })
        return data.get("result", [])

    def send_chunks(self, chat_ids: list, chunks: list, pause: float = 0.8) -> None:
        """Рассылка частей поста по всем чатам с паузой против флуд-контроля."""
        for chat_id in chat_ids:
            for chunk in chunks:
                self.send_message(chat_id, chunk)
                time.sleep(pause)
