"""Клиент OpenRouter: генерация комментариев на русском с перебором моделей.

Особенности бесплатного тарифа, учтённые здесь:
- HTTP 200 может содержать объект error внутри тела (сбой провайдера);
- ответ может быть пустым (модель израсходовала max_tokens на рассуждения);
- 429 бывает как квотой, так и перегрузкой конкретного провайдера,
  поэтому перебираем список моделей, а не долбим одну.
"""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger("llm")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class LLMClient:
    def __init__(self, api_key: str, models: tuple, timeout: int = 120):
        self.api_key = (api_key or "").strip()
        self.models = list(models) or ["openrouter/free"]
        self.timeout = timeout

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def complete(self, prompt: str, max_tokens: int = 500,
                 temperature: float = 0.3) -> str | None:
        """Возвращает текст ответа или None, если ни одна модель не ответила.

        Не более 2 попыток на модель, затем переход к следующей.
        """
        if not self.available:
            return None
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        for model in self.models:
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            for attempt in range(2):
                try:
                    resp = requests.post(OPENROUTER_URL, headers=headers,
                                         json=payload, timeout=self.timeout)
                except requests.RequestException as exc:
                    log.warning("LLM: сетевая ошибка (%s), попытка %s", exc, attempt + 1)
                    time.sleep(3)
                    continue
                if resp.status_code == 429:
                    try:
                        wait = int(resp.headers.get("Retry-After", "0") or 0)
                    except ValueError:
                        wait = 0
                    log.warning("LLM 429 у модели %s, пауза %s c", model, wait or 10)
                    time.sleep(min(wait or 10, 60))
                    continue
                if resp.status_code >= 500:
                    time.sleep(5)
                    continue
                if resp.status_code != 200:
                    log.warning("LLM HTTP %s у модели %s: %s",
                                resp.status_code, model, resp.text[:150])
                    break  # переходим к следующей модели
                data = resp.json()
                if data.get("error"):
                    log.warning("LLM: ошибка внутри 200 у %s: %s",
                                model, str(data["error"])[:150])
                    break
                try:
                    content = (data["choices"][0]["message"]["content"] or "").strip()
                except (KeyError, IndexError, TypeError):
                    content = ""
                if not content:
                    log.warning("LLM: пустой ответ у модели %s", model)
                    break
                return content
        return None
