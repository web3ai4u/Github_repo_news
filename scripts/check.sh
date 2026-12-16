#!/usr/bin/env bash
# Быстрая проверка окружения VPS перед запуском. Секреты не печатает.
set -u
cd "$(dirname "$0")/.." || exit 1

fail() { echo "FAIL: $1"; exit 1; }

python3 --version >/dev/null 2>&1 || fail "python3 не найден"
[ -f .env ] || fail ".env не найден (выполните: cp .env.example .env)"
perms=$(stat -c %a .env 2>/dev/null || echo "000")
if [ "$perms" != "600" ]; then
  echo "WARN: права .env = $perms, выполните: chmod 600 .env"
fi
[ -d venv ] || fail "venv не найден (выполните шаг 3 из DEPLOY.md)"
venv/bin/python -c "import requests, dotenv" 2>/dev/null || fail "зависимости не установлены (venv/bin/pip install -r requirements.txt)"
venv/bin/python -m src.main status >/dev/null 2>&1 || fail "конфигурация не загружается (проверьте .env: venv/bin/python -m src.main status)"
echo "OK: базовые проверки пройдены"
